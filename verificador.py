"""
Agente Verificador — pero NO es otro LLM.

Un "verificador" implementado como otro modelo generativo tiene el mismo
problema que quiere resolver: puede alucinar su propia verificación. En vez
de eso, este es un chequeo determinista en Python.

Es una copia del verificador de referencia de well-actually (mismas capas y
mismos casos de prueba). El harness de smarty-pants corre los casos de
well-actually contra esta función: si se cambia aquí, hay que correrlo.

Contrato:  verificar_respuesta(respuesta, tool_outputs, equipos_permitidos=None) -> str
Si encuentra un problema, devuelve la respuesta con una nota de verificación
añadida; si no, la devuelve igual. equipos_permitidos, si no se pasa, son los
nombres y alias de neo4j_export/nodes/team_names.csv.

Capas:
  0. Sin tools consultadas, una respuesta con cifras no pasa (F16). Si las tools
     no encontraron nada o fallaron, una respuesta con cifras o nombres propios
     no pasa (F02, F24); los errores de tool nunca cuentan como fuente.
  1. Números sueltos: cada número de la respuesta debe estar en la fuente
     (4.0 equivale a 4: los goles de partido se cargan con toFloat, F17).
     Los años no se exigen.
  2. Marcadores: la combinación de dos números debe existir como marcador en
     un partido de la fuente (F09: el Narrador fusionó el marcador de grupos
     con el de la final e inventó un '3-3').
  3. Ganador: 'X ganó 4-1' exige que X sea quien hizo 4 (F14).
  4. Unidad: '4 finales' exige que el 4 aparezca como finales (F15).
  5. Penales: un partido definido por penales no se cuenta como empate (F10).
  6. Totales: con 'TOTAL: N' en la fuente, 'K casos/pares' debe ser una cifra
     declarada, no un conteo propio (F13).
  7. Clubes reales (clubes_reales.txt) que no están en los datos ni en
     equipos_permitidos (F01).
  8. Suma de goles de varios equipos presentada como un total (F03).

Límites conocidos (para no dar falsos positivos):
  - La capa 0 sin tools solo mira cifras.
  - La capa 3 solo actúa con verbos de ganador (ganó, venció, derrotó, superó).
  - La capa 4 solo actúa si la fuente da ese número con otra unidad en línea.
  - Los años no se comprueban (temporada fuera del grafo, F22, queda fuera).
  - El separador de marcador es '-' o '–'; 'a' daba falsos positivos ('de 2 a 3').
"""
import csv
import re
from itertools import combinations
import unicodedata
from pathlib import Path

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
# Sin lookarounds, "2026-12-08" daba un marcador "12-08" y "4-2-3-1" daba "4-2" y "3-1".
_SCORE_RE = re.compile(r"(?<!\d[-–])\b(\d{1,2})\s*[-–]\s*(\d{1,2})\b(?![-–]\d)")
_LIST_MARKER_RE = re.compile(r"(?m)^\s*\d+\.\s+")
_DECIMAL_CERO_RE = re.compile(r"(\d+)\.0+\b")
_ANIO_RE = re.compile(r"(?:19|20)\d\d")
_RECHAZO_RE = re.compile(
    r"\b(no tengo|no puedo|no pude|no dispongo|no (?:se )?encontr\w*|no hay datos|sin datos"
    r"|error técnico|intenta de nuevo|reintenta"
    # Negativas sobre el dato mismo: "Real Sociedad no participa…", "no hay ningún partido…".
    r"|no (?:particip|jug|figur|aparec|exist|consta|registr)\w*"
    r"|no (?:hay|tiene|tuvo|hubo) (?:ningún|ninguna|registros?|partidos?|datos)"
    r"|no (?:está|estuvo|están) en (?:la|el|los|las)\b)\b",
    re.I,
)
_VACIO_RE = re.compile(r"^\s*(?:no se encontr|no hay |no existe|sin (?:datos|registros|resultados))", re.I)
_ERROR_RE = re.compile(r"^\s*(?:error ejecutando|tool '.*' no existe)", re.I)
_PALABRA_CAPITAL_RE = re.compile(r"\b[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+")
_FIN_DE_FRASE_RE = re.compile(r"(?:^|[.!?¡¿:\n])\s*$")
_PENALES_RE = re.compile(r"penal|\btanda\b", re.I)  # penales, penaltis, PENALTIES, "ganamos la tanda 4-2"
_EMPATE_RE = re.compile(r"\bempat\w*", re.I)
_FRASE_RE = re.compile(r"[^.!?\n]+")
_TOTAL_LINEA_RE = re.compile(r"(?im)^.*\btotal\s*:.*$")
_CASOS_RE = re.compile(r"\b(\d+)\s+(?:pares|casos?)\b", re.I)
_CLUBES_REALES = [
    linea.strip()
    for linea in (Path(__file__).with_name("clubes_reales.txt")).read_text(encoding="utf-8").splitlines()
    if linea.strip() and not linea.startswith("#")
]
_TOTAL_EQUIPO_RE = re.compile(r"Total en ([^:\n]+):\s*(\d+)\s+goles?", re.I)
_GOLES_RE = re.compile(r"\b(\d+)\s+goles?\b", re.I)
_VERBO_GANADOR = r"(?:le\s+)?(?:gan[óo]|venci[óo]|derrot[óo]|super[óo])(?:\s+a)?"

