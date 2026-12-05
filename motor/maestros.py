"""Altas y consultas de maestros, y apertura de períodos."""
import calendar
import re

from .comun import atomico, Alto, auditar, exigir, existe, numero, r2, validar_periodo

CODIGO_RE = re.compile(r"[A-Z0-9][A-Z0-9_.-]{0,29}")


def _codigo(texto: str) -> str:
    c = (texto or "").strip().upper()
    if not CODIGO_RE.fullmatch(c):
        raise Alto(f"Código '{texto}' inválido: usar letras, números, guion o punto (máx. 30).")
    return c


def _nuevo(con, tabla: str, codigo: str, que: str) -> None:
    if existe(con, tabla, codigo):
        raise Alto(f"Ya existe {que} '{codigo}'.")


@atomico
def empresa(con, razon_social: str, cuit: str | None = None, rubro: str | None = None) -> dict:
    if not razon_social:
        raise Alto("Falta la razón social.")
    cuit = re.sub(r"\D", "", cuit or "") or None
    if cuit and len(cuit) != 11:
        raise Alto("El CUIT tiene que tener 11 dígitos.")
    con.execute(
        "INSERT INTO empresa (id, razon_social, cuit, rubro) VALUES (1, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET razon_social=excluded.razon_social, cuit=excluded.cuit, rubro=excluded.rubro",
        (razon_social, cuit, rubro),
    )
    auditar(con, "alta", "empresa", 1, {"razon_social": razon_social, "cuit": cuit, "rubro": rubro})
    return {"razon_social": razon_social, "cuit": cuit, "rubro": rubro}


@atomico
def abrir_periodo(con, periodo: str) -> dict:
    periodo = validar_periodo(periodo)
    if existe(con, "periodos", periodo, "id"):
        raise Alto(f"El período {periodo} ya existe.")
    previos_abiertos = con.execute(
        "SELECT id FROM periodos WHERE estado = 'abierto' ORDER BY id").fetchall()
    if len(previos_abiertos) >= 2:
        raise Alto("Ya hay dos períodos abiertos: cerrá el más viejo antes de abrir otro.")
    ultimo = con.execute("SELECT MAX(id) FROM periodos").fetchone()[0]
    if ultimo and periodo != _siguiente(ultimo):
        raise Alto(f"El próximo período a abrir es {_siguiente(ultimo)}: no se pueden saltear meses.")
    a, m = map(int, periodo.split("-"))
    desde, hasta = f"{periodo}-01", f"{periodo}-{calendar.monthrange(a, m)[1]:02d}"
    con.execute("INSERT INTO periodos (id, desde, hasta) VALUES (?,?,?)", (periodo, desde, hasta))
    auditar(con, "abrir_periodo", "periodos", periodo)
    return {"periodo": periodo, "desde": desde, "hasta": hasta}


def _siguiente(periodo: str) -> str:
    a, m = map(int, periodo.split("-"))
    return f"{a + (m == 12)}-{1 if m == 12 else m + 1:02d}"


def anterior(periodo: str) -> str:
    a, m = map(int, periodo.split("-"))
    return f"{a - (m == 1)}-{12 if m == 1 else m - 1:02d}"


