"""
Une identidades de jugador duplicadas (F19 de well-actually, bloqueo B4).

Cada par de FUSIONES tiene un id que queda, uno que desaparece y el nombre completo.
Lo decidió el dueño de los agentes el 2026-12-05
(well-actually/casos/datos/cronista_jugadores_revisados.yaml).

Dos destinos, con la misma lista:

  python pipeline/fusionar_jugadores.py export
      Reescribe neo4j_export/: el id que desaparece se reemplaza por el que queda en
      todas las relaciones (sin dejar filas repetidas), se borra su fila de players.csv
      y se pone el nombre completo.

  python pipeline/fusionar_jugadores.py aura            # solo muestra lo que haría
  python pipeline/fusionar_jugadores.py aura --aplicar  # escribe en Aura
      Mueve las relaciones del nodo que desaparece al que queda, respetando la clave de
      cada MERGE del loader (SCORED_IN por teamId, PLAYED_FOR por editionId), y borra el
      nodo. Si la relación ya existía en el que queda, conserva la suya. Es idempotente.
      Necesita NEO4J_URI, NEO4J_USER y NEO4J_PASSWORD.
"""
import argparse
import csv
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EXPORT = RAIZ / "neo4j_export"

# Cambios de nombre sin unir a nadie: (id, nombre nuevo, nota que queda en NOTES).
RENOMBRES: list[tuple[str, str, str]] = []

# (queda, desaparece, nombre completo)
FUSIONES = [
    ("pl_0061", "pl_0224", "Luis Miguel Milla Vera"),
    ("pl_0071", "pl_0233", "Rodolfo Valverde"),  # "Vlaverde" era una errata
    ("pl_0077", "pl_0213", "Patrick Searles Mejia"),
    ("pl_0082", "pl_0222", "Pablo Eduardo Tabini Cacho Sousa"),
    ("pl_0111", "pl_0214", "Rafael Noriega Schultz"),
    ("pl_0113", "pl_0216", "Joel Alfaro Hurtado"),
    ("pl_0118", "pl_0223", "Vasco Cilloniz Gonzales Daly"),
    ("pl_0141", "pl_0142", "Nicolas Corbetto Bellido"),
    ("pl_0187", "pl_0218", "Benjamin Arrospide Benavides"),
    ("pl_0190", "pl_0215", "Dante Vasquez Schwarz"),
    ("pl_0084", "pl_0229", "Giorfi Perez-Palma Kleimam"),  # confirmado el 2026-12-06
    # "Pepe" / Jose Soto: amarilla con Manchester City, Apertura 2025 (fecha 1, 0-5 ante Fiorentina).
    # El dueño confirmó el 2026-12-06 que es Jose Antonio Soto. "Pepe P" (pl_0255) es otra persona.
    ("pl_0180", "pl_0271", "Jose Antonio Soto"),
    # "Pepe P" (Real Cambridge, ex Real Madrid, Clausura 2024): el dueño confirmó el 2026-12-06 que es
    # Jose Linares, el Jose Garcia Linares del padrón (pl_0226, que no tenía goles ni equipo).
    ("pl_0226", "pl_0255", "Jose Garcia Linares"),
]

# Archivo de relación -> columnas que forman su clave en el loader (además de :START_ID).
RELACIONES = {
    "player_scored_in_edition.csv": (":END_ID", "TEAM_ID"),
    "player_carded_in_match.csv": (":END_ID",),
    "player_played_for_team.csv": (":END_ID", "EDITION_ID"),
    "player_won_award.csv": (":END_ID",),
}

# Tipo de relación en Aura -> propiedades que forman su clave en el loader.
TIPOS_AURA = {"SCORED_IN": ("teamId",), "CARDED_IN": (), "PLAYED_FOR": ("editionId",), "WON": ()}


