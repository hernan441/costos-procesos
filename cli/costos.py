#!/usr/bin/env python3
"""Sistema de Costos por Procesos — punto de entrada único.

Lo usa el agente (no la persona). Reglas:
  - Todo comando que graba SIMULA por defecto; graba solo con --aplicar.
  - Si algo no cuadra imprime `ALTO: …` y sale con código 2.
  - --json devuelve los datos crudos (lo usa el panel de la PWA).

Ver README_ARNES.md para la referencia completa de comandos.
"""
import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from cli import formato as F  # noqa: E402
from db.conexion import conectar, respaldar, ruta_db, transaccion  # noqa: E402
from motor import cierre, compras, excel, informes, maestros, produccion, ventas  # noqa: E402
from motor.comun import Alto, fecha_ar, validar_periodo  # noqa: E402

SALIDA = RAIZ / "salida"


# ───────────────────────── Comandos que graban ─────────────────────────
def c_empresa(con, a):
    return maestros.empresa(con, a.razon_social, a.cuit, a.rubro)


def c_periodo(con, a):
    if a.accion == "abrir":
        return maestros.abrir_periodo(con, a.periodo)
    raise Alto("Acción de período desconocida.")


def c_alta(con, a):
    t = a.tabla
    if t == "unidad":
        return maestros.unidad(con, a.codigo, a.descripcion)
    if t == "articulo":
        return maestros.articulo(con, a.codigo, a.descripcion, a.tipo, a.unidad, a.stock_minimo or 0,
                                 a.costo_estandar or 0)
    if t == "linea":
        return maestros.linea(con, a.codigo, a.descripcion, a.articulo)
    if t == "proceso":
        return maestros.proceso(con, a.codigo, a.descripcion, a.linea, a.orden, a.unidad)
    if t == "proveedor":
        return maestros.proveedor(con, a.codigo, a.descripcion, a.cuit)
    if t == "cliente":
        return maestros.cliente(con, a.codigo, a.descripcion, a.cuit)
    if t == "categoria":
        return maestros.categoria_mod(con, a.codigo, a.descripcion, a.costo_hora)
    if t == "concepto":
        return maestros.concepto_gasto(con, a.codigo, a.descripcion, a.funcion, a.comportamiento, a.base or "horas_mod")
    if t == "receta":
        return maestros.receta(con, a.proceso, a.articulo, a.cantidad, a.precio_estandar or 0)
    if t == "lote":
        return maestros.lote(con, a.codigo, a.linea, a.fecha, a.cantidad, a.descripcion)
    raise Alto(f"No sé dar de alta '{t}'.")


def c_modificar(con, a):
    if a.que == "costo-estandar":
        return maestros.costo_estandar(con, a.codigo, a.valor)
    if a.que == "costo-hora":
        return maestros.costo_hora(con, a.codigo, a.valor)
    if a.que == "parametro":
        return maestros.fijar_parametro(con, a.codigo, a.valor)
    raise Alto("Modificación desconocida.")


def c_baja(con, a):
    return maestros.baja(con, a.tabla, a.codigo)


def c_compra(con, a):
    return compras.registrar(con, proveedor=a.proveedor, fecha=a.fecha, items=a.item, comprobante=a.comprobante,
                             alicuota_iva=a.iva)


def c_consumo(con, a):
    return produccion.consumo(con, proceso=a.proceso, fecha=a.fecha, items=a.item, lote=a.lote)


def c_parte(con, a):
    return produccion.parte(con, proceso=a.proceso, fecha=a.fecha, recibidas=a.recibidas or 0,
                            terminadas=a.terminadas or 0, merma_normal=a.merma_normal or 0,
                            merma_anormal=a.merma_anormal or 0, lote=a.lote, observaciones=a.obs)


def c_inventario(con, a):
    return produccion.inventario_proceso(con, proceso=a.proceso, periodo=a.periodo, unidades=a.unidades,
                                         avance_mp=a.avance_mp, avance_conv=a.avance_conv)


def c_horas(con, a):
    return produccion.horas(con, proceso=a.proceso, fecha=a.fecha, categoria=a.categoria, horas=a.horas)


def c_gasto(con, a):
    return produccion.gasto(con, concepto=a.concepto, fecha=a.fecha, importe=a.importe, proceso=a.proceso,
                            proveedor=a.proveedor, comprobante=a.comprobante)


def c_venta(con, a):
    return ventas.registrar(con, cliente=a.cliente, fecha=a.fecha, items=a.item, comprobante=a.comprobante,
                            alicuota_iva=a.iva)


ANULADORES = {"compra": compras.anular, "consumo": produccion.anular_consumo, "parte": produccion.anular_parte,
              "horas": produccion.anular_horas, "gasto": produccion.anular_gasto, "venta": ventas.anular}


def c_anular(con, a):
    return ANULADORES[a.tipo](con, a.numero, a.motivo, a.fecha or date.today().isoformat())


def c_cierre(con, a):
    return cierre.ejecutar(con, a.periodo)


