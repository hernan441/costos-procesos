"""Ejercicio clásico de costeo por procesos, resuelto a mano.

Mes 1 — Proceso A: recibe 1.000 u; termina 800; quedan 150 en proceso (MP 100 %, conversión 40 %);
merma normal 30, anormal 20. MP $ 9.700; MOD $ 2.900 (29 h × $ 100); CIF $ 1.500.
    UE MP   = 800 + 150 + 20       = 970  → $ 10,00
    UE CONV = 800 + 150×0,4 + 20   = 880  → $ 4.400 / 880 = $ 5,00
    Terminadas 800 × 15 = 12.000 · Final 150×10 + 60×5 = 1.800 · Anormal 20 × 15 = 300 → total 14.100 ✓
Mes 1 — Proceso B: recibe 800 ($ 12.000); termina 700; quedan 100 (MP 0 %, conversión 50 %).
MP $ 1.400; conversión $ 1.500 (MOD 1.000 + CIF 500).
    UE TP 800 → 15 · UE MP 700 → 2 · UE CONV 750 → 2
    Terminadas 700 × 19 = 13.300 · Final 100×15 + 50×2 = 1.600 → total 14.900 ✓
Mes 2 — Proceso A (promedio ponderado): inicial 150 u (MP 1.500, conv 300); recibe 850; termina 900;
quedan 100 (MP 100 %, conversión 50 %). MP período 8.500; conversión período 4.925 (MOD 3.425 + CIF 1.500).
    UE MP 1.000 → 10 · UE CONV 950 → 5.225 / 950 = 5,50
    Terminadas 900 × 15,5 = 13.950 · Final 100×10 + 50×5,5 = 1.275 → total 15.225 ✓
"""
from base import BaseTest
from db.conexion import transaccion
from motor import cierre, compras, maestros, produccion, ventas
from motor.comun import Alto