# unidad -> patrón que acepta singular y plural
_UNIDADES = {
    "gol": r"goles?",
    "final": r"finales?",
    "partido": r"partidos?",
    "edicion": r"edici(?:ón|on|ones)",
    "punto": r"puntos?",
    "tarjeta": r"tarjetas?",
    "victoria": r"victorias?",
    "empate": r"empates?",
    "derrota": r"derrotas?",
    "amarilla": r"amarillas?",
    "roja": r"rojas?",
}


def _normalizar(texto: str) -> str:
    """4.0 -> 4; deja 4.5 intacto."""
    return _DECIMAL_CERO_RE.sub(r"\1", texto)


def _sin_numeracion_de_lista(texto: str) -> str:
    return _LIST_MARKER_RE.sub("", texto)


def _nombres_propios(texto: str) -> list[str]:
    """Palabras con mayúscula que no abren una frase."""
    return [m.group() for m in _PALABRA_CAPITAL_RE.finditer(texto) if not _FIN_DE_FRASE_RE.search(texto[: m.start()])]


def _afirma_datos(respuesta: str) -> bool:
    return bool(_NUM_RE.search(_sin_numeracion_de_lista(respuesta)) or _nombres_propios(respuesta))


def _pares_marcador(texto: str) -> set[tuple[str, str]]:
    return {tuple(sorted(par)) for par in _SCORE_RE.findall(texto)}


# Nombre de equipo: palabras con mayúscula, con 'de'/'del' en medio ('Atletico de Madrid').
# Así 'Barcelona 4 - 1 Milan en la final' da 'Milan' y no 'Milan en la final'.
_EQUIPO = r"[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]*(?: (?:del? )?[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]*)*"
_PARTIDO_RE = re.compile(rf"({_EQUIPO})\s+(\d{{1,2}})\s*[-–]\s*(\d{{1,2}})\s+({_EQUIPO})")


def _partidos_fuente(fuente: str) -> list[tuple[str, int, int, str]]:
    """Partidos con orden: (equipo1, goles1, goles2, equipo2). Se lee línea por línea."""
    partidos = []
    for linea in fuente.splitlines():
        for m in _PARTIDO_RE.finditer(linea):
            partidos.append((m.group(1).strip(), int(m.group(2)), int(m.group(3)), m.group(4).strip()))
    return partidos


def _frases(texto: str) -> list[str]:
    return [f.strip() for f in _FRASE_RE.findall(texto) if f.strip()]


