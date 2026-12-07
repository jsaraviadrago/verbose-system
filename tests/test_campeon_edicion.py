"""Pruebas de campeon_edicion (sin grafo: resolver_edicion y q simulados)."""
import pytest

import graph_skills.statistics as st


def _resolver(edicion):
    if edicion == "Torneo anual 2026":
        return "ed_2026_anual", "Torneo anual 2026", []
    return None, None, ["Apertura 2024", "Torneo anual 2026"]


def _final(**cambios):
    fila = {"partido": 53, "equipo1": "Fiorentina", "goles1": 2.0, "equipo2": "Barcelona", "goles2": 2.0,
            "resolucion": "PENALTIES", "ganador": "Barcelona", "penales1": 3, "penales2": 4}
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

    monkeypatch.setattr(st, "resolver_edicion", _resolver)
    return usar


def test_final_con_penales(grafo):
    grafo([_final()])
    texto = st.campeon_edicion("Torneo anual 2026")
    assert "Campeón del Torneo anual 2026: Barcelona." in texto
    assert "Fiorentina 2 - 2 Barcelona" in texto
    assert "penales 3-4" in texto


def test_final_sin_penales(grafo):
    grafo([_final(goles1=3.0, goles2=1.0, resolucion="REGULAR_TIME", ganador="Fiorentina",
                  penales1=None, penales2=None)])
    texto = st.campeon_edicion("Torneo anual 2026")
    assert "Campeón del Torneo anual 2026: Fiorentina." in texto
    assert "Fiorentina 3 - 1 Barcelona" in texto
    assert "penales" not in texto.split("REGLA")[0]


def test_consulta(grafo):
    llamadas = grafo([_final()])
    st.campeon_edicion("Torneo anual 2026")
    consulta, params = llamadas[0]
    assert "'stage_final'" in consulta and "winnerTeamId" in consulta
    assert params == {"eid": "ed_2026_anual"}


def test_final_sin_ganador(grafo):
    grafo([_final(ganador=None)])
    texto = st.campeon_edicion("Torneo anual 2026")
    assert "Campeón del" not in texto
    assert "no registra ganador" in texto


def test_edicion_sin_final(grafo):
    grafo([])
    assert "no registra una final" in st.campeon_edicion("Torneo anual 2026")


def test_edicion_inexistente(grafo):
    grafo([_final()])
    assert "No encontré la edición 'Torneo 1999'" in st.campeon_edicion("Torneo 1999")


def test_tool_registrada():
    from agents import AGENT_TOOLS
    from graph_tools import TOOL_REGISTRY, TOOL_SCHEMAS
    assert TOOL_REGISTRY["campeon_edicion"] is st.campeon_edicion
    assert "campeon_edicion" in TOOL_SCHEMAS
    for agente in ("historiador", "estadistico", "narrador"):
        assert "campeon_edicion" in AGENT_TOOLS[agente]
