import sqlite3

from base import BaseTest
from motor import compras, maestros, produccion, stock, ventas
from motor.comun import Alto


class TestStock(BaseTest):
    def setUp(self):
        super().setUp()
        maestros.abrir_periodo(self.con, "2026-03")

    def test_precio_promedio_ponderado(self):
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-01", items=["X:100:10"])
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-02", items=["X:300:14"])
        s = stock.saldo(self.con, "X")
        self.assertEqual((s["cantidad"], s["importe"]), (400, 5200))
        self.assertAlmostEqual(s["costo_promedio"], 13)
        r = produccion.consumo(self.con, proceso="A", fecha="2026-03-03", items=["X:150"])
        self.assertEqual(r["total"], 1950)
        self.assertEqual(stock.saldo(self.con, "X")["importe"], 3250)

    def test_vaciar_stock_no_deja_centavos(self):
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-01", items=["X:3:10"])
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-01", items=["X:3:10.01"])
        produccion.consumo(self.con, proceso="A", fecha="2026-03-03", items=["X:6"])
        self.assertEqual(stock.saldo(self.con, "X"), {"cantidad": 0.0, "importe": 0.0,
                                                       "costo_promedio": stock.saldo(self.con, "X")["costo_promedio"]})

    def test_stock_insuficiente(self):
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-01", items=["X:10:10"])
        with self.assertRaises(Alto):
            produccion.consumo(self.con, proceso="A", fecha="2026-03-03", items=["X:11"])

    def test_formato_argentino(self):
        r = compras.registrar(self.con, proveedor="PROV", fecha="05/03/2026", items=["X:1.000,5:2,5"])
        self.assertEqual(r["fecha"], "2026-03-05")
        self.assertEqual(r["neto"], 2501.25)

    def test_kardex_no_se_edita(self):
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-01", items=["X:10:10"])
        with self.assertRaises(sqlite3.DatabaseError):
            self.con.execute("UPDATE movimientos_stock SET importe = 0")
        with self.assertRaises(sqlite3.DatabaseError):
            self.con.execute("DELETE FROM compras")


class TestAnulaciones(BaseTest):
    def setUp(self):
        super().setUp()
        maestros.abrir_periodo(self.con, "2026-03")
        compras.registrar(self.con, proveedor="PROV", fecha="2026-03-01", items=["X:100:10"])

    def test_anular_compra_devuelve_el_stock(self):
        compras.anular(self.con, 1, "factura duplicada", "2026-03-02")
        self.assertEqual(stock.saldo(self.con, "X")["cantidad"], 0)
        with self.assertRaises(Alto):
            compras.anular(self.con, 1, "otra vez", "2026-03-02")

    def test_anular_consumo_reingresa_al_costo_original(self):
        produccion.consumo(self.con, proceso="A", fecha="2026-03-02", items=["X:40"])
        produccion.anular_consumo(self.con, 1, "era otro proceso", "2026-03-02")
        s = stock.saldo(self.con, "X")
        self.assertEqual((s["cantidad"], s["importe"]), (100, 1000))
        neto = self.con.execute("SELECT SUM(importe) FROM consumos").fetchone()[0]
        self.assertEqual(neto, 0)

    def test_parte_final_entra_a_estandar_y_se_anula(self):
        r = produccion.parte(self.con, proceso="B", fecha="2026-03-05", recibidas=10, terminadas=10)
        self.assertEqual(r["ingreso_deposito"]["importe"], 200)        # 10 × $ 20 estándar
        v = ventas.registrar(self.con, cliente="CLI", fecha="2026-03-06", items=["T:4:50"])
        self.assertEqual(v["costo"], 80)
        with self.assertRaises(Alto):  # quedan 6: no se pueden sacar 10 del depósito
            produccion.anular_parte(self.con, 1, "error", "2026-03-06")
        ventas.anular(self.con, 1, "devolución", "2026-03-06")
        produccion.anular_parte(self.con, 1, "error", "2026-03-06")
        self.assertEqual(stock.saldo(self.con, "T")["cantidad"], 0)

    def test_gasto_directo_exige_proceso(self):
        with self.assertRaises(Alto):
            produccion.gasto(self.con, concepto="DIR", fecha="2026-03-05", importe=100)
        with self.assertRaises(Alto):
            produccion.gasto(self.con, concepto="COM", fecha="2026-03-05", importe=100, proceso="A")

    def test_no_se_saltean_periodos(self):
        with self.assertRaises(Alto):
            maestros.abrir_periodo(self.con, "2026-05")