# ───────────────────────── Texto de los resultados ─────────────────────────
def t_generico(r) -> str:
    return "\n".join(f"  {k}: {v}" for k, v in r.items() if not isinstance(v, (list, dict)))


def t_compra(r) -> str:
    filas = [[l["articulo"], F.cant(l["cantidad"]), F.pesos(l["precio"]), F.pesos(l["importe"])] for l in r["lineas"]]
    out = [f"Compra N° {r['numero']} · {fecha_ar(r['fecha'])} · proveedor {r['proveedor']}"
           + (f" · {r['comprobante']}" if r.get("comprobante") else ""),
           F.tabla([("Artículo", "i"), ("Cantidad", "d"), ("Precio", "d"), ("Importe", "d")], filas),
           f"Neto {F.pesos(r['neto'])} · IVA {F.pesos(r['iva'])} · Total {F.pesos(r['total'])}",
           "Stock después: " + ", ".join(f"{m['articulo']} {F.cant(m['saldo_cantidad'])} a {F.pesos(m['costo_promedio'])} "
                                         f"prom." for m in r["stock"])]
    return "\n".join(out)


def t_consumo(r) -> str:
    filas = [[l["articulo"], F.cant(l["cantidad"]), F.pesos(l["costo_unitario"]), F.pesos(l["importe"]),
              F.cant(l["stock_restante"])] for l in r["lineas"]]
    return "\n".join([f"Consumo N° {r['numero']} · {fecha_ar(r['fecha'])} · proceso {r['proceso']}"
                      + (f" · lote {r['lote']}" if r.get("lote") else ""),
                      F.tabla([("Insumo", "i"), ("Cantidad", "d"), ("Costo PPP", "d"), ("Importe", "d"),
                               ("Queda", "d")], filas),
                      f"Total cargado al proceso: {F.pesos(r['total'])}"])


def t_parte(r) -> str:
    u = r["unidad"]
    out = [f"Parte N° {r['numero']} · {fecha_ar(r['fecha'])} · proceso {r['proceso']}"
           + (f" · lote {r['lote']}" if r.get("lote") else ""),
           f"  Recibidas {F.cant(r['recibidas'])} {u} · terminadas {F.cant(r['terminadas'])} {u} · "
           f"merma normal {F.cant(r['merma_normal'])} · anormal {F.cant(r['merma_anormal'])}"]
    if r.get("ingreso_deposito"):
        i = r["ingreso_deposito"]
        out.append(f"  Entra al depósito: {F.cant(i['cantidad'])} de {i['articulo']} a costo estándar "
                   f"{F.pesos(i['costo_estandar'])} = {F.pesos(i['importe'])} (se ajusta al costo real en el cierre)")
    return "\n".join(out)


def t_inventario(r) -> str:
    return (f"Producción en proceso al cierre de {r['periodo']} · {r['proceso']}: {F.cant(r['unidades'])} {r['unidad']} "
            f"con avance MP {F.pct(r['avance_mp'], 0)} y conversión {F.pct(r['avance_conv'], 0)}"
            + (" (reemplaza el recuento anterior)" if r["reemplaza_recuento_anterior"] else ""))


def t_horas(r) -> str:
    return (f"Horas N° {r['numero']} · {fecha_ar(r['fecha'])} · {r['proceso']} · {r['categoria']}: "
            f"{F.cant(r['horas'])} h × {F.pesos(r['costo_hora'])} = {F.pesos(r['importe'])}")


def t_gasto(r) -> str:
    return (f"Gasto N° {r['numero']} · {fecha_ar(r['fecha'])} · {r['concepto']} ({r['funcion']}, {r['comportamiento']}): "
            f"{F.pesos(r['importe'])} → {r['imputacion']}"
            + (f" · proveedor {r['proveedor']}" if r.get("proveedor") else "")
            + (f" · {r['comprobante']}" if r.get("comprobante") else ""))


def t_venta(r) -> str:
    filas = [[l["articulo"], F.cant(l["cantidad"]), F.pesos(l["precio"]), F.pesos(l["importe"]),
              F.pesos(l["costo_total"]), F.pesos(l["margen"])] for l in r["lineas"]]
    return "\n".join([f"Venta N° {r['numero']} · {fecha_ar(r['fecha'])} · cliente {r['cliente']}"
                      + (f" · {r['comprobante']}" if r.get("comprobante") else ""),
                      F.tabla([("Artículo", "i"), ("Cantidad", "d"), ("Precio", "d"), ("Neto", "d"), ("Costo", "d"),
                               ("Margen", "d")], filas),
                      f"Neto {F.pesos(r['neto'])} · IVA {F.pesos(r['iva'])} · Total {F.pesos(r['total'])} · "
                      f"margen {F.pesos(r['margen'])}",
                      r["nota"]])


