"""
Hora local del cronista (F26, F32).

Streamlit Cloud corre en UTC: un sábado 22:12 en Lima ya es domingo 03:12 en el servidor.
Todo lo que necesite "ahora" o "hoy" lo toma de aquí, en America/Lima. El harness de
smarty-pants reemplaza `ahora_local` para fijar el reloj en sus casos de prueba, así que
hay que llamarla como `reloj.ahora_local()`, no importarla suelta.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

ZONA = ZoneInfo("America/Lima")
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def ahora_local() -> datetime:
    return datetime.now(ZONA)


def sello_de_fecha(momento: datetime) -> str:
    """'sábado 2026-11-21 22:12' (el día de la semana en español, sin depender del locale)."""
    return f"{DIAS[momento.weekday()]} {momento:%Y-%m-%d %H:%M}"
