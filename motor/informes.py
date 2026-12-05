"""Informes: todos devuelven datos (dict/list) que la CLI imprime como texto, JSON o xlsx."""
import json

from . import stock
from .comun import Alto, ar, parametro, r2, r6, validar_periodo


def _cerrado(con, periodo):
    fila = con.execute("SELECT estado FROM periodos WHERE id=?", (periodo,)).fetchone()
    if fila is None:
        raise Alto(f"El período {periodo} no existe.")
    return fila["estado"] == "cerrado"


def ultimo_cerrado(con):
    return con.execute("SELECT MAX(id) FROM periodos WHERE estado='cerrado'").fetchone()[0]


def costo_proceso(con, periodo: str) -> dict:
    """Informe de costo de producción. Si el período está abierto, lo calcula en el momento (provisorio)."""
    periodo = validar_periodo(periodo)
    if _cerrado(con, periodo):
        filas = [dict(r) for r in con.execute(
            "SELECT c.*, p.nombre, p.linea, p.unidad, p.orden, p.orden = (SELECT MAX(q.orden) FROM procesos q "
            "WHERE q.linea = p.linea AND q.activo = 1) AS ultimo FROM costo_proceso_periodo c "
            "JOIN procesos p ON p.codigo = c.proceso WHERE c.periodo=? ORDER BY p.linea, p.orden", (periodo,))]
        estado = "cerrado"
    else:
        from .cierre import calcular
        filas = calcular(con, periodo)["procesos"]
        estado = "provisorio (período abierto)"
    return {"periodo": periodo, "estado": estado, "procesos": filas}


def stock_valuado(con) -> dict:
    filas = stock.existencias(con)
    return {"articulos": filas, "total": r2(sum(f["importe"] for f in filas)),
            "bajo_minimo": [f["codigo"] for f in filas if f["bajo_minimo"]]}


def kardex(con, articulo: str, periodo: str | None = None) -> dict:
    a = con.execute("SELECT codigo, descripcion, unidad FROM articulos WHERE codigo=?", (articulo,)).fetchone()
    if a is None:
        raise Alto(f"No existe el artículo '{articulo}'.")
    return {"articulo": dict(a), "periodo": periodo, "movimientos": stock.kardex(con, articulo, periodo)}