def t_informe_costo(r, titulo=None) -> str:
    out = [titulo or f"Informe de costo de producción · {r['periodo']} · {r['estado']}"]
    for p in r["procesos"]:
        u = p["unidad"]
        out.append("")
        out.append(f"■ {p['proceso']} {p['nombre']} (línea {p['linea']}) — unidades en {u}")
        out.append(f"  Unidades: inicial {F.cant(p['ini_unidades'])} + recibidas {F.cant(p['recibidas'])} = "
                   f"terminadas {F.cant(p['terminadas'])} + en proceso {F.cant(p['fin_unidades'])} "
                   f"(MP {F.pct(p['avance_mp'], 0)}, conv. {F.pct(p['avance_conv'], 0)}) + merma normal "
                   f"{F.cant(p['merma_normal'])} + anormal {F.cant(p['merma_anormal'])}")
        filas = [
            ["Transferido", F.pesos(p["ini_tp"]), F.pesos(p["per_tp"]), F.cant(p["ue_tp"]), F.num(p["cu_tp"], 4)],
            ["Materia prima", F.pesos(p["ini_mp"]), F.pesos(p["per_mp"]), F.cant(p["ue_mp"]), F.num(p["cu_mp"], 4)],
            ["Conversión", F.pesos(p["ini_conv"]), F.pesos(p["per_mod"] + p["per_cif"]), F.cant(p["ue_conv"]),
             F.num(p["cu_conv"], 4)],
        ]
        out.append(F.tabla([("Elemento", "i"), ("Inv. inicial", "d"), ("Del período", "d"), ("UE", "d"),
                            ("$ / UE", "d")], filas))
        out.append(f"  Conversión del período: MOD {F.pesos(p['per_mod'])} + CIF {F.pesos(p['per_cif'])} "
                   f"(variables {F.pesos(p['per_cif_variable'])})")
        destino = "al depósito" if p.get("ultimo") else "al proceso siguiente"
        fin = p["fin_tp"] + p["fin_mp"] + p["fin_conv"]
        out.append(f"  Costo unitario {F.num(p['cu_total'], 4)} · terminadas {F.pesos(p['costo_terminadas'])} {destino} · "
                   f"en proceso {F.pesos(fin)} · merma anormal (pérdida) {F.pesos(p['costo_merma_anormal'])}")
    return "\n".join(out)


def t_cierre(r) -> str:
    out = [t_informe_costo({"periodo": r["periodo"], "estado": "cierre", "procesos": r["procesos"]},
                           f"Cierre {r['periodo']} — informe de costo de producción")]
    if r["cif"]:
        out += ["", F.tabla([("Concepto", "i"), ("Proceso", "i"), ("Base", "d"), ("Importe", "d")],
                            [[f["concepto"], f["proceso"], F.cant(f["base_valor"]) if f["base_valor"] else "directo",
                              F.pesos(f["importe"])] for f in r["cif"]], "CIF imputados y prorrateados")]
    out += ["", F.tabla(
        [("Producto", "i"), ("Unid.", "d"), ("Costo real", "d"), ("$ unit.", "d"), ("Estándar", "d"),
         ("Diferencia", "d"), ("→ CMV", "d"), ("→ Stock", "d")],
        [[a["articulo"], F.cant(a["terminadas"]), F.pesos(a["costo_real"]), F.pesos(a["costo_real_unitario"]),
          F.pesos(a["valor_estandar"]), F.pesos(a["diferencia"]), F.pesos(a["a_cmv"]), F.pesos(a["a_stock"])]
         for a in r["ajustes"]], "Producto terminado: costo real contra estándar")]
    s = r["resumen"]
    out += ["", f"Costo de producción del mes {F.pesos(s['costo_produccion'])} (MP {F.pesos(s['mp'])} · "
                f"MOD {F.pesos(s['mod'])} · CIF {F.pesos(s['cif'])}) · producción en proceso final "
                f"{F.pesos(s['produccion_en_proceso_final'])} · pérdida por merma anormal {F.pesos(s['merma_anormal'])}"]
    return "\n".join(out)


def t_anulacion(r) -> str:
    return f"Anulación N° {r['numero']} del comprobante N° {r['anula']} · motivo: {r['motivo']}"


TEXTO = {"compra": t_compra, "consumo": t_consumo, "parte": t_parte, "inventario-proceso": t_inventario,
         "horas": t_horas, "gasto": t_gasto, "venta": t_venta, "anular": t_anulacion, "cierre": t_cierre}