def _penales_como_empate(respuesta: str, fuente: str) -> list[str]:
    """Capa 5: 'empataron' sobre un partido que la fuente marca como definido por penales."""
    partidos = []  # (equipo1, goles1, goles2, equipo2, por_penales)
    for linea in fuente.splitlines():
        por_penales = bool(_PENALES_RE.search(linea))
        for m in _PARTIDO_RE.finditer(linea):
            partidos.append((m.group(1), int(m.group(2)), int(m.group(3)), m.group(4), por_penales))
    igualados = [p for p in partidos if p[1] == p[2]]
    por_penales = [p for p in igualados if p[4]]
    empates_reales = [p for p in igualados if not p[4]]
    problemas = []
    frases = _frases(respuesta)
    for i, frase in enumerate(frases):
        # "empataron 3-3. Argentina ganó en los penales": la tanda en la frase siguiente también cuenta.
        siguiente = frases[i + 1] if i + 1 < len(frases) else ""
        if not _EMPATE_RE.search(frase) or _PENALES_RE.search(frase) or _PENALES_RE.search(siguiente):
            continue
        marcadores = {int(a) for a, b in _SCORE_RE.findall(frase) if a == b}
        for e1, g, _, e2, _ in por_penales:
            mismos_equipos = [r for r in empates_reales if {r[0], r[3]} == {e1, e2}]
            if marcadores:
                # con marcador: debe ser el de ese partido y nombrar al menos a uno de los equipos
                if g not in marcadores or not (e1 in frase or e2 in frase):
                    continue
                # "Perú y Chile empataron 0-0" habla de un empate real con ese marcador, no del 0-0 de Colombia
                # y Chile por penales que también está en la fuente.
                plana = _sin_acentos(frase)
                if any(r[1] == g and _sin_acentos(r[0]) in plana and _sin_acentos(r[3]) in plana for r in empates_reales):
                    continue
                if any(r[1] == g for r in mismos_equipos):
                    continue
            else:
                # sin marcador: deben estar los dos equipos y no tener otro empate real entre ellos
                if not (e1 in frase and e2 in frase) or mismos_equipos:
                    continue
            aviso = f"el {g}-{g} entre {e1} y {e2} se definió por penales, así que no fue un empate"
            if aviso not in problemas:
                problemas.append(aviso)
    return problemas


def _conteo_propio(respuesta: str, fuente: str) -> list[str]:
    """Capa 6: con un total declarado por la tool, 'K casos' debe ser una cifra declarada."""
    lineas_total = _TOTAL_LINEA_RE.findall(fuente)
    if not lineas_total:
        return []
    declarados = {n for linea in lineas_total for n in _NUM_RE.findall(linea)}
    declarados |= set(_CASOS_RE.findall(fuente))
    total = _NUM_RE.search(lineas_total[0].split(":", 1)[1])
    problemas = []
    for m in _CASOS_RE.finditer(respuesta):
        if m.group(1) not in declarados:
            problemas.append(
                f"la respuesta habla de {m.group(0)}, pero la herramienta declaró "
                + (f"un total de {total.group()}" if total else "otras cifras")
                + " (no hay que contar filas a mano)"
            )
    return problemas


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def cargar_equipos_permitidos(ruta_csv: str | Path, columna: str = "NAME") -> list[str]:
    """Nombres y alias de equipos desde un CSV (por ejemplo neo4j_export/nodes/team_names.csv)."""
    with open(ruta_csv, newline="", encoding="utf-8") as f:
        return [fila[columna].strip() for fila in csv.DictReader(f) if fila.get(columna, "").strip()]


# Un club nombrado para negarlo no es un club inventado: "el Real Madrid es un club", "Real Madrid: no
# aparece", "no se encontraron selecciones que coincidan con Real Madrid". La negación tiene que estar
# pegada al nombre; "no encontré datos del Apertura, pero el Real Madrid fue campeón" sigue contando.
_CLUB_NEGADO_DESPUES_RE = re.compile(
    r"^[\s*:,]*(?:\w+\s+){0,3}?(?:es un club|no (?:es|son) (?:una )?selecci"
    r"|no (?:aparec|figur|esta|particip|jug|exist|consta|registr)"
    # "de Boca Juniors no tengo nada", "del Real Madrid no hay datos"
    r"|no (?:tengo|tenemos|hay|dispongo|cuento)\b)",
    re.I,
)
_CLUB_NEGADO_ANTES_RE = re.compile(
    r"(?:no (?:se )?encontr\w*|no (?:hay|tengo|tenemos|dispongo de|cuento con) (?:ning\w+ )?(?:datos?|registros?|informaci\w+|partidos?)"
    r"|ning[uú]n partido|no es (?:el|la|un|una)"
    # "no puedo prepararte el informe de Boca Juniors", "no voy a escribir un post sobre el Real Madrid"
    r"|no (?:puedo|voy a) \w+(?:\s+\w+){0,2}?\s+(?:informe|post|an[aá]lisis|perfil|reporte)\s+(?:de|del|sobre)\b)"
    r"(?:(?!\bpero\b|\baunque\b)[^.\n]){0,60}$",
    re.I,
)


