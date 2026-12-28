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
from herramientas import mercado as m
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


@pytest.mark.parametrize(("columna", "filas"), [("ticker", 1), ("ticker", None), ("sesion", 2)])
def test_cierres_a_fecha_rechaza_los_mismos_nulos(columna, filas) -> None:
    d = _precios("SPY")
    d.loc[d.index[:filas], columna] = None if columna == "ticker" else pd.NaT
    for funcion in (timegate.ajustar_a_fecha, timegate.cierres_a_fecha):
        with pytest.raises(ValueError):
            funcion(d, "2024-12-31")


@pytest.mark.parametrize(("fecha", "con_aviso"), [("2020-12-15", True), ("2022-07-01", False)])
def test_vista_del_simulador_es_la_de_get_precios(fecha, con_aviso) -> None:
    """Con varios tickers en la base y, el 1 de diciembre de 2020, un dividendo imposible, que da aviso."""
    f, desde = pd.Timestamp(fecha), pd.Timestamp(fecha) - pd.Timedelta(days=500)
    d = pd.concat([_precios("TLT"), _precios("SPY")], ignore_index=True)
    avisos: list[str] = []
    vista = baselines._vista("SPY", f, d, desde, None, avisos)
    r = tools.get_precios("SPY", f, ajuste="total", divisa="original", base=d[(d["sesion"] >= desde) & (d["sesion"] <= f)])
    pd.testing.assert_frame_equal(vista, r.datos[["sesion", "fecha_publicacion", "open", "close"]], check_exact=True)
    assert avisos == r.avisos and any("SPY: dividendos que no se pueden ajustar" in a for a in avisos) == con_aviso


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


def _sustituir(ruta: Path, d: pd.DataFrame, cambia: str) -> None:
    """Escribe ``d`` en ``ruta`` de modo que de la firma del fichero (fecha, tamaño, inodo) solo varíe ``cambia``."""
    antes = ruta.stat()
    nuevo = ruta.with_suffix(".tmp")
    d.to_parquet(nuevo, index=False, compression="gzip" if cambia == "tamaño" else None, use_dictionary=False)
    if cambia == "inodo":
        os.replace(nuevo, ruta)
    else:
        ruta.write_bytes(nuevo.read_bytes())                 # en el mismo fichero
        nuevo.unlink()
    os.utime(ruta, ns=(antes.st_atime_ns, antes.st_mtime_ns + (10**9 if cambia == "fecha" else 0)))
    ahora = ruta.stat()
    assert [c for c, x in (("fecha", "st_mtime_ns"), ("tamaño", "st_size"), ("inodo", "st_ino"))
            if getattr(antes, x) != getattr(ahora, x)] == [cambia]


@pytest.mark.parametrize("cambia", ["fecha", "tamaño", "inodo"])
def test_basta_con_que_cambie_algo_del_fichero(corpus, cambia) -> None:
    ruta, viejo = corpus / "SPY.parquet", _precios("SPY")
    viejo.to_parquet(ruta, index=False, compression=None, use_dictionary=False)
    antes = almacen.leer_precios("SPY", curada=True)
    _sustituir(ruta, _precios("SPY", factor=2.0), cambia)
    np.testing.assert_allclose(almacen.leer_precios("SPY", curada=True)["close"], 2 * antes["close"])


@pytest.mark.parametrize("cambia", ["fecha", "tamaño", "inodo"])
def test_basta_con_que_cambie_algo_de_las_tablas_del_sp500(tmp_path, monkeypatch, cambia) -> None:
    from ingesta.mercados_series import sp500_master as sp

    monkeypatch.setattr(sp, "ruta", lambda t: tmp_path / f"{t}.parquet")
    f, sin_comprimir = pd.Timestamp(TARDE), {"index": False, "compression": None, "use_dictionary": False}
    miembros = pd.DataFrame({"id": ["E1", "E2"], "ticker": ["AAA", "BBB"], "alta": pd.Timestamp("2010-01-04"),
                             "baja": pd.to_datetime(["2030-01-02", "2030-01-02"]), "ticker_desde": pd.Timestamp("2010-01-04")})
    precios = _precios("SPY")
    miembros.to_parquet(sp.ruta("miembros"), **sin_comprimir)
    precios.to_parquet(sp.ruta("precios_empresa"), **sin_comprimir)
    assert sp.tramos_en(f)["hasta"].isna().all() and len(sp.leer_tabla_miembros()) == 2
    antes = sp.leer_empresa("SPY", f)["close"]
    _sustituir(sp.ruta("miembros"), miembros.assign(baja=pd.to_datetime(["2020-01-02", "2030-01-02"])), cambia)
    _sustituir(sp.ruta("precios_empresa"), _precios("SPY", factor=2.0), cambia)
    assert sp.tramos_en(f).set_index("id")["hasta"].notna().to_dict() == {"E1": True, "E2": False}
    assert sp.leer_tabla_miembros()["baja"].min() == pd.Timestamp("2020-01-02")
    np.testing.assert_allclose(sp.leer_empresa("SPY", f)["close"], 2 * antes)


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


