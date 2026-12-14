"""La fila comparte el decodificador y registra el resultado de cada trabajo."""
import sys
import tempfile
import time
import unittest
from concurrent.futures import Future
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from batea import analysis, config, db, jobs, keyfill, quality, rbsync


class InlinePool:
    def __init__(self, **_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def submit(self, fn, path):
        future = Future()
        try:
            future.set_result(fn(path))
        except Exception as exc:
            future.set_exception(exc)
        return future


def finish(job):
    deadline = time.monotonic() + 5
    while job.finished is None and time.monotonic() < deadline:
        time.sleep(0.01)
    if job.finished is None or job.status != "done":
        raise AssertionError(f"Job {job.label}: {job.status} · {job.message}")
    return job.result


class AnalysisQueueTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DB_PATH", root / "batea.db"))
        self.paths = [str(root / f"{i}.wav") for i in (1, 2, 3)]
        for path in self.paths:
            Path(path).touch()
        self.ids = dict(zip(self.paths, (1, 2, 3)))
        with db.conn() as c:
            c.executescript(db.SCHEMA)
            c.executemany("INSERT INTO tracks(path, id, source) VALUES (?, ?, 'local')", self.ids.items())
        self.enterContext(patch.object(analysis, "ProcessPoolExecutor", InlinePool))
        self.calls = []
        self.music = self.enterContext(patch.object(analysis, "analyze_file", side_effect=self.analyze))
        self.enterContext(patch.object(quality, "check_file", side_effect=self.listen))
        self.save_quality = self.enterContext(patch.object(quality, "save"))
        self.enterContext(patch.object(analysis, "_store", side_effect=lambda res, tid: self.ids[res["path"]]))
        self.recompute = self.enterContext(patch.object(rbsync, "recompute_energy"))

    def analyze(self, path):
        self.calls.append(("music", path))
        return {"path": path}

    def listen(self, path):
        self.calls.append(("quality", path))
        return {"info": {}, "measure": {}, "stat": (1, 1.0)}

    def block_music(self):
        started, release = Event(), Event()

        def work(path):
            started.set()
            if not release.wait(5):
                raise AssertionError("no se liberó el análisis")
            return self.analyze(path)

        self.music.side_effect = work
        return started, release

    def test_kinds_are_independent_and_dedupe_running_and_pending(self):
        path, second, _ = self.paths
        started, release = self.block_music()
        job = analysis.enqueue([path], ids=[1])
        try:
            self.assertTrue(started.wait(5))
            self.assertIs(analysis.enqueue([path, second, second], ids=[1, 2, 2]), job)
            self.assertIs(analysis.enqueue([path, path], kind="quality", ids=[1, 1]), job)
            now, waiting, progress_job, _, completed = analysis.queued(job.id)
            self.assertEqual(now, ("music", path, 1))
            self.assertEqual(waiting, [("music", second, 2), ("quality", path, 1)])
            self.assertEqual(progress_job, job.id)
            self.assertEqual(completed, [])
        finally:
            release.set()
            finish(job)
        self.assertEqual(self.calls, [("music", path), ("music", second), ("quality", path)])
        self.assertEqual(analysis.queued(job.id, after=1)[-1], [("music", 2), ("quality", 1)])
        self.recompute.assert_called_once()

    def test_music_alone_ignores_the_old_quality_preference(self):
        with db.conn() as c:
            db.set_meta(c, "quality_after_music", "1")
        result = finish(analysis.enqueue(self.paths[:1]))
        self.assertEqual(self.calls, [("music", self.paths[0])])
        self.save_quality.assert_not_called()
        self.assertNotIn("quality_follow_up", result)

    def test_explicit_quality_follows_all_music_and_includes_extra_tracks(self):
        first, second, third = self.paths
        started, release = self.block_music()
        job = analysis.enqueue([first], ids=[1])
        try:
            self.assertTrue(started.wait(5))
            analysis.enqueue([second], kind="quality", ids=[2])
            self.assertIs(analysis.enqueue(
                [first, second], ids=[1, 2], quality_after=[(1, first), (2, second), (3, third)],
            ), job)
        finally:
            release.set()
            finish(job)
        self.assertEqual(self.calls, [("music", first), ("music", second),
                                      ("quality", first), ("quality", second), ("quality", third)])
        self.assertEqual([c.args[1] for c in self.save_quality.call_args_list], [1, 2, 3])
        self.recompute.assert_called_once()

    def test_quality_persists_an_invalid_header_as_provisional(self):
        path = self.paths[0]
        invalid = {"invalid": True, "size": 0}
        snapshot = (0, 1.0)
        quality.check_file.side_effect = None
        quality.check_file.return_value = {"info": invalid, "measure": None, "stat": snapshot}

        job = analysis.enqueue([path], kind="quality", ids=[1])
        result = finish(job)
        self.save_quality.assert_called_once()
        self.assertEqual(self.save_quality.call_args.args[1:], (1, path, invalid, None))
        self.assertEqual(self.save_quality.call_args.kwargs, {"expected": snapshot})
        self.assertEqual(result["errores"], 1)
        self.assertEqual(analysis.queued(job.id)[-1], [("quality", 1)])
        self.assertEqual(job.label, "Análisis de audio")

    def test_quality_only_does_not_recompute_energy(self):
        finish(analysis.enqueue(self.paths[:1], kind="quality", ids=[1]))
        self.assertEqual(self.calls, [("quality", self.paths[0])])
        self.recompute.assert_not_called()

    def test_cancel_reports_only_the_item_that_actually_finished(self):
        started, release = self.block_music()
        job = analysis.enqueue(self.paths, ids=[1, 2, 3])
        try:
            self.assertTrue(started.wait(5))
            self.assertTrue(jobs.cancel(job.id))
            self.assertEqual(analysis.queued(job.id)[1], [])
        finally:
            release.set()
            finish(job)
        self.assertEqual(analysis.queued(job.id)[-1], [("music", 1)])
        self.assertEqual(self.calls, [("music", self.paths[0])])

    def test_queue_does_not_inherit_another_analyze_job(self):
        release = Event()
        unrelated = jobs.start("analyze", "Otro trabajo", lambda _: release.wait(5) and {})
        try:
            job = analysis.enqueue(self.paths[:1])
            self.assertIsNot(job, unrelated)
            finish(job)
            self.assertEqual(self.calls, [("music", self.paths[0])])
        finally:
            release.set()
            finish(unrelated)

    def test_keyfill_waits_for_the_queue(self):
        started, release = self.block_music()
        entered_keyfill = Event()
        job = analysis.enqueue(self.paths[:1])
        key_job = None
        try:
            self.assertTrue(started.wait(5))
            with patch.object(keyfill, "_run", side_effect=lambda _: entered_keyfill.set() or {}):
                key_job = jobs.start("keys", "Completando tonalidades", keyfill.run)
                self.assertFalse(entered_keyfill.wait(0.2))
                self.assertIn("Esperando", key_job.message)
                release.set()
                finish(key_job)
                self.assertTrue(entered_keyfill.is_set())
        finally:
            release.set()
            finish(job)


class AnalyzeFileTest(unittest.TestCase):
    def test_music_decoder_does_not_listen_to_quality(self):
        y = np.zeros(analysis.SR * 5)
        librosa = SimpleNamespace(
            stft=lambda *_a, **_k: np.ones((1025, 4)),
            fft_frequencies=lambda **_: np.linspace(0, analysis.SR / 2, 1025),
            onset=SimpleNamespace(onset_strength=lambda **_: np.zeros(4)),
            feature=SimpleNamespace(rms=lambda **_: np.ones((1, 4))),
        )
        with (
            patch.dict(sys.modules, {"librosa": librosa}),
            patch.object(analysis, "read_tags", return_value={}),
            patch.object(analysis, "_load", return_value=(y, y)),
            patch.object(analysis.tempo, "estimate", return_value=140),
            patch.object(keyfill, "detect_key_audio", return_value=("8A", 1.0)),
            patch.object(analysis.features, "compute", return_value=None),
            patch.object(analysis.features, "waveform", return_value={}),
            patch.object(quality, "check_file") as check_quality,
        ):
            result = analysis.analyze_file("tema.wav")
        self.assertEqual(result["bpm"], 140)
        self.assertEqual(result["key"], "8A")
        self.assertNotIn("quality", result)
        check_quality.assert_not_called()


if __name__ == "__main__":
    unittest.main()