def margenes(con, periodo: str) -> dict:
    """Margen bruto por producto y por cliente. El CMV incluye el ajuste de cierre si el mes está cerrado."""
    periodo = validar_periodo(periodo)
    _cerrado(con, periodo)
    por_producto = []
    for r in con.execute(
            "SELECT vl.articulo, a.descripcion, a.unidad, SUM(vl.cantidad) cant, SUM(vl.importe) ventas "
            "FROM venta_lineas vl JOIN ventas v ON v.id = vl.venta JOIN articulos a ON a.codigo = vl.articulo "
            "WHERE v.periodo = ? GROUP BY vl.articulo ORDER BY vl.articulo", (periodo,)):
        cmv = con.execute("SELECT COALESCE(SUM(importe),0) FROM cmv WHERE periodo=? AND articulo=?",
                          (periodo, r["articulo"])).fetchone()[0]
        mb = r2(r["ventas"] - cmv)
        por_producto.append({"articulo": r["articulo"], "descripcion": r["descripcion"], "unidad": r["unidad"],
                             "cantidad": r["cant"], "ventas": r2(r["ventas"]), "cmv": r2(cmv), "margen": mb,
                             "margen_pct": r6(mb / r["ventas"]) if r["ventas"] else 0,
                             "precio_promedio": r2(r["ventas"] / r["cant"]) if r["cant"] else 0})
    # por cliente: el ajuste de cierre se reparte en proporción al costo de venta de cada cliente
    ajuste = {r["articulo"]: r["imp"] for r in con.execute(
        "SELECT articulo, SUM(importe) imp FROM cmv WHERE periodo=? AND tipo='ajuste_cierre' GROUP BY articulo",
        (periodo,))}
    costo_art = {r["articulo"]: r["c"] for r in con.execute(
        "SELECT vl.articulo, SUM(vl.costo_total) c FROM venta_lineas vl JOIN ventas v ON v.id=vl.venta "
        "WHERE v.periodo=? GROUP BY vl.articulo", (periodo,))}
    por_cliente = {}
    for r in con.execute(
            "SELECT v.cliente, c.razon_social, vl.articulo, SUM(vl.importe) ventas, SUM(vl.costo_total) costo "
            "FROM venta_lineas vl JOIN ventas v ON v.id = vl.venta JOIN clientes c ON c.codigo = v.cliente "
            "WHERE v.periodo = ? GROUP BY v.cliente, vl.articulo", (periodo,)):
        aj = ajuste.get(r["articulo"], 0) * (r["costo"] / costo_art[r["articulo"]]) if costo_art.get(r["articulo"]) else 0
        d = por_cliente.setdefault(r["cliente"], {"cliente": r["cliente"], "razon_social": r["razon_social"],
                                                  "ventas": 0.0, "cmv": 0.0})
        d["ventas"] += r["ventas"]
        d["cmv"] += r["costo"] + aj
    clientes = []
    for d in sorted(por_cliente.values(), key=lambda x: -x["ventas"]):
        d["ventas"], d["cmv"] = r2(d["ventas"]), r2(d["cmv"])
        d["margen"] = r2(d["ventas"] - d["cmv"])
        d["margen_pct"] = r6(d["margen"] / d["ventas"]) if d["ventas"] else 0
        clientes.append(d)
    tv = r2(sum(p["ventas"] for p in por_producto))
    tc = r2(sum(p["cmv"] for p in por_producto))
    return {"periodo": periodo, "cmv_definitivo": _cerrado(con, periodo), "por_producto": por_producto,
            "por_cliente": clientes, "ventas": tv, "cmv": tc, "margen": r2(tv - tc),
            "margen_pct": r6((tv - tc) / tv) if tv else 0}


def estado_resultados(con, periodo: str) -> dict:
    m = margenes(con, periodo)
    gastos = {r["funcion"]: r2(r["imp"]) for r in con.execute(
        "SELECT c.funcion, SUM(g.importe) imp FROM gastos g JOIN conceptos_gasto c ON c.codigo = g.concepto "
        "WHERE g.periodo = ? AND c.funcion IN ('comercial','administracion') GROUP BY c.funcion", (periodo,))}
    perdida = 0.0
    if _cerrado(con, periodo):
        perdida = r2(con.execute("SELECT COALESCE(SUM(costo_merma_anormal),0) FROM costo_proceso_periodo "
                                 "WHERE periodo=?", (periodo,)).fetchone()[0])
    com, adm = gastos.get("comercial", 0.0), gastos.get("administracion", 0.0)
    resultado = r2(m["margen"] - com - adm - perdida)
    return {"periodo": periodo, "definitivo": m["cmv_definitivo"], "ventas": m["ventas"], "cmv": m["cmv"],
            "margen_bruto": m["margen"], "gastos_comerciales": com, "gastos_administracion": adm,
            "perdida_merma_anormal": perdida, "resultado_operativo": resultado,
            "resultado_pct": r6(resultado / m["ventas"]) if m["ventas"] else 0}


