"""
Registro de turnos en Supabase (tabla public.turnos_agente).

Cada turno guarda la pregunta, la respuesta cruda del modelo, la respuesta ya
verificada y las salidas de las tools. Sirve para armar controles con respuestas
reales en well-actually (bloqueo B1).

- Los turnos de producción se borran a los 2 días con un job de pg_cron en
  Supabase (pueden traer datos personales: F38). Los del harness se conservan.
- Si faltan credenciales, no registra nada. Si Supabase falla, lo anota en el log
  y sigue: el registro nunca debe romper una respuesta al usuario.

Credenciales: SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY como variables de entorno,
o la sección [supabase] (url, service_role_key) en los secrets de Streamlit.
La tabla no tiene políticas RLS, así que solo la clave de servicio puede escribir.
"""
import json
import logging
import os
import subprocess
import urllib.request
from functools import lru_cache

log = logging.getLogger(__name__)

TABLA = "turnos_agente"
TIMEOUT_S = 3


def _credenciales() -> tuple[str, str] | None:
    url = os.environ.get("SUPABASE_URL")
    clave = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if url and clave:
        return url, clave
    try:
        import streamlit as st

        cfg = st.secrets["supabase"]
        return cfg["url"], cfg["service_role_key"]
    except Exception:
        return None


@lru_cache(maxsize=1)
def _version() -> str | None:
    """Commit del código que respondió, si se puede saber."""
    if os.environ.get("GIT_COMMIT"):
        return os.environ["GIT_COMMIT"]
    try:
        salida = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True, text=True, timeout=2,
        )
        return salida.stdout.strip() or None
    except Exception:
        return None


def construir_fila(
    *,
    pregunta: str,
    respuesta: str | None,
    respuesta_verificada: str | None,
    tool_outputs: list,
    subagente: str | None,
    conversacion_id: str | None,
    origen: str,
    modelo: str | None,
) -> dict:
    return {
        "agente": "cronista",
        "origen": origen,
        "conversacion_id": conversacion_id,
        "subagente": subagente,
        "pregunta": pregunta,
        "respuesta": respuesta,
        "respuesta_verificada": respuesta_verificada,
        "tool_outputs": [str(o) for o in tool_outputs or []],
        "modelo": modelo,
        "version": _version(),
    }


def registrar_turno(origen: str = "produccion", **campos) -> bool:
    """Inserta un turno. Devuelve True si quedó guardado; nunca lanza excepciones."""
    cred = _credenciales()
    if cred is None:
        return False
    url, clave = cred
    try:
        fila = construir_fila(origen=origen, **campos)
        req = urllib.request.Request(
            f"{url.rstrip('/')}/rest/v1/{TABLA}",
            data=json.dumps(fila, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={
                "apikey": clave,
                "Authorization": f"Bearer {clave}",
                "Content-Type": "application/json",
                "Prefer": "return=minimal",
            },
        )
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return 200 <= resp.status < 300
    except Exception as e:  # el registro nunca rompe la respuesta
        log.warning("No se pudo registrar el turno en Supabase: %s", e)
        return False
