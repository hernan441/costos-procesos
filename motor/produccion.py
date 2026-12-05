"""Movimientos de producción: consumos, partes de proceso, horas de MOD, gastos y recuentos.

Cuando un parte del ÚLTIMO proceso de una línea declara unidades terminadas, el
producto entra al depósito al costo estándar. Al cerrar el mes, el cierre
reemplaza ese valor provisorio por el costo real (ver cierre.py).
"""
from . import stock
from .comun import (atomico, Alto, ahora, auditar, exigir, exigir_abierto, fecha_iso, numero, periodo_de, r2,
                    siguiente_numero)
from .compras import parsear_items


def _proceso(con, codigo):
    return exigir(con, "procesos", codigo, "el proceso")


def _es_ultimo(con, proc) -> bool:
    maximo = con.execute("SELECT MAX(orden) FROM procesos WHERE linea = ? AND activo = 1",
                         (proc["linea"],)).fetchone()[0]
    return proc["orden"] == maximo


def _lote(con, lote, proc):
    if not lote:
        return None
    fila = exigir(con, "lotes", lote, "el lote")
    if fila["linea"] != proc["linea"]:
        raise Alto(f"El lote {lote} es de la línea {fila['linea']}, no de {proc['linea']}.")
    return lote


def _ya_anulado(con, tabla, oid, que, nro):
    if con.execute(f"SELECT 1 FROM {tabla} WHERE anula = ?", (oid,)).fetchone():
        raise Alto(f"{que} N° {nro} ya está anulado.")


# ─── Consumos de materia prima ───
@atomico
def consumo(con, *, proceso: str, fecha: str, items: list[str], lote: str | None = None) -> dict:
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    proc = _proceso(con, proceso)
    lote = _lote(con, lote, proc)
    nro = siguiente_numero(con, "CONSUMO")
    lineas = []
    for li in parsear_items(items, con_precio=False):
        art = exigir(con, "articulos", li["articulo"], "el artículo")
        if art["tipo"] != "insumo":
            raise Alto(f"{li['articulo']} no es un insumo.")
        mov = stock.registrar(con, fecha=fecha, periodo=periodo, articulo=li["articulo"], tipo="consumo",
                              cantidad=-li["cantidad"], doc_tipo="CONSUMO", doc_id=None)
        cid = con.execute(
            "INSERT INTO consumos (numero, fecha, periodo, proceso, lote, articulo, cantidad, costo_unitario, "
            "importe, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (nro, fecha, periodo, proceso, lote, li["articulo"], li["cantidad"], mov["costo_unitario"],
             -mov["importe"], ahora())).lastrowid
        lineas.append({"id": cid, "articulo": li["articulo"], "cantidad": li["cantidad"],
                       "costo_unitario": mov["costo_unitario"], "importe": -mov["importe"],
                       "stock_restante": mov["saldo_cantidad"]})
    res = {"numero": nro, "fecha": fecha, "proceso": proceso, "lote": lote, "lineas": lineas,
           "total": r2(sum(x["importe"] for x in lineas))}
    auditar(con, "consumo", "consumos", nro, res)
    return res


@atomico
def anular_consumo(con, numero_doc: int, motivo: str, fecha: str) -> dict:
    filas = con.execute("SELECT * FROM consumos WHERE numero = ? AND anula IS NULL", (numero_doc,)).fetchall()
    if not filas:
        raise Alto(f"No existe el consumo N° {numero_doc}.")
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    nro = siguiente_numero(con, "CONSUMO")
    for f in filas:
        _ya_anulado(con, "consumos", f["id"], "El consumo", numero_doc)
        stock.registrar(con, fecha=fecha, periodo=periodo, articulo=f["articulo"], tipo="anulacion",
                        cantidad=f["cantidad"], importe=f["importe"], doc_tipo="CONSUMO", doc_id=None)
        con.execute(
            "INSERT INTO consumos (numero, fecha, periodo, proceso, lote, articulo, cantidad, costo_unitario, "
            "importe, anula, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (nro, fecha, periodo, f["proceso"], f["lote"], f["articulo"], -f["cantidad"], f["costo_unitario"],
             -f["importe"], f["id"], ahora()))
    auditar(con, "anulacion", "consumos", nro, {"anula_numero": numero_doc, "motivo": motivo})
    return {"numero": nro, "anula": numero_doc, "motivo": motivo,
            "importe": r2(-sum(f["importe"] for f in filas))}