class TestCierrePorProcesos(BaseTest):
    def cargar_mes1(self):
        c = self.con
        maestros.abrir_periodo(c, "2026-01")
        compras.registrar(c, proveedor="PROV", fecha="2026-01-02", items=["X:970:10", "Y:700:2"])
        produccion.consumo(c, proceso="A", fecha="2026-01-03", items=["X:970"])
        produccion.horas(c, proceso="A", fecha="2026-01-10", categoria="OP", horas=29)
        produccion.gasto(c, concepto="DIR", fecha="2026-01-31", importe=1500, proceso="A")
        produccion.parte(c, proceso="A", fecha="2026-01-31", recibidas=1000, terminadas=800,
                         merma_normal=30, merma_anormal=20)
        produccion.inventario_proceso(c, proceso="A", periodo="2026-01", unidades=150, avance_mp=1, avance_conv=0.4)
        produccion.consumo(c, proceso="B", fecha="2026-01-31", items=["Y:700"])
        produccion.horas(c, proceso="B", fecha="2026-01-31", categoria="OP", horas=10)
        produccion.gasto(c, concepto="DIR", fecha="2026-01-31", importe=500, proceso="B")
        produccion.parte(c, proceso="B", fecha="2026-01-31", recibidas=800, terminadas=700)
        produccion.inventario_proceso(c, proceso="B", periodo="2026-01", unidades=100, avance_mp=0, avance_conv=0.5)

    def test_mes1_y_mes2(self):
        self.cargar_mes1()
        res = cierre.ejecutar(self.con, "2026-01")
        a, b = res["procesos"]
        self.assertEqual((a["ue_mp"], a["ue_conv"]), (970, 880))
        self.assertAlmostEqual(a["cu_mp"], 10)
        self.assertAlmostEqual(a["cu_conv"], 5)
        self.assertEqual(a["costo_terminadas"], 12000)
        self.assertEqual(a["fin_mp"] + a["fin_conv"], 1800)
        self.assertEqual(a["costo_merma_anormal"], 300)
        self.assertEqual(b["per_tp"], 12000)
        self.assertEqual((b["cu_tp"], b["cu_mp"], b["cu_conv"]), (15, 2, 2))
        self.assertEqual(b["costo_terminadas"], 13300)
        self.assertEqual(b["fin_tp"] + b["fin_mp"] + b["fin_conv"], 1600)
        # el producto entró a $ 20 estándar (14.000) y costó 13.300: la diferencia (−700) va al stock (no hubo ventas)
        aj = res["ajustes"][0]
        self.assertEqual((aj["valor_estandar"], aj["diferencia"], aj["a_stock"], aj["a_cmv"]), (14000, -700, -700, 0))
        from motor import stock
        self.assertEqual(stock.saldo(self.con, "T")["importe"], 13300)
        self.assertAlmostEqual(stock.saldo(self.con, "T")["costo_promedio"], 19)

        # Mes 2
        c = self.con
        maestros.abrir_periodo(c, "2026-02")
        compras.registrar(c, proveedor="PROV", fecha="2026-02-01", items=["X:850:10"])
        produccion.consumo(c, proceso="A", fecha="2026-02-02", items=["X:850"])
        produccion.horas(c, proceso="A", fecha="2026-02-15", categoria="OP", horas=34.25)
        produccion.gasto(c, concepto="DIR", fecha="2026-02-28", importe=1500, proceso="A")
        produccion.parte(c, proceso="A", fecha="2026-02-28", recibidas=850, terminadas=900)
        produccion.inventario_proceso(c, proceso="A", periodo="2026-02", unidades=100, avance_mp=1, avance_conv=0.5)
        with self.assertRaises(Alto) as e:
            cierre.calcular(c, "2026-02")
        self.assertIn("B (Proceso B)", str(e.exception))
        produccion.parte(c, proceso="B", fecha="2026-02-28", recibidas=900, terminadas=1000)
        produccion.inventario_proceso(c, proceso="B", periodo="2026-02", unidades=0, avance_mp=0, avance_conv=0)
        res2 = cierre.calcular(c, "2026-02")
        a2 = res2["procesos"][0]
        self.assertEqual((a2["ue_mp"], a2["ue_conv"]), (1000, 950))
        self.assertAlmostEqual(a2["cu_conv"], 5.5)
        self.assertEqual(a2["costo_terminadas"], 13950)
        self.assertEqual(a2["fin_mp"] + a2["fin_conv"], 1275)

    def test_ajuste_reparte_entre_cmv_y_stock(self):
        self.cargar_mes1()
        # vende 350 de las 700 terminadas: la mitad de la diferencia va al CMV
        ventas.registrar(self.con, cliente="CLI", fecha="2026-01-31", items=["T:350:30"])
        res = cierre.ejecutar(self.con, "2026-01")
        aj = res["ajustes"][0]
        self.assertEqual((aj["a_cmv"], aj["a_stock"]), (-350, -350))
        cmv = self.con.execute("SELECT SUM(importe) FROM cmv WHERE periodo='2026-01'").fetchone()[0]
        self.assertEqual(cmv, 350 * 20 - 350)        # 6.650 = 350 × 19 (costo real)
        from motor import stock
        self.assertEqual(stock.saldo(self.con, "T")["importe"], 350 * 19)

    def test_periodo_cerrado_no_admite_movimientos(self):
        self.cargar_mes1()
        cierre.ejecutar(self.con, "2026-01")
        with self.assertRaises(Alto):
            compras.registrar(self.con, proveedor="PROV", fecha="2026-01-15", items=["X:1:1"])
        # aunque se saltee el motor, la base lo rechaza sola
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            self.con.execute("INSERT INTO gastos (numero, fecha, periodo, concepto, importe, creado_en) "
                             "VALUES (99, '2026-01-20', '2026-01', 'DIR', 1, 'x')")

    def test_cif_prorrateado_por_horas(self):
        c = self.con
        maestros.abrir_periodo(c, "2026-01")
        produccion.horas(c, proceso="A", fecha="2026-01-05", categoria="OP", horas=30)
        produccion.horas(c, proceso="B", fecha="2026-01-05", categoria="OP", horas=10)
        produccion.gasto(c, concepto="LUZ", fecha="2026-01-31", importe=1000)
        produccion.gasto(c, concepto="COM", fecha="2026-01-31", importe=777)   # comercial: no va al producto
        procesos = [dict(p) for p in c.execute("SELECT * FROM procesos")]
        cif, cif_var, filas, problemas = cierre.prorratear_cif(c, "2026-01", procesos)
        self.assertEqual((cif["A"], cif["B"]), (750, 250))
        self.assertEqual(cif_var["A"], 750)
        self.assertEqual(problemas, [])

    def test_simulacion_no_graba(self):
        self.cargar_mes1()
        with transaccion(self.con, aplicar=False):
            cierre.ejecutar(self.con, "2026-01")
        estado = self.con.execute("SELECT estado FROM periodos WHERE id='2026-01'").fetchone()[0]
        self.assertEqual(estado, "abierto")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM costo_proceso_periodo").fetchone()[0], 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
