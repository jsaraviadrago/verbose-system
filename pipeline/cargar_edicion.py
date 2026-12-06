"""
Carga en Aura una edición de neo4j_export/ (por ejemplo ed_2026_anual), sin tocar las demás.

Hace lo mismo que neo4j_export/load_to_neo4j.cypher, pero solo con las filas de esa edición (sus
partidos, premios, relaciones y los jugadores nuevos que trae) y con parámetros en vez de LOAD CSV.
Todo es MERGE con la misma clave que el loader completo: correrlo dos veces no duplica nada.

Sin --aplicar solo cuenta lo que cargaría y lo que ya está en Aura.

    python pipeline/cargar_edicion.py ed_2026_anual [--aplicar]      # NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
"""
from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path

EXPORT = Path(__file__).resolve().parent.parent / "neo4j_export"


def _leer(nombre: str) -> list[dict]:
    with (EXPORT / nombre).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def filas_de_la_edicion(ed: str) -> dict[str, list[dict]]:
    partidos = {r[":START_ID"] for r in _leer("relationships/match_in_edition.csv") if r[":END_ID"] == ed}
    premios = {r[":START_ID"] for r in _leer("relationships/award_in_edition.csv") if r[":END_ID"] == ed}
    jugadores = (
        {r[":START_ID"] for r in _leer("relationships/player_scored_in_edition.csv") if r[":END_ID"] == ed}
        | {r[":START_ID"] for r in _leer("relationships/player_played_for_team.csv") if r["EDITION_ID"] == ed}
    )
    return {
        "editions": [r for r in _leer("nodes/editions.csv") if r["EDITION_ID"] == ed],
        "players": [r for r in _leer("nodes/players.csv") if r["PLAYER_ID"] in jugadores],
        "matches": [r for r in _leer("nodes/matches.csv") if r["MATCH_ID"] in partidos],
        "awards": [r for r in _leer("nodes/awards.csv") if r["AWARD_RECORD_ID"] in premios],
        "part_of": [r for r in _leer("relationships/edition_part_of_tournament.csv") if r[":START_ID"] == ed],
        "match_in_edition": [r for r in _leer("relationships/match_in_edition.csv") if r[":START_ID"] in partidos],
        "match_at_stage": [r for r in _leer("relationships/match_at_stage.csv") if r[":START_ID"] in partidos],
        "team_played_match": [r for r in _leer("relationships/team_played_match.csv") if r[":END_ID"] in partidos],
        "participated": [r for r in _leer("relationships/team_participated_in_edition.csv") if r[":END_ID"] == ed],
        "reached_stage": [r for r in _leer("relationships/team_reached_stage.csv") if r["EDITION_ID"] == ed],
        "scored_in": [r for r in _leer("relationships/player_scored_in_edition.csv") if r[":END_ID"] == ed],
        "carded_in": [r for r in _leer("relationships/player_carded_in_match.csv") if r[":END_ID"] in partidos],
        "played_for": [r for r in _leer("relationships/player_played_for_team.csv") if r["EDITION_ID"] == ed],
        "award_for_team": [r for r in _leer("relationships/award_for_team.csv") if r[":START_ID"] in premios],
        "award_in_edition": [r for r in _leer("relationships/award_in_edition.csv") if r[":START_ID"] in premios],
        "won": [r for r in _leer("relationships/player_won_award.csv") if r[":END_ID"] in premios],
    }


