"""Las cachés y los atajos que aceleran las tools no cambian ninguna respuesta (``timegate.cierres_a_fecha``,
``almacen._precios_curados``, ``baselines._vista``, el lector de YAML).

Un test por riesgo: atajo distinto de la cuenta completa, mezcla de fechas (consultar 2024 y luego 2021), datos viejos tras
una actualización, memoria sin límite. Los del S&P 500 histórico están en ``test_sp500_master.py``. Precios inventados.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from herramientas import invocar, macro
from ingesta.mercados_series import almacen, contrato, timegate, tools, visibilidad
from ingesta.mercados_series.cartera import baselines

CONFIG = Path(visibilidad.__file__).parent / "config"
PRONTO, TARDE = date(2021, 6, 15), date(2024, 6, 14)


def _precios(ticker: str, factor: float = 1.0) -> pd.DataFrame:
    """Diarios con splits, dividendos y uno imposible (mayor que el cierre previo)."""
    sesiones = pd.bdate_range("2019-01-02", "2024-12-31")
    rng = np.random.default_rng(sum(map(ord, ticker)))
    cierre = factor * 100.0 * np.cumprod(1.0 + 0.01 * rng.standard_normal(len(sesiones)))
    split, dividendo = np.ones(len(sesiones)), np.zeros(len(sesiones))
    dividendo[40::63], dividendo[500] = 0.37, 1e6
    for i, s in ((300, 3.0), (900, 0.1), (1400, 7.0)):
        split[i], cierre[i:] = s, cierre[i:] / s
    s = pd.Series(sesiones)
    return contrato.validar_precios(pd.DataFrame({
        "ticker": ticker, "sesion": sesiones, "mercado": "ARCX", "open": cierre * 0.997, "high": cierre * 1.01,
        "low": cierre * 0.99, "close": cierre, "volume": 1e6 + np.arange(len(sesiones)), "dividendo": dividendo,
        "split": split, "divisa": "USD", "fecha_publicacion": visibilidad.fecha_publicacion_cierre_serie(s, "ARCX").to_numpy(),
        "disponible_utc": pd.to_datetime(visibilidad.disponible_cierre_serie(s, "ARCX").to_numpy(), utc=True),
        "fuente": "sintetica", "descargado": pd.Timestamp("2025-01-02", tz="UTC")}))


@pytest.fixture
def corpus(tmp_path, monkeypatch) -> Path:
    """Almacén con SPY, TLT y GLD; devuelve la carpeta de precios."""
    monkeypatch.setattr(almacen, "corpus_dir", lambda tema=None: tmp_path / tema if tema else tmp_path)
    carpeta = tmp_path / almacen.TEMA / almacen.CARPETA_PRECIOS_CURADOS / "yahoo"
    carpeta.mkdir(parents=True)
    (tmp_path / almacen.TEMA / "series").mkdir()
    for tk in ("SPY", "TLT", "GLD"):
        _precios(tk).to_parquet(carpeta / f"{tk}.parquet", index=False)
    return carpeta


def _olvidar() -> None:
    almacen._precios_curados.cache_clear()


# --- El atajo da lo mismo que la cuenta completa -------------------------------------------------
@pytest.mark.parametrize("fecha", ["2018-01-02", "2019-01-02", "2020-06-30", "2022-07-01", "2024-12-31"])
def test_cierres_a_fecha_es_ajustar_a_fecha(fecha) -> None:
    d = _precios("SPY").sample(frac=1.0, random_state=1)   # desordenada y con futuro
    d.loc[d.index[:5], "volume"] = np.nan
    completo = timegate.ajustar_a_fecha(d, fecha, avisar=False)
    atajo = timegate.cierres_a_fecha(d[[*timegate.COLUMNAS_CIERRES, "open"]], fecha)
    for c in ("sesion", "fecha_publicacion", "close", "volume", "close_aj_splits", "close_aj_total", "open_aj_total"):
        np.testing.assert_array_equal(getattr(atajo, c), completo[c].to_numpy())   # bit a bit
    assert atajo.avisos == completo.attrs["avisos"]
    assert timegate.cierres_a_fecha(d[list(timegate.COLUMNAS_CIERRES)], fecha).open_aj_total is None


def test_cierres_a_fecha_rechaza_lo_mismo() -> None:
    d = _precios("SPY")
    for malo in (pd.concat([d, d.tail(1)]), pd.concat([d, _precios("TLT")])):
        for funcion in (timegate.ajustar_a_fecha, timegate.cierres_a_fecha):
            with pytest.raises(ValueError):
                funcion(malo, "2024-12-31")


@pytest.mark.parametrize("fecha", ["2020-06-30", "2022-07-01"])
def test_vista_del_simulador_es_la_de_get_precios(fecha) -> None:
    d, f, desde = _precios("SPY"), pd.Timestamp(fecha), pd.Timestamp(fecha) - pd.Timedelta(days=500)
    avisos: list[str] = []
    vista = baselines._vista("SPY", f, d, desde, None, avisos)
    r = tools.get_precios("SPY", f, ajuste="total", divisa="original", base=d[(d["sesion"] >= desde) & (d["sesion"] <= f)])
    pd.testing.assert_frame_equal(vista, r.datos[["sesion", "fecha_publicacion", "open", "close"]], check_exact=True)
    assert avisos == r.avisos


def test_el_lector_de_yaml_en_c_lee_lo_mismo() -> None:
    def iguales(a, b) -> bool:
        if type(a) is not type(b):
            return False
        if isinstance(a, dict):
            return list(a) == list(b) and all(iguales(a[k], b[k]) for k in a)
        if isinstance(a, list):
            return len(a) == len(b) and all(map(iguales, a, b))
        return a == b or a != a
    for nombre in ("mercados", "publicaciones", "lags", "corte", "catalogo_agentes", "preprocesado"):
        ruta = CONFIG / f"{nombre}.yaml"
        assert iguales(visibilidad.leer_yaml(ruta), yaml.load(ruta.read_text(encoding="utf-8"), yaml.SafeLoader)), nombre


# --- Ninguna caché mezcla fechas -----------------------------------------------------------------
LLAMADAS = (("get_precios", {"tickers": ["SPY", "TLT"]}), ("get_riesgo", {"tickers": ["GLD"], "ventana": "todo"}),
            ("get_momentum", {"tickers": ["SPY", "TLT", "GLD"]}),
            ("simular_cartera", {"pesos": {"SPY": 60, "TLT": 40}, "desde": "2019-06-03", "broker": "sin_costes"}))


@pytest.mark.parametrize(("tool", "args"), LLAMADAS)
def test_consultar_2024_y_luego_2021_no_ensena_el_futuro(corpus, tool, args) -> None:
    if tool == "simular_cartera":   # pide el EUR/USD
        dias = pd.bdate_range("2019-01-01", "2024-12-31")
        contrato.validar_series(pd.DataFrame({
            "serie": "ecb:EXR.D.USD.EUR", "fecha_referencia": dias, "fecha_publicacion": dias,
            "disponible_utc": pd.Series(pd.NaT, index=range(len(dias)), dtype="datetime64[ns, UTC]"), "vintage": "unico",
            "valor": 1.1, "unidad": "USD por EUR", "divisa": "USD", "fuente": "sintetica",
            "metodo_publicacion": "calendario", "nota": None})).to_parquet(
            corpus.parents[1] / "series" / almacen.FICHERO_SERIES_CURADA, index=False)
    _olvidar()
    limpia = invocar(tool, args, fecha=PRONTO).model_dump_json()
    _olvidar()
    tarde = invocar(tool, args, fecha=TARDE).model_dump_json()
    assert invocar(tool, args, fecha=PRONTO).model_dump_json() == limpia != tarde
    for ruta in corpus.glob("*.parquet"):                    # y es lo que diría una base que acaba en 2021
        d = pd.read_parquet(ruta)
        d[d["fecha_publicacion"] <= pd.Timestamp(PRONTO)].to_parquet(ruta, index=False)
    assert invocar(tool, args, fecha=PRONTO).model_dump_json() == limpia


# --- Ni sirve datos viejos -----------------------------------------------------------------------
def test_tras_una_actualizacion_se_sirve_lo_nuevo(corpus) -> None:
    def cierre(tk: str):
        return invocar("get_precios", {"tickers": [tk], "ajuste": "ninguno"}, fecha=TARDE).tickers[0]
    antes = cierre("SPY").resumen.ultimo_cierre
    assert not cierre("EFA").encontrado
    nuevo = corpus / "SPY.tmp"
    _precios("SPY", factor=2.0).to_parquet(nuevo, index=False)
    os.replace(nuevo, corpus / "SPY.parquet")                # como ``escribir_parquet_atomico``
    _precios("EFA").to_parquet(corpus / "EFA.parquet", index=False)
    assert cierre("SPY").resumen.ultimo_cierre == pytest.approx(2 * antes, rel=1e-6) and cierre("EFA").encontrado


def test_quien_modifica_lo_leido_no_toca_la_cache(corpus) -> None:
    d = almacen.leer_precios("SPY", curada=True)
    bueno = d.copy()
    d["close"] = 0.0
    d.loc[0, "ticker"] = "OTRO"
    pd.testing.assert_frame_equal(almacen.leer_precios("SPY", curada=True), bueno)


def test_las_caches_tienen_limite() -> None:
    from ingesta.mercados_series import sp500_master as sp

    assert almacen._precios_curados.cache_info().maxsize <= 64 and sp._empresa.cache_info().maxsize <= 64
    assert sp._tramos_en.cache_info().maxsize <= 16


# --- Los YAML se leen una vez ---------------------------------------------------------------------
def test_los_hilos_no_leen_los_mismos_yaml_a_la_vez(monkeypatch) -> None:
    orden: list[str] = []
    monkeypatch.setattr(macro._tools, "precargar_catalogos", lambda: orden.append("yaml"))
    monkeypatch.setattr(macro, "leer", lambda i, f: orden.append(i))
    macro.precargar(["a", "b"], TARDE)
    assert orden[0] == "yaml" and sorted(orden[1:]) == ["a", "b"]
