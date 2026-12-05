#!/usr/bin/env python3
"""Crea la empresa de ejemplo: «Quesería La Esperanza S.A.» (inventada, datos ficticios).

Dos líneas de producción:
  QCR Queso cremoso (kg):  Recepción y pasteurización (L) → Elaboración (kg) → Salado (kg)
                           → Maduración (kg) → Envasado (kg)
  DDL Dulce de leche (kg): Concentración (kg) → Envasado (kg)

Carga septiembre, octubre y noviembre de 2026. Cierra septiembre y octubre; noviembre queda
abierto para practicar el cierre.

    python3 seed_demo.py              crea costos.db (falla si ya existe)
    python3 seed_demo.py --reemplazar borra la base anterior y la vuelve a crear
    python3 seed_demo.py --db otra.db
"""
import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

from db.conexion import conectar, transaccion  # noqa: E402
from motor import cierre, compras, maestros, produccion, ventas  # noqa: E402

M = maestros


def maestros_demo(con):
    M.empresa(con, "Quesería La Esperanza S.A. (EJEMPLO)", None, "Elaboración de quesos y dulce de leche")
    for u, d in (("L", "litro"), ("kg", "kilogramo"), ("un", "unidad")):
        M.unidad(con, u, d)
    insumos = [
        ("LECHE", "Leche cruda refrigerada", "L", 15000), ("CUAJO", "Cuajo líquido", "L", 5),
        ("FERM", "Fermento láctico (dosis 50 U)", "un", 20), ("CLCA", "Cloruro de calcio", "kg", 10),
        ("SAL", "Sal fina para salmuera", "kg", 300), ("FILM", "Bolsa termocontraíble horma 4 kg", "un", 500),
        ("ETIQ", "Etiqueta autoadhesiva", "un", 1000), ("CAJA", "Caja de cartón x 4 hormas", "un", 150),
        ("AZUCAR", "Azúcar común", "kg", 500), ("GLUCOSA", "Jarabe de glucosa", "kg", 100),
        ("BICARB", "Bicarbonato de sodio", "kg", 5), ("VAINI", "Esencia de vainilla", "L", 2),
        ("POTE", "Pote plástico 400 g con tapa", "un", 2000),
    ]
    for cod, desc, un, minimo in insumos:
        M.articulo(con, cod, desc, "insumo", un, stock_minimo=minimo)
    M.articulo(con, "QCREMOSO", "Queso cremoso en horma", "terminado", "kg", stock_minimo=200, costo_estandar=5200)
    M.articulo(con, "DULCE", "Dulce de leche familiar", "terminado", "kg", stock_minimo=150, costo_estandar=3200)

    M.linea(con, "QCR", "Queso cremoso", "QCREMOSO")
    M.linea(con, "DDL", "Dulce de leche", "DULCE")
    for cod, nombre, linea, orden, un in (
            ("REC", "Recepción y pasteurización", "QCR", 1, "L"), ("ELA", "Elaboración (cuajado y moldeo)", "QCR", 2, "kg"),
            ("SAL", "Salado en salmuera", "QCR", 3, "kg"), ("MAD", "Maduración en cámara", "QCR", 4, "kg"),
            ("ENV", "Envasado y etiquetado", "QCR", 5, "kg"),
            ("CON", "Concentración en paila", "DDL", 1, "kg"), ("ENVD", "Envasado de dulce", "DDL", 2, "kg")):
        M.proceso(con, cod, nombre, linea, orden, un)

    # Receta estándar por kg de producto terminado
    for proc, art, cant, precio in (
            ("REC", "LECHE", 8.2, 420), ("ELA", "CUAJO", 0.0017, 18000), ("ELA", "FERM", 0.0028, 9500),
            ("ELA", "CLCA", 0.0023, 2600), ("SAL", "SAL", 0.036, 380), ("ENV", "FILM", 0.25, 160),
            ("ENV", "ETIQ", 0.25, 45), ("ENV", "CAJA", 0.0625, 900),
            ("CON", "LECHE", 2.5, 420), ("CON", "AZUCAR", 0.45, 1050), ("CON", "GLUCOSA", 0.05, 1800),
            ("CON", "BICARB", 0.001, 3000), ("CON", "VAINI", 0.0005, 24000), ("ENVD", "POTE", 2.5, 210)):
        M.receta(con, proc, art, cant, precio)

    for cod, rs in (("TAMBO", "Tambo Los Álamos (ejemplo)"), ("INSUL", "Insumos Lácteos del Sur (ejemplo)"),
                    ("ENVAS", "Envases del Centro (ejemplo)"), ("AZUC", "Azucarera Regional (ejemplo)"),
                    ("ENERG", "Cooperativa Eléctrica (ejemplo)"), ("GASNA", "Distribuidora de Gas (ejemplo)"),
                    ("ESTUD", "Estudio Contable (ejemplo)"), ("FLETE", "Transporte Refrigerado (ejemplo)")):
        M.proveedor(con, cod, rs)
    for cod, rs in (("SUPOE", "Supermercados del Oeste (ejemplo)"), ("DISR7", "Distribuidora Ruta 7 (ejemplo)"),
                    ("ALMDT", "Almacén Don Tito (ejemplo)")):
        M.cliente(con, cod, rs)

    M.categoria_mod(con, "QUESERO", "Operario quesero (con cargas)", 9500)
    M.categoria_mod(con, "AYUDANTE", "Ayudante de producción (con cargas)", 7800)
    for cod, desc, fun, comp, base in (
            ("ENERGIA", "Energía eléctrica de planta", "produccion", "variable", "horas_mod"),
            ("GAS", "Gas para caldera y paila", "produccion", "variable", "directo"),
            ("LIMPIEZA", "Limpieza y sanitizantes (CIP)", "produccion", "variable", "partes_iguales"),
            ("AMORT", "Amortización de equipos", "produccion", "fijo", "horas_mod"),
            ("ALQUILER", "Alquiler de la planta", "produccion", "fijo", "horas_mod"),
            ("SUPERV", "Supervisión de planta y calidad", "produccion", "fijo", "partes_iguales"),
            ("MANT", "Mantenimiento", "produccion", "fijo", "horas_mod"),
            ("FLETES", "Fletes de distribución", "comercial", "variable", "horas_mod"),
            ("COMIS", "Comisiones de venta", "comercial", "variable", "horas_mod"),
            ("ADMIN", "Sueldos de administración", "administracion", "fijo", "horas_mod"),
            ("HONOR", "Honorarios contables", "administracion", "fijo", "horas_mod")):
        M.concepto_gasto(con, cod, desc, fun, comp, base)