# Mismas sentencias que load_to_neo4j.cypher, con UNWIND $filas en vez de LOAD CSV. Los jugadores
# que ya existen no se reescriben (ON CREATE): su nombre canónico viene del padrón y no de esta edición.
SENTENCIAS = {
    "editions": """MERGE (n:Edition {id: row.EDITION_ID})
        SET n.year = row.YEAR, n.name = row.NAME, n.format = row.FORMAT, n.status = row.STATUS""",
    "players": """MERGE (n:Player {id: row.PLAYER_ID})
        ON CREATE SET n.name = row.CANONICAL_NAME, n.identityStatus = row.IDENTITY_STATUS,
            n.identityMethod = row.IDENTITY_METHOD, n.confidence = row.CONFIDENCE, n.notes = row.NOTES""",
    "matches": """MERGE (n:Match {id: row.MATCH_ID})
        SET n.fecha = toInteger(row.FECHA), n.partido = row.PARTIDO, n.specialName = row.SPECIAL_NAME,
            n.cancha = row.CANCHA, n.hora = row.HORA,
            n.goalsTeam1 = toFloat(row.GOALS_TEAM_1), n.goalsTeam2 = toFloat(row.GOALS_TEAM_2),
            n.resultTeam1 = row.RESULT_TEAM_1, n.resultTeam2 = row.RESULT_TEAM_2,
            n.winnerTeamId = row.WINNER_TEAM_ID, n.resolutionMethod = row.RESOLUTION_METHOD,
            n.dataQualityStatus = row.DATA_QUALITY_STATUS, n.sourceFile = row.SOURCE_FILE,
            n.penaltiesTeam1 = toInteger(row.PENALTIES_TEAM_1), n.penaltiesTeam2 = toInteger(row.PENALTIES_TEAM_2)""",
    "awards": """MERGE (n:Award {id: row.AWARD_RECORD_ID})
        SET n.type = row.AWARD_TYPE, n.name = row.AWARD_NAME, n.derivation = row.DERIVATION,
            n.identityConfidence = row.IDENTITY_CONFIDENCE""",
    "part_of": """MATCH (a:Edition {id: row.`:START_ID`}), (b:Tournament {id: row.`:END_ID`})
        MERGE (a)-[:PART_OF]->(b)""",
    "match_in_edition": """MATCH (a:Match {id: row.`:START_ID`}), (b:Edition {id: row.`:END_ID`})
        MERGE (a)-[:IN_EDITION]->(b)""",
    "match_at_stage": """MATCH (a:Match {id: row.`:START_ID`}), (b:Stage {id: row.`:END_ID`})
        MERGE (a)-[:AT_STAGE]->(b)""",
    "team_played_match": """MATCH (a:Team {id: row.`:START_ID`}), (b:Match {id: row.`:END_ID`})
        MERGE (a)-[r:PLAYED_MATCH]->(b)
        SET r.goals = toFloat(row.GOALS), r.result = row.RESULT, r.side = toInteger(row.SIDE)""",
    "participated": """MATCH (a:Team {id: row.`:START_ID`}), (b:Edition {id: row.`:END_ID`})
        MERGE (a)-[:PARTICIPATED_IN]->(b)""",
    "reached_stage": """MATCH (a:Team {id: row.`:START_ID`}), (b:Stage {id: row.`:END_ID`})
        MERGE (a)-[r:REACHED_STAGE {editionId: row.EDITION_ID}]->(b)
        SET r.stageOrder = toInteger(row.STAGE_ORDER)""",
    "scored_in": """MATCH (a:Player {id: row.`:START_ID`}), (b:Edition {id: row.`:END_ID`})
        MERGE (a)-[r:SCORED_IN {teamId: row.TEAM_ID}]->(b)
        SET r.goals = toInteger(row.GOALS), r.confidence = row.IDENTITY_CONFIDENCE""",
    "carded_in": """MATCH (a:Player {id: row.`:START_ID`}), (b:Match {id: row.`:END_ID`})
        MERGE (a)-[r:CARDED_IN]->(b)
        SET r.teamId = row.TEAM_ID, r.yellowCards = toInteger(row.YELLOW_CARDS),
            r.redCards = toInteger(row.RED_CARDS), r.redCardType = row.RED_CARD_TYPE,
            r.confidence = row.IDENTITY_CONFIDENCE""",
    "played_for": """MATCH (a:Player {id: row.`:START_ID`}), (b:Team {id: row.`:END_ID`})
        MERGE (a)-[r:PLAYED_FOR {editionId: row.EDITION_ID}]->(b)""",
    "award_for_team": """MATCH (a:Award {id: row.`:START_ID`}), (b:Team {id: row.`:END_ID`})
        MERGE (a)-[:FOR_TEAM]->(b)""",
    "award_in_edition": """MATCH (a:Award {id: row.`:START_ID`}), (b:Edition {id: row.`:END_ID`})
        MERGE (a)-[:IN_EDITION]->(b)""",
    "won": """MATCH (a:Player {id: row.`:START_ID`}), (b:Award {id: row.`:END_ID`})
        MERGE (a)-[:WON]->(b)""",
}

# Lo que ya hay en Aura de la edición, para el informe antes y después.
CONTEOS = {
    "partidos": "MATCH (m:Match)-[:IN_EDITION]->(:Edition {id: $ed}) RETURN count(m) AS n",
    "goles de partidos": "MATCH (:Team)-[r:PLAYED_MATCH]->(:Match)-[:IN_EDITION]->(:Edition {id: $ed}) RETURN sum(r.goals) AS n",
    "goles de jugadores": "MATCH (:Player)-[r:SCORED_IN]->(:Edition {id: $ed}) RETURN sum(r.goals) AS n",
    "tarjetas": "MATCH (:Player)-[r:CARDED_IN]->(:Match)-[:IN_EDITION]->(:Edition {id: $ed}) RETURN count(r) AS n",
    "premios": "MATCH (a:Award)-[:IN_EDITION]->(:Edition {id: $ed}) RETURN count(a) AS n",
    "plantel": "MATCH (:Player)-[r:PLAYED_FOR {editionId: $ed}]->(:Team) RETURN count(r) AS n",
}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("edicion")
    ap.add_argument("--aplicar", action="store_true", help="escribir en Aura (sin esto: simulación)")
    args = ap.parse_args(argv)
    filas = filas_de_la_edicion(args.edicion)
    if not filas["editions"]:
        raise SystemExit(f"{args.edicion} no está en neo4j_export/nodes/editions.csv")

    print(f"## Carga de {args.edicion} en Aura ({'APLICADA' if args.aplicar else 'simulación'})\n")
    print("| Bloque | Filas en el export |\n|---|---|")
    for k, v in filas.items():
        print(f"| {k} | {len(v)} |")

    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]))
    with driver, driver.session() as s:
        antes = {k: s.run(q, ed=args.edicion).single()["n"] for k, q in CONTEOS.items()}
        ids = [r["PLAYER_ID"] for r in filas["players"]]
        faltan = s.run("UNWIND $ids AS id OPTIONAL MATCH (p:Player {id: id}) WITH id, p WHERE p IS NULL RETURN collect(id) AS f",
                       ids=ids).single()["f"]
        print(f"\nJugadores de la edición que todavía no están en Aura: {len(faltan)} {faltan}\n")
        if args.aplicar:
            for k, q in SENTENCIAS.items():
                if filas[k]:
                    s.run(f"UNWIND $filas AS row {q}", filas=filas[k]).consume()
        despues = {k: s.run(q, ed=args.edicion).single()["n"] for k, q in CONTEOS.items()}
    print("| En Aura | Antes | Después |\n|---|---|---|")
    for k in CONTEOS:
        print(f"| {k} | {antes[k]} | {despues[k]} |")


if __name__ == "__main__":
    main()
