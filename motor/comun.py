"""Piezas compartidas por todo el motor."""
import functools
import getpass
import json
import os
import re
from datetime import date, datetime


class Alto(Exception):
    """El motor se niega a hacer algo. La CLI lo imprime como `ALTO:` y sale con código 2."""


def atomico(funcion):
    """Cada operación del motor es todo o nada: si falla a mitad de camino, no deja nada grabado."""
    @functools.wraps(funcion)
    def envoltura(con, *args, **kwargs):
        con.execute("SAVEPOINT op")
        try:
            resultado = funcion(con, *args, **kwargs)
        except BaseException:
            con.execute("ROLLBACK TO op")
            con.execute("RELEASE op")
            raise
        con.execute("RELEASE op")
        return resultado
    return envoltura


def ar(x: float, dec: int = 0) -> str:
    """Número en formato argentino para textos: 1.234,5"""
    t = f"{float(x):,.{dec}f}"
    return t.replace(",", "X").replace(".", ",").replace("X", ".")


def r2(x: float) -> float:
    return round(float(x) + 0.0, 2)


def r6(x: float) -> float:
    return round(float(x) + 0.0, 6)


def ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def usuario() -> str:
    return os.environ.get("COSTOS_USUARIO") or getpass.getuser()


def numero(texto) -> float:
    """Acepta 1234.5, 1234,5 y 1.234,5 (formato argentino)."""
    if isinstance(texto, (int, float)):
        return float(texto)
    s = str(texto).strip().replace("$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        raise Alto(f"'{texto}' no es un número válido.")


def fecha_iso(texto: str) -> str:
    """Acepta AAAA-MM-DD o dd/mm/aaaa y devuelve AAAA-MM-DD."""
    s = str(texto).strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    try:
        if m:
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        return date.fromisoformat(s).isoformat()
    except ValueError:
        raise Alto(f"'{texto}' no es una fecha válida (usar AAAA-MM-DD o dd/mm/aaaa).")


def fecha_ar(iso: str) -> str:
    if not iso:
        return ""
    a, m, d = iso[:10].split("-")
    return f"{d}/{m}/{a}"


def periodo_de(fecha: str) -> str:
    return fecha[:7]


def validar_periodo(texto: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", texto or ""):
        raise Alto(f"'{texto}' no es un período válido (usar AAAA-MM).")
    return texto


def exigir_abierto(con, periodo: str) -> None:
    fila = con.execute("SELECT estado FROM periodos WHERE id = ?", (periodo,)).fetchone()
    if fila is None:
        raise Alto(f"El período {periodo} no existe. Abrilo primero con `periodo abrir {periodo}`.")
    if fila["estado"] != "abierto":
        raise Alto(f"El período {periodo} está cerrado: no admite movimientos nuevos.")


def siguiente_numero(con, tipo: str) -> int:
    con.execute("UPDATE numeradores SET ultimo = ultimo + 1 WHERE tipo = ?", (tipo,))
    return con.execute("SELECT ultimo FROM numeradores WHERE tipo = ?", (tipo,)).fetchone()[0]


def auditar(con, accion: str, tabla: str, registro_id, detalle: dict | None = None) -> None:
    con.execute(
        "INSERT INTO auditoria (ts, usuario, accion, tabla, registro_id, detalle) VALUES (?,?,?,?,?,?)",
        (ahora(), usuario(), accion, tabla, None if registro_id is None else str(registro_id),
         json.dumps(detalle or {}, ensure_ascii=False, default=str)),
    )


def parametro(con, clave: str, defecto=None):
    fila = con.execute("SELECT valor FROM parametros WHERE clave = ?", (clave,)).fetchone()
    return fila["valor"] if fila else defecto


def existe(con, tabla: str, codigo: str, campo: str = "codigo") -> bool:
    return con.execute(f"SELECT 1 FROM {tabla} WHERE {campo} = ?", (codigo,)).fetchone() is not None


def exigir(con, tabla: str, codigo: str, que: str):
    fila = con.execute(f"SELECT * FROM {tabla} WHERE codigo = ?", (codigo,)).fetchone()
    if fila is None:
        raise Alto(f"No existe {que} '{codigo}'.")
    if "activo" in fila.keys() and not fila["activo"]:
        raise Alto(f"{que.capitalize()} '{codigo}' está dado de baja.")
    return fila
