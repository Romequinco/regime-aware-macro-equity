"""``get_calendario`` con un calendario inventado: solo sale lo que se sabía en la fecha."""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from herramientas import calendario as c
from herramientas import invocar

F = date(2024, 3, 10)


def _fila(evento, ocurrencia, dia, estado, conocido, version, tipo="publicacion", metodo="calendario"):
    return {"evento": evento, "ocurrencia": ocurrencia, "nombre": evento.upper(), "zona": evento[:2].upper(), "tipo": tipo,
            "organismo": "X", "periodo_referencia": pd.Timestamp("2024-01-01"), "fecha_evento": dia, "hora_local": "08:30", "huso": "UTC",
            "estado": estado, "conocido_desde": conocido, "metodo_conocido": metodo, "fuente_url": "u", "version": version,
            "notas": None}


BASE = [
    _fila("us_ipc", "2024-01", "2024-02-13", "programado", "2023-10-01", 1),
    _fila("us_ipc", "2024-01", "2024-02-13", "realizado", "2024-02-13", 2),
    _fila("us_ipc", "2024-02", "2024-03-12", "programado", "2023-10-01", 1),
    _fila("us_ipc", "2024-02", "2024-03-14", "programado", "2024-03-01", 2),
    _fila("us_pib", "2023T4", "2024-02-28", "realizado", "2024-02-28", 1, metodo=c.SIN_PRUEBA),
    _fila("ea_reunion", "2024-03-07", "2024-03-07", "realizado", "2024-03-07", 2, tipo="reunion")]
FUTURO = [
    _fila("us_ipc", "2024-02", "2024-03-20", "programado", "2024-03-11", 3),            # se mueve otra vez
    _fila("us_reunion", "2024-03-13", "2024-03-13", "extraordinario", "2024-03-13", 1, tipo="reunion"),
    _fila("us_nuevo", "2024-02", "2024-03-15", "programado", "2024-03-12", 1)]


@pytest.fixture
def tabla(monkeypatch, tmp_path):
    def escribir(filas) -> None:
        pd.DataFrame(filas).to_parquet(tmp_path / f"{len(filas)}.parquet", index=False)
        monkeypatch.setattr(c, "ruta", lambda: tmp_path / f"{len(filas)}.parquet")
    escribir(BASE + FUTURO)
    return escribir


def _pedir(fecha=F, **k):
    return invocar("get_calendario", k, fecha=fecha)


def test_alterar_el_futuro_no_cambia_la_respuesta(tabla) -> None:
    con = _pedir(dias_adelante=90, dias_atras=60).model_dump_json()
    tabla(BASE)
    assert _pedir(dias_adelante=90, dias_atras=60).model_dump_json() == con


def test_proximos_recientes_y_cambio_de_fecha(tabla) -> None:
    s = _pedir()
    assert [(e.evento, e.fecha, e.fecha_anterior, e.conocido_desde) for e in s.proximos] == [
        ("US_IPC", date(2024, 3, 14), date(2024, 3, 12), date(2024, 3, 1))]
    assert s.proximos[0].periodo == "2024-02" and s.recientes[0].periodo is None
    assert [(e.evento, e.fecha) for e in s.recientes] == [("EA_REUNION", date(2024, 3, 7)), ("US_PIB", date(2024, 2, 28))]
    assert _pedir(date(2024, 2, 20)).proximos[0].fecha == date(2024, 3, 12)     # el cambio aún no se sabía


def test_una_reunion_de_urgencia_se_ve_el_dia_que_se_anuncia(tabla) -> None:
    assert "US_REUNION" not in _pedir(date(2024, 3, 12)).model_dump_json()
    assert _pedir(date(2024, 3, 13)).recientes[0].estado == "extraordinario"


def test_filtros_y_avisos(tabla) -> None:
    assert {e.zona for e in _pedir(zonas=["EA"]).recientes} == {"EA"}
    assert not _pedir(tipo="reunion").proximos
    assert any("US_PIB" in a for a in _pedir().avisos)                          # sin fecha futura probada
    s = _pedir(date(1990, 1, 1))
    assert not s.encontrado and s.citas == []


def test_sin_datos_locales_es_un_error_claro(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(c, "ruta", lambda: tmp_path / "no_esta.parquet")
    assert _pedir().error == "datos_no_disponibles"
