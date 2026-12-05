#!/usr/bin/env python3
"""Controles de consistencia de la base de costos. Solo lee: no cambia nada.

  python3 cli/verificar.py           detalle de cada control
  python3 cli/verificar.py --corto   una línea (para correr después de cada grabación)
  python3 cli/verificar.py --json

Sale con código 0 si todo está bien y 1 si algún control falla.
"""
import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from db.conexion import conectar  # noqa: E402

TOL_Q, TOL_IMP = 1e-6, 0.011


def kardex(con) -> list[str]:
    """Recalcula el kardex de cada artículo desde cero y lo compara con los saldos grabados."""
    errores = []
    for (art,) in con.execute("SELECT DISTINCT articulo FROM movimientos_stock"):
        cant = imp = 0.0
        for m in con.execute("SELECT * FROM movimientos_stock WHERE articulo=? ORDER BY id", (art,)):
            cant += m["cantidad"]
            imp += m["importe"]
            if abs(cant - m["saldo_cantidad"]) > TOL_Q or abs(imp - m["saldo_importe"]) > TOL_IMP:
                errores.append(f"{art}: el saldo del movimiento {m['id']} no coincide con la suma del kardex.")
                break
            if cant < -TOL_Q:
                errores.append(f"{art}: stock negativo en el movimiento {m['id']}.")
                break
            if m["saldo_importe"] < -TOL_IMP:
                errores.append(f"{art}: valor negativo en el movimiento {m['id']}.")
                break
    return errores


def documentos_vs_kardex(con) -> list[str]:
    errores = []
    for tipo, tabla, signo in (("compra", "compra_lineas", 1), ("venta", "venta_lineas", -1)):
        doc = con.execute(f"SELECT COALESCE(SUM(cantidad),0) FROM {tabla}").fetchone()[0]
        mov = con.execute("SELECT COALESCE(SUM(cantidad),0) FROM movimientos_stock WHERE doc_tipo=?",
                          (tipo.upper(),)).fetchone()[0]
        if abs(doc * signo - mov) > 1e-4:
            errores.append(f"Las cantidades de {tipo}s ({doc:g}) no coinciden con el kardex ({mov * signo:g}).")
    cons = con.execute("SELECT COALESCE(SUM(importe),0) FROM consumos").fetchone()[0]
    mov = con.execute("SELECT COALESCE(SUM(importe),0) FROM movimientos_stock WHERE doc_tipo='CONSUMO'").fetchone()[0]
    if abs(cons + mov) > TOL_IMP:
        errores.append(f"Los consumos ({cons:,.2f}) no coinciden con las salidas del kardex ({-mov:,.2f}).")
    cmv = con.execute("SELECT COALESCE(SUM(importe),0) FROM cmv WHERE tipo IN ('venta','anulacion')").fetchone()[0]
    vl = con.execute("SELECT COALESCE(SUM(costo_total),0) FROM venta_lineas").fetchone()[0]
    if abs(cmv - vl) > TOL_IMP:
        errores.append(f"El CMV de ventas ({cmv:,.2f}) no coincide con el costo de las líneas de venta ({vl:,.2f}).")
    return errores


def cierres(con) -> list[str]:
    errores = []
    for c in con.execute("SELECT * FROM costo_proceso_periodo ORDER BY periodo, proceso"):
        cargado = c["ini_tp"] + c["ini_mp"] + c["ini_conv"] + c["per_tp"] + c["per_mp"] + c["per_mod"] + c["per_cif"]
        asignado = c["costo_terminadas"] + c["fin_tp"] + c["fin_mp"] + c["fin_conv"] + c["costo_merma_anormal"]
        if abs(cargado - asignado) > 0.02:
            errores.append(f"{c['periodo']} {c['proceso']}: costo cargado {cargado:,.2f} ≠ asignado {asignado:,.2f}.")
        unidades = c["ini_unidades"] + c["recibidas"] - c["terminadas"] - c["fin_unidades"] - c["merma_normal"] - c["merma_anormal"]
        if abs(unidades) > 0.01:
            errores.append(f"{c['periodo']} {c['proceso']}: las unidades no cuadran ({unidades:g}).")
    # cadena de transferencias entre procesos de una línea
    for c in con.execute(
            "SELECT c.periodo, c.proceso, c.per_tp, p.linea, p.orden FROM costo_proceso_periodo c "
            "JOIN procesos p ON p.codigo = c.proceso ORDER BY c.periodo, p.linea, p.orden"):
        prev = con.execute(
            "SELECT c.costo_terminadas FROM costo_proceso_periodo c JOIN procesos p ON p.codigo=c.proceso "
            "WHERE c.periodo=? AND p.linea=? AND p.orden<? ORDER BY p.orden DESC LIMIT 1",
            (c["periodo"], c["linea"], c["orden"])).fetchone()
        esperado = prev["costo_terminadas"] if prev else 0.0
        if abs(esperado - c["per_tp"]) > 0.02:
            errores.append(f"{c['periodo']} {c['proceso']}: recibió {c['per_tp']:,.2f} pero el proceso anterior "
                           f"transfirió {esperado:,.2f}.")
    # inventario inicial = final del mes anterior
    for c in con.execute("SELECT * FROM costo_proceso_periodo"):
        a, m = map(int, c["periodo"].split("-"))
        prev = f"{a - (m == 1)}-{12 if m == 1 else m - 1:02d}"
        p = con.execute("SELECT fin_unidades, fin_tp + fin_mp + fin_conv AS v FROM costo_proceso_periodo "
                        "WHERE periodo=? AND proceso=?", (prev, c["proceso"])).fetchone()
        ini_v = c["ini_tp"] + c["ini_mp"] + c["ini_conv"]
        fin_u, fin_v = (p["fin_unidades"], p["v"]) if p else (0.0, 0.0)
        if abs(fin_u - c["ini_unidades"]) > 1e-6 or abs(fin_v - ini_v) > 0.02:
            errores.append(f"{c['periodo']} {c['proceso']}: el inventario inicial no es el final de {prev}.")
    return errores


