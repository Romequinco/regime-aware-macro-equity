"""Arreglos de la revisión externa del Tema 1 (notebooks/fase2/revision_mercados, 2026-12-23).

E01/E02 (fechas oficiales del H.15 y la H.10), E05 (cota del paro en la RTD), E12 (errores de dato de un día), A5
(aviso del Banco Mundial) y las bajas de la lista curada.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
import yaml

from ingesta.mercados_series import catalogo_agentes as ca
from ingesta.mercados_series import curada, visibilidad
from ingesta.mercados_series.fuentes import bce_rtd


# --- E01/E02: fechas oficiales de la Fed ------------------------------------------------------------------------------
@pytest.mark.parametrize("pub, dato, esperado", [
    ("fed_h15", "2015-02-13", "2015-02-18"),   # martes 17 cerrado por nieve (OPM): sale el miércoles
    ("fed_h15", "2015-03-04", "2015-03-06"),   # jueves 5 cerrado por nieve
    ("fed_h15", "2016-01-22", "2016-01-27"),   # ventisca: lunes 25 y martes 26 cerrados
    ("fed_h15", "2017-01-19", "2017-01-23"),   # toma de posesión el viernes 20
    ("fed_h15", "2021-01-19", "2021-01-21"),   # toma de posesión el miércoles 20
    ("fed_h15", "2010-06-02", "2010-06-03"),   # antes de 2014-03-31: la regla (hábil siguiente), sin cambios
    ("fed_h10", "2018-07-25", "2018-07-31"),   # la edición salió el martes sin festivo ni cierre
    ("fed_h10", "2016-01-20", "2016-01-27"),   # cierre de Washington: sale el miércoles
])
def test_fechas_oficiales_de_h15_y_h10(pub, dato, esperado):
    t = visibilidad.disponible_publicador(pub, dato)
    assert visibilidad.primera_decision(t).date() == pd.Timestamp(esperado).date()


def test_ajustar_fecha_oficial_solo_retrasa_y_respeta_el_tramo(tmp_path):
    f = tmp_path / "f.csv"
    f.write_text("# comentario\npublicador,fecha,origen\np,2020-01-02,x\np,2020-01-06,x\n", encoding="utf-8")
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 1, 3), ruta=f) == date(2020, 1, 6)
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 1, 2), ruta=f) == date(2020, 1, 2)
    assert visibilidad.ajustar_fecha_oficial("p", date(2019, 12, 31), ruta=f) == date(2019, 12, 31)   # antes del tramo
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 2, 3), ruta=f) == date(2020, 2, 3)       # después
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 1, 3), date(2020, 1, 4), ruta=f) == date(2020, 1, 3)
    assert visibilidad.ajustar_fecha_oficial("otro", date(2020, 1, 3), ruta=f) == date(2020, 1, 3)


def test_fichero_de_fechas_oficiales_versionado():
    t = pd.read_csv(visibilidad.RUTA_FECHAS_OFICIALES, comment="#")
    assert set(t["publicador"]) == {"fed_h15", "fed_h10"}
    assert t.loc[t["publicador"] == "fed_h15", "fecha"].min() >= "2014-03-31"
    for dia in ("2015-02-17", "2015-03-05", "2016-01-25", "2016-01-26", "2018-03-02", "2019-01-14", "2019-02-20",
                "2017-01-20", "2021-01-20"):
        assert dia not in set(t.loc[t["publicador"] == "fed_h15", "fecha"]), dia


# --- E05: cota inferior del paro en la RTD ----------------------------------------------------------------------------
def test_paro_rtd_descarta_lo_cargado_antes_de_t27():
    crudo = pd.DataFrame({
        "TIME_PERIOD": ["2006-11", "2006-12", "2006-12"], "OBS_VALUE": [7.6, 7.5, 7.5],
        "ACTION": ["Replace"] * 3, "VALID_TO": [None] * 3,
        "VALID_FROM": pd.to_datetime(["2007-01-10 12:00", "2007-01-10 12:00", "2007-03-07 12:00"], utc=True)})
    sin, _ = bce_rtd.versiones(crudo, "mensual")
    con, info = bce_rtd.versiones(crudo, "mensual", bce_rtd.SERIES_RTD[bce_rtd.ID_PARO]["cota_inferior_dias"])
    dic = con[con["fecha_referencia"] == pd.Timestamp("2006-12-01")]
    assert len(sin[sin["fecha_referencia"] == pd.Timestamp("2006-12-01")]) >= 1
    assert list(dic["vintage"]) == ["2007-03-07"] and info["anomalias_descartadas"] == 1
    assert (con["fecha_referencia"] == pd.Timestamp("2006-11-01")).any()        # t+41: se queda


# --- E12: errores de dato de un día -----------------------------------------------------------------------------------
def test_corregir_errores_dato_arrastra_el_dia_anterior():
    df = pd.DataFrame({"serie": ["fred:DEXTAUS"] * 3 + ["fred:OTRA"],
                       "fecha_referencia": pd.to_datetime(["2000-01-31", "2000-02-01", "2000-02-02", "2000-02-01"]),
                       "fecha_publicacion": pd.to_datetime(["2000-02-07"] * 4), "vintage": "unico",
                       "valor": [30.75, 31.75, 30.8, 1.0], "nota": [None, "x", None, None]})
    out, n = curada.corregir_errores_dato(df)
    assert n == 1 and out.loc[1, "valor"] == 30.75 and out.loc[1, "nota"].startswith("x; error de dato corregido")
    assert out.loc[[0, 2, 3], "valor"].tolist() == [30.75, 30.8, 1.0]
    assert (out["fecha_publicacion"] == df["fecha_publicacion"]).all()


def test_errores_dato_son_series_que_quedan():
    lista = yaml.safe_load(open(visibilidad.RUTA_PUBLICACIONES.parent / "lista_curada.yaml", encoding="utf-8"))["series"]
    for sid in curada.ERRORES_DATO:
        assert lista[sid]["decision"] == "queda", sid


# --- A5 y bajas -------------------------------------------------------------------------------------------------------
def test_banco_mundial_por_ediciones_del_wdi():
    assert ca._de_archivo_wdi("wb:DEU.NY.GDP.MKTP.KD.ZG")
    assert not ca._de_archivo_wdi("wb:XXX.NY.GDP.MKTP.KD.ZG") and not ca._de_archivo_wdi("fred:GDP")


def test_bajas_de_la_revision_externa():
    lista = yaml.safe_load(open(visibilidad.RUTA_PUBLICACIONES.parent / "lista_curada.yaml", encoding="utf-8"))
    s, p = lista["series"], lista["precios"]
    for sid in ("fred:DED3", "fred:DTWEXBGS", "fred:DTWEXAFEGS", "fred:TWEXAFEGSMTH", "fred:DCPF3M",
                "deriv:DCPF3M-DFF", "fred:CPFF", "ecb:EXR.D.ISK.EUR", "bis:WS_CBPOL.M.JP", "fred:DGS20",
                "fred:DTB1YR", "fred:USRECD", "fred:USREC"):
        assert s[sid]["decision"] == "fuera" and s[sid]["regla"] == "revision_externa_2026_12", sid
    assert s["ust:PAR.20Y"]["decision"] == "queda"
    assert p["NGAS.L"]["decision"] == p["ITPS.L"]["decision"] == "fuera"
    queda = {k for k, v in s.items() if v["decision"] == "queda"}
    assert not [k for k, v in s.items() if v["decision"] == "alias" and v.get("alias_de") not in queda]
