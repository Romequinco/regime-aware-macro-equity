"""Qué emisor de la SEC es cada empresa del S&P 500."""
from __future__ import annotations

import pandas as pd

from ingesta.empresas import identidad_sp500 as I


def test_sin_nombre_no_gana_una_filial_con_el_mismo_ticker():
    """Las altas recientes llegan sin nombre. Cheniere (3570) y su filial Sabine Pass usan LNG en sus informes."""
    dias = pd.to_datetime(["2015-02-20", "2026-08-06"])
    indice = pd.DataFrame([{"cik": c, "form": "10-K", "filed": d, "name": n, "former": None, "ticker_instancia": "LNG"}
                           for c, n in ((3570, "CHENIERE ENERGY INC"), (1499200, "SABINE PASS LIQUEFACTION, LLC")) for d in dias])
    empresas = pd.DataFrame([{"id": "EMP1", "simbolo": "LNG", "yahoo": None, "nombre_final": None}])
    miembros = pd.DataFrame([{"id": "EMP1", "ticker": "LNG", "alta": pd.Timestamp("2026-12-21"), "baja": pd.NaT}])
    t = I.proponer(empresas, miembros, indice, {"LNG": {3570}}, {3570: "Cheniere Energy, Inc."})
    assert t[["cik", "via"]].values.tolist() == [[3570, "ticker"]]
    assert I.parecido(None, "") == 0.0


def test_vylor_tiene_emisor():
    """Escisión de Corteva: entra en el índice el 01-10-2026, sin nombre en la tabla."""
    assert I.leer().set_index("simbolo").at["VYLR", "cik"] == 2128626
