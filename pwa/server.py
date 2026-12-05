#!/usr/bin/env python3
"""Servidor de la PWA del agente de costos (solo biblioteca estándar).

  - Sirve la app (pwa/static/), instalable en Android, iOS y Windows.
  - /api/chat: le pasa el mensaje al agente `costos` (claude -p) en segundo plano.
  - /api/panel: datos del panel de la PC, leídos DIRECTO de la base con el motor, sin IA.
  - /salida/<archivo>.xlsx: descarga de informes generados por el agente.

Variables de entorno (ver config.ejemplo.env):
  COSTOS_PWA_TOKEN  obligatorio: clave de acceso que se pega una vez en la app
  COSTOS_PWA_HOST   por defecto 127.0.0.1 (ponerlo detrás de un proxy HTTPS para usarlo desde el celular)
  COSTOS_PWA_PORT   por defecto 8080
  COSTOS_MODELO     por defecto claude-opus-5-5
  CLAUDE_BIN        por defecto `claude`
  COSTOS_DB         ruta de la base (por defecto costos.db en la raíz del proyecto)
"""
import base64
import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from pwa.sesiones import RotadorSesiones, contexto_tokens  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
ENTRADA = Path(__file__).resolve().parent / "entrada"
SALIDA = RAIZ / "salida"
TOKEN = os.environ.get("COSTOS_PWA_TOKEN", "")
HOST = os.environ.get("COSTOS_PWA_HOST", "127.0.0.1")
PORT = int(os.environ.get("COSTOS_PWA_PORT", "8080"))
MODELO = os.environ.get("COSTOS_MODELO", "claude-opus-5-5")
CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
TIMEOUT_S = int(os.environ.get("COSTOS_TIMEOUT_S", "600"))
MAX_BODY = 25 * 1024 * 1024
HERRAMIENTAS = ["Bash(python3 cli/costos.py:*)", "Bash(python3 cli/verificar.py:*)", "Read"]
TIPOS_ADJUNTO = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic",
                 "application/pdf": ".pdf"}
SID_RE = re.compile(r"[0-9a-f-]{36}")

ROTADOR = RotadorSesiones(Path(__file__).resolve().parent / "sesiones.json")
_trabajos: dict[str, dict] = {}
_lock = threading.Lock()
ULTIMO_MODELO = {"id": None}


def estilo() -> str:
    hoy = datetime.now()
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    return (f"Hoy es {dias[hoy.weekday()]} {hoy:%d/%m/%Y}, {hoy:%H:%M} h. Estás respondiendo en la app de chat "
            "(celular o PC): respuestas breves, en castellano rioplatense, sin encabezados largos. "
            "Si generás un informe en Excel, mencioná la ruta tal cual (salida/archivo.xlsx): la app la "
            "convierte en un enlace de descarga.")


def preguntar_al_agente(mensaje: str, sid: str, nueva: bool) -> str:
    cmd = [CLAUDE_BIN, "-p", mensaje, "--output-format", "json", "--agent", "costos", "--model", MODELO,
           "--permission-mode", "dontAsk", "--append-system-prompt", estilo(), "--allowedTools", *HERRAMIENTAS]
    cmd += ["--session-id", sid] if nueva else ["--resume", sid]
    proc = subprocess.run(cmd, cwd=RAIZ, capture_output=True, text=True, timeout=TIMEOUT_S)
    try:
        datos = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError(f"el agente no respondió bien ({proc.returncode}): {proc.stderr.strip()[:300]}")
    if proc.returncode != 0 or datos.get("is_error"):
        raise RuntimeError(datos.get("result") or proc.stderr.strip()[:300] or "error del agente")
    uso = datos.get("modelUsage") or {}
    if uso:
        ULTIMO_MODELO["id"] = max(uso, key=lambda m: (uso[m] or {}).get("outputTokens", 0))
    return datos.get("result", "")


def _trabajar(tid: str, mensaje: str, sid_app: str, nueva: bool):
    try:
        sid, es_nueva, nota = ROTADOR.resolver(sid_app, nueva)
        respuesta = preguntar_al_agente(nota + mensaje, sid, es_nueva)
        ROTADOR.confirmar(sid_app, respuesta, contexto_tokens(sid))
        resultado = {"estado": "listo", "respuesta": respuesta, "modelo": ULTIMO_MODELO["id"] or MODELO}
    except subprocess.TimeoutExpired:
        resultado = {"estado": "error", "error": "El agente tardó demasiado en responder."}
    except Exception as exc:  # noqa: BLE001
        resultado = {"estado": "error", "error": str(exc)}
    with _lock:
        _trabajos[tid].update(resultado)


def guardar_adjuntos(adjuntos: list) -> list[str]:
    rutas = []
    carpeta = ENTRADA / datetime.now().strftime("%Y-%m-%d")
    for a in (adjuntos or [])[:8]:
        tipo = a.get("tipo", "")
        if tipo not in TIPOS_ADJUNTO:
            raise ValueError(f"Tipo de archivo no admitido: {tipo or 'desconocido'} (solo fotos y PDF).")
        datos = base64.b64decode(a.get("datos", ""), validate=True)
        base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(a.get("nombre") or "adjunto").stem[:40]).strip("._") or "adjunto"
        carpeta.mkdir(parents=True, exist_ok=True)
        destino = carpeta / f"{datetime.now():%H%M%S}-{secrets.token_hex(2)}_{base}{TIPOS_ADJUNTO[tipo]}"
        destino.write_bytes(datos)
        rutas.append(str(destino.relative_to(RAIZ)))
    return rutas


