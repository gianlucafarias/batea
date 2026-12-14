"""agents.test(): lo mismo con selectors (macOS) y con un hilo lector (Windows), con un servidor MCP de mentira."""
import sys
import unittest
from unittest.mock import patch

from batea import agents, plataforma

SERVIDOR = r"""
import json, sys, time
for line in sys.stdin:
    m = json.loads(line)
    if m.get("id") == 1:
        print(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}), flush=True)
    if m.get("id") == 2:
        time.sleep(0.3)   # como un servidor real: la respuesta no llega pegada a la anterior (selectors no ve lo ya leído al buffer)
        print(json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "a"}, {"name": "b"}, {"name": "ñ"}]}}), flush=True)
"""
VARIANTES = (True,) if sys.platform == "win32" else (False, True)   # selectors no funciona con pipes en Windows
CAE = "import sys; print('no pude arrancar', file=sys.stderr); sys.exit(1)"


class AgentsTestTests(unittest.TestCase):
    def correr(self, codigo, windows):
        spec = {"command": sys.executable, "args": ["-c", codigo], "env": {}}
        with patch.object(agents, "spec", return_value=spec), patch.object(plataforma, "ES_WINDOWS", windows):
            return agents.test()

    def test_responde_con_selectors_y_con_hilo(self):
        for windows in VARIANTES:
            with self.subTest(windows=windows):
                r = self.correr(SERVIDOR, windows)
                self.assertEqual(r, {"ok": True, "tools": 3, "message": "Funciona: 3 herramientas disponibles"})

    def test_servidor_que_no_arranca(self):
        for windows in VARIANTES:
            with self.subTest(windows=windows):
                r = self.correr(CAE, windows)
                self.assertFalse(r["ok"])
                self.assertIn("no pude arrancar", r["message"])


if __name__ == "__main__":
    unittest.main()
