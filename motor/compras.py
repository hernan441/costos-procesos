"""Compras de insumos: ingresan al stock al precio neto (el IVA es crédito fiscal, no costo)."""
from . import stock
from .comun import (atomico, Alto, ahora, auditar, exigir, exigir_abierto, fecha_iso, numero, periodo_de, r2,
                    siguiente_numero)


def parsear_items(items: list[str], con_precio: bool = True) -> list[dict]:
    """'ART:CANT:PRECIO' (o 'ART:CANT' sin precio)."""
    salida = []
    for it in items or []:
        partes = it.split(":")
        if len(partes) != (3 if con_precio else 2):
            formato = "ARTICULO:CANTIDAD:PRECIO" if con_precio else "ARTICULO:CANTIDAD"
            raise Alto(f"Ítem '{it}' mal escrito: usar {formato}.")
        d = {"articulo": partes[0].strip().upper(), "cantidad": numero(partes[1])}
        if con_precio:
            d["precio"] = numero(partes[2])
        if d["cantidad"] <= 0 or (con_precio and d["precio"] < 0):
            raise Alto(f"Ítem '{it}': la cantidad tiene que ser positiva y el precio no negativo.")
        salida.append(d)
    if not salida:
        raise Alto("Falta al menos un ítem.")
    return salida


@atomico
def registrar(con, *, proveedor: str, fecha: str, items: list[str], comprobante: str | None = None,
              alicuota_iva: float = 21.0) -> dict:
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    exigir(con, "proveedores", proveedor, "el proveedor")
    lineas = parsear_items(items)
    for li in lineas:
        art = exigir(con, "articulos", li["articulo"], "el artículo")
        if art["tipo"] != "insumo":
            raise Alto(f"{li['articulo']} no es un insumo: los productos terminados no se compran acá.")
        li["importe"] = r2(li["cantidad"] * li["precio"])
    neto = r2(sum(li["importe"] for li in lineas))
    iva = r2(neto * numero(alicuota_iva) / 100)
    total = r2(neto + iva)
    nro = siguiente_numero(con, "COMPRA")
    cid = con.execute(
        "INSERT INTO compras (numero, fecha, periodo, proveedor, comprobante, neto, iva, total, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (nro, fecha, periodo, proveedor, comprobante, neto, iva, total, ahora())).lastrowid
    movs = []
    for li in lineas:
        con.execute("INSERT INTO compra_lineas (compra, articulo, cantidad, precio_unitario, importe) "
                    "VALUES (?,?,?,?,?)", (cid, li["articulo"], li["cantidad"], li["precio"], li["importe"]))
        movs.append(stock.registrar(con, fecha=fecha, periodo=periodo, articulo=li["articulo"], tipo="compra",
                                    cantidad=li["cantidad"], importe=li["importe"], doc_tipo="COMPRA", doc_id=cid))
    resultado = {"numero": nro, "fecha": fecha, "proveedor": proveedor, "comprobante": comprobante,
                 "lineas": lineas, "neto": neto, "iva": iva, "total": total, "stock": movs}
    auditar(con, "compra", "compras", cid, resultado)
    return resultado


@atomico
def anular(con, numero_doc: int, motivo: str, fecha: str) -> dict:
    orig = con.execute("SELECT * FROM compras WHERE numero = ? AND anula IS NULL", (numero_doc,)).fetchone()
    if orig is None:
        raise Alto(f"No existe la compra N° {numero_doc}.")
    if con.execute("SELECT 1 FROM compras WHERE anula = ?", (orig["id"],)).fetchone():
        raise Alto(f"La compra N° {numero_doc} ya está anulada.")
    fecha = fecha_iso(fecha)
    periodo = periodo_de(fecha)
    exigir_abierto(con, periodo)
    nro = siguiente_numero(con, "COMPRA")
    cid = con.execute(
        "INSERT INTO compras (numero, fecha, periodo, proveedor, comprobante, neto, iva, total, anula, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (nro, fecha, periodo, orig["proveedor"], f"ANULA {orig['comprobante'] or numero_doc}: {motivo}",
         -orig["neto"], -orig["iva"], -orig["total"], orig["id"], ahora())).lastrowid
    for li in con.execute("SELECT * FROM compra_lineas WHERE compra = ?", (orig["id"],)).fetchall():
        con.execute("INSERT INTO compra_lineas (compra, articulo, cantidad, precio_unitario, importe) "
                    "VALUES (?,?,?,?,?)", (cid, li["articulo"], -li["cantidad"], li["precio_unitario"], -li["importe"]))
        stock.registrar(con, fecha=fecha, periodo=periodo, articulo=li["articulo"], tipo="anulacion",
                        cantidad=-li["cantidad"], costo_unitario=li["precio_unitario"],
                        doc_tipo="COMPRA", doc_id=cid)
    auditar(con, "anulacion", "compras", cid, {"anula_numero": numero_doc, "motivo": motivo})
    return {"numero": nro, "anula": numero_doc, "neto": -orig["neto"], "motivo": motivo}