def datos_panel() -> dict:
    """Panel de la PC: el motor lee la base directamente. Nada de esto pasa por la IA."""
    from db.conexion import conectar
    from motor import informes
    try:
        con = conectar(crear=False)
    except FileNotFoundError:
        return {"vacio": True}
    try:
        return informes.resumen(con)
    finally:
        con.close()


class Manejador(BaseHTTPRequestHandler):
    server_version = "CostosPWA/1"

    def log_message(self, fmt, *args):  # registro corto en stderr
        sys.stderr.write(f"{datetime.now():%H:%M:%S} {self.command} {urlparse(self.path).path} {args[1] if len(args) > 1 else ''}\n")

    # ─── utilidades ───
    def _json(self, codigo: int, datos):
        cuerpo = json.dumps(datos, ensure_ascii=False, default=str).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _autorizado(self, token_query: str | None = None) -> bool:
        cabecera = self.headers.get("Authorization", "")
        dado = cabecera[7:] if cabecera.startswith("Bearer ") else (token_query or "")
        return bool(TOKEN) and hmac.compare_digest(dado.encode(), TOKEN.encode())

    def _archivo(self, ruta: Path, cache: str = "no-cache", descarga: bool = False):
        datos = ruta.read_bytes()
        tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
        if ruta.suffix == ".webmanifest":
            tipo = "application/manifest+json"
        self.send_response(200)
        self.send_header("Content-Type", tipo + ("; charset=utf-8" if tipo.startswith("text/") or tipo.endswith("javascript") else ""))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if descarga:
            self.send_header("Content-Disposition", f'attachment; filename="{ruta.name}"')
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    # ─── rutas ───
    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path.startswith("/api/"):
            if not self._autorizado():
                return self._json(401, {"error": "Token inválido."})
            if url.path == "/api/panel":
                return self._json(200, datos_panel())
            if url.path == "/api/chat/estado":
                with _lock:
                    t = _trabajos.get((q.get("id") or [""])[0])
                return self._json(200, t) if t else self._json(404, {"error": "Trabajo desconocido."})
            if url.path == "/api/version":
                return self._json(200, {"modelo": ULTIMO_MODELO["id"] or MODELO})
            return self._json(404, {"error": "No existe."})
        if url.path.startswith("/salida/"):
            if not self._autorizado((q.get("t") or [""])[0]):
                return self._json(401, {"error": "Token inválido."})
            nombre = Path(url.path).name
            ruta = SALIDA / nombre
            if not re.fullmatch(r"[A-Za-z0-9._-]+\.xlsx", nombre) or not ruta.is_file():
                return self._json(404, {"error": "No existe ese archivo."})
            return self._archivo(ruta, "no-store", descarga=True)
        nombre = "index.html" if url.path in ("/", "") else url.path.lstrip("/")
        ruta = (STATIC / nombre).resolve()
        if STATIC not in ruta.parents or not ruta.is_file():
            return self._json(404, {"error": "No existe."})
        self._archivo(ruta, "no-cache" if ruta.suffix in (".html", ".js", ".webmanifest", ".json") else "public, max-age=86400")

    def do_POST(self):
        url = urlparse(self.path)
        if url.path != "/api/chat":
            return self._json(404, {"error": "No existe."})
        if not self._autorizado():
            return self._json(401, {"error": "Token inválido."})
        largo = int(self.headers.get("Content-Length") or 0)
        if largo <= 0 or largo > MAX_BODY:
            return self._json(413, {"error": "Mensaje vacío o demasiado grande (máx. 25 MB)."})
        try:
            pedido = json.loads(self.rfile.read(largo))
            mensaje = str(pedido.get("mensaje") or "").strip()[:20000]
            sid = str(pedido.get("sesion") or "")
            if not SID_RE.fullmatch(sid):
                raise ValueError("Sesión inválida.")
            rutas = guardar_adjuntos(pedido.get("adjuntos"))
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        if not mensaje and not rutas:
            return self._json(400, {"error": "Mensaje vacío."})
        if rutas:
            mensaje = (mensaje or "Te mando estos archivos.") + "\n\n[Archivos adjuntos, leelos con Read: " + \
                ", ".join(rutas) + "]"
        tid = uuid.uuid4().hex
        with _lock:
            for k in [k for k, v in _trabajos.items() if time.time() - v["inicio"] > 6 * 3600]:
                del _trabajos[k]
            _trabajos[tid] = {"estado": "pensando", "inicio": time.time()}
        threading.Thread(target=_trabajar, args=(tid, mensaje, sid, bool(pedido.get("nueva"))), daemon=True).start()
        self._json(202, {"id": tid})


def main():
    if len(TOKEN) < 16:
        sys.exit("Falta COSTOS_PWA_TOKEN (mínimo 16 caracteres). Generá uno con: "
                 "python3 -c 'import secrets; print(secrets.token_urlsafe(24))'")
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    mimetypes.add_type("text/javascript", ".js")
    servidor = ThreadingHTTPServer((HOST, PORT), Manejador)
    print(f"PWA de costos en http://{HOST}:{PORT} (modelo {MODELO})")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
