"""Conteo y encolado de calidad con una biblioteca temporal."""
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from batea import api_helpers, config, db, jobs, quality


class QualityApiTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        db.init()
        # El módulo abre la base al importarse. Usar la que acabamos de preparar.
        with patch.object(db, "init"):
            from batea import api
        self.api = api

    def test_pending_counts_in_one_query_without_checking_files(self):
        with db.conn() as c:
            c.executemany("INSERT INTO tracks(id) VALUES (?)", [(tid,) for tid in range(1, 7)])
            ver = quality.QUALITY_VERSION
            c.executemany(
                "INSERT INTO track_quality(track_id, info, measure, full, ver) VALUES (?, ?, ?, ?, ?)",
                [(2, "{}", None, 0, None), (3, "{}", "{}", 1, ver - 1), (4, "{}", "{}", 1, ver),
                 (5, '{"invalid": true}', None, 0, None), (6, "{}", None, 1, ver)],
            )
            statements = []
            body = self.api.TrackIds(track_ids=[1, 2, 3, 4, 5, 6, 6, 700])
            c.set_trace_callback(statements.append)
            with (patch.object(db, "conn", return_value=nullcontext(c)),
                  patch.object(quality.os, "stat") as stat,
                  patch.object(self.api, "real_path") as resolve,
                  patch.object(self.api, "reset_online_cache") as reset):
                self.assertEqual(self.api.quality_pending(body), {"count": 4})
            c.set_trace_callback(None)
            self.assertEqual(len(statements), 1, statements)
            stat.assert_not_called()
            resolve.assert_not_called()
            reset.assert_not_called()

            rows = api_helpers.query_tracks(c, "all", {})
            self.assertEqual({r["id"] for r in rows if r["quality_pending"]}, {1, 2, 3, 6})

    def test_listen_skips_empty_file_until_it_changes(self):
        path = self.root / "empty.wav"
        path.touch()
        with db.conn() as c:
            c.execute("INSERT INTO tracks(id, path) VALUES (1, ?)", (str(path),))
            self.assertIsNone(quality.get(c, 1, str(path)))
        with patch.object(self.api.analysis, "enqueue", return_value=jobs.Job("q", "analyze", "Análisis de audio")) as enqueue:
            self.assertEqual(self.api.quality_pending(self.api.TrackIds(track_ids=[1])), {"count": 0})
            for again in (False, True):
                self.assertEqual(self.api.quality_listen(self.api.QualityListen(track_ids=[1], again=again)), {"count": 0})
            enqueue.assert_not_called()

            path.write_bytes(b"replacement")
            self.assertEqual(self.api.quality_listen(self.api.QualityListen(track_ids=[1]))["id"], "q")
            enqueue.assert_called_once_with([str(path)], kind="quality", ids=[1])

    def test_combined_analysis_limits_music_to_local_tracks(self):
        local, rekordbox, missing = (self.root / f"{name}.wav" for name in ("local", "rb", "missing"))
        local.touch()
        rekordbox.touch()
        with db.conn() as c:
            c.executemany("INSERT INTO tracks(id, path, source) VALUES (?, ?, ?)", [
                (1, str(local), "local"), (2, str(rekordbox), "rekordbox"), (3, str(missing), "local"),
            ])
        body = self.api.AnalyzeTracks(track_ids=[1, 2, 3], quality_track_ids=[1, 2, 3, 2])
        with patch.object(self.api.analysis, "enqueue", return_value=jobs.Job("q", "analyze", "Análisis de audio")) as enqueue:
            self.assertEqual(self.api.analyze_tracks(body)["id"], "q")
            enqueue.assert_called_once_with([str(local)], ids=[1], quality_after=[(1, str(local)), (2, str(rekordbox))])

    def test_combined_analysis_skips_current_quality_and_detects_changed_files(self):
        paths = {tid: self.root / f"{tid}.wav" for tid in range(1, 6)}
        for path in paths.values():
            path.touch()
        ver = quality.QUALITY_VERSION
        with db.conn() as c:
            c.executemany("INSERT INTO tracks(id, path, source) VALUES (?, ?, 'local')",
                          [(tid, str(path)) for tid, path in paths.items()])
            c.executemany(
                """INSERT INTO track_quality(track_id, path, size, mtime, info, measure, full, ver)
                   VALUES (?, ?, 0, ?, '{}', ?, ?, ?)""",
                [(tid, str(paths[tid]), paths[tid].stat().st_mtime, measure, full, version)
                 for tid, measure, full, version in [(1, "{}", 1, ver), (2, "{}", 1, ver),
                                                      (3, "{}", 1, ver - 1), (4, None, 0, None)]],
            )
        paths[2].write_bytes(b"changed")
        body = self.api.AnalyzeTracks(track_ids=[1], quality_track_ids=list(paths))
        with patch.object(self.api.analysis, "enqueue", return_value=jobs.Job("q", "analyze", "Análisis de audio")) as enqueue:
            self.assertEqual(self.api.quality_pending(body.model_copy(update={"track_ids": list(paths)})), {"count": 3})
            self.assertEqual(self.api.analyze_tracks(body)["id"], "q")
            enqueue.assert_called_once_with(
                [str(paths[1])], ids=[1], quality_after=[(tid, str(paths[tid])) for tid in (2, 3, 4, 5)],
            )

    def test_listen_requires_confirmation_above_200_candidates(self):
        candidates = [(i, f"{i}.wav") for i in range(1, 202)]
        body = self.api.QualityListen(track_ids=[tid for tid, _ in candidates])
        with (patch.object(self.api, "_quality_candidates", return_value=candidates) as find,
              patch.object(self.api.analysis, "enqueue", return_value=jobs.Job("q", "analyze", "Análisis de audio")) as enqueue):
            self.assertEqual(self.api.quality_listen(body), {"count": 201})
            enqueue.assert_not_called()
            self.assertEqual(self.api.quality_listen(body.model_copy(update={"confirmed": True}))["id"], "q")
            enqueue.assert_called_once_with([path for _, path in candidates], kind="quality", ids=body.track_ids)
            find.return_value = candidates[:200]
            enqueue.reset_mock()
            self.assertEqual(self.api.quality_listen(body)["id"], "q")
            enqueue.assert_called_once()
