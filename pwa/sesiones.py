"""Rotación de sesiones del agente.

La app manda siempre el mismo id de conversación (el chat se ve continuo), pero acá se lo traduce a la
sesión real de `claude`. Se arranca una sesión nueva si pasaron más de 3 horas desde el último mensaje
o si el contexto pasó de MAX_TOKENS: retomar una conversación larga con el caché vencido es caro.
El primer mensaje de la sesión nueva lleva la última respuesta recortada, para no arrancar a ciegas.
"""
import json
import os
import threading
import time
import uuid
from pathlib import Path

INACTIVIDAD_S = 3 * 3600
MAX_TOKENS = 80_000
LARGO_ULTIMA = 600
MAX_ENTRADAS = 200


def _transcript(sid: str):
    return next((Path.home() / ".claude" / "projects").glob(f"*/{sid}.jsonl"), None)


def existe_transcript(sid: str) -> bool:
    return _transcript(sid) is not None


def contexto_tokens(sid: str):
    """Tokens de contexto del último turno del agente principal, leídos del transcript."""
    f = _transcript(sid)
    if not f:
        return None
    ultimo = None
    try:
        with open(f, encoding="utf-8") as fh:
            for renglon in fh:
                if '"assistant"' not in renglon:
                    continue
                try:
                    r = json.loads(renglon)
                except ValueError:
                    continue
                if r.get("type") != "assistant" or r.get("isSidechain"):
                    continue
                u = (r.get("message") or {}).get("usage") or {}
                total = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                    "cache_read_input_tokens"))
                ultimo = total or ultimo
    except OSError:
        return None
    return ultimo


class RotadorSesiones:
    def __init__(self, archivo: Path, inactividad_s=INACTIVIDAD_S, max_tokens=MAX_TOKENS,
                 existe=existe_transcript):
        self.archivo = Path(archivo)
        self.inactividad_s, self.max_tokens, self.existe = inactividad_s, max_tokens, existe
        self._lock = threading.Lock()

    def _leer(self) -> dict:
        try:
            return json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _guardar(self, datos: dict):
        if len(datos) > MAX_ENTRADAS:
            datos = dict(sorted(datos.items(), key=lambda kv: kv[1].get("ultimo") or 0)[-MAX_ENTRADAS:])
        tmp = self.archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.archivo)

    def resolver(self, sid_app: str, nueva_app: bool, ahora: float | None = None):
        """Devuelve (sid_real, es_nueva, nota_para_anteponer_al_mensaje)."""
        ahora = ahora or time.time()
        with self._lock:
            datos = self._leer()
            e = {"real": sid_app, "nueva": True} if nueva_app or sid_app not in datos else datos[sid_app]
            nota, motivo = "", None
            if not e.get("nueva"):
                if e.get("ultimo") and ahora - e["ultimo"] > self.inactividad_s:
                    motivo = f"pasaron {(ahora - e['ultimo']) / 3600:.0f} h desde el último mensaje"
                elif (e.get("tokens") or 0) > self.max_tokens:
                    motivo = "la conversación anterior se hizo larga"
            if motivo:
                nota = f"[Conversación nueva: {motivo}; lo anterior ya no está en tu contexto."
                if e.get("ultima_respuesta"):
                    nota += f" Tu última respuesta había sido: «{e['ultima_respuesta']}»"
                nota += "]\n\n"
                e = {"real": str(uuid.uuid4()), "nueva": True}
            elif not e.get("nueva") and not self.existe(e["real"]):
                e["nueva"] = True          # el transcript no está: --resume fallaría
            e["ultimo"] = ahora
            datos[sid_app] = e
            self._guardar(datos)
            return e["real"], bool(e["nueva"]), nota

    def confirmar(self, sid_app: str, respuesta: str, tokens: int | None = None):
        with self._lock:
            datos = self._leer()
            e = datos.get(sid_app)
            if e is None:
                return
            e.update(nueva=False, ultimo=time.time(), tokens=tokens)
            texto = " ".join((respuesta or "").split())
            e["ultima_respuesta"] = texto if len(texto) <= LARGO_ULTIMA else texto[:LARGO_ULTIMA - 1] + "…"
            self._guardar(datos)
