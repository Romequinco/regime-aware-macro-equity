"""Índices de incertidumbre (EPU y GPR): cuándo se ve cada versión y qué se guarda de ella. Valores inventados, sin red."""
from __future__ import annotations

import io

import pandas as pd
import pytest

from ingesta.mercados_series.fuentes import incertidumbre as inc

T = pd.Timestamp


def _s(**v) -> pd.Series:
    return pd.Series({T(k.replace("_", "-").lstrip("d")): float(x) for k, x in v.items()})


@pytest.mark.parametrize(("clase", "sello", "dia"), [
    ("daily_recent", "20240205", "2024-02-06"),      # el lunes sale; se usa el martes
    ("daily_recent", "20240216", "2024-02-20"),      # viernes; el lunes 19 es festivo
    ("export", "202409", "2024-09-10"),
    ("export", "202408", "2024-08-12"),              # el 10 es sábado
])
def test_desde_cuando_se_ve_una_version(clase, sello, dia) -> None:
    assert inc.visible_desde(clase, sello) == T(dia)


def test_solo_se_guarda_lo_nuevo_y_lo_corregido() -> None:
    d = inc.unir_versiones([(T("2024-01-10"), _s(d2023_11_01=100, d2023_12_01=110)),
                            (T("2024-02-12"), _s(d2023_11_01=100.00001, d2023_12_01=130, d2024_01_01=90))])
    assert [tuple(x) for x in d.itertuples(index=False)] == [
        (T("2023-11-01"), T("2024-01-10"), 100.0), (T("2023-12-01"), T("2024-01-10"), 110.0),
        (T("2023-12-01"), T("2024-02-12"), 130.0), (T("2024-01-01"), T("2024-02-12"), 90.0)]


def test_una_version_futura_no_cambia_las_filas_anteriores() -> None:
    antes = [(T("2024-01-10"), _s(d2023_12_01=110))]
    a, b = inc.unir_versiones(antes), inc.unir_versiones([*antes, (T("2024-02-12"), _s(d2023_12_01=999))])
    pd.testing.assert_frame_equal(b[b["fecha_publicacion"] <= T("2024-01-10")], a)


def test_no_se_admite_un_dato_posterior_a_su_version() -> None:
    d = inc.unir_versiones([(T("2024-01-10"), _s(d2024_01_09=1, d2024_01_10=2, d2024_01_11=3))])
    assert d["fecha_referencia"].tolist() == [T("2024-01-09")]


def test_ficheros_con_fecha_o_con_numero() -> None:
    for d in (pd.DataFrame({"DAY": [20240101.0, 20240102.0], "GPRD": [1.0, 2.0]}),
              pd.DataFrame({"date": pd.to_datetime(["2024-01-01", "2024-01-02"]), "GPRD": [1.0, 2.0]})):
        f = io.BytesIO()
        d.to_stata(f, write_index=False)
        assert inc.leer_version("x.dta", f.getvalue()).index.tolist() == [T("2024-01-01"), T("2024-01-02")]


def test_un_fichero_con_el_mes_entero_cuenta_desde_el_mes_siguiente() -> None:
    """El de enero de 2022 trae enero completo: no pudo existir el día 10 de ese mes."""
    assert inc.visible_mensual("202201", pd.Timestamp("2022-01-01")) == pd.Timestamp("2022-02-10")
    assert inc.visible_mensual("202203", pd.Timestamp("2022-02-01")) == pd.Timestamp("2022-03-10")
    dia = pd.Timestamp("2022-02-10")
    v = inc.unir_versiones([(dia, pd.Series([1.0], [pd.Timestamp("2022-01-01")])),
                            (dia, pd.Series([2.0], [pd.Timestamp("2022-01-01")]))])
    assert v["valor"].tolist() == [2.0]                                         # el mismo día vale la última