# ─── Partes de proceso (unidades físicas) ───
@atomico
def parte(con, *, proceso: str, fecha: str, recibidas=0, terminadas=0, merma_normal=0, merma_anormal=0,
          lote: str | None = None, observaciones: str | None = None) -> dict:
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    proc = _proceso(con, proceso)
    lote = _lote(con, lote, proc)
    valores = {k: numero(v) for k, v in (("recibidas", recibidas), ("terminadas", terminadas),
                                         ("merma_normal", merma_normal), ("merma_anormal", merma_anormal))}
    if any(v < 0 for v in valores.values()):
        raise Alto("Las cantidades de un parte no pueden ser negativas (para corregir, anular el parte).")
    if not any(valores.values()):
        raise Alto("El parte está vacío.")
    nro = siguiente_numero(con, "PARTE")
    pid = con.execute(
        "INSERT INTO partes_proceso (numero, fecha, periodo, proceso, lote, recibidas, terminadas, merma_normal, "
        "merma_anormal, observaciones, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (nro, fecha, periodo, proceso, lote, valores["recibidas"], valores["terminadas"],
         valores["merma_normal"], valores["merma_anormal"], observaciones, ahora())).lastrowid
    res = {"numero": nro, "fecha": fecha, "proceso": proceso, "unidad": proc["unidad"], "lote": lote, **valores}
    if valores["terminadas"] > 0 and _es_ultimo(con, proc):
        art = con.execute("SELECT a.codigo, a.costo_estandar FROM lineas l JOIN articulos a "
                          "ON a.codigo = l.articulo_terminado WHERE l.codigo = ?", (proc["linea"],)).fetchone()
        mov = stock.registrar(con, fecha=fecha, periodo=periodo, articulo=art["codigo"], tipo="produccion",
                              cantidad=valores["terminadas"], costo_unitario=art["costo_estandar"],
                              doc_tipo="PARTE", doc_id=pid)
        res["ingreso_deposito"] = {"articulo": art["codigo"], "cantidad": valores["terminadas"],
                                   "costo_estandar": art["costo_estandar"], "importe": mov["importe"]}
    auditar(con, "parte", "partes_proceso", pid, res)
    return res


@atomico
def anular_parte(con, numero_doc: int, motivo: str, fecha: str) -> dict:
    f = con.execute("SELECT * FROM partes_proceso WHERE numero = ? AND anula IS NULL", (numero_doc,)).fetchone()
    if f is None:
        raise Alto(f"No existe el parte N° {numero_doc}.")
    _ya_anulado(con, "partes_proceso", f["id"], "El parte", numero_doc)
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    nro = siguiente_numero(con, "PARTE")
    pid = con.execute(
        "INSERT INTO partes_proceso (numero, fecha, periodo, proceso, lote, recibidas, terminadas, merma_normal, "
        "merma_anormal, observaciones, anula, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (nro, fecha, periodo, f["proceso"], f["lote"], -f["recibidas"], -f["terminadas"], -f["merma_normal"],
         -f["merma_anormal"], f"ANULA parte {numero_doc}: {motivo}", f["id"], ahora())).lastrowid
    mov = con.execute("SELECT * FROM movimientos_stock WHERE doc_tipo='PARTE' AND doc_id=? AND tipo='produccion'",
                      (f["id"],)).fetchone()
    if mov:
        stock.registrar(con, fecha=fecha, periodo=periodo, articulo=mov["articulo"], tipo="anulacion",
                        cantidad=-mov["cantidad"], costo_unitario=mov["costo_unitario"], doc_tipo="PARTE", doc_id=pid)
    auditar(con, "anulacion", "partes_proceso", pid, {"anula_numero": numero_doc, "motivo": motivo})
    return {"numero": nro, "anula": numero_doc, "motivo": motivo}