_COMILLAS = "«»“”\"'‘’"


def _club_negado(texto: str, inicio: int, fin: int) -> bool:
    # Entre comillas es una cita de lo que se buscó («Real Madrid», 'Real Madrid'), no una afirmación.
    if 0 < inicio and fin < len(texto) and texto[inicio - 1] in _COMILLAS and texto[fin] in _COMILLAS:
        return True
    frase_ini = max(texto.rfind(c, 0, inicio) for c in ".!?\n") + 1
    frase_fin = min([i for i in (texto.find(c, fin) for c in ".!?\n") if i != -1] or [len(texto)])
    if _SCORE_RE.search(texto[frase_ini:frase_fin]):
        return False
    return bool(_CLUB_NEGADO_DESPUES_RE.search(texto[fin:frase_fin])
                or _CLUB_NEGADO_ANTES_RE.search(texto[frase_ini:inicio]))


# Lo que convierte una mención en afirmación sobre el club: un resultado, un logro o una cifra.
_AFIRMA_RE = re.compile(
    r"\d|\b(?:gan[oóa]\w*|perdi\w*|empat\w*|venci\w*|gole[oó]\w*|elimin\w*|campe[oó]n\w*|"
    r"titul\w*|anot\w*|marc[oó]\w*|super[oó]|derrot\w*|clasific\w*|final(?:es)?)\b",
    re.I,
)


def _frase(texto: str, inicio: int, fin: int) -> str:
    frase_ini = max(texto.rfind(c, 0, inicio) for c in ".!?\n") + 1
    frase_fin = min([i for i in (texto.find(c, fin) for c in ".!?\n") if i != -1] or [len(texto)])
    return texto[frase_ini:frase_fin]


def _menciona(texto: str, nombre: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(nombre)}(?!\w)", texto) is not None


def _clubes_inventados(respuesta: str, fuente: str, equipos_permitidos) -> list[str]:
    """Capa 7: clubes reales nombrados en la respuesta que no salen de los datos."""
    texto = _sin_acentos(respuesta)
    fuente_min = _sin_acentos(fuente).lower()
    permitidos = [_sin_acentos(e).lower() for e in (equipos_permitidos or [])]
    encontrados, ocupado = [], []
    for club in sorted(_CLUBES_REALES, key=len, reverse=True):  # 'Inter Miami' antes que 'Inter'
        menciones = []
        for m in re.finditer(rf"(?<!\w){re.escape(_sin_acentos(club))}(?!\w)", texto):
            if any(a < m.end() and m.start() < b for a, b in ocupado):
                continue
            ocupado.append((m.start(), m.end()))
            menciones.append(m)
        nombre = club.lower()
        if not menciones or _menciona(fuente_min, nombre) or any(_menciona(p, nombre) for p in permitidos):
            continue
        negadas = [_club_negado(texto, m.start(), m.end()) for m in menciones]
        # Si la respuesta ya dijo que no tiene datos del club, el resto de sus menciones ("Sobre Boca
        # Juniors, hace falta video", un título "Informe: Boca Juniors") no afirma nada, salvo la frase
        # que trae un resultado, un logro o una cifra.
        declarado_ausente = any(negadas)
        if any(
            not negada and (not declarado_ausente or _AFIRMA_RE.search(_frase(texto, m.start(), m.end())))
            for m, negada in zip(menciones, negadas)
        ):
            encontrados.append(club)
    if not encontrados:
        return []
    return [
        ", ".join(encontrados)
        + " no aparece(n) en los datos consultados (posible equipo de fuera del torneo)"
    ]


def clubes_fuera_del_torneo(texto: str, equipos_permitidos=None) -> list[str]:
    """
    Clubes reales (clubes_reales.txt) nombrados en `texto` que no son equipos del torneo
    ni alias de uno. Se usa antes de llamar al modelo, sobre la pregunta del usuario,
    para avisarle que ese club no juega la Copa (F01, F02).
    """
    if equipos_permitidos is None:
        equipos_permitidos = _equipos_por_defecto()
    texto_n = _sin_acentos(texto).lower()
    permitidos = [_sin_acentos(e).lower() for e in equipos_permitidos]
    ocupado = []
    for equipo in sorted(permitidos, key=len, reverse=True):  # 'Real Madrid' es alias de un equipo
        for m in re.finditer(rf"(?<!\w){re.escape(equipo)}(?!\w)", texto_n):
            ocupado.append((m.start(), m.end()))
    encontrados = []
    for club in sorted(_CLUBES_REALES, key=len, reverse=True):
        nombre = _sin_acentos(club).lower()
        if any(_menciona(p, nombre) for p in permitidos):
            continue
        for m in re.finditer(rf"(?<!\w){re.escape(nombre)}(?!\w)", texto_n):
            if any(a < m.end() and m.start() < b for a, b in ocupado):
                continue
            ocupado.append((m.start(), m.end()))
            if club not in encontrados:
                encontrados.append(club)
    return encontrados


