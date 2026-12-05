"""Empresa mínima para los tests: base en memoria."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.conexion import conectar  # noqa: E402
from motor import maestros  # noqa: E402


def empresa_minima(con, costo_estandar=20.0):
    """Una línea L con dos procesos (A y B), un insumo X, un terminado T."""
    maestros.empresa(con, "Empresa de Prueba S.A.", None, "pruebas")
    maestros.unidad(con, "u", "unidad")
    maestros.articulo(con, "X", "Insumo X", "insumo", "u")
    maestros.articulo(con, "Y", "Insumo Y", "insumo", "u")
    maestros.articulo(con, "T", "Producto T", "terminado", "u", costo_estandar=costo_estandar)
    maestros.linea(con, "L", "Línea L", "T")
    maestros.proceso(con, "A", "Proceso A", "L", 1, "u")
    maestros.proceso(con, "B", "Proceso B", "L", 2, "u")
    maestros.proveedor(con, "PROV", "Proveedor")
    maestros.cliente(con, "CLI", "Cliente")
    maestros.categoria_mod(con, "OP", "Operario", 100)
    maestros.concepto_gasto(con, "DIR", "Gasto directo", "produccion", "fijo", "directo")
    maestros.concepto_gasto(con, "LUZ", "Energía", "produccion", "variable", "horas_mod")
    maestros.concepto_gasto(con, "COM", "Fletes de venta", "comercial", "variable", "horas_mod")


class BaseTest(unittest.TestCase):
    def setUp(self):
        self.con = conectar(":memory:")
        empresa_minima(self.con)
