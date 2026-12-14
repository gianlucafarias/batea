"""Plan del set y mezclas guardadas sobre una biblioteca temporal."""
import unittest

from tests.test_crate_edits import run


class SetPlanTests(unittest.TestCase):
    def test_orden_real_sin_filtros_y_sesion_con_repeticiones(self):
        result = run("""
from batea import universe
with db.conn() as c:
    session = c.execute("INSERT INTO crates(name, kind) VALUES ('Historial', 'session')").lastrowid
    c.executemany("INSERT INTO session_plays VALUES (?,?,?)",
                  [(session, 5, b), (session, 1, a), (session, 4, d), (session, 2, a)])
    c.execute("INSERT INTO crate_tracks VALUES (?,?,?)", (session, e, 1))
    c.execute("UPDATE tracks SET hidden=1 WHERE id=?", (d,))
    c.execute("UPDATE crate_tracks SET position=0 WHERE crate_id=? AND track_id=?", (crate, d))
    c.execute("INSERT INTO crate_order VALUES (?,?,?)", (crate, e, 1))  # Solo rige en playlists.
    other = c.execute("INSERT INTO crates(name, kind) VALUES ('Universo', 'user')").lastrowid
    c.execute("INSERT INTO crate_tracks VALUES (?,?,?)", (other, e, 1))
    uid = c.execute("INSERT INTO universes(name, crate_ids) VALUES ('U', ?)", (json.dumps([other]),)).lastrowid
    universe.set_active(c, uid)
playlist_before = api.set_plan(rb)
api.reorder_crate(rb, api.TrackOrder(track_ids=[e, d, c3, b, a]))
with db.conn() as c:
    new = c.execute("INSERT INTO tracks(path, title) VALUES ('/x/nuevo.mp3', 'Nuevo')").lastrowid
    c.execute("INSERT INTO crate_tracks VALUES (?,?,?)", (rb, new, 0))
print(json.dumps({'ids': ids, 'new': new, 'crate': api.set_plan(crate), 'playlist_before': playlist_before,
                  'playlist_after': api.set_plan(rb), 'session': api.set_plan(session)}))
""")
        a, b, c, d, e = result["ids"]
        for name, expected, editable in [
            ("crate", [d, a, b, c, e], True),
            ("playlist_before", [a, b, c, d, e], True),
            ("playlist_after", [e, d, c, b, a, result["new"]], True),
            ("session", [a, a, d, b], False),
        ]:
            with self.subTest(name=name):
                plan = result[name]
                self.assertEqual([item["track_id"] for item in plan["items"]], expected)
                self.assertEqual([item["occ"] for item in plan["items"]], list(range(len(expected))))
                self.assertEqual(plan["crate"]["editable"], editable)
                self.assertFalse(plan["truncated"])
        self.assertEqual(result["session"]["transitions"][0]["skip_reason"], "same_track")

    def test_graves_por_compas_acota_el_final(self):
        from batea import setplan
        wave = {"low": [255] * 10, "duration": 10.0}
        lows = setplan._low_by_bar(wave, [0.0, 4.0, 8.0], 12.0)  # el último compás se pasa del final de la waveform
        self.assertEqual(lows, [1.0, 1.0, 1.0])

    def test_sesion_sin_secuencia_usa_la_lista_de_temas(self):
        result = run("""
with db.conn() as c:
    session = c.execute("INSERT INTO crates(name, kind) VALUES ('Vacía', 'session')").lastrowid
    c.executemany("INSERT INTO crate_tracks VALUES (?,?,?)", [(session, b, 1), (session, a, 0), (session, c3, 2)])
print(json.dumps({'ids': ids, 'plan': api.set_plan(session)}))
""")
        a, b, c3 = result["ids"][:3]
        self.assertEqual([i["track_id"] for i in result["plan"]["items"]], [a, b, c3])

    def test_limite_de_apariciones_y_errores(self):
        result = run("""
from fastapi import HTTPException
with db.conn() as c:
    session = c.execute("INSERT INTO crates(name, kind) VALUES ('Historial', 'session')").lastrowid
    c.executemany("INSERT INTO session_plays VALUES (?,?,?)", [(session, i, a) for i in range(300)])
    smart = c.execute("INSERT INTO crates(name, kind) VALUES ('Inteligente', 'smart')").lastrowid
    folder = c.execute("INSERT INTO crates(name, kind) VALUES ('Carpeta', 'folder')").lastrowid
full = api.set_plan(session)
with db.conn() as c:
    c.execute("INSERT INTO session_plays VALUES (?,?,?)", (session, 300, b))
truncated = api.set_plan(session)
errors = []
for cid in (smart, folder, -1):
    try:
        api.set_plan(cid)
    except HTTPException as e:
        errors.append([e.status_code, e.detail])
print(json.dumps({'before': full['truncated'], 'after': truncated['truncated'], 'errors': errors,
                  'n': len(truncated['items']), 'transitions': len(truncated['transitions']), 'last': truncated['items'][-1]}))
""")
        self.assertFalse(result["before"])
        self.assertTrue(result["after"])
        self.assertEqual((result["n"], result["transitions"], result["last"]["occ"]), (300, 299, 299))
        self.assertEqual([error[0] for error in result["errors"]], [400, 400, 404])
        self.assertIn("Podés crear un set", result["errors"][0][1])

    def test_plan_usa_misma_grilla_y_cues_efectivas(self):
        result = run("""
import struct
from batea import analysis, config, cues
anlz_dir = config.APP_DIR / 'anlz'
anlz_dir.mkdir()
beats = b''.join(struct.pack('>HHI', i % 4 + 1, 12000, 250 + i * 500) for i in range(384))
(anlz_dir / 'ANLZ0000.DAT').write_bytes(b'PMAI' + struct.pack('>I', 8) + b'PQTZ' +
                                       struct.pack('>II', 12, 12 + len(beats)) + beats)
audio = config.APP_DIR / 'tema.mp3'
audio.touch()
with db.conn() as c:
    c.execute("UPDATE tracks SET path=?, duration=192, intro_bars=32, outro_bars=32", (str(audio),))
    c.execute("UPDATE tracks SET bpm=100, anlz_dir=? WHERE id IN (?,?)", (str(anlz_dir), a, b))
    c.execute("UPDATE tracks SET bpm=NULL WHERE id=?", (e,))
    c.execute("INSERT INTO rb_cues(track_id, kind, in_ms, comment) VALUES (?,1,2000,'in')", (b,))
    cues.save_user(c, b, [{'kind': 'hot', 'slot': 0, 'name': 'Empezá', 'start_ms': 18000}])
    cues.save_user(c, a, [{'kind': 'memory', 'name': 'Mix Out', 'start_ms': 100250}])
api.put_grid(b, api.GridIn(inizio=0, bpm=120))
for tid in [a, b, c3]:
    analysis.waveform_cache(tid).write_text(json.dumps({'duration': 192, 'downbeats': [0., 1., 2.], 'low': [20] * 384}))
plan = api.set_plan(crate)
grids = [api.grid(tid) for tid in ids]
print(json.dumps({'plan': plan, 'grids': grids}))
""")
        plan = result["plan"]
        grid_sources = ["rekordbox", "user", "analysis", "bpm", "none"]
        self.assertEqual([item["grid"] for item in plan["items"]], grid_sources)
        self.assertEqual([item["bars"] for item in plan["items"]], [len(g["downbeats"]) for g in result["grids"]])
        self.assertEqual([g["approx"] for g in result["grids"]], [False, False, True, True, True])
        self.assertEqual(result["grids"][0]["downbeats"][:2], [0.25, 2.25])
        self.assertEqual(result["grids"][2]["downbeats"], [0.0, 1.0, 2.0])
        self.assertEqual(result["grids"][3]["downbeats"][:2], [0.0, 1.875])
        self.assertEqual(result["grids"][4]["downbeats"], [])
        self.assertEqual(set(result["grids"][0]), {"bpm", "duration", "downbeats", "approx", "stale", "intro_bars", "outro_bars"})
        self.assertEqual(result["grids"][1]["bpm"], 120)
        self.assertTrue(result["grids"][1]["user"])
        self.assertEqual(plan["items"][1]["bpm"], 120)
        transition = plan["transitions"][0]
        self.assertEqual(transition["mix"]["mixBar"], 48)
        self.assertEqual(transition["mix"]["startBar"], 9)
        self.assertEqual(transition["mix"]["style"], "cut")  # 100 → 120 BPM, aunque los dos tengan pocos graves.
        self.assertEqual([t["skip_reason"] for t in plan["transitions"]], [None, None, "no_grid", "no_grid"])

    def test_guardada_dirigida_eliminar_y_saltear(self):
        result = run("""
from batea import analysis, config
audio = config.APP_DIR / 'copia.mp3'
audio.touch()
with db.conn() as c:
    c.execute("UPDATE tracks SET path=? WHERE id IN (?,?,?)", (str(audio), b, d, e))
    c.execute("UPDATE tracks SET bpm=120, duration=192, intro_bars=32, outro_bars=32 WHERE id<>?", (d,))
    c.executemany("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', ?)",
                  [(str(audio), a), (str(config.APP_DIR / 'ruta-vieja.mp3'), c3)])
    session = c.execute("INSERT INTO crates(name, kind) VALUES ('Historial', 'session')").lastrowid
    c.executemany("INSERT INTO session_plays VALUES (?,?,?)",
                  [(session, i, t) for i, t in enumerate([a, a, b, a, c3, d, e])])
for tid in [a, b]:
    api.put_grid(tid, api.GridIn(inizio=0, bpm=120))
    analysis.waveform_cache(tid).write_text(json.dumps({'duration': 192, 'low': [20] * 384}))
saved = {'v': 1, 'mixBar': 27, 'automation': {'x': [{'at': 0, 'v': 0}]}, 'tune': {'sync': True}}
api.put_mix_settings(a, b, api.MixSettingsIn(settings=saved))
api.put_mix_settings(a, c3, api.MixSettingsIn(settings={}))
api.put_mix_settings(d, e, api.MixSettingsIn(settings={}))
api.create_relation(api.RelationIn(a=a, b=b, kind='avoid'))
before = api.set_plan(session)
deleted = api.delete_mix_settings(a, b)
again = api.delete_mix_settings(a, b)
after = api.set_plan(session)
api.put_mix_settings(b, a, api.MixSettingsIn(settings={'mixBar': 8}))
api.delete_mix_settings(a, b)
with db.conn() as c:
    saved_count = c.execute("SELECT COUNT(*) FROM mix_settings").fetchone()[0]
print(json.dumps({'before': before, 'after': after, 'saved': saved, 'deleted': deleted, 'again': again,
                  'reverse': api.get_mix_settings(b, a), 'saved_count': saved_count}))
""")
        before = result["before"]["transitions"]
        self.assertEqual([t["source"] for t in before], ["skip", "saved", "auto", "skip", "skip", "skip"])
        self.assertEqual([t["skip_reason"] for t in before], ["same_track", None, None, "offline", "offline", "no_grid"])
        self.assertEqual(before[1]["mix"], result["saved"])
        self.assertIsNone(before[1]["confidence"])
        self.assertIsNone(before[3]["mix"])
        self.assertEqual(before[2]["mix"]["style"], "blend")
        self.assertIn("Marcaste este par para evitar", before[2]["warnings"])
        self.assertEqual(result["deleted"], {"ok": True, "deleted": True})
        self.assertEqual(result["again"], {"ok": True, "deleted": False})
        self.assertEqual(result["after"]["transitions"][1]["source"], "auto")
        self.assertEqual(result["reverse"]["saved"], {"mixBar": 8})
        self.assertEqual(result["saved_count"], 3)
