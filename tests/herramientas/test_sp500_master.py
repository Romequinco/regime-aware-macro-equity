"""Fuente local del S&P 500 (``ingesta.mercados_series.sp500_master``) y su uso en las tools. Empresas y precios inventados.

El look-ahead se prueba con dos mundos iguales hasta ``F`` y distintos después: los precios ajustados del fichero de
origen cambian ENTEROS (llevan dentro splits y dividendos futuros) y las respuestas en ``F`` tienen que ser idénticas.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herramientas import invocar
from herramientas import mercado as m
from ingesta.mercados_series import almacen, contrato, estado_3b, nube, supervivencia, timegate, visibilidad
from ingesta.mercados_series import sp500_master as sp
from ingesta.mercados_series import sp500_nube

pytest.importorskip("duckdb")
F = date(2025, 11, 14)
SESIONES = supervivencia.sesiones_nyse("2024-06-03", "2026-11-13")
INICIO, FIN = SESIONES[0], sp.FIN_ORIGEN
T = pd.Timestamp
#: símbolo final -> (id, nombre final, alta, baja, última sesión en el fichero)
EMPRESAS = {
    "AAA": (1, "Alfa Inc", INICIO, None, None),
    "BBB": (2, "Beta Inc", INICIO, None, None),                                             # será BBN
    "CCCQ-202512": (3, "Gamma en liquidacion", INICIO, T("2025-12-01"), T("2025-12-19")),  # quiebra después de F
    "DDD-202509": (4, "Delta Inc", INICIO, T("2025-09-08"), T("2025-09-05")),              # comprada
    "ZNEW": (5, "Omega Renombrada", INICIO, None, None),                                   # hasta 2026-01-05, EEE
}
FJA = [("AAA", INICIO, None), ("BBB", INICIO, "2026-03-02"), ("CCCQ", INICIO, "2025-12-01"),
       ("DDD", INICIO, "2025-09-08"), ("EEE", INICIO, "2026-01-05"), ("ZNEW", "2026-01-05", None),
       ("BBN", "2026-03-02", None), ("FFF", "2026-03-02", None)]
CCC, OMEGA = sp.codigo("M3"), sp.codigo("M5")
YAHOO = {"AAA": "AAA", "BBN": "BBB", "ZNEW": "ZNEW", "FFF": None}


def _serie(simbolo: str, futuro: str) -> pd.DataFrame:
    """Precios as-traded de una empresa en todas las sesiones."""
    rng = np.random.default_rng(sum(map(ord, simbolo)))
    r = np.clip(0.02 * rng.standard_normal(len(SESIONES)), -0.05, 0.05)
    despues = SESIONES > T(F)
    if futuro == "otro":
        r = np.where(despues, -2 * r + 0.004, r)
    split, div = np.ones(len(r)), np.zeros(len(r))
    split[200], div[60::63] = 2.0, 0.5
    if futuro == "otro":
        split[np.flatnonzero(despues)[4]], div[np.flatnonzero(despues)[9]] = 5.0, 1.5
    cierre = np.empty(len(r))
    cierre[0] = 100.0
    for i in range(1, len(r)):
        cierre[i] = (cierre[i - 1] / split[i] - div[i]) * (1 + r[i])
    return pd.DataFrame({"sesion": SESIONES, "close": cierre, "split": split, "dividendo": div, "rent": r})


def _ohlc(d: pd.DataFrame) -> pd.DataFrame:
    return d.assign(open=d["close"] * 0.99, high=d["close"] * 1.01, low=d["close"] * 0.98, volume=2e6)


def _origen(futuro: str) -> pd.DataFrame:
    partes = []
    for simbolo, (id_, nombre, alta, baja, ultima) in EMPRESAS.items():
        d = _ohlc(_serie(simbolo, futuro))
        d = d[d["sesion"] <= (ultima or FIN)]
        previo = d["close"].shift()
        g = (d["split"] / (1 - d["dividendo"] * d["split"] / previo)).fillna(1.0).to_numpy()
        factor = 1 / np.r_[np.cumprod(g[::-1])[::-1][1:], 1.0]          # ajuste hacia atrás, con todo el futuro
        partes.append(pd.DataFrame({
            "date": d["sesion"], "symbol": simbolo, "assetid": id_, "security_name": nombre, "sector": "Sector final",
            "industry": "x", "subsector": "x",
            "in_sp500": ((d["sesion"] >= alta) & ((d["sesion"] < baja) if baja is not None else True)).astype("int32"),
            **{c: d[c] * factor for c in ("open", "high", "low", "close")}, "volume": d["volume"] / factor,
            "unadjusted_close": d["close"]}))
    return pd.concat(partes, ignore_index=True)


def _fja(futuro: str) -> pd.DataFrame:
    d = pd.DataFrame(FJA, columns=["ticker", "alta", "baja"])
    d["alta"], d["baja"] = pd.to_datetime(d["alta"]), pd.to_datetime(d["baja"])
    return d.assign(fecha_publicacion=d["alta"], fecha_publicacion_baja=d["baja"], indice="sp500", nota=None)


def _mundo(raiz: Path, futuro: str) -> Path:
    base = raiz / almacen.TEMA
    precios = base / almacen.CARPETA_PRECIOS_CURADOS / "yahoo"
    for c in (precios, base / "series", base / "constituyentes"):
        c.mkdir(parents=True, exist_ok=True)
    _fja(futuro).to_parquet(base / "constituyentes" / "sp500.parquet", index=False)
    for tk, simbolo in YAHOO.items():
        d = _ohlc(_serie(simbolo or tk, futuro)).drop(columns="rent")
        s = d["sesion"]
        d.assign(ticker=tk, mercado="XNYS", divisa="USD", fuente="yahoo", descargado=T("2026-11-20", tz="UTC"),
                 fecha_publicacion=visibilidad.fecha_publicacion_cierre_serie(s, "XNYS"),
                 disponible_utc=visibilidad.disponible_cierre_serie(s, "XNYS")).to_parquet(
            precios / f"{tk}.parquet", index=False)
    dias = pd.bdate_range("2024-01-01", "2026-11-13")                   # EUR/USD: lo pide el simulador
    contrato.validar_series(pd.DataFrame({
        "serie": "ecb:EXR.D.USD.EUR", "fecha_referencia": dias, "fecha_publicacion": dias,
        "disponible_utc": pd.Series(pd.NaT, index=range(len(dias)), dtype="datetime64[ns, UTC]"), "vintage": "unico",
        "valor": 1.1, "unidad": "USD por EUR", "divisa": "USD", "fuente": "sintetica",
        "metodo_publicacion": "calendario", "nota": None})).to_parquet(
        base / "series" / almacen.FICHERO_SERIES_CURADA, index=False)
    _origen(futuro).to_parquet(raiz / "origen.parquet", index=False)
    return raiz


def _apuntar(mp, raiz: Path) -> None:
    def corpus_dir(tema=None):
        return raiz / tema if tema else raiz
    mp.setattr(almacen, "corpus_dir", corpus_dir)
    mp.setattr(supervivencia, "corpus_dir", corpus_dir)
    mp.setattr(estado_3b, "CAMBIOS_SP500_POSTERIORES", ())
    mp.delenv(sp.VARIABLE_FUENTE, raising=False)


@pytest.fixture(scope="module")
def mundos(tmp_path_factory) -> dict[str, Path]:
    out = {}
    with pytest.MonkeyPatch.context() as mp:
        for f in ("igual", "otro"):
            out[f] = _mundo(tmp_path_factory.mktemp(f), f)
            _apuntar(mp, out[f])
            sp.construir(out[f] / "origen.parquet")
    return out


@pytest.fixture
def igual(mundos, monkeypatch) -> Path:
    _apuntar(monkeypatch, mundos["igual"])
    return mundos["igual"]


def _respuestas(fecha: date) -> list[str]:
    return [invocar("get_constituyentes", {"indice": "sp500"}, fecha=fecha).model_dump_json(),
            invocar("get_amplitud", {}, fecha=fecha).model_dump_json(),
            invocar("comparar_acciones", {"n": 50}, fecha=fecha).model_dump_json(),
            invocar("get_precios", {"tickers": ["AAA", "EEE", CCC], "max_filas": 5}, fecha=fecha).model_dump_json()]


# --- Look-ahead ---------------------------------------------------------------------------------
@pytest.mark.parametrize("fecha", [date(2025, 6, 2), F])
def test_alterar_el_futuro_no_cambia_la_respuesta(mundos, monkeypatch, fecha) -> None:
    out = []
    for f in ("igual", "otro"):
        _apuntar(monkeypatch, mundos[f])
        out.append(_respuestas(fecha))
    assert out[0] == out[1]
    origen = [pd.read_parquet(mundos[f] / "origen.parquet") for f in ("igual", "otro")]
    antes = [o.loc[o["date"] <= T(F), "close"].to_numpy()[:50] for o in origen]
    assert not np.allclose(antes[0], antes[1])                          # el ajustado sí llevaba el futuro dentro


def test_consultar_tarde_y_luego_pronto_no_ensena_el_futuro(mundos, monkeypatch) -> None:
    """Las cachés no mezclan fechas: tras preguntar por 2026, 2025 responde igual que en un proceso nuevo."""
    for futuro in ("igual", "otro"):
        _apuntar(monkeypatch, mundos[futuro])
        for cache in (sp._miembros, sp._tramos_en, sp._empresa, almacen._precios_curados):
            cache.cache_clear()
        limpia = _respuestas(date(2025, 6, 2))
        tarde = _respuestas(date(2026, 11, 13))
        assert _respuestas(date(2025, 6, 2)) == limpia != tarde


def test_al_rehacer_las_tablas_se_sirven_las_nuevas(mundos, monkeypatch, tmp_path) -> None:
    raiz = tmp_path / "corpus"
    shutil.copytree(mundos["igual"], raiz)
    _apuntar(monkeypatch, raiz)
    antes = _respuestas(date(2026, 11, 13))
    for t in sp.TABLAS_TOOLS:                                   # la actualización cambia los ficheros enteros
        shutil.copy(mundos["otro"] / sp.CARPETA / f"{t}.parquet", raiz / sp.CARPETA / "nuevo.tmp")
        (raiz / sp.CARPETA / "nuevo.tmp").replace(raiz / sp.CARPETA / f"{t}.parquet")
        os.utime(raiz / sp.CARPETA / f"{t}.parquet")
    despues = _respuestas(date(2026, 11, 13))
    _apuntar(monkeypatch, mundos["otro"])
    assert despues[1:] == _respuestas(date(2026, 11, 13))[1:] and despues[1:] != antes[1:]


def test_leer_ventana_con_menos_columnas_da_las_mismas_filas(igual) -> None:
    p, f = pd.read_parquet(sp.ruta("precios")), T(F)
    ids = [sp.codigo("M1"), sp.codigo("M5"), sp.codigo("M999")]
    columnas = ["ticker", "sesion", "close", "fecha_publicacion"]
    poca, toda = sp.leer_ventana(ids, F, 90, columnas), sp.leer_ventana(ids, F, 90)
    assert set(poca) == set(toda) == set(ids[:2])
    for i, d in poca.items():
        e = p[(p["ticker"] == i) & (p["fecha_publicacion"] <= f) & (p["fecha_publicacion"] > f - pd.Timedelta(days=90))]
        e = e.sort_values("sesion").reset_index(drop=True).astype({"close": "float64"})
        pd.testing.assert_frame_equal(d.reset_index(drop=True), e[columnas], check_exact=True)
        pd.testing.assert_frame_equal(toda[i][columnas], d, check_exact=True)


def test_leer_ventana_no_lee_ni_un_dia_de_mas(igual) -> None:
    """Entre semana: al día siguiente ya hay otra sesión publicada."""
    f, id_ = T("2025-11-12"), sp.codigo("M1")
    publicadas = pd.read_parquet(sp.ruta("precios")).query("ticker == @id_")["fecha_publicacion"]
    assert {f, f + pd.Timedelta(days=1), f - pd.Timedelta(days=9), f - pd.Timedelta(days=8)} <= set(publicadas)
    d = sp.leer_ventana([id_], f, 9)[id_]["fecha_publicacion"]
    assert d.max() == f and d.min() == f - pd.Timedelta(days=8)


def test_ninguna_salida_lleva_nombres_ni_sufijos_posteriores(igual) -> None:
    for fecha, prohibidos in ((date(2024, 6, 3), ("ZNEW", "BBN", "FFF", "2025-", "2026-")),
                              (F, ("ZNEW", "BBN", "FFF", "2026-")),
                              (date(2026, 2, 27), ("BBN", "FFF")), (date(2026, 11, 13), ())):
        texto = "".join(_respuestas(fecha))
        siempre = ("CCC", "-2025", "liquidacion", "Renombrada", "Sector final", "Alfa")
        sin_fechas = re.sub(r"\d{4}-\d{2}-\d{2}", "", texto)
        assert not [x for x in prohibidos if x in texto] and not [x for x in siempre if x in sin_fechas]


def test_miembros_y_cambios_en_su_fecha(igual) -> None:
    s = invocar("get_constituyentes", {"indice": "sp500"}, fecha=date(2025, 9, 5))
    assert s.miembros == ["AAA", "BBB", "DDD", "EEE", CCC] and (s.n_miembros, s.miembros_sin_ticker) == (5, 1)
    assert s.cambios == [] and s.citas[0].fuente.startswith("sp500_master")
    s = invocar("get_constituyentes", {"indice": "sp500"}, fecha=date(2025, 9, 8))
    assert "DDD" not in s.miembros and [(c.fecha, c.bajas) for c in s.cambios] == [(date(2025, 9, 8), ["DDD"])]
    s = invocar("get_constituyentes", {"indice": "sp500", "meses_cambios": 60}, fecha=date(2026, 3, 2))
    assert s.miembros == ["AAA", "BBN", "FFF", "ZNEW"]                  # BBB pasa a BBN: no es alta ni baja
    assert [(c.fecha, c.altas, c.bajas) for c in s.cambios] == [
        (date(2026, 3, 2), ["FFF"], []), (date(2025, 12, 1), [], [CCC]),
        (date(2025, 9, 8), [], ["DDD"])]


def test_amplitud_cuenta_a_todos_y_coincide_con_un_calculo_aparte(igual) -> None:
    s = invocar("get_amplitud", {}, fecha=F)
    assert (s.cobertura.miembros, s.cobertura.con_precio) == (4, 4)     # también la que quebrará
    encima = []
    for x in ("AAA", "BBB", "CCCQ-202512", "ZNEW"):
        d = _serie(x, "igual")
        d = d[d["sesion"] <= T(F)]
        c = (d["close"] * d["split"].cumprod()).to_numpy()[-200:]
        encima.append(c[-1] > c.mean())
    assert s.pct_sobre_media_200 == 100 * np.mean(encima)


# --- Precios y empalme --------------------------------------------------------------------------
def test_precios_sin_ajustar_con_sus_eventos(igual) -> None:
    p = pd.read_parquet(sp.ruta("precios"))
    d, real = p[p["ticker"] == sp.codigo("M1")].sort_values("sesion").reset_index(drop=True), _serie("AAA", "igual")
    assert (d["sesion"].to_numpy() == real["sesion"].to_numpy()).all()  # llega al corte con Yahoo
    for c in ("close", "split", "dividendo"):
        assert np.allclose(d[c], real[c], atol=1e-6)
    assert np.allclose(d["open"], real["close"] * 0.99) and np.allclose(d["volume"], 2e6)


def test_empalme_sin_saltos(igual) -> None:
    r = sp.rentabilidades()
    for id_, simbolo in (("M1", "AAA"), ("M2", "BBB"), ("M5", "ZNEW")):
        real = _serie(simbolo, "igual")
        assert np.allclose(r[sp.codigo(id_)]["rentabilidad"].to_numpy()[1:], real["rent"].to_numpy()[1:], atol=1e-6)
    assert sp.codigo("Y:FFF") in r and r[CCC]["sesion"].max() == T("2025-12-19")


def test_no_se_empalma_con_otra_empresa() -> None:
    s = pd.Series(np.linspace(50, 55, 30), index=pd.bdate_range("2025-12-15", periods=30))
    y = pd.DataFrame({"sesion": s.index, "close": s.to_numpy()})
    assert sp.mismo_precio(s, y) and not sp.mismo_precio(s, y.assign(close=y["close"] * 1.01))
    assert not sp.mismo_precio(s, None) and not sp.mismo_precio(s.iloc[:5], y)


def test_correccion_de_un_ajuste_duplicado() -> None:
    d = pd.DataFrame({"sesion": pd.bdate_range("2020-01-01", periods=4), "close": [100.0, 100.0, 70.0, 70.0],
                      "factor": [0.49, 0.49, 1.0, 1.0]})                # escisión del 30 % aplicada dos veces
    yahoo = pd.Series([0.0, 0.0, 0.0], index=d["sesion"].iloc[1:])
    bien, notas = sp.corregir_factor(d, yahoo)
    assert len(notas) == 1 and np.allclose((bien["factor"] * bien["close"]), 70.0)
    assert sp.corregir_factor(d, None)[1] == []


# --- Tramos, cruce y tickers --------------------------------------------------------------------
def test_una_suspension_no_corta_el_tramo_y_una_salida_si() -> None:
    dias = pd.bdate_range("2020-01-01", periods=30)
    d = pd.DataFrame({"id": "M1", "sesion": [*dias[:5], *dias[7:12], *dias[20:]]})
    t = sp.tramos_miembro(d, dias)
    assert list(zip(t["alta"], t["ultima"], strict=True)) == [(dias[0], dias[11]), (dias[20], dias[29])]
    assert t["baja"].iloc[0] == dias[12] and pd.isna(t["baja"].iloc[1])


def _tabla(filas, cols):
    d = pd.DataFrame(filas, columns=cols)
    for c in set(cols) - {"id", "simbolo", "ticker"}:
        d[c] = pd.to_datetime(d[c])
    return d


def test_ticker_usado_por_dos_empresas() -> None:
    """La lista externa pone un solo tramo «XX»; la segunda empresa no se nombra hasta que hay prueba."""
    emp = _tabla([("M1", "XX-200011", "1990-01-02", "2000-11-30"), ("M2", "XX", "1990-01-02", "2026-01-30")],
                 ["id", "simbolo", "primera", "ultima"])
    tr = _tabla([("M1", "1990-01-02", "2000-11-30", "2000-12-01"), ("M2", "1990-01-02", "2026-01-30", None)],
                ["id", "alta", "ultima", "baja"])
    c = sp.cruzar(tr, emp, _tabla([("XX", "1996-01-02", None)], ["ticker", "alta", "baja"]))
    assert set(c["tipo"]) == {"ticker_de_dos_empresas"} and set(c["id"]) == {"M1", "M2"}
    v = sp.tickers_visibles(tr, emp, c, sp.leer_epoca()).set_index("id")
    assert v.loc[["M1"], "desde"].min() == T("1990-01-02") and v.loc[["M1"], "hasta"].max() == T("2000-12-01")
    assert v.loc["M2", "desde"] == sp.LISTAS[0]


def _visibles(emp, tr, fja):
    c = sp.cruzar(tr, emp, fja)
    return c, sp.tickers_visibles(tr, emp, c, sp.leer_epoca())


def test_un_extremo_que_comparten_todos_no_une_empresas() -> None:
    """«YY» empieza con fja05680 y sale en 2000; la única empresa libre sigue después: no hay prueba de que sea ella."""
    emp = _tabla([("M1", "ZZ", "1990-01-02", "2026-01-30")], ["id", "simbolo", "primera", "ultima"])
    tr = _tabla([("M1", "1990-01-02", "2019-12-04", "2019-12-05")], ["id", "alta", "ultima", "baja"])
    c, v = _visibles(emp, tr, _tabla([("YY", "1996-01-02", "2000-06-13")], ["ticker", "alta", "baja"]))
    assert set(c["tipo"]) == {"solo_en_fja", "falta_en_fja"} and v.empty


def test_un_ticker_conocido_despues_no_se_lleva_hacia_atras() -> None:
    emp = _tabla([("M1", "ZZ", "1990-01-02", "2026-01-30")], ["id", "simbolo", "primera", "ultima"])
    tr = _tabla([("M1", "1994-01-03", "2026-01-30", None)], ["id", "alta", "ultima", "baja"])
    _, v = _visibles(emp, tr, _tabla([("ZZ", "2019-12-05", None)], ["ticker", "alta", "baja"]))
    assert v["desde"].tolist() == [T("2019-12-05")]
    _, v = _visibles(emp, tr, _tabla([("ZZ", "1996-01-02", None)], ["ticker", "alta", "baja"]))
    assert v["desde"].min() == T("1994-01-03")


def test_un_ticker_estrenado_antes_de_las_listas_se_oculta_hasta_la_primera() -> None:
    tk = min(sp.ESTRENADOS_ANTES_DE_LISTAS)
    emp = _tabla([("M1", tk, "1990-01-02", "2026-01-30")], ["id", "simbolo", "primera", "ultima"])
    tr = _tabla([("M1", "1990-01-02", "2026-01-30", None)], ["id", "alta", "ultima", "baja"])
    _, v = _visibles(emp, tr, _tabla([(tk, "1996-01-02", None)], ["ticker", "alta", "baja"]))
    assert v["desde"].min() == sp.LISTAS[0]


def test_el_ultimo_ticker_llega_hasta_la_baja_si_faltan_unos_dias() -> None:
    tr = _tabla([("M1", "2010-01-04", "2020-06-09")], ["id", "alta", "baja"])
    for fin, n in (("2020-06-04", 1), ("2020-03-02", 2)):
        m_ = sp.tabla_miembros(tr, _tabla([("M1", "XX", "2010-01-04", fin)], ["id", "ticker", "desde", "hasta"]))
        assert len(m_) == n and m_["ticker_hasta"].iloc[-1] == T("2020-06-09")


def test_cambio_de_ticker_despues_del_empalme_no_es_baja() -> None:
    viejo, nuevo = next(iter(sp.CAMBIOS_TRAS_EMPALME.items()))
    y = pd.DataFrame({"sesion": pd.bdate_range("2026-01-02", periods=150), "close": 10.0})
    fja = _tabla([(viejo, "2026-03-23", "2026-06-24"), (nuevo, "2026-06-24", None)], ["ticker", "alta", "baja"])
    cruce = pd.DataFrame({c: pd.Series(dtype=d) for c, d in (("id", object), ("ticker_fja", object),
                          ("baja", "datetime64[ns]"), ("hasta", "datetime64[ns]"))})
    mie, vis, enlaces = sp.empalmar(_tabla([], ["id", "alta", "baja"]), _tabla([], ["id", "ticker", "desde", "hasta"]),
                                    cruce, fja, pd.DataFrame({"id": [], "simbolo": []}, dtype=object),
                                    lambda i: pd.Series(dtype=float), lambda t: y if t == nuevo else None)
    assert len(mie) == 1 and pd.isna(mie["baja"].iloc[0]) and vis["ticker"].tolist() == [viejo, nuevo]
    assert list(enlaces.values()) == [nuevo]


def test_vale_la_fecha_posterior_de_las_dos_fuentes() -> None:
    emp = _tabla([("M1", "XX", "1997-01-02", "2026-01-30")], ["id", "simbolo", "primera", "ultima"])
    tr = _tabla([("M1", "2001-03-01", "2005-06-01", "2005-06-02")], ["id", "alta", "ultima", "baja"])
    c = sp.cruzar(tr, emp, _tabla([("XX", "2001-03-05", "2005-06-07")], ["ticker", "alta", "baja"]))
    p = sp.fechas_prudentes(tr, c).iloc[0]
    assert (p["alta"], p["baja"]) == (T("2001-03-05"), T("2005-06-07"))


def test_tabla_de_tickers_de_epoca_coherente() -> None:
    d = sp.leer_epoca()
    assert (d["vista_desde"].dropna() <= d["vista_hasta"].dropna()).all()
    v = d.dropna(subset=["vista_hasta", "visible_desde"])
    assert (v["vista_hasta"] < v["visible_desde"]).all() and set(v["visible_desde"]) <= set(sp.LISTAS)


# --- Activación, errores y nube -----------------------------------------------------------------
def test_sin_tablas_o_con_la_variable_se_usa_la_fuente_de_siempre(igual, monkeypatch, tmp_path) -> None:
    assert m._fuente_local("sp500") and not m._fuente_local("dax")
    monkeypatch.setenv(sp.VARIABLE_FUENTE, "fja")
    assert not m._fuente_local("sp500")
    assert invocar("get_constituyentes", {"indice": "sp500"}, fecha=F).citas[0].fuente == "mercados_series/constituyentes/sp500.parquet"
    monkeypatch.delenv(sp.VARIABLE_FUENTE)
    _apuntar(monkeypatch, tmp_path)
    assert not sp.activa()


def test_error_claro_si_falta_el_origen(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(sp, "env", lambda n: None)
    monkeypatch.setattr(sp, "CARPETA_REPO", tmp_path)
    with pytest.raises(FileNotFoundError, match=sp.VARIABLE_ORIGEN):
        sp.ruta_origen()
    monkeypatch.setattr(sp, "env", lambda n: str(tmp_path / "no.parquet"))
    with pytest.raises(FileNotFoundError, match="no existe"):
        sp.ruta_origen()


def test_las_tablas_no_van_con_las_de_yahoo(igual) -> None:
    assert sp.carpeta().parent == igual and almacen.TEMA not in sp.carpeta().parts
    assert sp.CARPETA not in (*nube.CARPETAS_ORIGINALES, almacen.TEMA)


# --- Código de empresa y precios por empresa ----------------------------------------------------
def test_el_codigo_no_sigue_el_orden_del_proveedor() -> None:
    n = [int(sp.codigo(f"M{i}")[3:]) for i in range(1000, 1400)]
    assert len(set(n)) == 400 and all(map(sp.es_codigo, map(sp.codigo, ("M1", "Y:FFF"))))
    assert abs(np.corrcoef(n, range(400))[0, 1]) < 0.15 and not sp.es_codigo("EMP") and not sp.es_codigo("AAA")


def test_identificar_por_fecha(igual) -> None:
    assert sp.identificar("EEE", F) == OMEGA == sp.identificar(OMEGA, F)
    assert sp.identificar("ZNEW", F) is None and sp.identificar("ZNEW", date(2026, 2, 2)) == OMEGA
    assert sp.identificar("DDD", F) == sp.codigo("M4")                          # salió, y nadie más usa su ticker
    assert sp.identificar(sp.codigo("Y:FFF"), F) is None                        # aún no había entrado en el índice
    assert sp.identificar(sp.codigo("Y:FFF"), date(2026, 3, 2)) and sp.identificar("NADA", F) is None


def test_get_precios_por_codigo_y_por_ticker_de_la_epoca(igual) -> None:
    s = invocar("get_precios", {"tickers": [CCC, "EEE", sp.codigo("Y:FFF")], "ajuste": "ninguno", "max_filas": 3}, fecha=F)
    a, b, c = s.tickers
    assert (a.encontrado, b.encontrado, c.encontrado) == (True, True, False)
    d = _serie("CCCQ-202512", "igual")
    assert a.filas[-1].close == pytest.approx(d.loc[d["sesion"] <= T(F), "close"].iloc[-1], rel=1e-5)
    assert s.citas[0].fuente == "sp500_master/precios_empresa.parquet" and s.citas[0].id == CCC


def test_simular_una_quiebra_cobra_la_perdida(igual) -> None:
    """La empresa sale del índice el 2025-12-01 y sigue cotizando hasta el 19: su caída entra en la simulación."""
    s = invocar("simular_cartera", {"pesos": {CCC: 100}, "rebalanceo": "nunca", "desde": "2025-01-02",
                                    "broker": "sin_costes"}, fecha=date(2026, 6, 1))
    d = _serie("CCCQ-202512", "igual")
    d = d[d["sesion"] <= T("2025-12-19")]
    total = (1 + d["rent"]).cumprod().set_axis(pd.DatetimeIndex(d["sesion"]))
    compra = total[total.index > T(s.desde)].iloc[0]
    assert s.simulada and s.cartera.rentabilidad_acumulada == pytest.approx(100 * (total.iloc[-1] / compra - 1), abs=3)
    assert any("sin precios recientes" in a for a in s.avisos)


def test_buscar_una_accion_ausente_no_dice_nada_de_ella() -> None:
    def aviso(texto):
        return [a for a in invocar("buscar_series", {"texto": texto}, fecha=date(2015, 6, 30)).avisos
                if a.startswith("acciones: el catálogo no tiene todas")]
    assert len(aviso("AAPL")) == len(aviso("YHOO")) == 1 and aviso("inflación zona euro") == []


def test_buscar_un_codigo_dice_donde_usarlo(igual) -> None:
    s = invocar("buscar_series", {"texto": CCC}, fecha=F)
    assert s.n == 0 and "get_precios" in s.avisos[0]


# --- comparar_acciones --------------------------------------------------------------------------
def test_comparar_coincide_con_un_calculo_aparte(igual) -> None:
    s = invocar("comparar_acciones", {"ordenar_por": "rentabilidad_3m"}, fecha=F)
    esperado = {}
    for x, tk in (("AAA", "AAA"), ("BBB", "BBB"), ("CCCQ-202512", CCC), ("ZNEW", "EEE")):
        d = _serie(x, "igual")
        t = (1 + d["rent"]).cumprod().set_axis(pd.DatetimeIndex(d["sesion"]))[:T(F)]
        esperado[tk] = 100 * (t.iloc[-1] / t[:t.index[-1] - pd.DateOffset(months=3)].iloc[-1] - 1)
    assert [a.ticker for a in s.acciones] == sorted(esperado, key=esperado.get, reverse=True)
    assert {a.ticker: a.rentabilidad_3m for a in s.acciones} == pytest.approx(esperado, rel=1e-3)
    assert [a.puesto for a in s.acciones] == [1, 2, 3, 4] and (s.miembros, s.comparados) == (4, 4)
    al_reves = invocar("comparar_acciones", {"ordenar_por": "rentabilidad_3m", "sentido": "menor_a_mayor"}, fecha=F)
    assert [a.ticker for a in al_reves.acciones] == [a.ticker for a in s.acciones][::-1]


def test_comparar_filtros_e_incluidos(igual) -> None:
    todas = invocar("comparar_acciones", {"ordenar_por": "volatilidad_12m"}, fecha=F).acciones
    corte = todas[1].volatilidad_12m
    s = invocar("comparar_acciones", {"ordenar_por": "volatilidad_12m", "volatilidad_max": corte * 1.0001, "n": 1,
                                      "incluir": [todas[0].ticker, "NADA"]}, fecha=F)
    assert s.comparados == 3 and [(a.ticker, a.puesto) for a in s.acciones] == [(todas[1].ticker, 1), (todas[0].ticker, None)]
    assert any(a.startswith("NADA: no era miembro") for a in s.avisos)
    nada = invocar("comparar_acciones", {"efectivo_min_musd": 1e9}, fecha=F)
    assert nada.acciones == [] and "ninguna acción cumple" in nada.avisos[0]
    assert not invocar("comparar_acciones", {}, fecha=date(1980, 1, 2)).encontrado


def test_efectivo_diario_es_la_mediana_de_tres_meses() -> None:
    """63 sesiones, como dice la descripción: la constante del simulador (un mes) la pisaba."""
    n = 300
    efectivo = np.r_[np.full(n - 63, 9e6), np.full(43, 2e6), np.full(20, 7e6)]   # un mes: 7; tres meses: 2
    uno, dias = np.ones(n), pd.bdate_range("2024-01-01", periods=n).to_numpy()
    aj = timegate.CierresAjustados(sesion=dias, fecha_publicacion=dias, close=uno, volume=efectivo, close_aj_splits=uno,
                                   close_aj_total=uno, open_aj_total=None, avisos=[])
    assert m._medidas_accion(aj)["efectivo_diario_musd"] == 2.0
    assert "3 meses" in m.FilaAccion.model_fields["efectivo_diario_musd"].description


def test_amplitud_de_otro_indice_con_la_fuente_local_del_sp500(igual, monkeypatch, tmp_path) -> None:
    """Ninguno de sus miembros está en las tablas del S&P 500: antes, error interno de pyarrow por la lista vacía."""
    assert sp.leer_ventana([], F, 90) == {}
    shutil.copytree(igual, tmp_path / "c")
    _apuntar(monkeypatch, tmp_path / "c")
    base = tmp_path / "c" / almacen.TEMA
    yahoo = base / almacen.CARPETA_PRECIOS_CURADOS / "yahoo"
    pd.read_parquet(yahoo / "AAA.parquet").assign(ticker="ADS.DE", mercado="XETR", divisa="EUR").to_parquet(
        yahoo / "ADS.DE.parquet", index=False)
    monkeypatch.setattr(m, "_fichas", lambda t: {})
    for tickers, con in ((["ADS.DE", "NOHAY.DE"], 1), (["NOHAY.DE"], 0)):
        pd.DataFrame({"indice": "dax", "ticker": tickers, "nombre": "x", "foto_actual": True, "fecha_foto": T("2025-10-01"),
                      "fecha_publicacion": T("2025-10-01")}).to_parquet(base / "constituyentes" / "dax.parquet", index=False)
        s = invocar("get_amplitud", {"indice": "dax"}, fecha=F)
        assert s.encontrado and (s.cobertura.miembros, s.cobertura.con_precio) == (len(tickers), con)
        assert (s.pct_sobre_media_200 is not None) == bool(con) and any("única foto" in a for a in s.avisos)
    antes = invocar("get_amplitud", {"indice": "dax"}, fecha=date(2025, 9, 30))
    assert not antes.encontrado and "sin composición visible" in antes.avisos[0]


# --- Nada delata quién sobrevivió ----------------------------------------------------------------
def test_ninguna_accion_identificada_lleva_nombre(igual, monkeypatch) -> None:
    cat = pd.DataFrame({"id": ["AAA", "BBB"], "tipo": "precio", "clase": "accion", "nombre": "Nombre de hoy", "avisos": "x"})
    from ingesta.mercados_series import catalogo_agentes
    monkeypatch.setattr(catalogo_agentes, "cargar_catalogo", lambda: cat)
    s = invocar("get_riesgo", {"tickers": ["AAA", "BBB", CCC, "EEE"], "indice": None}, fecha=F)
    assert [t.encontrado for t in s.tickers] == [True] * 4 and {t.nombre for t in s.tickers} == {None}
    assert {f.nombre for f in invocar("get_momentum", {"tickers": ["AAA", CCC]}, fecha=F).filas} == {None}


def test_antes_de_1996_todos_van_con_codigo(monkeypatch, tmp_path) -> None:
    T_ = pd.Timestamp
    d = pd.DataFrame([(sp.codigo("M1"), T_("1990-01-02"), pd.NaT, "AAA", T_("1990-01-02"), pd.NaT),
                      (sp.codigo("M2"), T_("1990-01-02"), T_("1994-05-02"), "BBB", T_("1990-01-02"), T_("1994-05-02")),
                      (sp.codigo("M3"), T_("1990-01-02"), T_("1993-05-03"), None, T_("1990-01-02"), T_("1993-05-03"))],
                     columns=["id", "alta", "baja", "ticker", "ticker_desde", "ticker_hasta"])
    d.to_parquet(tmp_path / "miembros.parquet")
    monkeypatch.setattr(sp, "ruta", lambda t: tmp_path / f"{t}.parquet")
    monkeypatch.setattr(sp, "activa", lambda: True)
    assert all(map(sp.es_codigo, sp.tramos_en("1992-06-30")["clave"]))
    assert sorted(t for t in sp.tramos_en("1996-01-02")["clave"] if not sp.es_codigo(t)) == ["AAA"]
    assert sp.identificar("AAA", "1992-06-30") == sp.codigo("M1")               # quien lo pregunta, lo encuentra


# --- Acciones que no se podían comprar ------------------------------------------------------------
def _hundida(precio_final: float, volumen: float = 1e6) -> pd.DataFrame:
    """Cae a ``precio_final`` el 2025-03-12 y desde abril, el día 11 de los meses pares se multiplica por
    diez y el de los impares vuelve a caer: rebalancear a primeros de mes compra abajo y vende arriba."""
    d = _serie("AAA", "igual").reset_index(drop=True)
    dias = pd.DatetimeIndex(d["sesion"])
    c = np.where(dias < T("2025-03-12"), 50.0, np.where((dias.month > 3) & ((dias.month % 2 == 0) == (dias.day > 10)), 10 * precio_final, precio_final))
    return pd.DataFrame({"sesion": dias, "close": c, "volume": volumen})


@pytest.mark.parametrize(("precio", "volumen"), [(0.01, 1e6), (2.0, 100.0)])
def test_las_acciones_de_centimos_no_se_recompran(igual, monkeypatch, precio, volumen) -> None:
    h, real = _hundida(precio, volumen), sp.leer_empresa

    def leer(id_, fecha, ticker=None):
        d = real(id_, fecha, ticker)
        if id_ != sp.identificar("AAA", fecha):
            return d
        x = h.set_index("sesion").reindex(d["sesion"])
        if volumen < 1e3:
            x.loc[x.index < T("2025-03-12"), "volume"] = 1e6
        for col in ("open", "high", "low", "close"):
            d[col] = x["close"].to_numpy()
        return d.assign(volume=x["volume"].to_numpy(), split=1.0, dividendo=0.0)
    monkeypatch.setattr(sp, "leer_empresa", leer)
    s = invocar("simular_cartera", {"pesos": {"AAA": 50, "BBB": 50}, "rebalanceo": "mensual", "desde": "2024-06-03",
                                    "broker": "sin_costes"}, fecha=F)
    assert s.simulada and s.cartera.rentabilidad_acumulada < 100
    assert any(a.startswith("a menos de 1 USD") and "AAA (" in a for a in s.avisos)
    monkeypatch.setattr("herramientas.mercado._no_operable", lambda d, f: False)      # sin la regla, una fortuna
    sin = invocar("simular_cartera", {"pesos": {"AAA": 50, "BBB": 50}, "rebalanceo": "mensual", "desde": "2024-06-03",
                                      "broker": "sin_costes"}, fecha=F)
    assert sin.cartera.rentabilidad_acumulada > 1000


def test_no_operable_solo_mira_lo_publicado() -> None:
    from herramientas.mercado import _no_operable
    d = _hundida(0.01).assign(fecha_publicacion=lambda x: x["sesion"])
    assert not _no_operable(d, T("2025-02-28")) and _no_operable(d, T("2025-03-12"))
    assert _no_operable(d[d["sesion"] <= T("2025-01-10")], T("2025-01-20"))      # suspendida


def test_accion_parada_se_avisa(igual) -> None:
    fin = _serie("CCCQ-202512", "igual")["sesion"].max()
    s = invocar("get_riesgo", {"tickers": [CCC], "indice": None}, fecha=(fin + pd.Timedelta(days=10)).date())
    assert any(a.startswith("sin cotizar desde hace más de 7 días") and CCC in a for a in s.avisos)


# --- Fuente de reserva, copia del repo y S3 -----------------------------------------------------
def test_sin_tablas_se_avisa(igual, monkeypatch) -> None:
    def avisos(tool="get_constituyentes"):
        return invocar(tool, {"indice": "sp500"} if tool != "comparar_acciones" else {}, fecha=F).avisos
    assert not any("RESERVA" in a for a in avisos())
    monkeypatch.setattr(sp, "TABLAS_TOOLS", ("miembros", "falta"))
    for tool in ("get_constituyentes", "get_amplitud", "comparar_acciones"):
        assert any("RESERVA" in a for a in avisos(tool))
    s = invocar("get_precios", {"tickers": [CCC]}, fecha=F)
    assert not s.tickers[0].encontrado and any(sp.ORDEN_BAJAR in a for a in s.avisos)
    for tool, args in (("get_precios", {"tickers": ["AAA", "SPY"]}), ("get_riesgo", {"tickers": ["AAA"]}),
                       ("get_correlaciones", {"tickers": ["AAA", "BBB"]}), ("get_momentum", {"tickers": ["AAA", "SPY"]}),
                       ("simular_cartera", {"pesos": {"AAA": 100}})):
        a = [x for x in invocar(tool, args, fecha=F).avisos if "RESERVA" in x]
        assert len(a) == 1 and "AAA" in a[0] and "SPY" not in a[0], tool
    assert not any("RESERVA" in a for a in invocar("get_precios", {"tickers": ["SPY", "^VIX"]}, fecha=F).avisos)
    monkeypatch.setenv(sp.VARIABLE_FUENTE, "fja")                               # pedida a propósito: sin aviso
    assert not any("RESERVA" in a for a in avisos())


def test_regla_de_miembros_con_precio(igual) -> None:
    con, sin, aviso = supervivencia.miembros_con_precio(F)
    assert set(con) == {"AAA", "BBB", "EEE", CCC} and sin == [] and aviso.startswith("0 de 4")


def test_la_copia_por_anios_da_las_mismas_tablas(igual, monkeypatch, tmp_path) -> None:
    antes = {t: pd.read_parquet(sp.ruta(t)) for t in sp.TABLAS}
    sp.exportar(igual / "origen.parquet", tmp_path / "copia")
    shutil.copytree(igual, tmp_path / "otro", ignore=shutil.ignore_patterns(sp.CARPETA, "origen.parquet"))
    _apuntar(monkeypatch, tmp_path / "otro")
    sp.construir(tmp_path / "copia")
    for t, d in antes.items():
        pd.testing.assert_frame_equal(pd.read_parquet(sp.ruta(t)).drop(columns="descargado", errors="ignore"),
                                      d.drop(columns="descargado", errors="ignore"))


def test_bajar_verifica_e_instala(igual, monkeypatch, tmp_path) -> None:
    nube_ = {f"v1/{f}": (sp.carpeta() / f).read_bytes() for f in sp500_nube.FICHEROS}
    m_ = json.dumps({"version": "v1", "ficheros": [{"ruta": k[3:], "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                                                  for k, b in nube_.items()]}).encode()
    nube_ |= {"v1/version.json": m_, "vigente.json": json.dumps(
        {"version": "v1", "manifiesto_sha256": hashlib.sha256(m_).hexdigest()}).encode()}

    def aws(args, perfil):
        datos = nube_[args[0].removeprefix(sp500_nube.URL + "/")]
        if args[1] == "-":
            return datos
        Path(args[1]).write_bytes(datos)
        return b""
    monkeypatch.setattr(sp500_nube.nube_bajar, "_aws", aws)
    sp500_nube.bajar(tmp_path, None, "x")
    sp500_nube.comprobar(tmp_path)
    assert not (tmp_path / ".nueva").exists()
    nube_["v1/precios.parquet"] = b"roto"
    (tmp_path / "precios.parquet").write_bytes(b"otro")
    with pytest.raises(sp500_nube.ErrorBajada, match="no se ha instalado"):
        sp500_nube.bajar(tmp_path, None, "x")
    assert (tmp_path / "precios.parquet").read_bytes() == b"otro"
    with pytest.raises(sp500_nube.ErrorBajada, match="no coinciden"):
        sp500_nube.comprobar(tmp_path)


def test_bajar_no_instala_restos_de_una_bajada_cortada(igual, monkeypatch, tmp_path) -> None:
    nube_ = {f"v1/{f}": (sp.carpeta() / f).read_bytes() for f in sp500_nube.FICHEROS}
    m_ = json.dumps({"version": "v1", "ficheros": [{"ruta": k[3:], "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                                                  for k, b in nube_.items()]}).encode()
    nube_ |= {"v1/version.json": m_, "vigente.json": json.dumps(
        {"version": "v1", "manifiesto_sha256": hashlib.sha256(m_).hexdigest()}).encode()}

    def aws(args, perfil):
        datos = nube_[args[0].removeprefix(sp500_nube.URL + "/")]
        return datos if args[1] == "-" else Path(args[1]).write_bytes(datos) and b""
    monkeypatch.setattr(sp500_nube.nube_bajar, "_aws", aws)
    (tmp_path / ".nueva").mkdir()
    (tmp_path / ".nueva" / "miembros.parquet").write_bytes(b"viejo")
    (tmp_path / "miembros.parquet").write_bytes(nube_["v1/miembros.parquet"])     # la instalada ya es la buena
    sp500_nube.bajar(tmp_path, None, "x")
    sp500_nube.comprobar(tmp_path)


def test_subir_cortada_antes_del_puntero_no_dice_que_todo_va_bien(igual, monkeypatch, capsys) -> None:
    s3: dict[str, bytes] = {}
    n = sp500_nube.nube

    def subir_json(d, clave, perfil):
        s3[clave] = json.dumps(d).encode()
        return hashlib.sha256(s3[clave]).hexdigest()
    monkeypatch.setattr(n, "listar", lambda pre, perfil: {k: 1 for k in s3 if k.startswith(pre)})
    monkeypatch.setattr(n, "_pendientes", lambda fs, pre, perfil: [k for k in fs if f"{pre}/{k}" not in s3])
    monkeypatch.setattr(n, "subir", lambda fs, pre, faltan, raiz, perfil: s3.update(
        {f"{pre}/{k}": fs[k].read_bytes() for k in faltan}))
    monkeypatch.setattr(n, "_subir_json", subir_json)
    monkeypatch.setattr(sp500_nube.nube_bajar, "_aws",
                        lambda a, perfil: s3[a[0].removeprefix(f"s3://{n.BUCKET}/")])
    clave = f"{sp500_nube.PREFIJO}/vigente.json"

    def vigente():
        return json.loads(s3[clave])["version"]
    raiz = sp.carpeta()
    assert sp500_nube.subir(raiz, "v1", None, None, True) == 0 and vigente() == "v1"
    puntero = s3[clave]
    assert sp500_nube.subir(raiz, "v2", None, None, True) == 0 and vigente() == "v2"
    s3[clave] = puntero                                                          # v2 se cortó antes del puntero
    capsys.readouterr()
    assert sp500_nube.subir(raiz, "v2", None, None, True) == 1 and vigente() == "v1"
    assert "la vigente es v1" in capsys.readouterr().out
    assert sp500_nube.subir(raiz, "v2", None, None, True, hacer_vigente=True) == 0 and vigente() == "v2"
    assert json.loads(s3[clave])["manifiesto_sha256"] == hashlib.sha256(
        s3[f"{sp500_nube.PREFIJO}/v2/version.json"]).hexdigest()
    del s3[clave]                                                                # se cortó la primera subida
    assert sp500_nube.subir(raiz, "v1", None, None, True) == 1 and clave not in s3
