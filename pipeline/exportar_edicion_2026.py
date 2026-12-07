"""
Pasa el Torneo anual 2026 (ya terminado) al formato histórico: Data/ y neo4j_export/.

Fuente: las tres hojas públicas del campeonato (resultados, goleadores y tarjetas), las mismas que
lee sync_campeonato.yml. Firestore se deriva de ellas, así que no hace falta su credencial.

Escribe:
  Data/Partidos_anual_2026_CLC_1.csv, Goleadores_anual_2026_CLC.csv, Tarjetas_anual_2026_CLC.csv
      (el "crudo" que lee el oráculo de well-actually; ed_2026_anual -> anual/2026)
  neo4j_export/: la edición, sus partidos, goles, tarjetas, fases, plantillas y premios, y los
      jugadores nuevos. Reemplaza lo que hubiera de ed_2026_anual, así que se puede correr de nuevo.
  pipeline/ediciones/anual_2026.md: informe de identidades (qué nombre de la hoja se unió a qué
      jugador del grafo y con qué confianza) y de lo que quedó fuera.

Las decisiones que no se pueden sacar de los datos (premios, penales, identidades dudosas) están en
las constantes de abajo. Un nombre sin decisión y sin candidato claro queda "pendiente": no entra al
grafo y aparece en el informe.

    python -m pipeline.exportar_edicion_2026                 # lee las hojas de Google
    python -m pipeline.exportar_edicion_2026 --hojas DIR     # Resultados.csv, Goleadores.csv, Tarjetas.csv
"""
from __future__ import annotations

import argparse
import csv
import difflib
import io
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from pipeline import pipeline_goleadores as pg  # noqa: E402
from pipeline import pipeline_tarjetas as pt  # noqa: E402

EDICION = {"EDITION_ID": "ed_2026_anual", "YEAR": "2026", "NAME": "Torneo anual 2026",
           "FORMAT": "Liguilla anual", "STATUS": "CLOSED"}
TORNEO = "tournament_ccl"
FUENTE = "Hojas del campeonato 2026 (Resultados; Goleadores; Tarjetas)"

HOJAS = {
    "Resultados": "1W_2_TOEyyh8LBJe6MA9NCK_ivx89dEjFO_8NUyvwMO4",
    "Goleadores": "15fdBty1qflPukp4uDg6ncS9WXphhcvkKTvqXiPLbPFM",
    "Tarjetas": "1HYWjmjt2zqaTdJ11j9nmjwHS-NH2sgmU3agxlnQkWXk",
}

FASES = {
    "FASE DE GRUPOS": ("stage_group", 1),
    "CUARTOS DE FINAL": ("stage_quarterfinal", 2),
    "SEMIFINAL": ("stage_semifinal", 3),
    "TERCER Y CUARTO PUESTO": ("stage_third_place", 4),
    "FINAL": ("stage_final", 5),
}

# Penales por (fecha, partido): (penales equipo 1, penales equipo 2). La hoja trae los de la tanda
# como texto libre; el dueño confirmó el único partido definido así (2026-12-06).
PENALES = {(12, 52): (2, 1)}  # tercer puesto: Fiorentina 1-1 Chelsea, 2-1 en penales
# Partidos ganados por W.O. por (fecha, partido): equipo que gana. La hoja trae el 3-0 reglamentario
# (wiki 5.10) y esos goles no tienen goleador: se cuentan para el equipo, no para un jugador.
WALKOVER = {(6, 28): "Real Cambridge"}

# Premios que da el dueño (2026-12-06). El Botín de Oro se deriva de los goles.
PREMIOS = [
    ("best_player", "BEST_PLAYER", "Mejor Jugador", "David Ruiz", "Chelsea"),
    ("best_goalkeeper", "BEST_GOALKEEPER", "Mejor Arquero", "Alejandro Borasino", "Real Cambridge"),
]