# ───────────────────────── Informes (solo lectura) ─────────────────────────
def informe(con, a):
    tipo = a.tipo
    p = a.periodo or informes.ultimo_cerrado(con)
    if tipo == "resumen":
        d = informes.resumen(con, a.periodo)
        return d, t_resumen(d), None
    if tipo == "stock":
        d = informes.stock_valuado(con)
        filas = [[f["codigo"], f["descripcion"][:34], f["unidad"], F.cant(f["cantidad"]), F.pesos(f["costo_promedio"]),
                  F.pesos(f["importe"]), "BAJO MÍNIMO" if f["bajo_minimo"] else ""] for f in d["articulos"]]
        txt = F.tabla([("Código", "i"), ("Descripción", "i"), ("Un.", "i"), ("Cantidad", "d"), ("$ prom.", "d"),
                       ("Valor", "d"), ("", "i")], filas, "Stock valuado a precio promedio ponderado") + \
            f"\nTotal {F.pesos(d['total'])}"
        hoja = {"nombre": "Stock", "columnas": [("Código", "codigo", "texto"), ("Descripción", "descripcion", "texto"),
                                                ("Unidad", "unidad", "texto"), ("Cantidad", "cantidad", "num"),
                                                ("Costo promedio", "costo_promedio", "cu"), ("Valor", "importe", "pesos")],
                "filas": d["articulos"], "totales": {"importe": d["total"]}}
        return d, txt, ("stock", "Stock valuado", [hoja])
    _necesita(p)
    if tipo == "costo-proceso":
        d = informes.costo_proceso(con, p)
        hoja = {"nombre": "Costo por proceso", "columnas": [
            ("Proceso", "proceso", "texto"), ("Nombre", "nombre", "texto"), ("Unidad", "unidad", "texto"),
            ("Inicial", "ini_unidades", "num"), ("Recibidas", "recibidas", "num"), ("Terminadas", "terminadas", "num"),
            ("En proceso", "fin_unidades", "num"), ("Merma normal", "merma_normal", "num"),
            ("Merma anormal", "merma_anormal", "num"), ("Transferido", "per_tp", "pesos"), ("MP", "per_mp", "pesos"),
            ("MOD", "per_mod", "pesos"), ("CIF", "per_cif", "pesos"), ("UE MP", "ue_mp", "num"),
            ("UE conversión", "ue_conv", "num"), ("$/u total", "cu_total", "cu"),
            ("Costo terminadas", "costo_terminadas", "pesos"), ("Pérdida anormal", "costo_merma_anormal", "pesos")],
            "filas": d["procesos"]}
        return d, t_informe_costo(d), (f"costo_proceso_{p}", f"Informe de costo de producción {p}", [hoja])
    if tipo == "kardex":
        if not a.articulo:
            raise Alto("El kardex necesita --articulo.")
        d = informes.kardex(con, a.articulo.upper(), a.periodo)
        filas = [[fecha_ar(m["fecha"]), m["tipo"], f"{m['doc_tipo']} {m['doc_id'] or ''}".strip(), F.cant(m["cantidad"]),
                  F.pesos(m["costo_unitario"]), F.pesos(m["importe"]), F.cant(m["saldo_cantidad"]),
                  F.pesos(m["saldo_importe"]), F.pesos(m["costo_promedio"])] for m in d["movimientos"]]
        txt = F.tabla([("Fecha", "i"), ("Tipo", "i"), ("Doc.", "i"), ("Cantidad", "d"), ("$ unit.", "d"),
                       ("Importe", "d"), ("Saldo", "d"), ("Saldo $", "d"), ("$ prom.", "d")], filas,
                      f"Kardex {d['articulo']['codigo']} — {d['articulo']['descripcion']} ({d['articulo']['unidad']})")
        hoja = {"nombre": "Kardex", "columnas": [
            ("Fecha", "fecha", "fecha"), ("Tipo", "tipo", "texto"), ("Doc.", "doc_tipo", "texto"),
            ("Cantidad", "cantidad", "num"), ("Costo unitario", "costo_unitario", "cu"), ("Importe", "importe", "pesos"),
            ("Saldo", "saldo_cantidad", "num"), ("Saldo $", "saldo_importe", "pesos"),
            ("Costo promedio", "costo_promedio", "cu")], "filas": d["movimientos"]}
        return d, txt, (f"kardex_{a.articulo.upper()}", f"Kardex {a.articulo.upper()}", [hoja])
    if tipo == "margenes":
        d = informes.margenes(con, p)
        aviso = "" if d["cmv_definitivo"] else "\n(CMV provisorio: el mes no está cerrado)"
        t1 = F.tabla([("Producto", "i"), ("Cantidad", "d"), ("Ventas", "d"), ("CMV", "d"), ("Margen", "d"), ("%", "d")],
                     [[x["articulo"], F.cant(x["cantidad"]), F.pesos(x["ventas"]), F.pesos(x["cmv"]), F.pesos(x["margen"]),
                       F.pct(x["margen_pct"])] for x in d["por_producto"]], f"Margen bruto por producto · {p}")
        t2 = F.tabla([("Cliente", "i"), ("Ventas", "d"), ("CMV", "d"), ("Margen", "d"), ("%", "d")],
                     [[x["razon_social"][:30], F.pesos(x["ventas"]), F.pesos(x["cmv"]), F.pesos(x["margen"]),
                       F.pct(x["margen_pct"])] for x in d["por_cliente"]], "Por cliente")
        txt = f"{t1}\nTotal: ventas {F.pesos(d['ventas'])} · CMV {F.pesos(d['cmv'])} · margen {F.pesos(d['margen'])} " \
              f"({F.pct(d['margen_pct'])})\n\n{t2}{aviso}"
        hojas = [{"nombre": "Por producto", "columnas": [
            ("Producto", "articulo", "texto"), ("Descripción", "descripcion", "texto"), ("Cantidad", "cantidad", "num"),
            ("Ventas netas", "ventas", "pesos"), ("CMV", "cmv", "pesos"), ("Margen", "margen", "pesos"),
            ("Margen %", "margen_pct", "pct")], "filas": d["por_producto"],
            "totales": {"ventas": d["ventas"], "cmv": d["cmv"], "margen": d["margen"]}},
            {"nombre": "Por cliente", "columnas": [
                ("Cliente", "cliente", "texto"), ("Razón social", "razon_social", "texto"), ("Ventas netas", "ventas", "pesos"),
                ("CMV", "cmv", "pesos"), ("Margen", "margen", "pesos"), ("Margen %", "margen_pct", "pct")],
             "filas": d["por_cliente"]}]
        return d, txt, (f"margenes_{p}", f"Márgenes {p}", hojas)
    if tipo == "resultados":
        d = informes.estado_resultados(con, p)
        filas = [["Ventas netas", F.pesos(d["ventas"])], ["Costo de lo vendido", F.pesos(-d["cmv"])],
                 ["Margen bruto", F.pesos(d["margen_bruto"])], ["Gastos de comercialización", F.pesos(-d["gastos_comerciales"])],
                 ["Gastos de administración", F.pesos(-d["gastos_administracion"])],
                 ["Pérdida por merma anormal", F.pesos(-d["perdida_merma_anormal"])],
                 ["Resultado operativo", F.pesos(d["resultado_operativo"])]]
        txt = F.tabla([("Concepto", "i"), ("Importe", "d")], filas, f"Estado de resultados (costeo por absorción) · {p}"
                      + ("" if d["definitivo"] else " · PROVISORIO")) + f"\nResultado sobre ventas {F.pct(d['resultado_pct'])}"
        hoja = {"nombre": "Resultados", "columnas": [("Concepto", "concepto", "texto"), ("Importe", "importe", "pesos")],
                "filas": [{"concepto": "Ventas netas", "importe": d["ventas"]},
                          {"concepto": "Costo de lo vendido", "importe": -d["cmv"]},
                          {"concepto": "Margen bruto", "importe": d["margen_bruto"]},
                          {"concepto": "Gastos de comercialización", "importe": -d["gastos_comerciales"]},
                          {"concepto": "Gastos de administración", "importe": -d["gastos_administracion"]},
                          {"concepto": "Pérdida por merma anormal", "importe": -d["perdida_merma_anormal"]},
                          {"concepto": "Resultado operativo", "importe": d["resultado_operativo"]}]}
        return d, txt, (f"resultados_{p}", f"Estado de resultados {p}", [hoja])
    if tipo == "equilibrio":
        d = informes.equilibrio(con, p)
        t1 = F.tabla([("Producto", "i"), ("Precio", "d"), ("C. var. u.", "d"), ("MC u.", "d"), ("Mezcla", "d"),
                      ("Unid. equilibrio", "d")],
                     [[x["articulo"], F.pesos(x["precio_promedio"]), F.pesos(x["costo_variable_unitario"]),
                       F.pesos(x["margen_contribucion_unitario"]), F.pct(x["mezcla_pct"]),
                       F.cant(x["unidades_equilibrio"]) if x["unidades_equilibrio"] else "—"] for x in d["productos"]],
                     f"Punto de equilibrio · {p} (MOD tratada como {d['mod_tratada_como']})")
        txt = f"{t1}\nCostos fijos {F.pesos(d['costos_fijos'])} · margen de contribución {F.pct(d['margen_contribucion_pct'])}" \
              f" · ventas de equilibrio {F.pesos(d['ventas_equilibrio'])} · ventas reales {F.pesos(d['ventas'])} · " \
              f"margen de seguridad {F.pct(d['margen_seguridad_pct'])}\n{d['nota']}"
        return d, txt, None
    if tipo == "desvios":
        d = informes.desvios(con, p)
        filas = [[f["proceso"], f["articulo"], F.cant(f["cantidad_estandar"]), F.cant(f["cantidad_real"]),
                  F.pesos(f["precio_estandar"]), F.pesos(f["precio_real"]), F.pesos(f["variacion_cantidad"]),
                  F.pesos(f["variacion_precio"]), F.pct(f["desvio_pct"]), "⚠" if f["alerta"] else ""] for f in d["filas"]]
        txt = F.tabla([("Proceso", "i"), ("Insumo", "i"), ("Cant. std", "d"), ("Cant. real", "d"), ("$ std", "d"),
                       ("$ real", "d"), ("Var. cantidad", "d"), ("Var. precio", "d"), ("Desvío", "d"), ("", "i")], filas,
                      f"Materia prima real contra receta estándar · {p} (alerta > {F.pct(d['umbral'], 0)})") + \
            f"\nVariación total {F.pesos(d['variacion_total'])} (positivo = se gastó más que el estándar)"
        hoja = {"nombre": "Desvíos", "columnas": [
            ("Proceso", "proceso", "texto"), ("Insumo", "articulo", "texto"), ("Cantidad estándar", "cantidad_estandar", "num"),
            ("Cantidad real", "cantidad_real", "num"), ("Precio estándar", "precio_estandar", "pesos"),
            ("Precio real", "precio_real", "pesos"), ("Variación cantidad", "variacion_cantidad", "pesos"),
            ("Variación precio", "variacion_precio", "pesos"), ("Desvío %", "desvio_pct", "pct")], "filas": d["filas"]}
        return d, txt, (f"desvios_{p}", f"Desvíos contra estándar {p}", [hoja])
    if tipo == "evolucion":
        d = informes.evolucion(con, a.articulo.upper() if a.articulo else None, a.meses)
        txt = F.tabla([("Período", "i"), ("Producto", "i"), ("Terminadas", "d"), ("Costo total", "d"), ("$ unit.", "d"),
                       ("Estándar", "d"), ("Desvío", "d")],
                      [[x["periodo"], x["articulo"], F.cant(x["terminadas"]), F.pesos(x["costo_total"]),
                        F.pesos(x["costo_unitario"]), F.pesos(x["costo_estandar"]), F.pct(x["desvio_pct"])] for x in d],
                      "Evolución del costo unitario real")
        return d, txt, None
    raise Alto(f"Informe desconocido: {tipo}")