def equilibrio(con, periodo: str) -> dict:
    """Punto de equilibrio con la mezcla de ventas del período (necesita el mes cerrado)."""
    periodo = validar_periodo(periodo)
    if not _cerrado(con, periodo):
        raise Alto(f"El punto de equilibrio usa costos reales: primero hay que cerrar {periodo}.")
    mod_variable = parametro(con, "mod_comportamiento", "fijo") == "variable"
    fijos = 0.0
    productos = []
    for linea in con.execute("SELECT l.codigo, l.articulo_terminado art, a.descripcion, a.unidad FROM lineas l "
                             "JOIN articulos a ON a.codigo = l.articulo_terminado"):
        t = con.execute(
            "SELECT COALESCE(SUM(c.per_mp),0) mp, COALESCE(SUM(c.per_mod),0) mod, COALESCE(SUM(c.per_cif),0) cif, "
            "COALESCE(SUM(c.per_cif_variable),0) cifv FROM costo_proceso_periodo c JOIN procesos p "
            "ON p.codigo = c.proceso WHERE c.periodo=? AND p.linea=?", (periodo, linea["codigo"])).fetchone()
        ult = con.execute("SELECT c.terminadas FROM costo_proceso_periodo c JOIN procesos p ON p.codigo=c.proceso "
                          "WHERE c.periodo=? AND p.linea=? ORDER BY p.orden DESC LIMIT 1",
                          (periodo, linea["codigo"])).fetchone()
        unidades = ult["terminadas"] if ult else 0
        variable = t["mp"] + t["cifv"] + (t["mod"] if mod_variable else 0)
        fijos += (t["cif"] - t["cifv"]) + (0 if mod_variable else t["mod"])
        v = con.execute("SELECT COALESCE(SUM(vl.cantidad),0) q, COALESCE(SUM(vl.importe),0) imp FROM venta_lineas vl "
                        "JOIN ventas ve ON ve.id = vl.venta WHERE ve.periodo=? AND vl.articulo=?",
                        (periodo, linea["art"])).fetchone()
        cvu = variable / unidades if unidades else 0
        precio = v["imp"] / v["q"] if v["q"] else 0
        productos.append({"articulo": linea["art"], "descripcion": linea["descripcion"], "unidad": linea["unidad"],
                          "unidades_producidas": unidades, "unidades_vendidas": v["q"],
                          "precio_promedio": r2(precio), "costo_variable_unitario": r2(cvu),
                          "margen_contribucion_unitario": r2(precio - cvu), "ventas": r2(v["imp"])})
    gastos_fijos = con.execute(
        "SELECT COALESCE(SUM(g.importe),0) FROM gastos g JOIN conceptos_gasto c ON c.codigo=g.concepto "
        "WHERE g.periodo=? AND c.funcion IN ('comercial','administracion') AND c.comportamiento='fijo'",
        (periodo,)).fetchone()[0]
    gastos_var = con.execute(
        "SELECT COALESCE(SUM(g.importe),0) FROM gastos g JOIN conceptos_gasto c ON c.codigo=g.concepto "
        "WHERE g.periodo=? AND c.funcion IN ('comercial','administracion') AND c.comportamiento='variable'",
        (periodo,)).fetchone()[0]
    fijos += gastos_fijos
    ventas_tot = sum(p["ventas"] for p in productos)
    variables_vend = sum(p["costo_variable_unitario"] * p["unidades_vendidas"] for p in productos) + gastos_var
    mc_total = ventas_tot - variables_vend
    mc_pct = mc_total / ventas_tot if ventas_tot else 0
    pe_pesos = fijos / mc_pct if mc_pct > 0 else None
    for p in productos:
        mezcla = p["ventas"] / ventas_tot if ventas_tot else 0
        p["mezcla_pct"] = r6(mezcla)
        p["unidades_equilibrio"] = r2(pe_pesos * mezcla / p["precio_promedio"]) if pe_pesos and p["precio_promedio"] else None
    return {"periodo": periodo, "costos_fijos": r2(fijos), "ventas": r2(ventas_tot),
            "margen_contribucion": r2(mc_total), "margen_contribucion_pct": r6(mc_pct),
            "ventas_equilibrio": r2(pe_pesos) if pe_pesos else None,
            "margen_seguridad_pct": r6((ventas_tot - pe_pesos) / ventas_tot) if pe_pesos and ventas_tot else None,
            "mod_tratada_como": "variable" if mod_variable else "fija", "productos": productos,
            "nota": "Costo variable unitario = (MP + CIF variables" + (" + MOD" if mod_variable else "")
                    + ") de la línea / unidades terminadas del mes."}


