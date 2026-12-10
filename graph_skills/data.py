"""
skills/data — Capa 1 (histórico 2024-2026)

Búsquedas básicas de "¿existe esto, y qué id tiene?". Estas son las skills
que usan las demás capas (history, statistics, graph) para resolver nombres
escritos por el usuario contra los ids reales del grafo — nunca inventan
datos, solo resuelven identidad.
"""
from graph_skills._client import q


def buscar_jugador(nombre: str) -> str:
    """
    Confirma si un jugador existe en el grafo y devuelve su nombre canónico.

    Devuelve una persona por PLAYER_ID, con sus equipos: hay nombres idénticos
    que son personas distintas (4 'Jose Garcia'), y una lista de solo nombres
    los hacía parecer repetidos o una sola persona.
    """
    filas = q(
        """
        MATCH (p:Player) WHERE apoc.text.clean(p.name) CONTAINS apoc.text.clean($nombre)
        OPTIONAL MATCH (p)-[:PLAYED_FOR]->(t:Team)
        RETURN p.id AS id, p.name AS nombre, collect(DISTINCT t.name) AS equipos
        ORDER BY nombre, id
        """,
        {"nombre": nombre},
    )
    if not filas:
        return f"No se encontró ningún jugador que coincida con '{nombre}'."
    lineas = [f"Coincidencias encontradas ({len(filas)} jugador(es) distinto(s)):"]
    for f in filas[:15]:
        equipos = ", ".join(e for e in f["equipos"] if e) or "sin equipo registrado"
        lineas.append(f"  - {f['nombre']} (id {f['id']}; equipos: {equipos})")
    if len(filas) > 15:
        lineas.append(f"  ... y {len(filas) - 15} más; pide un nombre más completo.")
    repetidos = sorted({f["nombre"] for f in filas if sum(g["nombre"] == f["nombre"] for g in filas) > 1})
    if repetidos:
        lineas.append(
            "OJO: " + ", ".join(repetidos) + " corresponde(n) a varias personas distintas con el mismo "
            "nombre; no sumes ni mezcles sus datos y pregunta cuál es si no queda claro."
        )
    return "\n".join(lineas)


def buscar_equipo(nombre: str) -> str:
    """
    Resuelve un nombre de equipo contra el nombre canónico actual,
    incluyendo si el nombre buscado es en realidad un alias histórico
    (ej. 'Holanda' -> resuelve a 'Liverpool').
    """
    filas = q(
        """
        MATCH (t:Team)-[:USED_NAME]->(n:TeamName)
        WHERE apoc.text.clean(n.name) CONTAINS apoc.text.clean($nombre)
        RETURN DISTINCT t.name AS equipo_actual, n.name AS coincidio_con, n.nameType AS tipo
        """,
        {"nombre": nombre},
    )
    if not filas:
        return f"No se encontró ningún equipo que coincida con '{nombre}'."
    lineas = [f"Equipo actual: {filas[0]['equipo_actual']}"]
    alias = [f["coincidio_con"] for f in filas if f["tipo"] != "CANONICAL"]
    if alias:
        lineas.append(f"(coincidió por nombre histórico: {', '.join(alias)})")
    return "\n".join(lineas)


def buscar_partido(equipo1: str, equipo2: str | None = None, edicion: str | None = None) -> str:
    """
    Encuentra CUÁNDO se jugó un partido (fecha, edición) — NO trae marcador.
    Si necesitas el resultado, usa resultados_equipo (los partidos de un equipo),
    historial_entre_equipos o enfrentamientos_entre_equipos en vez de esta.
    """
    cypher = """
        MATCH (t1:Team)-[:PLAYED_MATCH]->(m:Match)-[:IN_EDITION]->(e:Edition)
        WHERE apoc.text.clean(t1.name) CONTAINS apoc.text.clean($equipo1)
    """
    params = {"equipo1": equipo1}
    if equipo2:
        cypher += """
        MATCH (t2:Team)-[:PLAYED_MATCH]->(m)
        WHERE apoc.text.clean(t2.name) CONTAINS apoc.text.clean($equipo2) AND t1 <> t2
        """
        params["equipo2"] = equipo2
    if edicion:
        cypher += " AND apoc.text.clean(e.name) CONTAINS apoc.text.clean($edicion)"
        params["edicion"] = edicion
    cypher += " RETURN DISTINCT m.partido AS partido, m.fecha AS fecha, e.name AS edicion ORDER BY m.fecha"

    filas = q(cypher, params)
    if not filas:
        return "No se encontraron partidos para esa combinación."
    lineas = [f"{f['partido']} — {f['edicion']} (fecha {f['fecha']})" for f in filas]
    lineas.append("")
    lineas.append(
        "REGLA: Esto NO incluye marcador ni resultado — solo cuándo se jugó. "
        "Si te preguntan quién ganó o el marcador, usa resultados_equipo; no lo inventes."
    )
    return "\n".join(lineas)


def buscar_torneo() -> str:
    """Lista los torneos/ediciones disponibles en el grafo."""
    filas = q(
        "MATCH (e:Edition)-[:PART_OF]->(t:Tournament) "
        "RETURN t.name AS torneo, e.name AS edicion, e.year AS anio "
        "ORDER BY e.year"
    )
    if not filas:
        return "No hay torneos cargados en el grafo."
    lineas = [f"{f['edicion']} ({f['torneo']}, {f['anio']})" for f in filas]
    return "\n".join(lineas)


def listar_equipos() -> str:
    """
    Lista TODOS los equipos que realmente existen en el grafo — sin esto,
    un agente que no tiene un nombre de equipo en mente puede terminar
    adivinando nombres de clubes reales que no son de este torneo. Llamar
    esto primero cuando no hay un equipo específico en la pregunta.
    """
    filas = q("MATCH (t:Team) RETURN t.name AS equipo ORDER BY t.name")
    if not filas:
        return "No hay equipos cargados en el grafo."
    return "Equipos de la CLC: " + ", ".join(f["equipo"] for f in filas)