def _necesita(p):
    if not p:
        raise Alto("No hay ningún período cerrado: indicar --periodo.")


def t_resumen(d) -> str:
    if not d["empresa"]:
        return "La base está vacía: falta cargar la empresa."
    out = [f"{d['empresa']['razon_social']} · períodos abiertos: {', '.join(d['periodos_abiertos']) or 'ninguno'} · "
           f"último cierre: {d['ultimo_cierre'] or 'ninguno'}"
           + (f" · mostrando {d['periodo']} (PROVISORIO, mes abierto)" if d.get("provisorio") else "")]
    if d["costos"]:
        out.append(F.tabla([("Producto", "i"), ("Terminadas", "d"), ("$ unit. real", "d"), ("Estándar", "d"),
                            ("Desvío", "d")],
                           [[c["nombre"], f"{F.cant(c['terminadas'])} {c['unidad']}", F.pesos(c["costo_unitario"]),
                             F.pesos(c["costo_estandar"]), F.pct(c["desvio_pct"])] for c in d["costos"]],
                           f"Costo unitario · {d['periodo']}"))
    if d["resultado"]:
        r = d["resultado"]
        out.append(f"Ventas {F.pesos(r['ventas'])} · margen bruto {F.pesos(r['margen_bruto'])} · resultado operativo "
                   f"{F.pesos(r['resultado_operativo'])} ({F.pct(r['resultado_pct'])})")
    out.append(f"Stock valuado: {F.pesos(d['stock_total'])}")
    if d["alertas"]:
        out.append("Alertas:\n" + "\n".join(f"  · {a['texto']}" for a in d["alertas"]))
    return "\n".join(out)


