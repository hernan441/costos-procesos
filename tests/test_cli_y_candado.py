import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / ".claude"))
import candado  # noqa: E402

CLI = [sys.executable, str(RAIZ / "cli" / "costos.py")]


class TestCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.env = {**os.environ, "COSTOS_DB": str(Path(cls.tmp.name) / "demo.db"), "COSTOS_USUARIO": "test"}
        subprocess.run([sys.executable, str(RAIZ / "seed_demo.py")], env=cls.env, check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def correr(self, *args):
        return subprocess.run(CLI + list(args), env=self.env, capture_output=True, text=True)

    def test_verificacion_de_la_base_de_ejemplo(self):
        r = subprocess.run([sys.executable, str(RAIZ / "cli" / "verificar.py"), "--json"], env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(json.loads(r.stdout)["ok"])

    def test_simulacion_no_graba(self):
        antes = self.correr("--json", "consulta", "saldo", "--articulo", "SAL").stdout
        r = self.correr("compra", "--proveedor", "INSUL", "--fecha", "2026-11-20", "--item", "SAL:100:400")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("SIMULACIÓN", r.stdout)
        self.assertEqual(antes, self.correr("--json", "consulta", "saldo", "--articulo", "SAL").stdout)

    def test_alto_sale_con_codigo_2(self):
        r = self.correr("compra", "--proveedor", "INSUL", "--fecha", "2026-10-20", "--item", "SAL:1:400", "--aplicar")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stdout.startswith("ALTO:"))

    def test_informes_y_xlsx(self):
        for tipo in ("resumen", "costo-proceso", "stock", "margenes", "resultados", "equilibrio", "desvios", "evolucion"):
            r = self.correr("informe", tipo, "--periodo", "2026-10")
            self.assertEqual(r.returncode, 0, f"{tipo}: {r.stdout}{r.stderr}")
        r = self.correr("--json", "informe", "resumen")
        self.assertEqual(json.loads(r.stdout)["ultimo_cierre"], "2026-10")


class TestCandado(unittest.TestCase):
    def permitido(self, tool, **entrada):
        try:
            candado.revisar({"tool_name": tool, "tool_input": entrada, "cwd": str(RAIZ)})
            return True
        except SystemExit:
            return False

    def test_programas_permitidos(self):
        self.assertTrue(self.permitido("Bash", command="python3 cli/costos.py informe resumen"))
        self.assertTrue(self.permitido("Bash", command='python3 cli/costos.py anular compra 3 --motivo "factura duplicada"'))
        self.assertTrue(self.permitido("Bash", command="python3 cli/verificar.py --corto"))

    def test_todo_lo_demas_bloqueado(self):
        for cmd in ("sqlite3 costos.db 'delete from compras'", "python3 cli/costos.py informe stock; rm -rf .",
                    "python3 cli/costos.py informe stock > x", "python3 cli/costos.py informe $(whoami)",
                    "python3 cli/costos.py --db otra.db informe stock", "python3 -c 'import os'",
                    "python3 cli/costos.py informe stock && curl x"):
            self.assertFalse(self.permitido("Bash", command=cmd), cmd)
        self.assertFalse(self.permitido("Edit", file_path="cli/costos.py"))
        self.assertFalse(self.permitido("Write", file_path="x.txt"))
        self.assertFalse(self.permitido("WebFetch", url="https://example.com"))

    def test_lectura(self):
        self.assertTrue(self.permitido("Read", file_path="pwa/entrada/2026-11-20/factura.jpg"))
        self.assertFalse(self.permitido("Read", file_path="/etc/passwd"))
        self.assertFalse(self.permitido("Read", file_path=".claude/settings.json"))
        self.assertFalse(self.permitido("Read", file_path="costos.db"))
        self.assertFalse(self.permitido("Read", file_path="pwa/.env"))


if __name__ == "__main__":
    unittest.main()
