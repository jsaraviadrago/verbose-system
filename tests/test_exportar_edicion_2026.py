"""Pruebas del paso del Torneo anual 2026 al export (datos inventados)."""
import pandas as pd
import pytest

from pipeline import exportar_edicion_2026 as x


def _df(filas, cols):
    return pd.DataFrame(filas, columns=cols, dtype=str)


CAL = ["FECHA_NUM", "FECHA", "PARTIDO", "HORA", "FASE", "EQUIPO_1", "EQUIPO_2"]
RES = ["Fecha", "Partido", "Equipo_1", "Goles_1", "Equipo_2", "Goles_2"]
FIX = ["Fecha", "Partido", "Cancha", "Hora", "Equipo_numero", "Equipo"]


def test_partidos_resultado_empate_y_penales(monkeypatch):
    monkeypatch.setattr(x, "PENALES", {(2, 3): (4, 5)})
    res = _df([[1, 1, "A", 2, "B", 2], [1, 2, "C", 0, "D", 1], [2, 3, "A", 1, "C", 1]], RES)
    cal = _df([[1, "", 1, "08:50", "Fase de Grupos", "", ""], [1, "", 2, "09:50", "Fase de Grupos", "", ""],
               [2, "", 3, "08:50", "Tercer y Cuarto Puesto", "", ""]], CAL)
    p = {m["partido"]: m for m in x.partidos(res, cal, _df([], FIX))}
    assert p[1]["metodo"] == "DRAW" and p[1]["resultados"] == ("E", "E")
    assert p[2]["resultados"] == ("P", "G") and p[2]["metodo"] == "REGULAR_TIME"
    assert p[3]["metodo"] == "PENALTIES" and p[3]["resultados"] == ("P", "G") and p[3]["penales"] == (4, 5)
    assert p[3]["fase"] == ("stage_third_place", 4)


def test_eliminacion_empatada_sin_penales_falla(monkeypatch):
    monkeypatch.setattr(x, "PENALES", {})
    res = _df([[1, 1, "A", 1, "B", 1]], RES)
    cal = _df([[1, "", 1, "08:50", "Final", "", ""]], CAL)
    with pytest.raises(ValueError, match="sin penales"):
        x.partidos(res, cal, _df([], FIX))


def test_identidades():
    jugadores = [{"PLAYER_ID": "pl_0001", "CANONICAL_NAME": "Ana Pérez Soto"},
                 {"PLAYER_ID": "pl_0002", "CANONICAL_NAME": "Juan Ruiz"},
                 {"PLAYER_ID": "pl_0003", "CANONICAL_NAME": "Juan Ruiz"},
                 {"PLAYER_ID": "pl_0004", "CANONICAL_NAME": "Bruno Diaz"}]
    ident = x.Identidades(jugadores, decisiones={("Gol en contra", None): "excluir", ("Lia Nueva", None): "nuevo"},
                          historial={"pl_0003": {"MILAN"}})
    assert ident.resolver("Bruno Díaz", "Celtic") == ("pl_0004", "HIGH")          # tildes no importan
    assert ident.resolver("Ana Perez", "Celtic") == ("pl_0001", "MEDIUM")         # nombre parcial
    assert ident.resolver("Juan Ruiz", "Milan") == ("pl_0003", "MEDIUM")          # homónimo con historial
    assert ident.resolver("Juan Ruiz", "Celtic") == (None, "")                    # homónimo sin desempate
    assert ident.resolver("Gol en contra", "Milan") == (None, "")
    assert ident.resolver("Lia Nueva", "Milan") == ("pl_0005", "MEDIUM")
    assert ident.resolver("Lia Nueva", "Celtic") == ("pl_0005", "MEDIUM")         # mismo id en otro equipo
    assert ident.resolver("Ana", "Celtic") == (None, "")                          # un solo nombre: pendiente