# Datos de cada mes: (período, índice de precios, litros de leche a quesería, kg de dulce, recuentos)
MESES = [
    {"p": "2026-09", "i": 1.00, "leche_q": 84000, "dulce": 9600, "fin_mad": 2400, "fin_con": 300},
    {"p": "2026-10", "i": 1.03, "leche_q": 88000, "dulce": 10200, "fin_mad": 2600, "fin_con": 250},
    {"p": "2026-11", "i": 1.06, "leche_q": 86000, "dulce": 9800, "fin_mad": 2500, "fin_con": 280},
]


def cargar_mes(con, m, previo):
    p, i = m["p"], m["i"]
    d = lambda dia: f"{p}-{dia:02d}"  # noqa: E731
    M.abrir_periodo(con, p)
    lq, kd = m["leche_q"], m["dulce"]
    leche_dulce = round(kd * 2.55)
    precio_leche = round(430 * i, 2) if p != "2026-11" else round(480 * i, 2)   # noviembre: suba fuerte de la leche

    # Compras
    mitad = (lq + leche_dulce) // 2
    compras.registrar(con, proveedor="TAMBO", fecha=d(1), items=[f"LECHE:{mitad + 6000}:{precio_leche}"],
                      comprobante=f"FA A 0003-{int(p[5:]) * 100 + 1:08d}")
    compras.registrar(con, proveedor="TAMBO", fecha=d(15), items=[f"LECHE:{lq + leche_dulce - mitad}:{precio_leche}"],
                      comprobante=f"FA A 0003-{int(p[5:]) * 100 + 2:08d}")
    compras.registrar(con, proveedor="INSUL", fecha=d(2), items=[
        f"CUAJO:20:{round(18500 * i, 2)}", f"FERM:34:{round(9800 * i, 2)}", f"CLCA:25:{round(2700 * i, 2)}",
        f"SAL:380:{round(390 * i, 2)}", f"BICARB:12:{round(3100 * i, 2)}", f"VAINI:6:{round(24500 * i, 2)}"],
        comprobante=f"FA A 0012-{int(p[5:]) * 100:08d}")
    compras.registrar(con, proveedor="ENVAS", fecha=d(3), items=[
        f"FILM:2700:{round(165 * i, 2)}", f"ETIQ:3000:{round(46 * i, 2)}", f"CAJA:700:{round(920 * i, 2)}",
        f"POTE:{kd * 3}:{round(215 * i, 2)}"], comprobante=f"FA A 0007-{int(p[5:]) * 100:08d}")
    compras.registrar(con, proveedor="AZUC", fecha=d(4), items=[
        f"AZUCAR:{round(kd * 0.5)}:{round(1080 * i, 2)}", f"GLUCOSA:{round(kd * 0.06)}:{round(1850 * i, 2)}"],
        comprobante=f"FA A 0001-{int(p[5:]) * 100:08d}")

    # ── Línea QCR ──
    merma_rec = round(lq * 0.008)
    l_ela = lq - merma_rec                             # litros pasteurizados que pasan a elaboración
    kg_cuajada = round(l_ela / 7.4)                    # rinde de cuajada fresca
    merma_sal = round(kg_cuajada * 0.02)
    kg_salado = kg_cuajada - merma_sal
    anormal_mad = 120 if p == "2026-10" else 0         # octubre: falla de la cámara, hormas descartadas
    ini_mad = previo.get("fin_mad", 0)
    merma_mad = round(kg_salado * 0.05)
    kg_maduro = ini_mad + kg_salado - merma_mad - anormal_mad - m["fin_mad"]
    kg_envasado = kg_maduro

    produccion.consumo(con, proceso="REC", fecha=d(28), items=[f"LECHE:{lq}"])
    produccion.parte(con, proceso="REC", fecha=d(28), recibidas=lq, terminadas=l_ela, merma_normal=merma_rec)
    produccion.consumo(con, proceso="ELA", fecha=d(28), items=[
        f"CUAJO:{round(kg_envasado * 0.0016, 2)}", f"FERM:{round(kg_envasado * 0.0026)}",
        f"CLCA:{round(kg_envasado * 0.0021, 2)}"])
    produccion.parte(con, proceso="ELA", fecha=d(28), recibidas=kg_cuajada, terminadas=kg_cuajada)
    produccion.consumo(con, proceso="SAL", fecha=d(28), items=[f"SAL:{round(kg_salado * 0.031)}"])
    produccion.parte(con, proceso="SAL", fecha=d(28), recibidas=kg_cuajada, terminadas=kg_salado, merma_normal=merma_sal)
    produccion.parte(con, proceso="MAD", fecha=d(29), recibidas=kg_salado, terminadas=kg_maduro,
                     merma_normal=merma_mad, merma_anormal=anormal_mad,
                     observaciones="Falla de temperatura en cámara 2" if anormal_mad else None)
    produccion.inventario_proceso(con, proceso="MAD", periodo=p, unidades=m["fin_mad"], avance_mp=1, avance_conv=0.5)
    hormas = round(kg_envasado / 4)
    produccion.consumo(con, proceso="ENV", fecha=d(29), items=[f"FILM:{hormas}", f"ETIQ:{hormas}",
                                                              f"CAJA:{round(hormas / 4)}"])
    produccion.parte(con, proceso="ENV", fecha=d(29), recibidas=kg_maduro, terminadas=kg_envasado)

    # ── Línea DDL ──
    ini_con = previo.get("fin_con", 0)
    term_con = ini_con + kd - m["fin_con"]
    produccion.consumo(con, proceso="CON", fecha=d(27), items=[
        f"LECHE:{leche_dulce}", f"AZUCAR:{round(kd * 0.46)}", f"GLUCOSA:{round(kd * 0.05)}",
        f"BICARB:{round(kd * 0.001, 2)}", f"VAINI:{round(kd * 0.0005, 2)}"])
    produccion.parte(con, proceso="CON", fecha=d(27), recibidas=kd, terminadas=term_con)
    produccion.inventario_proceso(con, proceso="CON", periodo=p, unidades=m["fin_con"], avance_mp=1, avance_conv=0.6)
    produccion.consumo(con, proceso="ENVD", fecha=d(28), items=[f"POTE:{round(term_con * 2.5)}"])
    produccion.parte(con, proceso="ENVD", fecha=d(28), recibidas=term_con, terminadas=term_con)

    # MOD
    for proc, cat, h in (("REC", "QUESERO", 176), ("ELA", "QUESERO", 352), ("SAL", "AYUDANTE", 176),
                         ("MAD", "AYUDANTE", 88), ("ENV", "AYUDANTE", 264), ("CON", "QUESERO", 264),
                         ("ENVD", "AYUDANTE", 176)):
        produccion.horas(con, proceso=proc, fecha=d(28), categoria=cat, horas=h)

    # Gastos
    for concepto, imp, proc, prov in (
            ("ENERGIA", 2_350_000, None, "ENERG"), ("GAS", 980_000, "REC", "GASNA"), ("GAS", 1_150_000, "CON", "GASNA"),
            ("LIMPIEZA", 640_000, None, "INSUL"), ("AMORT", 1_800_000, None, None), ("ALQUILER", 2_200_000, None, None),
            ("SUPERV", 2_900_000, None, None), ("MANT", 450_000, None, None), ("FLETES", 1_250_000, None, "FLETE"),
            ("COMIS", 900_000, None, None), ("ADMIN", 3_100_000, None, None), ("HONOR", 650_000, None, "ESTUD")):
        produccion.gasto(con, concepto=concepto, fecha=d(28), importe=round(imp * i, 2), proceso=proc, proveedor=prov)

    # Ventas (precio neto por kg)
    pq, pd = round(7600 * i, 2), round(4500 * i, 2)
    disp_q = kg_envasado + previo.get("stock_q", 0)
    disp_d = term_con + previo.get("stock_d", 0)
    vq, vd = round(disp_q * 0.85), round(disp_d * 0.88)
    reparto = (("SUPOE", 0.5, 0.97), ("DISR7", 0.35, 0.94), ("ALMDT", 0.15, 1.0))
    for n, (cli, parte, desc) in enumerate(reparto):
        ventas.registrar(con, cliente=cli, fecha=d(29 if n < 2 else 30), items=[
            f"QCREMOSO:{round(vq * parte)}:{round(pq * desc, 2)}", f"DULCE:{round(vd * parte)}:{round(pd * desc, 2)}"],
            comprobante=f"FA A 0002-{int(p[5:]) * 100 + n + 1:08d}")
    vendidas_q = sum(round(vq * x[1]) for x in reparto)
    vendidas_d = sum(round(vd * x[1]) for x in reparto)
    return {"fin_mad": m["fin_mad"], "fin_con": m["fin_con"], "stock_q": disp_q - vendidas_q,
            "stock_d": disp_d - vendidas_d}


def crear(con, cerrar=("2026-09", "2026-10")):
    with transaccion(con, aplicar=True):
        maestros_demo(con)
    previo = {}
    for m in MESES:
        with transaccion(con, aplicar=True):
            previo = cargar_mes(con, m, previo)
            if m["p"] in cerrar:
                cierre.ejecutar(con, m["p"])


def main():
    ap = argparse.ArgumentParser(description="Crea la base de ejemplo (datos ficticios).")
    ap.add_argument("--db")
    ap.add_argument("--reemplazar", action="store_true")
    a = ap.parse_args()
    from db.conexion import ruta_db
    destino = ruta_db(a.db)
    if destino.exists():
        if not a.reemplazar:
            print(f"ALTO: ya existe {destino}. Usar --reemplazar para borrarla y crearla de nuevo.")
            return 2
        for sufijo in ("", "-wal", "-shm"):
            Path(str(destino) + sufijo).unlink(missing_ok=True)
    con = conectar(destino)
    crear(con)
    print(f"Base de ejemplo creada en {destino}: septiembre y octubre de 2026 cerrados, noviembre abierto.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