def listar(con, a):
    filas = maestros.listar(con, a.que)
    if not filas:
        return filas, f"No hay {a.que} cargados."
    cols = list(filas[0].keys())
    return filas, F.tabla([(c, "i") for c in cols], [[("" if f[c] is None else f[c]) for c in cols] for f in filas])


DOCS = {"compra": ("compras", "numero, fecha, proveedor AS tercero, comprobante, total AS importe, anula"),
        "venta": ("ventas", "numero, fecha, cliente AS tercero, comprobante, total AS importe, anula"),
        "consumo": ("consumos", "numero, fecha, proceso AS tercero, articulo AS comprobante, importe, anula"),
        "parte": ("partes_proceso", "numero, fecha, proceso AS tercero, "
                                    "printf('rec %g / term %g', recibidas, terminadas) AS comprobante, NULL AS importe, anula"),
        "horas": ("horas_mod", "numero, fecha, proceso AS tercero, categoria AS comprobante, importe, anula"),
        "gasto": ("gastos", "numero, fecha, concepto AS tercero, comprobante, importe, anula")}


def consulta(con, a):
    if a.que == "comprobantes":
        if a.tipo not in DOCS:
            raise Alto(f"Tipo de comprobante: {', '.join(DOCS)}.")
        tabla, campos = DOCS[a.tipo]
        sql, args = f"SELECT {campos} FROM {tabla}", []
        if a.periodo:
            sql += " WHERE periodo = ?"
            args.append(validar_periodo(a.periodo))
        filas = [dict(r) for r in con.execute(sql + " ORDER BY numero DESC LIMIT ?", args + [a.ultimos])]
        txt = F.tabla([("N°", "d"), ("Fecha", "i"), ("Tercero/Proceso", "i"), ("Detalle", "i"), ("Importe", "d"),
                       ("", "i")],
                      [[f["numero"], fecha_ar(f["fecha"]), f["tercero"], f["comprobante"] or "",
                        F.pesos(f["importe"]) if f["importe"] is not None else "", "ANULACIÓN" if f["anula"] else ""]
                       for f in filas], f"Últimos comprobantes de {a.tipo}")
        return filas, txt
    if a.que == "auditoria":
        filas = [dict(r) for r in con.execute("SELECT ts, usuario, accion, tabla, registro_id FROM auditoria "
                                              "ORDER BY id DESC LIMIT ?", (a.ultimos,))]
        return filas, F.tabla([("Fecha y hora", "i"), ("Usuario", "i"), ("Acción", "i"), ("Tabla", "i"), ("Registro", "i")],
                              [[f["ts"], f["usuario"], f["accion"], f["tabla"], f["registro_id"] or ""] for f in filas])
    if a.que == "saldo":
        from motor import stock
        if not a.articulo:
            raise Alto("Falta --articulo.")
        d = stock.saldo(con, a.articulo.upper())
        return d, f"{a.articulo.upper()}: {F.cant(d['cantidad'])} · {F.pesos(d['importe'])} · promedio {F.pesos(d['costo_promedio'])}"
    raise Alto("Consulta desconocida.")