# ─── Recuento de producción en proceso al cierre ───
@atomico
def inventario_proceso(con, *, proceso: str, periodo: str, unidades, avance_mp, avance_conv,
                       fecha: str | None = None) -> dict:
    from .comun import validar_periodo
    periodo = validar_periodo(periodo)
    exigir_abierto(con, periodo)
    proc = _proceso(con, proceso)
    u, amp, aconv = numero(unidades), numero(avance_mp), numero(avance_conv)
    for nombre, v in (("avance de MP", amp), ("avance de conversión", aconv)):
        if v > 1 and v <= 100:
            raise Alto(f"El {nombre} va entre 0 y 1 (por ejemplo 0.4 para 40 %).")
        if not 0 <= v <= 1:
            raise Alto(f"El {nombre} tiene que estar entre 0 y 1.")
    if u < 0:
        raise Alto("Las unidades en proceso no pueden ser negativas.")
    fecha = fecha_iso(fecha) if fecha else con.execute("SELECT hasta FROM periodos WHERE id=?", (periodo,)).fetchone()[0]
    previo = con.execute("SELECT id FROM inventario_proceso WHERE periodo=? AND proceso=? ORDER BY id DESC LIMIT 1",
                         (periodo, proceso)).fetchone()
    iid = con.execute(
        "INSERT INTO inventario_proceso (periodo, proceso, unidades, avance_mp, avance_conv, fecha, creado_en, reemplaza) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (periodo, proceso, u, amp, aconv, fecha, ahora(), previo["id"] if previo else None)).lastrowid
    res = {"periodo": periodo, "proceso": proceso, "unidad": proc["unidad"], "unidades": u,
           "avance_mp": amp, "avance_conv": aconv, "reemplaza_recuento_anterior": bool(previo)}
    auditar(con, "inventario_proceso", "inventario_proceso", iid, res)
    return res


# ─── Horas de mano de obra directa ───
@atomico
def horas(con, *, proceso: str, fecha: str, categoria: str, horas) -> dict:
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    _proceso(con, proceso)
    cat = exigir(con, "categorias_mod", categoria, "la categoría de MOD")
    h = numero(horas)
    if h <= 0:
        raise Alto("Las horas tienen que ser positivas (para corregir, anular el registro).")
    importe = r2(h * cat["costo_hora"])
    nro = siguiente_numero(con, "HORAS")
    hid = con.execute(
        "INSERT INTO horas_mod (numero, fecha, periodo, proceso, categoria, horas, costo_hora, importe, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?)", (nro, fecha, periodo, proceso, categoria, h, cat["costo_hora"], importe,
                                       ahora())).lastrowid
    res = {"numero": nro, "fecha": fecha, "proceso": proceso, "categoria": categoria, "horas": h,
           "costo_hora": cat["costo_hora"], "importe": importe}
    auditar(con, "horas", "horas_mod", hid, res)
    return res


@atomico
def anular_horas(con, numero_doc: int, motivo: str, fecha: str) -> dict:
    f = con.execute("SELECT * FROM horas_mod WHERE numero = ? AND anula IS NULL", (numero_doc,)).fetchone()
    if f is None:
        raise Alto(f"No existe el registro de horas N° {numero_doc}.")
    _ya_anulado(con, "horas_mod", f["id"], "El registro de horas", numero_doc)
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    nro = siguiente_numero(con, "HORAS")
    con.execute("INSERT INTO horas_mod (numero, fecha, periodo, proceso, categoria, horas, costo_hora, importe, "
                "anula, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (nro, fecha, periodo, f["proceso"], f["categoria"], -f["horas"], f["costo_hora"], -f["importe"],
                 f["id"], ahora()))
    auditar(con, "anulacion", "horas_mod", nro, {"anula_numero": numero_doc, "motivo": motivo})
    return {"numero": nro, "anula": numero_doc, "importe": -f["importe"], "motivo": motivo}


# ─── Gastos (CIF, comerciales, administrativos) ───
@atomico
def gasto(con, *, concepto: str, fecha: str, importe, proceso: str | None = None, proveedor: str | None = None,
          comprobante: str | None = None) -> dict:
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    c = exigir(con, "conceptos_gasto", concepto, "el concepto de gasto")
    if proceso:
        _proceso(con, proceso)
        if c["funcion"] != "produccion":
            raise Alto("Solo los gastos de producción se imputan a un proceso.")
    elif c["base"] == "directo":
        raise Alto(f"El concepto {concepto} se imputa directo: falta indicar el proceso.")
    if proveedor:
        exigir(con, "proveedores", proveedor, "el proveedor")
    imp = r2(numero(importe))
    if imp <= 0:
        raise Alto("El importe tiene que ser positivo (para corregir, anular el gasto).")
    nro = siguiente_numero(con, "GASTO")
    gid = con.execute(
        "INSERT INTO gastos (numero, fecha, periodo, concepto, proceso, proveedor, comprobante, importe, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?)", (nro, fecha, periodo, concepto, proceso, proveedor, comprobante, imp,
                                       ahora())).lastrowid
    res = {"numero": nro, "fecha": fecha, "concepto": concepto, "funcion": c["funcion"],
           "comportamiento": c["comportamiento"], "proceso": proceso,
           "imputacion": f"directo a {proceso}" if proceso else (
               f"se prorratea al cierre ({c['base']})" if c["funcion"] == "produccion" else "gasto del período"),
           "proveedor": proveedor, "comprobante": comprobante, "importe": imp}
    auditar(con, "gasto", "gastos", gid, res)
    return res


@atomico
def anular_gasto(con, numero_doc: int, motivo: str, fecha: str) -> dict:
    f = con.execute("SELECT * FROM gastos WHERE numero = ? AND anula IS NULL", (numero_doc,)).fetchone()
    if f is None:
        raise Alto(f"No existe el gasto N° {numero_doc}.")
    _ya_anulado(con, "gastos", f["id"], "El gasto", numero_doc)
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    nro = siguiente_numero(con, "GASTO")
    con.execute("INSERT INTO gastos (numero, fecha, periodo, concepto, proceso, proveedor, comprobante, importe, "
                "anula, creado_en) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (nro, fecha, periodo, f["concepto"], f["proceso"], f["proveedor"],
                 f"ANULA gasto {numero_doc}: {motivo}", -f["importe"], f["id"], ahora()))
    auditar(con, "anulacion", "gastos", nro, {"anula_numero": numero_doc, "motivo": motivo})
    return {"numero": nro, "anula": numero_doc, "importe": -f["importe"], "motivo": motivo}