def desvios(con, periodo: str) -> dict:
    """Materia prima real contra la receta estándar, por proceso e insumo (variación de precio y de cantidad)."""
    periodo = validar_periodo(periodo)
    umbral = float(parametro(con, "umbral_desvio", "0.10"))
    filas = []
    for rl in con.execute(
            "SELECT r.linea, r.proceso, r.articulo, r.cantidad_por_unidad, r.precio_estandar, a.unidad, "
            "l.articulo_terminado FROM receta_lineas r JOIN articulos a ON a.codigo = r.articulo "
            "JOIN lineas l ON l.codigo = r.linea ORDER BY r.linea, r.proceso, r.articulo"):
        ult = con.execute("SELECT p.codigo FROM procesos p WHERE p.linea=? AND p.activo=1 ORDER BY p.orden DESC "
                          "LIMIT 1", (rl["linea"],)).fetchone()
        producidas = con.execute("SELECT COALESCE(SUM(terminadas),0) FROM partes_proceso WHERE periodo=? AND proceso=?",
                                 (periodo, ult["codigo"])).fetchone()[0]
        real = con.execute("SELECT COALESCE(SUM(cantidad),0) q, COALESCE(SUM(importe),0) imp FROM consumos "
                           "WHERE periodo=? AND proceso=? AND articulo=?",
                           (periodo, rl["proceso"], rl["articulo"])).fetchone()
        q_std = producidas * rl["cantidad_por_unidad"]
        p_real = real["imp"] / real["q"] if real["q"] else 0
        var_cant = (real["q"] - q_std) * rl["precio_estandar"]
        var_precio = (p_real - rl["precio_estandar"]) * real["q"]
        std_imp = q_std * rl["precio_estandar"]
        desvio_pct = (real["imp"] - std_imp) / std_imp if std_imp else None
        filas.append({"linea": rl["linea"], "proceso": rl["proceso"], "articulo": rl["articulo"],
                      "unidad": rl["unidad"], "producidas": producidas, "cantidad_estandar": r2(q_std),
                      "cantidad_real": r2(real["q"]), "precio_estandar": rl["precio_estandar"],
                      "precio_real": r2(p_real), "importe_estandar": r2(std_imp), "importe_real": r2(real["imp"]),
                      "variacion_cantidad": r2(var_cant), "variacion_precio": r2(var_precio),
                      "desvio_pct": r6(desvio_pct) if desvio_pct is not None else None,
                      "alerta": desvio_pct is not None and abs(desvio_pct) > umbral})
    return {"periodo": periodo, "umbral": umbral, "filas": filas,
            "variacion_total": r2(sum(f["importe_real"] - f["importe_estandar"] for f in filas))}


def costo_unitario_lineas(con, periodo: str) -> list[dict]:
    """Costo unitario real del producto terminado de cada línea en un período cerrado."""
    salida = []
    for l in con.execute("SELECT l.codigo, l.nombre, l.articulo_terminado, a.unidad, a.costo_estandar FROM lineas l "
                         "JOIN articulos a ON a.codigo = l.articulo_terminado ORDER BY l.codigo"):
        r = con.execute("SELECT c.terminadas, c.costo_terminadas FROM costo_proceso_periodo c JOIN procesos p "
                        "ON p.codigo=c.proceso WHERE c.periodo=? AND p.linea=? ORDER BY p.orden DESC LIMIT 1",
                        (periodo, l["codigo"])).fetchone()
        if r and r["terminadas"]:
            cu = r["costo_terminadas"] / r["terminadas"]
            salida.append({"linea": l["codigo"], "nombre": l["nombre"], "articulo": l["articulo_terminado"],
                           "unidad": l["unidad"], "terminadas": r["terminadas"], "costo_total": r["costo_terminadas"],
                           "costo_unitario": r2(cu), "costo_estandar": l["costo_estandar"],
                           "desvio_pct": r6(cu / l["costo_estandar"] - 1) if l["costo_estandar"] else None})
    return salida