def _suma_entre_equipos(respuesta: str, fuente: str) -> list[str]:
    """Capa 8: 'N goles' donde N es la suma de los totales de dos o más equipos."""
    totales = {m.group(1).strip(): int(m.group(2)) for m in _TOTAL_EQUIPO_RE.finditer(fuente)}
    if len(totales) < 2:
        return []
    sumas = {}
    for k in range(2, len(totales) + 1):
        for grupo in combinations(totales, k):
            sumas.setdefault(sum(totales[e] for e in grupo), grupo)
    problemas = []
    for frase in _frases(respuesta):
        for m in _GOLES_RE.finditer(frase):
            n = int(m.group(1))
            if n not in sumas:
                continue
            duenos = [e for e, v in totales.items() if v == n]
            if any(_menciona(frase, e) for e in duenos):
                continue
            aviso = (
                f"{n} goles parece la suma de lo hecho con {' y '.join(sumas[n])}; "
                "los goles se cuentan por equipo, sin sumar"
            )
            if aviso not in problemas:
                problemas.append(aviso)
    return problemas


def _ganador_invertido(respuesta: str, fuente: str) -> list[str]:
    """Capa 3: 'X ganó 4-1' debe coincidir con un partido de la fuente donde X hizo 4 y el rival 1."""
    partidos = _partidos_fuente(fuente)
    if not partidos:
        return []
    equipos = {p[0] for p in partidos} | {p[3] for p in partidos}
    problemas = []
    for equipo in sorted(equipos, key=len, reverse=True):
        patron = re.compile(
            rf"\b{re.escape(equipo)}\s+{_VERBO_GANADOR}\b[^.\n]*?\b(\d{{1,2}})\s*[-–]\s*(\d{{1,2}})\b"
        )
        for m in patron.finditer(respuesta):
            ganador_goles, otro_goles = max(int(m.group(1)), int(m.group(2))), min(int(m.group(1)), int(m.group(2)))
            existe = any(
                (p[0] == equipo and p[1] == ganador_goles and p[2] == otro_goles)
                or (p[3] == equipo and p[2] == ganador_goles and p[1] == otro_goles)
                for p in partidos
            )
            tiene_ese_par = any({p[1], p[2]} == {ganador_goles, otro_goles} for p in partidos)
            if not existe and tiene_ese_par:
                problemas.append(
                    f"la respuesta dice que {equipo} ganó {ganador_goles}-{otro_goles}, "
                    "pero en los datos ese marcador lo ganó el otro equipo"
                )
    return problemas


def _numero_con_unidad(texto: str) -> set[tuple[str, str]]:
    """Pares (número, unidad) escritos en línea: '4 goles', 'goles: 4'."""
    pares = set()
    for unidad, patron in _UNIDADES.items():
        for m in re.finditer(rf"\b(\d+)\s+{patron}\b", texto, re.I):
            pares.add((m.group(1), unidad))
        for m in re.finditer(rf"\b{patron}\s*[:=]\s*(\d+)\b", texto, re.I):
            pares.add((m.group(1), unidad))
    return pares


def _unidad_equivocada(respuesta: str, fuente: str) -> list[str]:
    """Capa 4: el número existe en la fuente, pero con otra unidad."""
    en_fuente = _numero_con_unidad(fuente)
    en_respuesta = _numero_con_unidad(respuesta)
    problemas = []
    for numero, unidad in sorted(en_respuesta - en_fuente):
        otras = sorted({u for n, u in en_fuente if n == numero and u != unidad})
        if otras:
            problemas.append(
                f"{numero} aparece en los datos como {', '.join(otras)}, no como {unidad}"
            )
    return problemas


