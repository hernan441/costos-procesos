"""Ventas de productos terminados: salen del stock a costo promedio y generan el CMV."""
from . import stock
from .comun import (atomico, Alto, ahora, auditar, exigir, exigir_abierto, fecha_iso, numero, periodo_de, r2,
                    siguiente_numero)
from .compras import parsear_items


@atomico
def registrar(con, *, cliente: str, fecha: str, items: list[str], comprobante: str | None = None,
              alicuota_iva: float = 21.0) -> dict:
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    exigir(con, "clientes", cliente, "el cliente")
    lineas = parsear_items(items)
    for li in lineas:
        art = exigir(con, "articulos", li["articulo"], "el artículo")
        if art["tipo"] != "terminado":
            raise Alto(f"{li['articulo']} no es un producto terminado.")
        li["importe"] = r2(li["cantidad"] * li["precio"])
    neto = r2(sum(li["importe"] for li in lineas))
    iva = r2(neto * numero(alicuota_iva) / 100)
    nro = siguiente_numero(con, "VENTA")
    vid = con.execute(
        "INSERT INTO ventas (numero, fecha, periodo, cliente, comprobante, neto, iva, total, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?)", (nro, fecha, periodo, cliente, comprobante, neto, iva, r2(neto + iva),
                                       ahora())).lastrowid
    for li in lineas:
        mov = stock.registrar(con, fecha=fecha, periodo=periodo, articulo=li["articulo"], tipo="venta",
                              cantidad=-li["cantidad"], doc_tipo="VENTA", doc_id=vid)
        li["costo_unitario"], li["costo_total"] = mov["costo_unitario"], -mov["importe"]
        li["margen"] = r2(li["importe"] - li["costo_total"])
        lid = con.execute(
            "INSERT INTO venta_lineas (venta, articulo, cantidad, precio_unitario, importe, costo_unitario, "
            "costo_total) VALUES (?,?,?,?,?,?,?)",
            (vid, li["articulo"], li["cantidad"], li["precio"], li["importe"], li["costo_unitario"],
             li["costo_total"])).lastrowid
        con.execute("INSERT INTO cmv (periodo, articulo, tipo, venta_linea, cantidad, importe, creado_en) "
                    "VALUES (?,?,?,?,?,?,?)", (periodo, li["articulo"], "venta", lid, li["cantidad"],
                                               li["costo_total"], ahora()))
    costo = r2(sum(li["costo_total"] for li in lineas))
    res = {"numero": nro, "fecha": fecha, "cliente": cliente, "comprobante": comprobante, "lineas": lineas,
           "neto": neto, "iva": iva, "total": r2(neto + iva), "costo": costo, "margen": r2(neto - costo),
           "nota": "Costo provisorio (estándar/promedio); el cierre del mes lo ajusta al costo real."}
    auditar(con, "venta", "ventas", vid, res)
    return res


@atomico
def anular(con, numero_doc: int, motivo: str, fecha: str) -> dict:
    orig = con.execute("SELECT * FROM ventas WHERE numero = ? AND anula IS NULL", (numero_doc,)).fetchone()
    if orig is None:
        raise Alto(f"No existe la venta N° {numero_doc}.")
    if con.execute("SELECT 1 FROM ventas WHERE anula = ?", (orig["id"],)).fetchone():
        raise Alto(f"La venta N° {numero_doc} ya está anulada.")
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    nro = siguiente_numero(con, "VENTA")
    vid = con.execute(
        "INSERT INTO ventas (numero, fecha, periodo, cliente, comprobante, neto, iva, total, anula, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (nro, fecha, periodo, orig["cliente"], f"ANULA venta {numero_doc}: {motivo}", -orig["neto"],
         -orig["iva"], -orig["total"], orig["id"], ahora())).lastrowid
    for li in con.execute("SELECT * FROM venta_lineas WHERE venta = ?", (orig["id"],)).fetchall():
        stock.registrar(con, fecha=fecha, periodo=periodo, articulo=li["articulo"], tipo="anulacion",
                        cantidad=li["cantidad"], importe=li["costo_total"], doc_tipo="VENTA", doc_id=vid)
        lid = con.execute(
            "INSERT INTO venta_lineas (venta, articulo, cantidad, precio_unitario, importe, costo_unitario, "
            "costo_total) VALUES (?,?,?,?,?,?,?)",
            (vid, li["articulo"], -li["cantidad"], li["precio_unitario"], -li["importe"], li["costo_unitario"],
             -li["costo_total"])).lastrowid
        con.execute("INSERT INTO cmv (periodo, articulo, tipo, venta_linea, cantidad, importe, creado_en) "
                    "VALUES (?,?,?,?,?,?,?)", (periodo, li["articulo"], "anulacion", lid, -li["cantidad"],
                                               -li["costo_total"], ahora()))
    auditar(con, "anulacion", "ventas", vid, {"anula_numero": numero_doc, "motivo": motivo})
    return {"numero": nro, "anula": numero_doc, "neto": -orig["neto"], "motivo": motivo}