@atomico
def unidad(con, codigo: str, descripcion: str) -> dict:
    codigo = (codigo or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{1,10}", codigo):
        raise Alto(f"Unidad '{codigo}' inválida.")
    _nuevo(con, "unidades", codigo, "la unidad")
    con.execute("INSERT INTO unidades VALUES (?,?)", (codigo, descripcion))
    auditar(con, "alta", "unidades", codigo, {"descripcion": descripcion})
    return {"codigo": codigo, "descripcion": descripcion}


@atomico
def articulo(con, codigo, descripcion, tipo, unidad, stock_minimo=0, costo_estandar=0) -> dict:
    codigo = _codigo(codigo)
    _nuevo(con, "articulos", codigo, "el artículo")
    if tipo not in ("insumo", "terminado"):
        raise Alto("El tipo de artículo tiene que ser 'insumo' o 'terminado'.")
    if not existe(con, "unidades", unidad):
        raise Alto(f"No existe la unidad '{unidad}'.")
    datos = {"codigo": codigo, "descripcion": descripcion, "tipo": tipo, "unidad": unidad,
             "stock_minimo": numero(stock_minimo), "costo_estandar": r2(numero(costo_estandar))}
    if tipo == "terminado" and datos["costo_estandar"] <= 0:
        raise Alto("Un producto terminado necesita un costo estándar (se usa hasta el cierre del mes).")
    con.execute("INSERT INTO articulos (codigo, descripcion, tipo, unidad, stock_minimo, costo_estandar) "
                "VALUES (:codigo, :descripcion, :tipo, :unidad, :stock_minimo, :costo_estandar)", datos)
    auditar(con, "alta", "articulos", codigo, datos)
    return datos


@atomico
def costo_estandar(con, codigo: str, valor) -> dict:
    exigir(con, "articulos", codigo, "el artículo")
    v = r2(numero(valor))
    if v <= 0:
        raise Alto("El costo estándar tiene que ser mayor que cero.")
    anterior_v = con.execute("SELECT costo_estandar FROM articulos WHERE codigo=?", (codigo,)).fetchone()[0]
    con.execute("UPDATE articulos SET costo_estandar = ? WHERE codigo = ?", (v, codigo))
    auditar(con, "modificacion", "articulos", codigo, {"costo_estandar": [anterior_v, v]})
    return {"codigo": codigo, "antes": anterior_v, "ahora": v}


@atomico
def linea(con, codigo, nombre, articulo_terminado) -> dict:
    codigo = _codigo(codigo)
    _nuevo(con, "lineas", codigo, "la línea")
    art = exigir(con, "articulos", articulo_terminado, "el artículo")
    if art["tipo"] != "terminado":
        raise Alto("Una línea de producción termina en un artículo de tipo 'terminado'.")
    con.execute("INSERT INTO lineas (codigo, nombre, articulo_terminado) VALUES (?,?,?)",
                (codigo, nombre, articulo_terminado))
    auditar(con, "alta", "lineas", codigo, {"nombre": nombre, "articulo_terminado": articulo_terminado})
    return {"codigo": codigo, "nombre": nombre, "articulo_terminado": articulo_terminado}


@atomico
def proceso(con, codigo, nombre, linea, orden, unidad) -> dict:
    codigo = _codigo(codigo)
    _nuevo(con, "procesos", codigo, "el proceso")
    exigir(con, "lineas", linea, "la línea")
    if not existe(con, "unidades", unidad):
        raise Alto(f"No existe la unidad '{unidad}'.")
    orden = int(orden)
    if con.execute("SELECT 1 FROM procesos WHERE linea=? AND orden=?", (linea, orden)).fetchone():
        raise Alto(f"La línea {linea} ya tiene un proceso con orden {orden}.")
    con.execute("INSERT INTO procesos (codigo, nombre, linea, orden, unidad) VALUES (?,?,?,?,?)",
                (codigo, nombre, linea, orden, unidad))
    auditar(con, "alta", "procesos", codigo, {"nombre": nombre, "linea": linea, "orden": orden})
    return {"codigo": codigo, "nombre": nombre, "linea": linea, "orden": orden, "unidad": unidad}


def proveedor(con, codigo, razon_social, cuit=None) -> dict:
    return _tercero(con, "proveedores", "el proveedor", codigo, razon_social, cuit)


def cliente(con, codigo, razon_social, cuit=None) -> dict:
    return _tercero(con, "clientes", "el cliente", codigo, razon_social, cuit)


@atomico
def _tercero(con, tabla, que, codigo, razon_social, cuit) -> dict:
    codigo = _codigo(codigo)
    _nuevo(con, tabla, codigo, que)
    cuit = re.sub(r"\D", "", cuit or "") or None
    if cuit and len(cuit) != 11:
        raise Alto("El CUIT tiene que tener 11 dígitos.")
    con.execute(f"INSERT INTO {tabla} (codigo, razon_social, cuit) VALUES (?,?,?)", (codigo, razon_social, cuit))
    auditar(con, "alta", tabla, codigo, {"razon_social": razon_social, "cuit": cuit})
    return {"codigo": codigo, "razon_social": razon_social, "cuit": cuit}


@atomico
def categoria_mod(con, codigo, descripcion, costo_hora) -> dict:
    codigo = _codigo(codigo)
    _nuevo(con, "categorias_mod", codigo, "la categoría")
    ch = r2(numero(costo_hora))
    con.execute("INSERT INTO categorias_mod VALUES (?,?,?)", (codigo, descripcion, ch))
    auditar(con, "alta", "categorias_mod", codigo, {"descripcion": descripcion, "costo_hora": ch})
    return {"codigo": codigo, "descripcion": descripcion, "costo_hora": ch}


@atomico
def costo_hora(con, codigo, valor) -> dict:
    exigir(con, "categorias_mod", codigo, "la categoría")
    v = r2(numero(valor))
    antes = con.execute("SELECT costo_hora FROM categorias_mod WHERE codigo=?", (codigo,)).fetchone()[0]
    con.execute("UPDATE categorias_mod SET costo_hora=? WHERE codigo=?", (v, codigo))
    auditar(con, "modificacion", "categorias_mod", codigo, {"costo_hora": [antes, v]})
    return {"codigo": codigo, "antes": antes, "ahora": v}


@atomico
def concepto_gasto(con, codigo, descripcion, funcion, comportamiento, base="horas_mod") -> dict:
    codigo = _codigo(codigo)
    _nuevo(con, "conceptos_gasto", codigo, "el concepto")
    if funcion not in ("produccion", "comercial", "administracion"):
        raise Alto("La función del gasto es 'produccion', 'comercial' o 'administracion'.")
    if comportamiento not in ("fijo", "variable"):
        raise Alto("El comportamiento es 'fijo' o 'variable'.")
    if not existe(con, "bases_prorrateo", base):
        raise Alto(f"No existe la base de prorrateo '{base}'.")
    con.execute("INSERT INTO conceptos_gasto VALUES (?,?,?,?,?)", (codigo, descripcion, funcion, comportamiento, base))
    datos = {"codigo": codigo, "descripcion": descripcion, "funcion": funcion,
             "comportamiento": comportamiento, "base": base}
    auditar(con, "alta", "conceptos_gasto", codigo, datos)
    return datos


@atomico
def receta(con, proceso, articulo, cantidad_por_unidad, precio_estandar=0) -> dict:
    p = exigir(con, "procesos", proceso, "el proceso")
    a = exigir(con, "articulos", articulo, "el artículo")
    if a["tipo"] != "insumo":
        raise Alto("En la receta solo van insumos.")
    cant, precio = numero(cantidad_por_unidad), r2(numero(precio_estandar))
    if cant <= 0:
        raise Alto("La cantidad por unidad tiene que ser mayor que cero.")
    if con.execute("SELECT 1 FROM receta_lineas WHERE proceso=? AND articulo=?", (proceso, articulo)).fetchone():
        raise Alto(f"El proceso {proceso} ya tiene {articulo} en la receta.")
    con.execute("INSERT INTO receta_lineas (linea, proceso, articulo, cantidad_por_unidad, precio_estandar) "
                "VALUES (?,?,?,?,?)", (p["linea"], proceso, articulo, cant, precio))
    datos = {"linea": p["linea"], "proceso": proceso, "articulo": articulo,
             "cantidad_por_unidad": cant, "precio_estandar": precio}
    auditar(con, "alta", "receta_lineas", f"{proceso}/{articulo}", datos)
    return datos


@atomico
def lote(con, codigo, linea, fecha_inicio, cantidad_planificada=None, observaciones=None) -> dict:
    from .comun import fecha_iso
    codigo = _codigo(codigo)
    _nuevo(con, "lotes", codigo, "el lote")
    exigir(con, "lineas", linea, "la línea")
    f = fecha_iso(fecha_inicio)
    cant = numero(cantidad_planificada) if cantidad_planificada not in (None, "") else None
    con.execute("INSERT INTO lotes VALUES (?,?,?,?,?)", (codigo, linea, f, cant, observaciones))
    auditar(con, "alta", "lotes", codigo, {"linea": linea, "fecha_inicio": f})
    return {"codigo": codigo, "linea": linea, "fecha_inicio": f, "cantidad_planificada": cant}


@atomico
def baja(con, tabla: str, codigo: str) -> dict:
    tablas = {"articulo": "articulos", "proveedor": "proveedores", "cliente": "clientes",
              "proceso": "procesos", "linea": "lineas"}
    if tabla not in tablas:
        raise Alto(f"No se puede dar de baja '{tabla}'.")
    t = tablas[tabla]
    exigir(con, t, codigo, f"el {tabla}")
    con.execute(f"UPDATE {t} SET activo = 0 WHERE codigo = ?", (codigo,))
    auditar(con, "baja", t, codigo)
    return {"tabla": t, "codigo": codigo}


LISTADOS = {
    "articulos": "SELECT codigo, descripcion, tipo, unidad, stock_minimo, costo_estandar, activo FROM articulos ORDER BY tipo, codigo",
    "lineas": "SELECT codigo, nombre, articulo_terminado, activo FROM lineas ORDER BY codigo",
    "procesos": "SELECT codigo, nombre, linea, orden, unidad, activo FROM procesos ORDER BY linea, orden",
    "proveedores": "SELECT codigo, razon_social, cuit, activo FROM proveedores ORDER BY codigo",
    "clientes": "SELECT codigo, razon_social, cuit, activo FROM clientes ORDER BY codigo",
    "categorias": "SELECT codigo, descripcion, costo_hora FROM categorias_mod ORDER BY codigo",
    "conceptos": "SELECT codigo, descripcion, funcion, comportamiento, base FROM conceptos_gasto ORDER BY funcion, codigo",
    "receta": "SELECT linea, proceso, articulo, cantidad_por_unidad, precio_estandar FROM receta_lineas ORDER BY linea, proceso, articulo",
    "unidades": "SELECT codigo, descripcion FROM unidades ORDER BY codigo",
    "periodos": "SELECT id AS periodo, desde, hasta, estado, cerrado_en FROM periodos ORDER BY id",
    "lotes": "SELECT codigo, linea, fecha_inicio, cantidad_planificada, observaciones FROM lotes ORDER BY fecha_inicio, codigo",
    "parametros": "SELECT clave, valor, descripcion FROM parametros ORDER BY clave",
}


def listar(con, que: str) -> list[dict]:
    if que not in LISTADOS:
        raise Alto(f"No hay listado de '{que}'. Opciones: {', '.join(LISTADOS)}.")
    return [dict(r) for r in con.execute(LISTADOS[que])]


@atomico
def fijar_parametro(con, clave: str, valor: str) -> dict:
    fila = con.execute("SELECT valor FROM parametros WHERE clave=?", (clave,)).fetchone()
    if fila is None:
        raise Alto(f"No existe el parámetro '{clave}'.")
    if clave in ("metodo_costeo", "metodo_valuacion"):
        raise Alto("El método de costeo y el de valuación son fijos en esta versión.")
    if clave in ("umbral_desvio", "tolerancia_unidades"):
        valor = str(numero(valor))
    if clave == "mod_comportamiento" and valor not in ("fijo", "variable"):
        raise Alto("mod_comportamiento es 'fijo' o 'variable'.")
    con.execute("UPDATE parametros SET valor=? WHERE clave=?", (valor, clave))
    auditar(con, "modificacion", "parametros", clave, {"valor": [fila["valor"], valor]})
    return {"clave": clave, "antes": fila["valor"], "ahora": valor}