# Decisiones de identidad: (nombre en la hoja, equipo) -> player_id | "nuevo" | "excluir".
# Equipo None vale para cualquier equipo.
IDENTIDAD: dict[tuple[str, str | None], str] = {
    ("Jose Camilo Moreno", None): "pl_0171",   # "Camilo Moreno" del padrón 2026; confirmado el 2026-12-06
    ("Autogol Milan", None): "excluir",        # gol en contra: cuenta para Milan, no es un jugador
    ("Diego Balarezo", None): "nuevo",
    ("Julio Pflucker", None): "nuevo",
    ("Diego Hanza", None): "nuevo",
    ("Eduardo Darcourt", None): "nuevo",
    ("Rodolfo Siles", None): "nuevo",
    ("Erik Monge", None): "nuevo",
    ("Juan Carlos Titinger", None): "nuevo",
    # Nombres incompletos, confirmados por el dueño el 2026-12-06:
    ("Jean", "Juventus"): "pl_0220",          # Jean Paul Leon
    ("Gala", "Chelsea"): "pl_0227",           # Alvaro Galarreta
    ("Pach", "Milan"): "pl_0029",             # Francisco Pardo
}

K = pg.normalize_player_key


# ---------------------------------------------------------------- lectura

def leer_hojas(directorio: Path | None = None) -> dict[str, pd.DataFrame]:
    hojas = {}
    for nombre, sheet_id in HOJAS.items():
        if directorio:
            texto = (directorio / f"{nombre}.csv").read_text(encoding="utf-8")
        else:
            url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={quote(nombre)}"
            with urlopen(url, timeout=60) as r:
                texto = r.read().decode("utf-8")
        df = pd.read_csv(io.StringIO(texto), dtype=str if nombre == "Resultados" else None)
        df.columns = df.columns.astype(str).str.strip()
        hojas[nombre] = df
    return hojas


def _csv(ruta: Path) -> list[dict]:
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- datos de la edición

def partidos(resultados: pd.DataFrame, calendario: pd.DataFrame, fixture: pd.DataFrame) -> list[dict]:
    fase_de = {int(f.PARTIDO): str(f.FASE) for f in calendario.itertuples()}
    hora_de = {int(f.PARTIDO): str(f.HORA) for f in calendario.itertuples()}
    cancha_de = {int(f.Partido): str(f.Cancha) for f in fixture.itertuples()}
    salida = []
    for f in resultados.itertuples():
        fecha, num = int(f.Fecha), int(f.Partido)
        g1, g2 = int(f.Goles_1), int(f.Goles_2)
        fase = FASES[pt._strip_accents(fase_de[num]).upper()]
        pen = PENALES.get((fecha, num))
        wo = WALKOVER.get((fecha, num))
        if g1 == g2 and fase[0] != "stage_group" and not pen and not wo:
            raise ValueError(f"Partido {num} (fecha {fecha}) de eliminación empatado sin penales en PENALES")
        if wo:
            norm = pg.normalize_team(wo)
            if norm not in (pg.normalize_team(f.Equipo_1), pg.normalize_team(f.Equipo_2)):
                raise ValueError(f"Partido {num} (fecha {fecha}): {wo} no jugó, no puede ganar por W.O. (jugaron {f.Equipo_1} y {f.Equipo_2})")
            r1, r2 = ("G", "P") if norm == pg.normalize_team(f.Equipo_1) else ("P", "G")
            metodo = "WALKOVER"
        elif pen:
            r1, r2 = ("G", "P") if pen[0] > pen[1] else ("P", "G")
            metodo = "PENALTIES"
        elif g1 == g2:
            r1 = r2 = "E"
            metodo = "DRAW"
        else:
            r1, r2 = ("G", "P") if g1 > g2 else ("P", "G")
            metodo = "REGULAR_TIME"
        salida.append({
            "fecha": fecha, "partido": num, "fase": fase, "hora": hora_de.get(num, ""),
            "cancha": cancha_de.get(num, ""), "equipos": (f.Equipo_1, f.Equipo_2), "goles": (g1, g2),
            "resultados": (r1, r2), "metodo": metodo, "penales": pen,
        })
    return salida