def respaldo(con, a):
    carpeta = RAIZ / "backups"
    destino = respaldar(con, carpeta / f"costos_{datetime.now():%Y%m%d_%H%M%S}.db")
    limite = datetime.now() - timedelta(days=a.dias)
    borrados = 0
    for f in carpeta.glob("costos_*.db"):
        if datetime.fromtimestamp(f.stat().st_mtime) < limite:
            f.unlink()
            borrados += 1
    return {"respaldo": str(destino), "borrados": borrados}, f"Respaldo en {destino.name} ({borrados} viejos borrados)"


# ───────────────────────── Parser ─────────────────────────
def armar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="costos.py", description="Sistema de Costos por Procesos")
    p.add_argument("--json", action="store_true", help="salida en JSON")
    sub = p.add_subparsers(dest="cmd", required=True)

    def graba(nombre, ayuda):
        s = sub.add_parser(nombre, help=ayuda)
        s.add_argument("--aplicar", action="store_true", help="grabar (sin esto, solo simula)")
        return s

    s = graba("empresa", "datos de la empresa")
    s.add_argument("--razon-social", required=True)
    s.add_argument("--cuit")
    s.add_argument("--rubro")
    s.set_defaults(func=c_empresa)

    s = graba("periodo", "abrir un período mensual")
    s.add_argument("accion", choices=["abrir"])
    s.add_argument("periodo")
    s.set_defaults(func=c_periodo)

    s = graba("alta", "alta de maestros")
    s.add_argument("tabla", choices=["unidad", "articulo", "linea", "proceso", "proveedor", "cliente", "categoria",
                                     "concepto", "receta", "lote"])
    s.add_argument("--codigo")
    s.add_argument("--descripcion")
    s.add_argument("--tipo", choices=["insumo", "terminado"])
    s.add_argument("--unidad")
    s.add_argument("--stock-minimo")
    s.add_argument("--costo-estandar")
    s.add_argument("--articulo")
    s.add_argument("--linea")
    s.add_argument("--orden", type=int)
    s.add_argument("--cuit")
    s.add_argument("--costo-hora")
    s.add_argument("--funcion", choices=["produccion", "comercial", "administracion"])
    s.add_argument("--comportamiento", choices=["fijo", "variable"])
    s.add_argument("--base", choices=["horas_mod", "partes_iguales", "directo"])
    s.add_argument("--proceso")
    s.add_argument("--cantidad")
    s.add_argument("--precio-estandar")
    s.add_argument("--fecha")
    s.set_defaults(func=c_alta)

    s = graba("modificar", "cambiar costo estándar, costo hora o un parámetro")
    s.add_argument("que", choices=["costo-estandar", "costo-hora", "parametro"])
    s.add_argument("codigo")
    s.add_argument("valor")
    s.set_defaults(func=c_modificar)

    s = graba("baja", "dar de baja un maestro")
    s.add_argument("tabla", choices=["articulo", "proveedor", "cliente", "proceso", "linea"])
    s.add_argument("codigo")
    s.set_defaults(func=c_baja)

    s = graba("compra", "factura de compra de insumos")
    s.add_argument("--proveedor", required=True)
    s.add_argument("--fecha", required=True)
    s.add_argument("--comprobante")
    s.add_argument("--iva", default="21", help="alícuota (21, 10.5, 27, 0)")
    s.add_argument("--item", action="append", required=True, help="ARTICULO:CANTIDAD:PRECIO_NETO (repetible)")
    s.set_defaults(func=c_compra)

    s = graba("consumo", "insumos que salen del depósito a un proceso")
    s.add_argument("--proceso", required=True)
    s.add_argument("--fecha", required=True)
    s.add_argument("--lote")
    s.add_argument("--item", action="append", required=True, help="ARTICULO:CANTIDAD (repetible)")
    s.set_defaults(func=c_consumo)

    s = graba("parte", "parte de producción de un proceso (unidades físicas)")
    s.add_argument("--proceso", required=True)
    s.add_argument("--fecha", required=True)
    s.add_argument("--recibidas")
    s.add_argument("--terminadas")
    s.add_argument("--merma-normal")
    s.add_argument("--merma-anormal")
    s.add_argument("--lote")
    s.add_argument("--obs")
    s.set_defaults(func=c_parte)

    s = graba("inventario-proceso", "recuento de producción en proceso al cierre del mes")
    s.add_argument("--proceso", required=True)
    s.add_argument("--periodo", required=True)
    s.add_argument("--unidades", required=True)
    s.add_argument("--avance-mp", required=True, help="0 a 1")
    s.add_argument("--avance-conv", required=True, help="0 a 1")
    s.set_defaults(func=c_inventario)

    s = graba("horas", "horas de mano de obra directa")
    s.add_argument("--proceso", required=True)
    s.add_argument("--fecha", required=True)
    s.add_argument("--categoria", required=True)
    s.add_argument("--horas", required=True)
    s.set_defaults(func=c_horas)

    s = graba("gasto", "gasto de producción, comercial o administrativo")
    s.add_argument("--concepto", required=True)
    s.add_argument("--fecha", required=True)
    s.add_argument("--importe", required=True, help="neto de IVA")
    s.add_argument("--proceso", help="si el gasto es de un proceso puntual")
    s.add_argument("--proveedor")
    s.add_argument("--comprobante")
    s.set_defaults(func=c_gasto)

    s = graba("venta", "factura de venta de productos terminados")
    s.add_argument("--cliente", required=True)
    s.add_argument("--fecha", required=True)
    s.add_argument("--comprobante")
    s.add_argument("--iva", default="21")
    s.add_argument("--item", action="append", required=True, help="ARTICULO:CANTIDAD:PRECIO_NETO (repetible)")
    s.set_defaults(func=c_venta)

    s = graba("anular", "anular un comprobante (genera el comprobante inverso)")
    s.add_argument("tipo", choices=list(ANULADORES))
    s.add_argument("numero", type=int)
    s.add_argument("--motivo", required=True)
    s.add_argument("--fecha", help="fecha de la anulación (por defecto hoy)")
    s.set_defaults(func=c_anular)

    s = graba("cierre", "cierre del mes: costeo por procesos y bloqueo del período")
    s.add_argument("--periodo", required=True)
    s.set_defaults(func=c_cierre)

    s = sub.add_parser("informe", help="informes (solo lectura)")
    s.add_argument("tipo", choices=["resumen", "costo-proceso", "stock", "kardex", "margenes", "resultados",
                                    "equilibrio", "desvios", "evolucion"])
    s.add_argument("--periodo")
    s.add_argument("--articulo")
    s.add_argument("--meses", type=int, default=6)
    s.add_argument("--xlsx", action="store_true", help="además, guardar el informe en salida/")
    s.set_defaults(func=None, lectura="informe")

    s = sub.add_parser("listar", help="listar maestros (solo lectura)")
    s.add_argument("que", choices=list(maestros.LISTADOS))
    s.set_defaults(func=None, lectura="listar")

    s = sub.add_parser("consulta", help="comprobantes, auditoría o saldo (solo lectura)")
    s.add_argument("que", choices=["comprobantes", "auditoria", "saldo"])
    s.add_argument("--tipo")
    s.add_argument("--periodo")
    s.add_argument("--articulo")
    s.add_argument("--ultimos", type=int, default=20)
    s.set_defaults(func=None, lectura="consulta")

    s = sub.add_parser("respaldo", help="copia de seguridad de la base")
    s.add_argument("--dias", type=int, default=30, help="borrar respaldos más viejos que esto")
    s.set_defaults(func=None, lectura="respaldo")
    return p