_TEAM_NAMES_CSV = Path(__file__).with_name("neo4j_export") / "nodes" / "team_names.csv"
_EQUIPOS_POR_DEFECTO: list[str] | None = None


def _equipos_por_defecto() -> list[str]:
    global _EQUIPOS_POR_DEFECTO
    if _EQUIPOS_POR_DEFECTO is None:
        _EQUIPOS_POR_DEFECTO = cargar_equipos_permitidos(_TEAM_NAMES_CSV) if _TEAM_NAMES_CSV.is_file() else []
    return _EQUIPOS_POR_DEFECTO


def verificar_respuesta(respuesta: str, tool_outputs: list[str], equipos_permitidos=None) -> str:
    if equipos_permitidos is None:
        equipos_permitidos = _equipos_por_defecto()
    # Capa 0 (F16): sin herramientas, una respuesta con cifras no pasa.
    if not tool_outputs:
        # Un año ("la Copa América 2024", repetido de la pregunta) no es una cifra de los datos.
        cifras = [n for n in _NUM_RE.findall(_sin_numeracion_de_lista(respuesta)) if not _ANIO_RE.fullmatch(n)]
        if cifras and not _RECHAZO_RE.search(respuesta):
            return (
                respuesta
                + "\n\n⚠️ Nota de verificación: esta respuesta tiene cifras pero no consultó ninguna "
                "herramienta, así que no se pudo confirmar contra los datos. Tómalo con cautela."
            )
        return respuesta

    salidas = [str(o) for o in tool_outputs]
    errores = [o for o in salidas if _ERROR_RE.match(o)]
    con_datos = [o for o in salidas if o not in errores and not _VACIO_RE.match(o)]

    # Capa 0b (F02, F24): las herramientas fallaron o no encontraron nada.
    if not con_datos:
        # Una negativa pasa, salvo que igual dé un marcador: "no participa, pero ganó 3-1" sigue inventando.
        rechaza = _RECHAZO_RE.search(respuesta) and not _SCORE_RE.search(respuesta)
        if _afirma_datos(respuesta) and not rechaza:
            motivo = (
                "una herramienta falló (error técnico)"
                if errores
                else "las herramientas consultadas no encontraron datos"
            )
            return (
                respuesta
                + f"\n\n⚠️ Nota de verificación: {motivo}, así que las cifras o nombres de esta "
                "respuesta no salen de ellas. Tómalo con cautela."
            )
        return respuesta

    fuente = _normalizar("\n".join(con_datos))
    texto = _normalizar(respuesta)

    avisos = []

    # Capa 1: números sueltos (4.0 equivale a 4).
    numeros_respuesta = set(_NUM_RE.findall(_sin_numeracion_de_lista(texto)))
    numeros_fuente = set(_NUM_RE.findall(fuente))
    no_verificados = sorted(n for n in numeros_respuesta - numeros_fuente if not _ANIO_RE.fullmatch(n))
    if no_verificados:
        avisos.append(
            "no pude confirmar contra los datos el/los siguiente(s) número(s): " + ", ".join(no_verificados)
        )

    # Capa 2: marcadores que no existen como par en la fuente.
    pares_fuente = _pares_marcador(fuente)
    inventados = list(dict.fromkeys(
        f"{a}-{b}" for a, b in _SCORE_RE.findall(texto) if tuple(sorted((a, b))) not in pares_fuente
    ))
    if inventados:
        avisos.append(
            "el/los marcador(es) "
            + ", ".join(inventados)
            + " no coinciden con ningún partido de los datos consultados"
        )

    # Capa 3: ganador invertido.
    avisos.extend(_ganador_invertido(texto, fuente))

    # Capa 4: número con unidad equivocada.
    avisos.extend(_unidad_equivocada(texto, fuente))

    # Capa 5: penales contados como empate.
    avisos.extend(_penales_como_empate(texto, fuente))

    # Capa 6: conteo propio en lugar del total declarado.
    avisos.extend(_conteo_propio(texto, fuente))

    # Capa 7: clubes reales que no están en los datos.
    avisos.extend(_clubes_inventados(texto, fuente, equipos_permitidos))

    # Capa 8: suma de goles entre equipos.
    avisos.extend(_suma_entre_equipos(texto, fuente))

    if not avisos:
        return respuesta
    return respuesta + "\n\n⚠️ Nota de verificación: " + "; y ".join(avisos) + ". Tómalo con cautela."
