"""Cierre mensual: costeo por procesos con promedio ponderado.

Para cada línea de producción, proceso por proceso en orden:

  1. Unidades físicas: inicial + recibidas = terminadas + final + merma normal + merma anormal.
  2. Costos a asignar por elemento:
       TP   costo transferido del proceso anterior (100 % de avance)
       MP   materia prima consumida en el proceso
       CONV conversión = MOD + CIF (directos + prorrateados)
     cada uno = inventario inicial + costo del período.
  3. Unidades equivalentes (la merma normal no suma: su costo lo absorben las unidades buenas;
     la merma anormal se detecta al final del proceso y lleva el 100 % de cada elemento):
       UE_TP   = terminadas + final + anormal
       UE_MP   = terminadas + final × avance MP + anormal
       UE_CONV = terminadas + final × avance conversión + anormal
  4. Costo unitario por elemento = costo a asignar / UE.
  5. Destino: final en proceso, merma anormal (pérdida del período) y terminadas (por diferencia,
     para que el informe cuadre al centavo). Las terminadas pasan al proceso siguiente o, en el
     último, al depósito.

El producto terminado entró al depósito durante el mes a costo estándar. El cierre calcula la
diferencia contra el costo real y la reparte entre el CMV y el stock, en proporción a las unidades
vendidas y a las que quedan.
"""
import json

from . import stock
from .comun import atomico, Alto, ahora, auditar, exigir_abierto, parametro, r2, r6, usuario, validar_periodo
from .maestros import anterior

TOL_IMPORTE = 0.005


def _suma(con, sql, args):
    return con.execute(sql, args).fetchone()[0] or 0.0


def prorratear_cif(con, periodo: str, procesos: list) -> tuple[dict, dict, list, list]:
    """Devuelve ({proceso: cif}, {proceso: cif_variable}, filas de cif_prorrateo, problemas)."""
    cif = {p["codigo"]: 0.0 for p in procesos}
    cif_var = {p["codigo"]: 0.0 for p in procesos}
    filas = {}
    problemas = []

    def sumar(concepto, proc, base_valor, importe, comportamiento):
        cif[proc] += importe
        if comportamiento == "variable":
            cif_var[proc] += importe
        clave = (concepto, proc)
        if clave in filas:
            filas[clave]["base_valor"] += base_valor
            filas[clave]["importe"] = r2(filas[clave]["importe"] + importe)
        else:
            filas[clave] = {"concepto": concepto, "proceso": proc, "base_valor": base_valor, "importe": r2(importe)}

    # Directos
    for g in con.execute(
            "SELECT g.concepto, g.proceso, SUM(g.importe) AS imp, c.comportamiento FROM gastos g "
            "JOIN conceptos_gasto c ON c.codigo = g.concepto WHERE g.periodo = ? AND c.funcion = 'produccion' "
            "AND g.proceso IS NOT NULL GROUP BY g.concepto, g.proceso", (periodo,)):
        if abs(g["imp"]) > TOL_IMPORTE:
            sumar(g["concepto"], g["proceso"], 0.0, r2(g["imp"]), g["comportamiento"])

    horas = {p["codigo"]: _suma(con, "SELECT SUM(horas) FROM horas_mod WHERE periodo=? AND proceso=?",
                                (periodo, p["codigo"])) for p in procesos}
    activos = [p["codigo"] for p in procesos if _suma(
        con, "SELECT SUM(ABS(recibidas)) + SUM(ABS(terminadas)) FROM partes_proceso WHERE periodo=? AND proceso=?",
        (periodo, p["codigo"])) > 0]

    # A prorratear
    for g in con.execute(
            "SELECT g.concepto, SUM(g.importe) AS imp, c.base, c.comportamiento FROM gastos g "
            "JOIN conceptos_gasto c ON c.codigo = g.concepto WHERE g.periodo = ? AND c.funcion = 'produccion' "
            "AND g.proceso IS NULL GROUP BY g.concepto", (periodo,)):
        total = r2(g["imp"])
        if abs(total) <= TOL_IMPORTE:
            continue
        if g["base"] == "horas_mod":
            base = {k: v for k, v in horas.items() if v > 0}
        elif g["base"] == "partes_iguales":
            base = {k: 1.0 for k in activos}
        else:
            base = {}
        if not base:
            problemas.append(f"El gasto {g['concepto']} ({total:,.2f}) no tiene a qué procesos repartirse "
                             f"(base {g['base']} vacía).")
            continue
        total_base = sum(base.values())
        repartido = 0.0
        claves = sorted(base)
        for i, proc in enumerate(claves):
            imp = r2(total - repartido) if i == len(claves) - 1 else r2(total * base[proc] / total_base)
            repartido = r2(repartido + imp)
            sumar(g["concepto"], proc, base[proc], imp, g["comportamiento"])
    return cif, cif_var, list(filas.values()), problemas


