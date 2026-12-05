from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pandas as pd

import reloj

DEFAULT_FIXTURE_PATH = (
    Path(__file__).resolve().parent
    / "CurrentTournament"
    / "fixture_schedule.csv"
)


def get_pending_fixture(
    df_partidos: pd.DataFrame,
    fixture_path: str | Path | None = None,
) -> pd.DataFrame:
    """
    Devuelve únicamente los partidos del fixture que todavía no han sido
    publicados en Firestore.

    La llave de comparación es FECHA_NUM + PARTIDO contra FECHA + PARTIDO
    de la colección partidos_clausura_2026.
    """
    path = Path(fixture_path) if fixture_path else DEFAULT_FIXTURE_PATH

    fixture = pd.read_csv(
        path,
        dtype={
            "FECHA_NUM": "int64",
            "PARTIDO": "int64",
            "HORA": "string",
            "FASE": "string",
            "EQUIPO_1": "string",
            "EQUIPO_2": "string",
        },
        parse_dates=["FECHA"],
    )

    if df_partidos is not None and not df_partidos.empty:
        played = df_partidos.copy()
        played.columns = (
            played.columns
            .astype(str)
            .str.strip()
            .str.upper()
        )
        if {"FECHA", "PARTIDO"}.issubset(played.columns):
            played = played[["FECHA", "PARTIDO"]].copy()
            played["FECHA"] = pd.to_numeric(
                played["FECHA"], errors="coerce"
            )
            played["PARTIDO"] = pd.to_numeric(
                played["PARTIDO"], errors="coerce"
            )
            played = (
                played.dropna()
                .astype({"FECHA": int, "PARTIDO": int})
                .drop_duplicates()
                .rename(columns={"FECHA": "FECHA_NUM"})
            )
            played["JUGADO"] = True

            fixture = fixture.merge(
                played,
                on=["FECHA_NUM", "PARTIDO"],
                how="left",
                validate="one_to_one",
            )
            fixture = fixture.loc[fixture["JUGADO"].isna()].copy()

    fixture = fixture.sort_values(
        ["FECHA", "HORA", "PARTIDO"]
    ).reset_index(drop=True)

    # Las cinco columnas que debe ver el usuario (FASE incluida).
    output = fixture[
        ["FECHA", "HORA", "FASE", "EQUIPO_1", "EQUIPO_2"]
    ].copy()
    output["FECHA"] = output["FECHA"].dt.strftime("%d/%m/%Y")

    return output.rename(
        columns={
            "FECHA": "Fecha",
            "HORA": "Hora",
            "FASE": "Fase",
            "EQUIPO_1": "Equipo 1",
            "EQUIPO_2": "Equipo 2",
        }
    )


def proximos_partidos(n: int = 5) -> str:
    """
    Tool del cronista: los próximos partidos del torneo en curso según el calendario
    (fixture_schedule.csv) y la hora actual de Lima. Un partido cuya hora de inicio ya
    pasó no cuenta como próximo, aunque sea de hoy (F32). FIXTURE_SCHEDULE permite
    usar otro calendario (lo usa el harness con un fixture de prueba).
    """
    ruta = Path(os.environ.get("FIXTURE_SCHEDULE") or DEFAULT_FIXTURE_PATH)
    fixture = pd.read_csv(ruta, dtype=str).fillna("")
    ahora = reloj.ahora_local()
    filas = []
    for f in fixture.to_dict("records"):
        inicio = datetime.fromisoformat(f"{f['FECHA']} {f['HORA'] or '00:00'}").replace(tzinfo=reloj.ZONA)
        if inicio > ahora:
            filas.append((inicio, f))
    filas.sort(key=lambda x: x[0])
    encabezado = f"Ahora: {reloj.sello_de_fecha(ahora)} (America/Lima)."
    if not filas:
        return encabezado + " No quedan partidos por jugar en el calendario del torneo en curso."
    lineas = [encabezado, f"Próximos partidos del torneo en curso (calendario, {min(n, len(filas))} de {len(filas)} pendientes):"]
    for inicio, f in filas[:n]:
        e1 = f["EQUIPO_1"] or "Por definir"
        e2 = f["EQUIPO_2"] or "Por definir"
        lineas.append(f"  {reloj.sello_de_fecha(inicio)} — {f['FASE']}: {e1} vs {e2}")
    lineas.append("")
    lineas.append(
        "REGLA: Los partidos cuya hora ya pasó no están en esta lista: no los presentes como "
        "próximos. Es el calendario, no resultados: no inventes marcadores ni posiciones."
    )
    return "\n".join(lineas)