# --- Las medidas de comparar_acciones y get_amplitud ----------------------------------------------
def _cierres(dias, precio, *, total=None, close=None, volume=None) -> timegate.CierresAjustados:
    dias = pd.DatetimeIndex(dias).to_numpy()
    precio = np.asarray(precio, dtype=float)
    total = precio if total is None else np.asarray(total, dtype=float)
    return timegate.CierresAjustados(
        sesion=dias, fecha_publicacion=dias, close=precio if close is None else np.asarray(close, dtype=float),
        volume=np.ones(len(dias)) if volume is None else np.asarray(volume, dtype=float), close_aj_splits=precio,
        close_aj_total=total, open_aj_total=None, avisos=[])


def test_mediana_como_la_de_pandas() -> None:
    for x in ([3.0, np.nan, 1.0, 10.0], [np.nan, 2.0, 4.0], [np.nan, np.nan], []):
        assert m._mediana(np.array(x, dtype=float)) == pytest.approx(pd.Series(x, dtype=float).median(), nan_ok=True)


@pytest.mark.parametrize(("hueco", "hay"), [(31, True), (32, False)])
def test_medidas_con_un_hueco_en_la_cotizacion(hueco, hay) -> None:
    """El cierre de hace 3 meses vale si es, como mucho, ``TOLERANCIA_PRECIO_DIAS`` anterior."""
    dias = pd.date_range("2022-01-03", "2024-06-14")
    objetivo = dias[-1] - pd.DateOffset(months=3)
    dias = dias[(dias <= objetivo - pd.Timedelta(days=hueco)) | (dias > objetivo)]
    precio = np.where(dias <= objetivo, 50.0, 100.0)
    assert m._medidas_accion(_cierres(dias, precio))["rentabilidad_3m"] == (100.0 if hay else None)


def test_efectivo_con_el_cierre_visto_y_solo_la_ventana() -> None:
    n, v = 300, m.SESIONES_EFECTIVO_3M
    dias = pd.bdate_range("2023-01-02", periods=n)
    volumen = np.r_[np.full(n - v, 9e9), np.full(v // 2 + 1, 2e6), np.full(v - v // 2 - 1, 7e6)]
    aj = _cierres(dias, np.full(n, 0.5), total=np.full(n, 0.4), close=np.full(n, 10.0), volume=volumen)   # split 20:1 después
    assert m._medidas_accion(aj)["efectivo_diario_musd"] == 20.0


def test_amplitud_sin_dividendos() -> None:
    """El último cierre está por debajo de su media sin ajustar por dividendos; con ellos parecería por encima."""
    dias = pd.bdate_range("2023-01-02", periods=300)
    precio = np.r_[np.full(299, 100.0), 99.0]
    s = m._amplitud_de(_cierres(dias, precio, total=np.r_[np.full(299, 90.0), 99.0]))
    assert not s["m200"] and not s["m50"] and s["minimo"] and not s["maximo"] and not s["sube"]


# --- Los YAML se leen una vez ---------------------------------------------------------------------
def test_los_hilos_no_leen_los_mismos_yaml_a_la_vez(monkeypatch) -> None:
    orden: list[str] = []
    monkeypatch.setattr(macro._tools, "precargar_catalogos", lambda: orden.append("yaml"))
    monkeypatch.setattr(macro, "leer", lambda i, f: orden.append(i))
    macro.precargar(["a", "b"], TARDE)
    assert orden[0] == "yaml" and sorted(orden[1:]) == ["a", "b"]