def main(argv=None) -> int:
    a = armar_parser().parse_args(argv)
    try:
        con = conectar()
        if a.func is None:                      # solo lectura
            if a.lectura == "informe":
                datos, txt, xlsx = informe(con, a)
                if a.xlsx:
                    if not xlsx:
                        raise Alto("Ese informe no tiene versión xlsx.")
                    nombre, titulo, hojas = xlsx
                    emp = con.execute("SELECT razon_social FROM empresa WHERE id=1").fetchone()
                    destino = excel.escribir(SALIDA / f"{nombre}.xlsx", titulo,
                                             f"{emp[0] if emp else ''} · generado {datetime.now():%d/%m/%Y %H:%M}", hojas)
                    txt += f"\n\nArchivo: salida/{destino.name}"
            else:
                datos, txt = {"listar": listar, "consulta": consulta, "respaldo": respaldo}[a.lectura](con, a)
            print(json.dumps(datos, ensure_ascii=False, indent=1, default=str) if a.json else txt)
            return 0
        with transaccion(con, a.aplicar):
            res = a.func(con, a)
        if a.json:
            print(json.dumps({"aplicado": a.aplicar, "resultado": res}, ensure_ascii=False, indent=1, default=str))
            return 0
        print(TEXTO.get(a.cmd, t_generico)(res))
        print()
        print("GRABADO." if a.aplicar else "SIMULACIÓN: no se grabó nada. Para grabar, repetir el mismo comando con --aplicar.")
        return 0
    except Alto as e:
        print(f"ALTO: {e}")
        return 2
    except FileNotFoundError as e:
        print(f"ALTO: {e}")
        return 2
    except Exception as e:  # error de la base (trigger, integridad) u otro inesperado
        import sqlite3
        if isinstance(e, sqlite3.DatabaseError):
            print(f"ALTO: la base rechazó la operación ({e}).")
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