def evolucion(con, articulo: str | None = None, meses: int = 6) -> list[dict]:
    """Costo unitario real por mes de cada producto (últimos `meses` cierres)."""
    periodos = [r[0] for r in con.execute("SELECT id FROM periodos WHERE estado='cerrado' ORDER BY id DESC LIMIT ?",
                                          (meses,))][::-1]
    salida = []
    for p in periodos:
        for f in costo_unitario_lineas(con, p):
            if articulo and f["articulo"] != articulo:
                continue
            salida.append({"periodo": p, **f})
    return salida


def resumen(con, periodo: str | None = None) -> dict:
    """Tablero: lo que muestra el panel de la PC. Todo sin IA."""
    emp = con.execute("SELECT razon_social, rubro FROM empresa WHERE id=1").fetchone()
    abiertos = [r[0] for r in con.execute("SELECT id FROM periodos WHERE estado='abierto' ORDER BY id")]
    cerrado = ultimo_cerrado(con)
    periodo = periodo or cerrado
    st = stock_valuado(con)
    alertas = []
    for f in st["articulos"]:
        if f["bajo_minimo"]:
            alertas.append({"nivel": "stock", "texto": f"{f['descripcion']}: quedan {ar(f['cantidad'], 1)} {f['unidad']} "
                                                       f"(mínimo {ar(f['stock_minimo'])})"})
    datos = {"empresa": dict(emp) if emp else None, "periodos_abiertos": abiertos, "ultimo_cierre": cerrado,
             "periodo": periodo, "provisorio": bool(periodo) and periodo != cerrado and periodo in abiertos,
             "stock_total": st["total"], "stock": [
                 {"codigo": f["codigo"], "descripcion": f["descripcion"], "tipo": f["tipo"], "unidad": f["unidad"],
                  "cantidad": f["cantidad"], "importe": f["importe"], "bajo_minimo": f["bajo_minimo"]}
                 for f in st["articulos"] if f["cantidad"] > 0 or f["bajo_minimo"]],
             "costos": [], "procesos": [], "margenes": [], "resultado": None, "alertas": alertas}
    if periodo:
        datos["costos"] = costo_unitario_lineas(con, periodo)
        datos["procesos"] = [{"proceso": r["proceso"], "nombre": r["nombre"], "linea": r["linea"],
                              "unidad": r["unidad"], "cu_total": r["cu_total"], "terminadas": r["terminadas"],
                              "costo_terminadas": r["costo_terminadas"], "merma_anormal": r["costo_merma_anormal"]}
                             for r in costo_proceso(con, periodo)["procesos"]]
        m = margenes(con, periodo)
        datos["margenes"] = [{"articulo": p["articulo"], "descripcion": p["descripcion"], "margen_pct": p["margen_pct"],
                              "margen": p["margen"], "ventas": p["ventas"]} for p in m["por_producto"]]
        datos["resultado"] = estado_resultados(con, periodo)
        for f in desvios(con, periodo)["filas"]:
            if f["alerta"]:
                alertas.append({"nivel": "desvio", "texto": f"{f['articulo']} en {f['proceso']}: "
                                                            f"{'+' if f['desvio_pct'] > 0 else ''}{ar(f['desvio_pct'] * 100, 1)} % contra la receta"})
        for c in datos["costos"]:
            umbral = float(parametro(con, "umbral_desvio", "0.10"))
            if c["desvio_pct"] is not None and abs(c["desvio_pct"]) > umbral:
                alertas.append({"nivel": "desvio", "texto": f"{c['nombre']}: costo real {c['desvio_pct'] * 100:+.1f} % "
                                                            f"contra el estándar"})
    if len(abiertos) > 1:
        alertas.append({"nivel": "cierre", "texto": f"{abiertos[0]} sigue abierto: conviene cerrarlo."})
    return datos


def a_json(datos) -> str:
    return json.dumps(datos, ensure_ascii=False, indent=1, default=str)