def periodos(con) -> list[str]:
    errores = []
    for p in con.execute("SELECT * FROM periodos WHERE estado='cerrado'"):
        if not con.execute("SELECT 1 FROM cierres WHERE periodo=?", (p["id"],)).fetchone():
            errores.append(f"{p['id']} figura cerrado pero no tiene cierre grabado.")
        for tabla in ("compras", "consumos", "partes_proceso", "horas_mod", "gastos", "ventas", "movimientos_stock"):
            n = con.execute(f"SELECT COUNT(*) FROM {tabla} WHERE periodo=? AND creado_en > ?",
                            (p["id"], p["cerrado_en"])).fetchone()[0]
            if n:
                errores.append(f"{p['id']}: {n} movimientos de {tabla} grabados después del cierre.")
    ids = [r[0] for r in con.execute("SELECT id FROM periodos ORDER BY id")]
    for x, y in zip(ids, ids[1:]):
        a, m = map(int, x.split("-"))
        if y != f"{a + (m == 12)}-{1 if m == 12 else m + 1:02d}":
            errores.append(f"Falta un período entre {x} y {y}.")
    return errores


def numeradores(con) -> list[str]:
    errores = []
    for tipo, tabla in (("COMPRA", "compras"), ("CONSUMO", "consumos"), ("PARTE", "partes_proceso"),
                        ("HORAS", "horas_mod"), ("GASTO", "gastos"), ("VENTA", "ventas")):
        ultimo = con.execute("SELECT ultimo FROM numeradores WHERE tipo=?", (tipo,)).fetchone()[0]
        usados = {r[0] for r in con.execute(f"SELECT DISTINCT numero FROM {tabla}")}
        faltan = set(range(1, ultimo + 1)) - usados
        if faltan or (usados and max(usados) > ultimo):
            errores.append(f"Numeración de {tabla} con huecos o fuera de rango: faltan {sorted(faltan)[:10]}.")
    return errores


def anulaciones(con) -> list[str]:
    errores = []
    for tabla in ("compras", "consumos", "partes_proceso", "horas_mod", "gastos", "ventas"):
        for r in con.execute(f"SELECT anula, COUNT(*) n FROM {tabla} WHERE anula IS NOT NULL GROUP BY anula HAVING n > 1"):
            errores.append(f"{tabla}: el comprobante id {r['anula']} está anulado {r['n']} veces.")
    return errores


def stock_actual(con) -> list[str]:
    """Avisos (no errores): stock por debajo del mínimo."""
    from motor import stock
    return [f"{e['codigo']} por debajo del mínimo ({e['cantidad']:g} < {e['stock_minimo']:g})"
            for e in stock.existencias(con) if e["bajo_minimo"]]


def integridad(con) -> list[str]:
    errores = []
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        errores.append("PRAGMA integrity_check falló.")
    fk = con.execute("PRAGMA foreign_key_check").fetchall()
    if fk:
        errores.append(f"{len(fk)} filas con referencias rotas.")
    return errores


CONTROLES = [("Integridad de la base", integridad), ("Kardex recalculado", kardex),
             ("Documentos contra kardex", documentos_vs_kardex), ("Cierres cuadrados", cierres),
             ("Períodos", periodos), ("Numeración correlativa", numeradores), ("Anulaciones", anulaciones)]


def correr(con) -> dict:
    resultado = {nombre: f(con) for nombre, f in CONTROLES}
    return {"ok": not any(resultado.values()), "controles": resultado, "avisos": stock_actual(con)}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--corto", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        con = conectar(crear=False)
    except FileNotFoundError as e:
        print(f"ALTO: {e}")
        return 2
    r = correr(con)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    elif a.corto:
        fallas = sum(len(v) for v in r["controles"].values())
        print("VERIFICACIÓN OK" if r["ok"] else f"VERIFICACIÓN CON {fallas} PROBLEMA(S): correr verificar.py sin --corto",
              f"· {len(r['avisos'])} aviso(s) de stock" if r["avisos"] else "")
    else:
        for nombre, errores in r["controles"].items():
            print(f"{'OK   ' if not errores else 'FALLA'} {nombre}")
            for e in errores:
                print(f"      - {e}")
        for av in r["avisos"]:
            print(f"AVISO {av}")
        print("\nTodo en orden." if r["ok"] else "\nHay problemas: no grabar nada más hasta revisarlos.")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
