"""Kardex valuado a precio promedio ponderado (PPP).

Cada movimiento guarda el saldo resultante (cantidad, importe y costo promedio),
así el kardex se lee directo y `verificar.py` puede recalcularlo desde cero.
"""
from .comun import Alto, ahora, r2, r6

TOL = 1e-6


def saldo(con, articulo: str) -> dict:
    fila = con.execute(
        "SELECT saldo_cantidad, saldo_importe, costo_promedio FROM movimientos_stock "
        "WHERE articulo = ? ORDER BY id DESC LIMIT 1", (articulo,)).fetchone()
    if fila is None:
        return {"cantidad": 0.0, "importe": 0.0, "costo_promedio": 0.0}
    return {"cantidad": fila[0], "importe": fila[1], "costo_promedio": fila[2]}


def registrar(con, *, fecha: str, periodo: str, articulo: str, tipo: str, cantidad: float,
              doc_tipo: str, doc_id: int | None, costo_unitario: float | None = None,
              importe: float | None = None) -> dict:
    """Agrega un movimiento al kardex y devuelve la fila grabada.

    - Ingreso (cantidad > 0): necesita costo_unitario o importe.
    - Egreso (cantidad < 0): sale al costo promedio, salvo que se indique otro
      costo (las anulaciones devuelven al costo original).
    - Ajuste de valor (cantidad = 0): solo cambia el importe del saldo.
    """
    s = saldo(con, articulo)
    cant = r6(cantidad)
    if cant > TOL:
        if importe is None:
            if costo_unitario is None:
                raise Alto("Un ingreso de stock necesita costo.")
            importe = cant * costo_unitario
        importe = r2(importe)
        cu = importe / cant
    elif cant < -TOL:
        if -cant > s["cantidad"] + TOL:
            raise Alto(f"Stock insuficiente de {articulo}: hay {s['cantidad']:g} y se quieren sacar {-cant:g}.")
        cu = s["costo_promedio"] if costo_unitario is None else costo_unitario
        importe = r2(cant * cu)
        if abs(s["cantidad"] + cant) <= TOL:      # se vacía: sale exactamente lo que quedaba valuado
            importe = -s["importe"]
            cu = importe / cant
    else:
        cant = 0.0
        if importe is None:
            raise Alto("Un ajuste de valor necesita importe.")
        if s["cantidad"] <= TOL:
            raise Alto(f"No hay stock de {articulo} para absorber el ajuste de valor.")
        importe = r2(importe)
        cu = 0.0
    nueva_cant = r6(s["cantidad"] + cant)
    nuevo_imp = r2(s["importe"] + importe)
    if abs(nueva_cant) <= TOL:
        nueva_cant, nuevo_imp = 0.0, 0.0
    promedio = r6(nuevo_imp / nueva_cant) if nueva_cant > TOL else s["costo_promedio"]
    if nuevo_imp < -0.005:
        raise Alto(f"El movimiento dejaría el stock de {articulo} con valor negativo.")
    cur = con.execute(
        "INSERT INTO movimientos_stock (fecha, periodo, articulo, tipo, cantidad, costo_unitario, importe, "
        "saldo_cantidad, saldo_importe, costo_promedio, doc_tipo, doc_id, creado_en) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fecha, periodo, articulo, tipo, cant, r6(cu), importe, nueva_cant, nuevo_imp, promedio,
         doc_tipo, doc_id, ahora()))
    return {"id": cur.lastrowid, "articulo": articulo, "cantidad": cant, "costo_unitario": r6(cu),
            "importe": importe, "saldo_cantidad": nueva_cant, "saldo_importe": nuevo_imp,
            "costo_promedio": promedio}


def kardex(con, articulo: str, periodo: str | None = None) -> list[dict]:
    sql = ("SELECT id, fecha, periodo, tipo, doc_tipo, doc_id, cantidad, costo_unitario, importe, "
           "saldo_cantidad, saldo_importe, costo_promedio FROM movimientos_stock WHERE articulo = ?")
    args = [articulo]
    if periodo:
        sql += " AND periodo = ?"
        args.append(periodo)
    return [dict(r) for r in con.execute(sql + " ORDER BY id", args)]


def existencias(con, solo_con_stock: bool = False) -> list[dict]:
    filas = []
    for a in con.execute("SELECT codigo, descripcion, tipo, unidad, stock_minimo FROM articulos "
                         "WHERE activo = 1 ORDER BY tipo DESC, codigo"):
        s = saldo(con, a["codigo"])
        if solo_con_stock and s["cantidad"] <= TOL:
            continue
        filas.append({**dict(a), **s, "bajo_minimo": s["cantidad"] < a["stock_minimo"] - TOL})
    return filas
