#!/usr/bin/env python3
"""Hook PreToolUse del agente `costos`: lo encierra en sus programas.

El agente NO calcula ni escribe datos por su cuenta. Lo único que puede hacer es:
  - Bash: correr `python3 cli/costos.py …` o `python3 cli/verificar.py …`, sin encadenar comandos,
    sin redirecciones, sin sustituciones de shell y sin elegir otra base (--db).
  - Read: leer archivos dentro del proyecto (por ejemplo la foto o el PDF de una factura que
    mandó el usuario), salvo la configuración del agente, secretos y la base misma.
Todo lo demás se bloquea (exit 2: Claude recibe el motivo y no ejecuta).
"""
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PROGRAMA = re.compile(r"^python3 (?:\./|" + re.escape(str(BASE)) + r"/)?cli/(?:costos|verificar)\.py(?: .*)?$", re.S)
PROHIBIDO = re.compile(r"[;&|`$<>\\\n\r]|--db\b")


def bloquear(motivo: str) -> None:
    print(f"Bloqueado por el candado del agente costos: {motivo}", file=sys.stderr)
    sys.exit(2)


def revisar(datos: dict) -> None:
    tool = datos.get("tool_name", "")
    entrada = datos.get("tool_input", {}) or {}
    if tool == "Bash":
        cmd = (entrada.get("command") or "").strip()
        if not PROGRAMA.match(cmd):
            bloquear("solo podés correr `python3 cli/costos.py …` o `python3 cli/verificar.py …`.")
        if PROHIBIDO.search(cmd):
            bloquear("el comando no puede encadenar, redirigir, usar $, ` o \\, ni elegir otra base con --db.")
        return
    if tool == "Read":
        ruta = entrada.get("file_path") or ""
        try:
            destino = (Path(datos.get("cwd") or BASE) / ruta).resolve()
        except Exception:
            bloquear("ruta inválida")
        if destino != BASE and BASE not in destino.parents:
            bloquear(f"solo podés leer dentro de {BASE}.")
        if (BASE / ".claude") in destino.parents or destino.name.startswith(".env"):
            bloquear("la configuración del agente y los secretos no se leen.")
        if ".db" in destino.name:
            bloquear("la base no se lee directo: usá los informes de cli/costos.py.")
        return
    bloquear(f"la herramienta {tool or '(desconocida)'} no está permitida para este agente.")


def main() -> None:
    try:
        datos = json.load(sys.stdin)
    except Exception:
        bloquear("no pude leer el pedido de la herramienta")
    revisar(datos)
    sys.exit(0)


if __name__ == "__main__":
    main()