def calcular(con, periodo: str) -> dict:
    periodo = validar_periodo(periodo)
    exigir_abierto(con, periodo)
    prev = anterior(periodo)
    fila_prev = con.execute("SELECT estado FROM periodos WHERE id=?", (prev,)).fetchone()
    if fila_prev and fila_prev["estado"] != "cerrado":
        raise Alto(f"Primero hay que cerrar {prev}.")
    tol_u = float(parametro(con, "tolerancia_unidades", "0.001"))

    procesos = [dict(p) for p in con.execute(
        "SELECT p.*, l.articulo_terminado FROM procesos p JOIN lineas l ON l.codigo = p.linea "
        "WHERE p.activo = 1 ORDER BY p.linea, p.orden")]
    cif, cif_var, filas_cif, problemas = prorratear_cif(con, periodo, procesos)

    primero = {}
    for p in procesos:
        primero[p["linea"]] = min(primero.get(p["linea"], p["orden"]), p["orden"])
    resultados = []
    transferido = {}  # linea -> costo de las terminadas del proceso anterior
    terminadas_ant = {}
    for p in procesos:
        cod, linea = p["codigo"], p["linea"]
        partes = con.execute(
            "SELECT COALESCE(SUM(recibidas),0) r, COALESCE(SUM(terminadas),0) t, COALESCE(SUM(merma_normal),0) mn, "
            "COALESCE(SUM(merma_anormal),0) ma FROM partes_proceso WHERE periodo=? AND proceso=?",
            (periodo, cod)).fetchone()
        ini = con.execute("SELECT fin_unidades, fin_tp, fin_mp, fin_conv FROM costo_proceso_periodo "
                          "WHERE periodo=? AND proceso=?", (prev, cod)).fetchone()
        ini_u, ini_tp, ini_mp, ini_conv = (ini["fin_unidades"], ini["fin_tp"], ini["fin_mp"], ini["fin_conv"]) \
            if ini else (0.0, 0.0, 0.0, 0.0)
        inv = con.execute("SELECT unidades, avance_mp, avance_conv FROM inventario_proceso WHERE periodo=? "
                          "AND proceso=? ORDER BY id DESC LIMIT 1", (periodo, cod)).fetchone()
        fin_u, a_mp, a_conv = (inv["unidades"], inv["avance_mp"], inv["avance_conv"]) if inv else (0.0, 0.0, 0.0)
        rec, ter, mn, ma = partes["r"], partes["t"], partes["mn"], partes["ma"]

        per_mp = r2(_suma(con, "SELECT SUM(importe) FROM consumos WHERE periodo=? AND proceso=?", (periodo, cod)))
        per_mod = r2(_suma(con, "SELECT SUM(importe) FROM horas_mod WHERE periodo=? AND proceso=?", (periodo, cod)))
        per_cif = r2(cif[cod])
        es_primero = p["orden"] == primero[linea]
        per_tp = 0.0 if es_primero else r2(transferido.get(linea, 0.0))

        nombre = f"{cod} ({p['nombre']})"
        dif = ini_u + rec - ter - mn - ma - fin_u
        if abs(dif) > tol_u:
            problemas.append(
                f"{nombre}: las unidades no cuadran. Inicial {ini_u:g} + recibidas {rec:g} = {ini_u + rec:g}, "
                f"pero terminadas {ter:g} + final {fin_u:g} + merma normal {mn:g} + anormal {ma:g} = "
                f"{ter + fin_u + mn + ma:g} (diferencia {dif:g} {p['unidad']}). "
                + ("Falta cargar el recuento de producción en proceso." if not inv else "Revisar partes y recuento."))
        if per_tp > TOL_IMPORTE and rec <= 0:
            problemas.append(f"{nombre}: el proceso anterior transfirió costo pero este no registra unidades recibidas.")
        if rec > 0 and not es_primero and terminadas_ant.get(linea, 0) <= 0:
            problemas.append(f"{nombre}: recibió {rec:g} {p['unidad']} pero el proceso anterior no terminó nada.")

        tot_tp, tot_mp, tot_conv = r2(ini_tp + per_tp), r2(ini_mp + per_mp), r2(ini_conv + per_mod + per_cif)
        ue_tp = ter + fin_u + ma
        ue_mp = ter + fin_u * a_mp + ma
        ue_conv = ter + fin_u * a_conv + ma
        cus = {}
        for elem, tot, ue in (("tp", tot_tp, ue_tp), ("mp", tot_mp, ue_mp), ("conv", tot_conv, ue_conv)):
            if ue <= 0 and abs(tot) > TOL_IMPORTE:
                problemas.append(f"{nombre}: hay costo de {elem.upper()} ({tot:,.2f}) pero ninguna unidad equivalente "
                                 f"que lo absorba.")
                cus[elem] = 0.0
            else:
                cus[elem] = tot / ue if ue > 0 else 0.0
        fin_tp, fin_mp, fin_conv = r2(fin_u * cus["tp"]), r2(fin_u * a_mp * cus["mp"]), r2(fin_u * a_conv * cus["conv"])
        anormal = r2(ma * (cus["tp"] + cus["mp"] + cus["conv"]))
        total = r2(tot_tp + tot_mp + tot_conv)
        costo_ter = r2(total - fin_tp - fin_mp - fin_conv - anormal)
        if ter <= 0 and abs(costo_ter) > TOL_IMPORTE:  # residuo de redondeo sin unidades terminadas
            fin_conv = r2(fin_conv + costo_ter)
            costo_ter = 0.0
        transferido[linea] = costo_ter
        terminadas_ant[linea] = ter
        resultados.append({
            "proceso": cod, "nombre": p["nombre"], "linea": linea, "orden": p["orden"], "unidad": p["unidad"],
            "ultimo": False, "articulo_terminado": p["articulo_terminado"],
            "ini_unidades": ini_u, "recibidas": rec, "terminadas": ter, "fin_unidades": fin_u,
            "merma_normal": mn, "merma_anormal": ma, "avance_mp": a_mp, "avance_conv": a_conv,
            "ini_tp": ini_tp, "ini_mp": ini_mp, "ini_conv": ini_conv,
            "per_tp": per_tp, "per_mp": per_mp, "per_mod": per_mod, "per_cif": per_cif,
            "per_cif_variable": r2(cif_var[cod]),
            "ue_tp": ue_tp, "ue_mp": ue_mp, "ue_conv": ue_conv,
            "cu_tp": r6(cus["tp"]), "cu_mp": r6(cus["mp"]), "cu_conv": r6(cus["conv"]),
            "cu_total": r6(cus["tp"] + cus["mp"] + cus["conv"]),
            "costo_terminadas": costo_ter, "fin_tp": fin_tp, "fin_mp": fin_mp, "fin_conv": fin_conv,
            "costo_merma_anormal": anormal, "costo_total": total,
        })
    # marcar el último proceso de cada línea
    ultimos = {}
    for r in resultados:
        ultimos[r["linea"]] = r
    for r in ultimos.values():
        r["ultimo"] = True

    if problemas:
        raise Alto("No se puede cerrar " + periodo + ":\n- " + "\n- ".join(problemas))

    ajustes = []
    for linea, r in ultimos.items():
        art = r["articulo_terminado"]
        estandar = r2(_suma(con, "SELECT SUM(importe) FROM movimientos_stock WHERE periodo=? AND articulo=? "
                                 "AND doc_tipo='PARTE'", (periodo, art)))
        diferencia = r2(r["costo_terminadas"] - estandar)
        vendidas = _suma(con, "SELECT SUM(cantidad) FROM cmv WHERE periodo=? AND articulo=? AND tipo IN "
                              "('venta','anulacion')", (periodo, art))
        en_stock = stock.saldo(con, art)["cantidad"]
        pool = vendidas + en_stock
        a_cmv = diferencia if en_stock <= 1e-6 or pool <= 0 else r2(diferencia * vendidas / pool)
        ajustes.append({"linea": linea, "articulo": art, "terminadas": r["terminadas"],
                        "costo_real": r["costo_terminadas"], "valor_estandar": estandar, "diferencia": diferencia,
                        "costo_real_unitario": r6(r["costo_terminadas"] / r["terminadas"]) if r["terminadas"] else 0,
                        "vendidas_mes": vendidas, "en_stock": en_stock,
                        "a_cmv": a_cmv, "a_stock": r2(diferencia - a_cmv)})

    resumen = {
        "periodo": periodo,
        "costo_produccion": r2(sum(r["per_mp"] + r["per_mod"] + r["per_cif"] for r in resultados)),
        "mp": r2(sum(r["per_mp"] for r in resultados)),
        "mod": r2(sum(r["per_mod"] for r in resultados)),
        "cif": r2(sum(r["per_cif"] for r in resultados)),
        "merma_anormal": r2(sum(r["costo_merma_anormal"] for r in resultados)),
        "produccion_en_proceso_final": r2(sum(r["fin_tp"] + r["fin_mp"] + r["fin_conv"] for r in resultados)),
        "terminado": {a["articulo"]: {"unidades": a["terminadas"], "costo": a["costo_real"],
                                      "unitario": a["costo_real_unitario"]} for a in ajustes},
    }
    return {"periodo": periodo, "procesos": resultados, "cif": filas_cif, "ajustes": ajustes, "resumen": resumen}