def _leer(ruta: Path) -> tuple[list[str], list[dict]]:
    with ruta.open(encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        return list(lector.fieldnames or []), list(lector)


def _escribir(ruta: Path, columnas: list[str], filas: list[dict]) -> None:
    with ruta.open("w", encoding="utf-8", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=columnas, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(filas)


def fusionar_export(export: Path = EXPORT) -> list[str]:
    reemplazo = {sale: queda for queda, sale, _ in FUSIONES}
    nombres = {queda: nombre for queda, _, nombre in FUSIONES}
    nombres |= {pid: nombre for pid, nombre, _ in RENOMBRES}
    notas = {pid: nota for pid, _, nota in RENOMBRES}
    informe = []

    columnas, jugadores = _leer(export / "nodes" / "players.csv")
    ids = {j["PLAYER_ID"] for j in jugadores}
    faltan = [i for par in FUSIONES for i in par[:1] if i not in ids]
    if faltan:
        raise SystemExit(f"No están en players.csv: {faltan}")
    quedan = []
    for j in jugadores:
        if j["PLAYER_ID"] in reemplazo:
            informe.append(f"players.csv: se borra {j['PLAYER_ID']} ({j['CANONICAL_NAME']})")
            continue
        if j["PLAYER_ID"] in nombres and j["CANONICAL_NAME"] != nombres[j["PLAYER_ID"]]:
            informe.append(f"players.csv: {j['PLAYER_ID']} {j['CANONICAL_NAME']} -> {nombres[j['PLAYER_ID']]}")
            j["CANONICAL_NAME"] = nombres[j["PLAYER_ID"]]
        if j["PLAYER_ID"] in notas:
            j["NOTES"] = notas[j["PLAYER_ID"]]
        quedan.append(j)
    _escribir(export / "nodes" / "players.csv", columnas, quedan)

    for archivo, clave in RELACIONES.items():
        ruta = export / "relationships" / archivo
        columnas, filas = _leer(ruta)
        vistas, salida = set(), []
        for fila in filas:
            if fila[":START_ID"] in reemplazo:
                nuevo = reemplazo[fila[":START_ID"]]
                informe.append(f"{archivo}: {fila[':START_ID']} -> {nuevo} ({', '.join(fila[c] for c in clave)})")
                fila[":START_ID"] = nuevo
            k = (fila[":START_ID"], *(fila[c] for c in clave))
            if k in vistas:
                informe.append(f"{archivo}: fila repetida tras la unión, se descarta {k}")
                continue
            vistas.add(k)
            salida.append(fila)
        _escribir(ruta, columnas, salida)
    return informe


def fusionar_aura(aplicar: bool) -> list[str]:
    sys.path.insert(0, str(RAIZ))
    from neo4j_client import get_driver

    informe = []
    with get_driver().session() as s:
        for queda, sale, nombre in FUSIONES:
            existe = s.run(
                "OPTIONAL MATCH (q:Player {id: $q}) OPTIONAL MATCH (x:Player {id: $x}) "
                "RETURN q IS NOT NULL AS hay_q, x IS NOT NULL AS hay_x, q.name AS nombre",
                q=queda, x=sale,
            ).single()
            if not existe["hay_q"]:
                raise SystemExit(f"Aura no tiene {queda}: no se toca nada más")
            if not existe["hay_x"]:
                informe.append(f"{sale}: ya no existe (unido antes)")
                if existe["nombre"] != nombre and aplicar:
                    s.run("MATCH (q:Player {id: $q}) SET q.name = $n", q=queda, n=nombre)
                continue
            for tipo, clave in TIPOS_AURA.items():
                rels = s.run(
                    f"MATCH (:Player {{id: $x}})-[r:{tipo}]->(b) RETURN elementId(b) AS b, properties(r) AS p",
                    x=sale,
                ).data()
                for rel in rels:
                    informe.append(f"{sale} -[{tipo} {rel['p']}]-> mover a {queda}")
                    if not aplicar:
                        continue
                    filtro = " AND ".join(f"r.{c} = $p.{c}" for c in clave) or "true"
                    s.run(
                        f"MATCH (q:Player {{id: $q}}), (b) WHERE elementId(b) = $b "
                        f"OPTIONAL MATCH (q)-[r:{tipo}]->(b) WHERE {filtro} "
                        f"WITH q, b, count(r) AS ya "
                        f"WHERE ya = 0 "
                        f"CREATE (q)-[n:{tipo}]->(b) SET n = $p",
                        q=queda, b=rel["b"], p=rel["p"],
                    )
            informe.append(f"{sale}: se borra; {queda} pasa a llamarse {nombre}")
            if aplicar:
                s.run("MATCH (x:Player {id: $x}) DETACH DELETE x", x=sale)
                s.run("MATCH (q:Player {id: $q}) SET q.name = $n", q=queda, n=nombre)
        for pid, nombre, nota in RENOMBRES:
            actual = s.run("MATCH (p:Player {id: $id}) RETURN p.name AS n", id=pid).single()
            if actual is None:
                informe.append(f"{pid}: no está en Aura, no se renombra")
            elif actual["n"] != nombre:
                informe.append(f"{pid}: {actual['n']} -> {nombre}")
                if aplicar:
                    s.run("MATCH (p:Player {id: $id}) SET p.name = $n, p.notes = $nota", id=pid, n=nombre, nota=nota)
        restantes = s.run(
            "MATCH (p:Player) WHERE p.id IN $ids RETURN collect(p.id) AS ids",
            ids=[sale for _, sale, _ in FUSIONES],
        ).single()["ids"]
        informe.append(f"Nodos que debían desaparecer y siguen en Aura: {restantes or 'ninguno'}")
    return informe


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("destino", choices=["export", "aura"])
    ap.add_argument("--aplicar", action="store_true", help="aura: escribir (sin esto solo muestra el plan)")
    args = ap.parse_args()
    if args.destino == "export":
        lineas = fusionar_export()
    else:
        lineas = fusionar_aura(args.aplicar)
        if not args.aplicar:
            lineas.insert(0, "SIMULACIÓN: no se escribió nada en Aura (usa --aplicar)")
    print("\n".join(lineas))


if __name__ == "__main__":
    main()
