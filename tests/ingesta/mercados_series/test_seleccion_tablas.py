"""Las tablas ``seleccion_*.csv`` dicen lo mismo que la lista curada vigente (I5 del cierre, 2026-11-30).

Tras el saneado, las decisiones solo viven en ``config/lista_curada.yaml``; las tablas se rehacen desde ella con
``python -m ingesta.mercados_series.seleccion --solo-tablas`` (no reescribe la lista). Sin corpus: solo el repo.
"""
from __future__ import annotations

import pandas as pd
import pytest
import yaml

from ingesta.comun.rutas import resultados_dir
from ingesta.mercados_series import seleccion

TABLAS = resultados_dir("mercados_series") / "tablas"


@pytest.fixture(scope="module")
def lista() -> dict:
    return yaml.safe_load(seleccion.RUTA_LISTA.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("tabla", "clave"), [("seleccion_series.csv", "series"), ("seleccion_precios.csv", "precios")])
def test_tablas_al_dia_con_la_lista(lista, tabla, clave):
    df = pd.read_csv(TABLAS / tabla, dtype=str, keep_default_na=False).set_index("id")
    esperado = {i: e["decision"] for i, e in lista[clave].items()}
    assert set(df.index) == set(esperado), f"{tabla} desfasada: python -m ingesta.mercados_series.seleccion --solo-tablas"
    assert df["decision"].to_dict() == esperado
    regla = {i: e.get("regla", "") for i, e in lista[clave].items()}
    assert df["regla"].to_dict() == regla


def test_resumen_al_dia(lista):
    r = pd.read_csv(TABLAS / "seleccion_resumen.csv")
    tot = r[r["desglose"] == "total"]
    for clave in ("series", "precios"):
        n = pd.Series([e["decision"] for e in lista[clave].values()]).value_counts().to_dict()
        assert tot[tot["tipo"] == clave].set_index("decision")["n"].to_dict() == n


def test_alinear_con_lista_manda_la_lista():
    df = pd.DataFrame({"id": ["a", "b"], "fuente": ["x", "y"], "decision": ["queda", "queda"], "regla": ["r", "r"],
                       "canonico_dudoso": [True, True]})
    out = seleccion.alinear_con_lista(df, {"a": {"decision": "fuera", "regla": "usuario"}, "c": {"decision": "queda"}},
                                      ("decision", "regla", "canonico_dudoso"))
    assert list(out["id"]) == ["a", "c"]
    assert list(out["decision"]) == ["fuera", "queda"] and out.loc[0, "fuente"] == "x"
    assert pd.isna(out.loc[1, "fuente"]) and list(out["canonico_dudoso"]) == [False, False]