@atomico
def ejecutar(con, periodo: str) -> dict:
    """Calcula y graba el cierre, y cierra el período. Fuera de una transacción aplicada, todo se deshace."""
    calc = calcular(con, periodo)
    periodo = calc["periodo"]
    fecha = con.execute("SELECT hasta FROM periodos WHERE id=?", (periodo,)).fetchone()[0]
    for tabla in ("costo_proceso_periodo", "cif_prorrateo", "costo_lote", "valuacion_stock"):
        con.execute(f"DELETE FROM {tabla} WHERE periodo = ?", (periodo,))
    columnas = ["ini_unidades", "recibidas", "terminadas", "fin_unidades", "merma_normal", "merma_anormal",
                "avance_mp", "avance_conv", "ini_tp", "ini_mp", "ini_conv", "per_tp", "per_mp", "per_mod",
                "per_cif", "per_cif_variable", "ue_tp", "ue_mp", "ue_conv", "cu_tp", "cu_mp", "cu_conv",
                "cu_total", "costo_terminadas", "fin_tp", "fin_mp", "fin_conv", "costo_merma_anormal"]
    for r in calc["procesos"]:
        con.execute(f"INSERT INTO costo_proceso_periodo (periodo, proceso, {', '.join(columnas)}) "
                    f"VALUES (?, ?, {', '.join('?' * len(columnas))})",
                    [periodo, r["proceso"]] + [r[c] for c in columnas])
    for f in calc["cif"]:
        con.execute("INSERT INTO cif_prorrateo VALUES (?,?,?,?,?)",
                    (periodo, f["concepto"], f["proceso"], f["base_valor"], f["importe"]))
    for a in calc["ajustes"]:
        if abs(a["a_stock"]) >= 0.01:
            stock.registrar(con, fecha=fecha, periodo=periodo, articulo=a["articulo"], tipo="ajuste_costo",
                            cantidad=0, importe=a["a_stock"], doc_tipo="CIERRE", doc_id=None)
        if abs(a["a_cmv"]) >= 0.01:
            con.execute("INSERT INTO cmv (periodo, articulo, tipo, cantidad, importe, creado_en) "
                        "VALUES (?,?,?,?,?,?)", (periodo, a["articulo"], "ajuste_cierre", 0, a["a_cmv"], ahora()))
    # costo por lote (último proceso de cada línea)
    for r in calc["procesos"]:
        if not r["ultimo"] or r["terminadas"] <= 0:
            continue
        unit = r["costo_terminadas"] / r["terminadas"]
        for lt in con.execute("SELECT lote, SUM(terminadas) t FROM partes_proceso WHERE periodo=? AND proceso=? "
                              "AND lote IS NOT NULL GROUP BY lote HAVING SUM(terminadas) > 0",
                              (periodo, r["proceso"])):
            con.execute("INSERT INTO costo_lote VALUES (?,?,?,?)", (periodo, lt["lote"], lt["t"], r2(lt["t"] * unit)))
    for e in stock.existencias(con):
        con.execute("INSERT INTO valuacion_stock VALUES (?,?,?,?,?)",
                    (periodo, e["codigo"], e["cantidad"], e["costo_promedio"], e["importe"]))
    con.execute("INSERT INTO cierres (periodo, cerrado_en, usuario, resumen) VALUES (?,?,?,?)",
                (periodo, ahora(), usuario(), json.dumps(calc["resumen"], ensure_ascii=False)))
    con.execute("UPDATE periodos SET estado='cerrado', cerrado_en=? WHERE id=?", (ahora(), periodo))
    auditar(con, "cierre", "periodos", periodo, calc["resumen"])
    return calc
