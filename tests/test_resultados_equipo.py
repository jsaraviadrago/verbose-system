"""resultados_equipo y nombres de equipo con errores de tipeo (sin grafo: q y resolvers simulados)."""
import pytest

import graph_skills._client as cliente
import graph_skills.statistics as st


def _partido(**cambios):
    fila = {"edicion": "Torneo anual 2026", "anio": 2026, "fecha": 1, "partido": 4, "fase": "Liguilla",
            "goles": 2.0, "rival": "Barcelona", "goles_rival": 1.0, "ganador": "Fiorentina",
            "resolucion": "REGULAR_TIME", "penales": None, "penales_rival": None}
    return {**fila, **cambios}


@pytest.fixture
def grafo(monkeypatch):
    llamadas = []

    def usar(filas):
        def q(consulta, params=None):
            llamadas.append((consulta, params))
            return filas
        monkeypatch.setattr(st, "q", q)
        return llamadas

    monkeypatch.setattr(st, "resolver_equipo", lambda nombre: ("t_fio", "Fiorentina", []))
    monkeypatch.setattr(
        st, "resolver_edicion",
        lambda ed: ("ed_2026_anual", "Torneo anual 2026", []) if "2026" in ed else (None, None, ["Apertura 2024"]),
    )
    return usar


def test_resultados_de_una_edicion_con_balance(grafo):
    llamadas = grafo([
        _partido(),
        _partido(fecha=2, partido=7, rival="Milan", goles=0.0, goles_rival=0.0, ganador=None),
        _partido(fecha=3, partido=14, rival="Ajax", goles=1.0, goles_rival=3.0, ganador="Ajax"),
        _partido(fecha=12, partido=53, fase="Final", rival="Manchester City", goles=2.0, goles_rival=2.0,
                 ganador="Manchester City", resolucion="PENALTIES", penales=3, penales_rival=4),
    ])
    texto = st.resultados_equipo("Fiorentina", "2026")
    assert texto.startswith("Resultados de Fiorentina en el Torneo anual 2026")
    assert "  - fecha 1, Liguilla: Fiorentina 2 - 1 Barcelona — ganó Fiorentina" in texto
    assert "Fiorentina 0 - 0 Milan — empate" in texto
    assert "Fiorentina 1 - 3 Ajax — ganó Ajax" in texto
    assert ("fecha 12, Final: Fiorentina 2 - 2 Manchester City — empate en el partido, definido por penales 3-4: "
            "ganó Manchester City") in texto
    assert ("Balance (ya calculado): 4 partidos; 1 ganados, 1 empatados, 1 perdidos; además 0 ganados y 1 perdidos "
            "por penales tras empatar en el partido. Goles: 5 a favor y 6 en contra.") in texto
    assert llamadas[0][1] == {"tid": "t_fio", "eid": "ed_2026_anual"}


def test_sin_edicion_trae_todas_y_nombra_cada_edicion(grafo):
    llamadas = grafo([_partido(edicion="Apertura 2024", anio=2024), _partido()])
    texto = st.resultados_equipo("Fiorentina")
    assert "(todas las ediciones)" in texto
    assert "  - Apertura 2024, fecha 1, Liguilla: Fiorentina 2 - 1 Barcelona" in texto
    assert llamadas[0][1] == {"tid": "t_fio"}


def test_edicion_que_no_existe(grafo):
    grafo([])
    assert "No encontré la edición '2019'" in st.resultados_equipo("Fiorentina", "2019")


def test_equipo_sin_partidos(grafo):
    grafo([])
    assert st.resultados_equipo("Fiorentina", "2026") == "Fiorentina no tiene partidos en el Torneo anual 2026 en el grafo."


NOMBRES = [
    {"id": "t_fio", "nombre": "Fiorentina", "alias": "Fiorentina"},
    {"id": "t_liv", "nombre": "Liverpool", "alias": "Liverpool"},
    {"id": "t_liv", "nombre": "Liverpool", "alias": "Holanda"},
    {"id": "t_bar", "nombre": "Barcelona", "alias": "Barcelona"},
]


@pytest.fixture
def nombres(monkeypatch):
    def q(consulta, params=None):
        if "CONTAINS" in consulta:  # la búsqueda por texto no encuentra nada
            return []
        return NOMBRES
    monkeypatch.setattr(cliente, "q", q)


def test_florentina_es_fiorentina(nombres):
    assert cliente.resolver_equipo("florentina") == ("t_fio", "Fiorentina", [])


def test_alias_historico_con_tipeo(nombres):
    assert cliente.resolver_equipo("Olanda") == ("t_liv", "Liverpool", [])


def test_nombre_sin_parecido_no_inventa(nombres):
    assert cliente.resolver_equipo("Real Madrid") == (None, None, [])
