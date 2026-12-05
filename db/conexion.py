"""Conexión a la base de costos.

- Crea la base desde `schema.sql` si no existe y aplica las migraciones pendientes.
- `transaccion(con, aplicar)` envuelve cada operación: si `aplicar` es False,
  todo se ejecuta igual (validaciones, cálculos, triggers) y al final se
  deshace. Así la simulación y la grabación usan exactamente el mismo código.
"""
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCHEMA = Path(__file__).resolve().parent / "schema.sql"
MIGRACIONES = Path(__file__).resolve().parent / "migraciones"


def ruta_db(ruta: str | os.PathLike | None = None) -> Path:
    return Path(ruta or os.environ.get("COSTOS_DB") or RAIZ / "costos.db")


def conectar(ruta: str | os.PathLike | None = None, crear: bool = True) -> sqlite3.Connection:
    destino = ruta_db(ruta)
    nueva = not destino.exists()
    if nueva and not crear:
        raise FileNotFoundError(f"No existe la base {destino}")
    con = sqlite3.connect(destino, isolation_level=None)  # transacciones manejadas a mano
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    if str(destino) != ":memory:":
        con.execute("PRAGMA journal_mode = WAL")
    if nueva:
        con.executescript(SCHEMA.read_text(encoding="utf-8"))
    migrar(con)
    return con


def version(con: sqlite3.Connection) -> int:
    return con.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0


def migrar(con: sqlite3.Connection) -> list[int]:
    aplicadas = []
    actual = version(con)
    for archivo in sorted(MIGRACIONES.glob("[0-9][0-9][0-9]_*.sql")):
        n = int(re.match(r"(\d+)_", archivo.name).group(1))
        if n <= actual:
            continue
        con.execute("BEGIN")
        try:
            for sentencia in _sentencias(archivo.read_text(encoding="utf-8")):
                con.execute(sentencia)
            con.execute("INSERT INTO schema_version (version, aplicada) VALUES (?, datetime('now'))", (n,))
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        aplicadas.append(n)
    return aplicadas


def _sentencias(sql: str):
    buffer = ""
    for renglon in sql.splitlines(keepends=True):
        buffer += renglon
        if sqlite3.complete_statement(buffer):
            if buffer.strip():
                yield buffer
            buffer = ""


@contextmanager
def transaccion(con: sqlite3.Connection, aplicar: bool):
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    if aplicar:
        con.execute("COMMIT")
    else:
        con.execute("ROLLBACK")


def respaldar(con: sqlite3.Connection, destino: str | os.PathLike) -> Path:
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    bk = sqlite3.connect(destino)
    with bk:
        con.backup(bk)
    bk.close()
    return destino