def _oficiales(resultados: pd.DataFrame) -> pd.DataFrame:
    filas = [{"FECHA": int(f.Fecha), "EQUIPO": e, "GOLES": int(g)}
             for f in resultados.itertuples() for e, g in ((f.Equipo_1, f.Goles_1), (f.Equipo_2, f.Goles_2))]
    df = pd.DataFrame(filas)
    df["EQUIPO_NORM"] = df["EQUIPO"].map(pg.normalize_team)
    return df


def goleadores(resultados: pd.DataFrame, hoja: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Mismas reglas que sync_campeonato: cada Fecha + Equipo debe sumar lo que dice el resultado."""
    respuestas, goles = pg.sheet_to_long(hoja)
    validos, pendientes, invalidos = pg.validate_teams(respuestas, goles, _oficiales(resultados))
    return pg.aggregate_scorers(validos), pendientes + invalidos


def tarjetas(resultados: pd.DataFrame, hoja: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    largas = pt.sheet_to_long(hoja, pt.validate_sheet_structure(hoja))
    validas, pendientes, invalidas = pt.validate_and_prepare(largas, _oficiales(resultados))
    return pt.calculate_cards_by_date(validas), pendientes + invalidas


# ---------------------------------------------------------------- identidad

class Identidades:
    """Une un (nombre de la hoja, equipo) a un jugador del grafo, con confianza."""

    def __init__(self, jugadores: list[dict], decisiones=IDENTIDAD, historial: dict[str, set[str]] | None = None):
        self.historial = historial or {}   # player_id -> equipos (normalizados) de ediciones anteriores
        self.nombre = {j["PLAYER_ID"]: j["CANONICAL_NAME"] for j in jugadores}
        self.clave = {pid: K(n) for pid, n in self.nombre.items()}
        self.decisiones = {(K(n), e and pg.normalize_team(e)): v for (n, e), v in decisiones.items()}
        self.nuevos: dict[str, str] = {}       # clave -> player_id asignado
        self.registro: dict[tuple[str, str], dict] = {}
        self._siguiente = max(int(p[3:]) for p in self.nombre) + 1

    def _candidatos(self, k: str) -> list[tuple[float, str]]:
        tokens = set(k.split())
        salida = []
        for pid, ck in self.clave.items():
            if ck == k:
                salida.append((3.0, pid))
            elif len(tokens) >= 2 and tokens <= set(ck.split()):
                salida.append((2.0, pid))
            elif difflib.SequenceMatcher(None, k, ck).ratio() >= 0.85:
                salida.append((1.5, pid))
        return sorted(salida, reverse=True)

    def resolver(self, nombre: str, equipo: str) -> tuple[str | None, str]:
        """(player_id o None, confianza). Guarda la decisión para el informe."""
        k, e = K(nombre), pg.normalize_team(equipo)
        decision = self.decisiones.get((k, e), self.decisiones.get((k, None)))
        cands = self._candidatos(k)
        if decision == "excluir":
            pid, conf, como = None, "", "excluido"
        elif decision == "nuevo":
            if k not in self.nuevos:
                self.nuevos[k] = f"pl_{self._siguiente:04d}"
                self._siguiente += 1
                self.nombre[self.nuevos[k]] = nombre
            pid, conf, como = self.nuevos[k], "MEDIUM", "nuevo"
        elif decision:
            pid, conf, como = decision, "MEDIUM", "decisión del dueño"
        elif cands and (len(cands) == 1 or cands[0][0] > cands[1][0]):
            pid = cands[0][1]
            conf, como = ("HIGH", "nombre exacto") if cands[0][0] == 3 else ("MEDIUM", "nombre parcial")
        elif cands and len(empate := [c for s, c in cands if s == cands[0][0] and e in self.historial.get(c, ())]) == 1:
            pid, conf, como = empate[0], "MEDIUM", "homónimo: el único que ya jugó en ese equipo"
        else:
            pid, conf, como = None, "", "pendiente" + (" (ambiguo)" if cands else "")
        self.registro[(nombre, equipo)] = {"id": pid, "conf": conf, "como": como,
                                           "otros": [c for _, c in cands if c != pid]}
        return pid, conf


# ---------------------------------------------------------------- export

def _escribir(ruta: Path, cabecera: list[str], filas: list[list]) -> None:
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cabecera)
        w.writerows(filas)


def _reemplazar(ruta: Path, nuevas: list[list], es_de_la_edicion) -> None:
    """Quita las filas de la edición (según es_de_la_edicion) y agrega las nuevas al final."""
    with ruta.open(encoding="utf-8", newline="") as f:
        filas = list(csv.reader(f))
    cabecera = filas[0]
    cuerpo = [r for r in filas[1:] if r and not es_de_la_edicion(dict(zip(cabecera, r)))]
    _escribir(ruta, cabecera, cuerpo + nuevas)


def exportar(hojas: dict[str, pd.DataFrame], raiz: Path = RAIZ) -> dict:
    ed = EDICION["EDITION_ID"]
    exp, nodos, rel = raiz / "neo4j_export", raiz / "neo4j_export" / "nodes", raiz / "neo4j_export" / "relationships"
    calendario = pd.read_csv(raiz / "CurrentTournament" / "fixture_schedule.csv", dtype=str)
    fixture = pd.read_csv(raiz / "CurrentTournament" / "fixture.csv", sep=";", dtype=str, encoding="utf-8-sig")
    equipo_id = {pg.normalize_team(n["NAME"]): n["NAME_ID"].split("_")[0] + "_" + n["NAME_ID"].split("_")[1]
                 for n in _csv(nodos / "team_names.csv")}

    def tid(nombre: str) -> str:
        return equipo_id[pg.normalize_team(nombre)]

    # Los nuevos de una corrida anterior se vuelven a crear con el mismo id (orden estable).
    jugadores = [j for j in _csv(nodos / "players.csv") if j["IDENTITY_STATUS"] != "NEW_2026"]
    nombre_equipo = {t["TEAM_ID"]: t["CANONICAL_NAME"] for t in _csv(nodos / "teams.csv")}
    historial = defaultdict(set)
    for r in _csv(rel / "player_played_for_team.csv"):
        if r["EDITION_ID"] != EDICION["EDITION_ID"]:
            historial[r[":START_ID"]].add(pg.normalize_team(nombre_equipo[r[":END_ID"]]))
    ident = Identidades(jugadores, historial=historial)
    lista = partidos(hojas["Resultados"], calendario, fixture)
    goles, pend_goles = goleadores(hojas["Resultados"], hojas["Goleadores"])
    cards, pend_cards = tarjetas(hojas["Resultados"], hojas["Tarjetas"])

    # --- crudo
    datos = raiz / "Data"
    _escribir(datos / "Partidos_anual_2026_CLC_1.csv",
              ["Fecha", "Partido", "Cancha", "Hora", "Equipo_numero", "Grupo", "Equipo", "Goles", "Resultado", "Penales"],
              [[p["fecha"], p["partido"], p["cancha"], p["hora"], i + 1, "", p["equipos"][i], p["goles"][i],
                p["resultados"][i], p["penales"][i] if p["penales"] else ""] for p in lista for i in (0, 1)])
    _escribir(datos / "Goleadores_anual_2026_CLC.csv", ["NOMBRE Y APELLIDO", "EQUIPO", "GOLES"],
              [[g["NOMBRE Y APELLIDO"], g["EQUIPO"], g["GOLES"]]
               for g in goles.sort_values(["GOLES", "NOMBRE Y APELLIDO"], ascending=[False, True]).to_dict("records")])
    fechas = sorted({p["fecha"] for p in lista})
    por_jugador = defaultdict(dict)
    for c in cards.to_dict("records"):
        codigo = "".join(f"{n}{t}" for n, t in ((c["AMARILLAS"], "A"), (c["ROJAS"], "R")) if n)
        por_jugador[(c["JUGADOR"], c["EQUIPO"])][c["FECHA"]] = codigo
    _escribir(datos / "Tarjetas_anual_2026_CLC.csv", ["JUGADOR", "Equipo", *[f"{f}F" for f in fechas]],
              [[j, e, *[v.get(f, "") for f in fechas]] for (j, e), v in sorted(por_jugador.items())])

    # --- partidos y equipos
    mid = {(p["fecha"], p["partido"]): f"match_{ed}_f{p['fecha']:02d}_p{p['partido']:03d}" for p in lista}
    match_por_equipo_fecha = {(p["fecha"], pg.normalize_team(e)): mid[(p["fecha"], p["partido"])]
                              for p in lista for e in p["equipos"]}
    n_matches, r_in_ed, r_stage, r_played = [], [], [], []
    alcanzada: dict[str, tuple[str, int]] = {}
    for p in lista:
        m = mid[(p["fecha"], p["partido"])]
        t1, t2 = (tid(e) for e in p["equipos"])
        ganador = "" if p["metodo"] == "DRAW" else (t1 if p["resultados"][0] == "G" else t2)
        pen = p["penales"] or ("", "")
        n_matches.append([m, p["fecha"], p["partido"], "", p["cancha"], p["hora"], f"{p['goles'][0]:.1f}",
                          f"{p['goles'][1]:.1f}", *p["resultados"], ganador, p["metodo"], "OK", FUENTE, *pen])
        r_in_ed.append([m, ed])
        r_stage.append([m, p["fase"][0]])
        for i, t in enumerate((t1, t2)):
            r_played.append([t, m, f"{p['goles'][i]:.1f}", p["resultados"][i], i + 1])
            if t not in alcanzada or p["fase"][1] > alcanzada[t][1]:
                alcanzada[t] = p["fase"]

    # --- goles y plantillas. Dos grafías del mismo jugador en el mismo equipo ("Jean" y "Jean Paul
    # Leon") se suman en una sola fila; la confianza es la menor de las dos.
    def _menor(a: str, b: str) -> str:
        return a if ["HIGH", "MEDIUM"].index(a) >= ["HIGH", "MEDIUM"].index(b) else b

    scored: dict[tuple[str, str], list] = {}
    plantel = set()
    for g in goles.to_dict("records"):
        pid, conf = ident.resolver(g["NOMBRE Y APELLIDO"], g["EQUIPO"])
        if pid:
            clave = (pid, tid(g["EQUIPO"]))
            previo = scored.get(clave, [0, conf])
            scored[clave] = [previo[0] + int(g["GOLES"]), _menor(previo[1], conf)]
            plantel.add(clave)
    r_scored = [[pid, ed, t, n, conf] for (pid, t), (n, conf) in scored.items()]
    tarjetas_de: dict[tuple[str, str], list] = {}
    for c in cards.to_dict("records"):
        pid, conf = ident.resolver(c["JUGADOR"], c["EQUIPO"])
        if not pid:
            continue
        clave = (pid, match_por_equipo_fecha[(int(c["FECHA"]), c["EQUIPO_NORM"])])
        previo = tarjetas_de.get(clave, [tid(c["EQUIPO"]), 0, 0, conf])
        tarjetas_de[clave] = [previo[0], previo[1] + int(c["AMARILLAS"]), previo[2] + int(c["ROJAS"]),
                              _menor(previo[3], conf)]
        plantel.add((pid, tid(c["EQUIPO"])))
    r_cards = []
    for (pid, m), (t, amarillas, rojas, conf) in tarjetas_de.items():
        tipo = "NONE" if not rojas else ("SECOND_YELLOW" if amarillas >= 2 else "DIRECT")
        r_cards.append([pid, m, t, amarillas, rojas, tipo, conf])

    # --- premios
    n_awards, r_won, r_for, r_aw_ed = [], [], [], []
    for clave, tipo, nombre, jugador, equipo in PREMIOS:
        pid, _ = ident.resolver(jugador, equipo)
        if not pid:
            raise ValueError(f"Premio {nombre}: no se pudo identificar a {jugador}")
        aid = f"awardrec_{ed}_{clave}"
        n_awards.append([aid, tipo, nombre, "USER_PROVIDED", "HIGH"])
        r_won.append([pid, aid]); r_for.append([aid, tid(equipo)]); r_aw_ed.append([aid, ed])
        plantel.add((pid, tid(equipo)))
    tope = int(goles["GOLES"].max())
    for i, g in enumerate(goles[goles["GOLES"] == tope].to_dict("records"), start=1):
        pid, conf = ident.resolver(g["NOMBRE Y APELLIDO"], g["EQUIPO"])
        aid = f"awardrec_{ed}_golden_boot_{i}"
        n_awards.append([aid, "GOLDEN_BOOT", "Botin de Oro CLC", f"DERIVED_MAX_GOALS={tope}", conf])
        r_won.append([pid, aid]); r_for.append([aid, tid(g["EQUIPO"])]); r_aw_ed.append([aid, ed])

    # --- escribir export (reemplaza lo anterior de la edición)
    es_partido = lambda r: r.get(":START_ID", r.get("MATCH_ID", "")).startswith(f"match_{ed}_") or r.get(":END_ID", "").startswith(f"match_{ed}_")  # noqa: E731
    es_premio = lambda r: f"awardrec_{ed}_" in (r.get(":START_ID", "") + r.get(":END_ID", "") + r.get("AWARD_RECORD_ID", ""))  # noqa: E731
    de_ed = lambda r: ed in (r.get(":END_ID"), r.get("EDITION_ID"), r.get(":START_ID"))  # noqa: E731

    _reemplazar(nodos / "editions.csv", [list(EDICION.values())], de_ed)
    _reemplazar(rel / "edition_part_of_tournament.csv", [[ed, TORNEO]], de_ed)
    _anadir_columnas(nodos / "matches.csv", ["PENALTIES_TEAM_1", "PENALTIES_TEAM_2"])
    _reemplazar(nodos / "matches.csv", n_matches, es_partido)
    _reemplazar(rel / "match_in_edition.csv", r_in_ed, es_partido)
    _reemplazar(rel / "match_at_stage.csv", r_stage, es_partido)
    _reemplazar(rel / "team_played_match.csv", r_played, es_partido)
    _reemplazar(rel / "player_carded_in_match.csv", r_cards, es_partido)
    _reemplazar(rel / "team_participated_in_edition.csv", [[t, ed] for t in sorted(alcanzada)], de_ed)
    _reemplazar(rel / "team_reached_stage.csv",
                [[t, ed, f[0], f[1]] for t, f in sorted(alcanzada.items())], de_ed)
    _reemplazar(rel / "player_scored_in_edition.csv", r_scored, de_ed)
    _reemplazar(rel / "player_played_for_team.csv", [[p, t, ed] for p, t in sorted(plantel)], de_ed)
    _reemplazar(nodos / "awards.csv", n_awards, es_premio)
    _reemplazar(rel / "award_in_edition.csv", r_aw_ed, es_premio)
    _reemplazar(rel / "award_for_team.csv", r_for, es_premio)
    _reemplazar(rel / "player_won_award.csv", r_won, es_premio)
    nuevos = [[pid, ident.nombre[pid], "NEW_2026", "SHEET_2026", "MEDIUM", "Aparece por primera vez en 2026"]
              for pid in sorted(ident.nuevos.values())]
    _reemplazar(nodos / "players.csv", nuevos, lambda r: r.get("IDENTITY_STATUS") == "NEW_2026")

    resumen = {
        "partidos": len(n_matches), "goles_partidos": sum(sum(p["goles"]) for p in lista),
        "goles_jugadores": int(goles["GOLES"].sum()), "goles_en_export": sum(r[3] for r in r_scored),
        "tarjetas": len(r_cards), "jugadores_nuevos": len(nuevos), "plantel": len(plantel),
        "campeon": next(p for p in lista if p["fase"][0] == "stage_final"),
        "pendientes_hojas": pend_goles + pend_cards, "identidades": ident.registro,
        "walkovers": [p for p in lista if p["metodo"] == "WALKOVER"],
    }
    (raiz / "pipeline" / "ediciones").mkdir(exist_ok=True)
    (raiz / "pipeline" / "ediciones" / "anual_2026.md").write_text(informe(resumen, ident), encoding="utf-8")
    return resumen


def _anadir_columnas(ruta: Path, columnas: list[str]) -> None:
    with ruta.open(encoding="utf-8", newline="") as f:
        filas = list(csv.reader(f))
    faltan = [c for c in columnas if c not in filas[0]]
    if faltan:
        _escribir(ruta, filas[0] + faltan, [r + [""] * len(faltan) for r in filas[1:] if r])


def informe(r: dict, ident: Identidades) -> str:
    final = r["campeon"]
    gana = final["equipos"][0] if final["resultados"][0] == "G" else final["equipos"][1]
    lineas = [
        f"# {EDICION['NAME']}: paso al grafo", "",
        "Generado por `pipeline/exportar_edicion_2026.py`. No editar a mano: cambiar las constantes y volver a correr.", "",
        f"- Partidos: {r['partidos']} ({r['goles_partidos']} goles). Campeón: {gana}.",
        f"- Goles con goleador en la hoja: {r['goles_jugadores']}; en el export: {r['goles_en_export']} "
        "(la diferencia son goles sin formulario, de W.O., en contra o de jugadores pendientes).",
        f"- Tarjetas por partido: {r['tarjetas']}. Jugadores nuevos: {r['jugadores_nuevos']}. "
        f"Jugador-equipo en la edición: {r['plantel']}.", "",
        "## Fechas y equipos sin goleadores o tarjetas en la hoja", "",
    ]
    lineas += [f"- Fecha {p.get('fecha')}, {p.get('equipo')}: {p.get('motivo', p)}" for p in r["pendientes_hojas"]] or ["- Ninguno."]
    lineas += ["", "## Partidos ganados por W.O.", ""]
    walkovers = []
    for p in r.get("walkovers", []):
        i = 0 if p["resultados"][0] == "G" else 1
        ganador, perdedor = p["equipos"][i], p["equipos"][1 - i]
        gg, gp = p["goles"][i], p["goles"][1 - i]
        walkovers.append(f"- Fecha {p['fecha']}, partido {p['partido']}: {ganador} {gg}-{gp} {perdedor}, "
                         f"3-0 reglamentario (wiki 5.10). Esos {gg + gp} goles no tienen goleador.")
    lineas += walkovers or ["- Ninguno."]
    lineas += ["", "## Identidades que no son nombre exacto", "",
               "| Hoja | Equipo | Jugador del grafo | Confianza | Cómo | Otros candidatos |", "|---|---|---|---|---|---|"]
    for (nombre, equipo), d in sorted(r["identidades"].items(), key=lambda x: (x[1]["como"], x[0])):
        if d["como"] == "nombre exacto" and not d["otros"]:
            continue
        destino = f"{d['id']} {ident.nombre.get(d['id'], '')}" if d["id"] else "—"
        otros = ", ".join(f"{o} {ident.nombre[o]}" for o in d["otros"])
        lineas.append(f"| {nombre} | {equipo} | {destino} | {d['conf'] or '—'} | {d['como']} | {otros} |")
    return "\n".join(lineas) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hojas", type=Path, help="carpeta con Resultados.csv, Goleadores.csv y Tarjetas.csv")
    args = ap.parse_args(argv)
    r = exportar(leer_hojas(args.hojas))
    pendientes = [k for k, d in r["identidades"].items() if d["como"].startswith("pendiente")]
    print(f"{r['partidos']} partidos, {r['goles_en_export']}/{r['goles_partidos']} goles con jugador, "
          f"{r['tarjetas']} tarjetas, {r['jugadores_nuevos']} jugadores nuevos, {len(pendientes)} nombres pendientes: "
          + ", ".join(f"{n} ({e})" for n, e in pendientes))


if __name__ == "__main__":
    main()
