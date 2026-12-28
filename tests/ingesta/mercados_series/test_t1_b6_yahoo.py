"""Tests del bloque 6 (Yahoo): ``proveedores.yahoo`` y ``calidad``.

Sin red: una vista SINTÉTICA con el formato real de yfinance (``auto_adjust=False, actions=True``:
índice con el huso de la bolsa, ``Open/High/Low/Close/Adj Close/Volume/Dividends/Stock Splits``)
recortada alrededor del split 4:1 de AAPL de 2020-08-31 y del dividendo de 2020-08-07, generada con
``sinteticos.vista_yahoo_hoy`` a partir de precios as-traded conocidos. Comprueban que se deshace el
split (cierre 499,23 y dividendo 0,82), que ``ajustar_a_fecha(hoy)`` reproduce ``Adj Close``, el
descarte de la vela incompleta, los dividendos en GBP de un valor en GBp, los eventos en días sin
precio, el mapa de mercados, la verificación del inicio y los controles de calidad. El
``@pytest.mark.live`` contrasta AAPL y NVDA reales (``INGESTA_LIVE=1``).
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ingesta.mercados_series import calidad, sinteticos, timegate, visibilidad
from ingesta.mercados_series.contrato import COLUMNAS_PRECIOS, validar_precios
from ingesta.mercados_series.proveedores import ProveedorPrecios
from ingesta.mercados_series.proveedores import yahoo as y

META_AAPL = {"currency": "USD", "exchangeName": "NMS", "instrumentType": "EQUITY",
             "exchangeTimezoneName": "America/New_York", "firstTradeDate": 345479400}
DESCARGA = pd.Timestamp("2026-10-13 12:00", tz="UTC")


def _as_traded() -> pd.DataFrame:
    """As-traded sintético tipo AAPL: 2020-08-03 a 2020-09-04 con split 4:1 el 31-08 y dividendo 0,82."""
    sesiones = pd.bdate_range("2020-08-03", "2020-09-04")
    n = len(sesiones)
    close = np.linspace(435.0, 499.23, n)
    i_split = list(sesiones).index(pd.Timestamp("2020-08-31"))
    close[i_split:] = close[i_split:] / 4.0 + 5.0
    close[list(sesiones).index(pd.Timestamp("2020-08-28"))] = 499.23
    p = pd.DataFrame({"ticker": "AAPL", "sesion": sesiones, "open": close * 0.99, "high": close * 1.01,
                      "low": close * 0.98, "close": close, "volume": 3.0e7, "dividendo": 0.0, "split": 1.0})
    p.loc[p["sesion"] == "2020-08-07", "dividendo"] = 0.82
    p.loc[i_split, "split"] = 4.0
    return p


def _vista(p: pd.DataFrame, huso: str = "America/New_York") -> pd.DataFrame:
    v = sinteticos.vista_yahoo_hoy(p)
    v.index = pd.DatetimeIndex(v.index).tz_localize(huso)
    return v[["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]]


def _contrato(v, meta=META_AAPL, ticker="AAPL", descargado=DESCARGA):
    tabla, info = y.a_contrato(v, meta, ticker, descargado)
    return validar_precios(tabla), info


def test_deshace_split_y_dividendo():
    p = _as_traded()
    tabla, info = _contrato(_vista(p))
    assert list(tabla.columns) == list(COLUMNAS_PRECIOS)
    t = tabla.set_index("sesion")
    assert t.loc["2020-08-28", "close"] == pytest.approx(499.23, rel=1e-9)
    assert t.loc["2020-08-07", "dividendo"] == pytest.approx(0.82, rel=1e-9)
    assert t.loc["2020-08-31", "split"] == 4.0
    np.testing.assert_allclose(tabla["volume"], 3.0e7)
    assert info["mercado"] == "XNAS" and info["splits"] == 1 and info["dividendos"] == 1
    assert not any("adj" in c.lower() for c in tabla.columns)


def test_ajustar_a_fecha_hoy_reproduce_adj_close():
    p = _as_traded()
    v = _vista(p)
    tabla, _ = _contrato(v)
    aj = timegate.ajustar_a_fecha(tabla, "2026-10-13")
    np.testing.assert_allclose(aj["close_aj_total"].to_numpy(), v["Adj Close"].to_numpy(), rtol=1e-12)
    np.testing.assert_allclose(aj["close_aj_splits"].to_numpy(), v["Close"].to_numpy(), rtol=1e-12)


def test_visibilidad_y_vela_incompleta():
    p = _as_traded()
    # Descarga a las 15:00 NY del 2020-09-04: la vela de ese día está en curso y se descarta.
    tabla, info = _contrato(_vista(p), descargado=pd.Timestamp("2020-09-04 19:00", tz="UTC"))
    assert tabla["sesion"].max() == pd.Timestamp("2020-09-03")
    assert info["velas_incompletas"] == 1
    # XNAS 16:00 + 30 min = 16:30 NY: visible en la decisión del mismo día.
    assert (tabla["fecha_publicacion"] == tabla["sesion"]).all()


def test_dividendo_en_unidad_de_valor_en_peniques():
    p = _as_traded().assign(ticker="VOD.L")
    p.loc[p["sesion"] == "2020-08-07", "dividendo"] = 0.045   # GBP sobre un cierre en peniques
    meta = {"currency": "GBp", "exchangeName": "LSE", "instrumentType": "EQUITY",
            "exchangeTimezoneName": "Europe/London"}
    tabla, info = _contrato(_vista(p, "Europe/London"), meta=meta, ticker="VOD.L")
    assert tabla.set_index("sesion").loc["2020-08-07", "dividendo"] == pytest.approx(4.5)
    assert tabla["divisa"].iloc[0] == "GBp" and info["mercado"] == "XLON"
    assert any("×100" in n for n in info["notas"])


def test_evento_en_dia_sin_precio_pasa_a_la_sesion_siguiente():
    v = _vista(_as_traded())
    extra = pd.DataFrame({c: [np.nan] for c in v.columns}, index=pd.DatetimeIndex(
        [pd.Timestamp("2020-08-08", tz="America/New_York")]))
    extra["Dividends"], extra["Stock Splits"] = 0.1, 0.0
    v = pd.concat([v, extra]).sort_index()
    tabla, info = _contrato(v)
    assert tabla.set_index("sesion").loc["2020-08-10", "dividendo"] == pytest.approx(0.1 * 4)
    assert pd.Timestamp("2020-08-08") not in set(tabla["sesion"])
    assert any("movidos" in n for n in info["notas"])


def test_contra_split_y_split_fraccionario_anotados():
    p = _as_traded()
    p.loc[p["sesion"] == "2020-08-31", "split"] = 0.875
    p.loc[p["sesion"] == "2020-08-14", "split"] = 1.05
    _, info = _contrato(_vista(p))
    assert any("contra-splits" in n for n in info["notas"])
    assert any("fraccionarios" in n for n in info["notas"])


@pytest.mark.parametrize("ticker,meta,esperado", [
    ("SPY", {"exchangeName": "PCX"}, "ARCX"),
    ("^VIX", {"exchangeName": "CBO"}, "CBOE_IDX"),
    ("ES=F", {"exchangeName": "CME"}, "CME"),
    ("EURUSD=X", {"exchangeName": "CCY"}, "FX_YAHOO"),
    ("VBMFX", {"exchangeName": "NAS", "instrumentType": "MUTUALFUND"}, "NAV_US"),
    ("^STOXX50E", {"exchangeName": "ZRH"}, "STOXX_IDX"),
    ("XYZ.XX", {"exchangeName": "???", "exchangeTimezoneName": "Asia/Tokyo"}, "XTKS"),
])
def test_mercado_de(ticker, meta, esperado):
    assert y.mercado_de(ticker, meta) == esperado
    assert esperado in visibilidad.cargar_mercados()


def test_mercado_desconocido_lanza():
    with pytest.raises(KeyError):
        y.mercado_de("X", {"exchangeName": "???", "exchangeTimezoneName": "Mars/Base"})


def test_inicio_recortado_reintenta_con_start(monkeypatch):
    v = _vista(_as_traded())
    llamadas = []

    def falso(ticker, **kw):
        llamadas.append(kw)
        meta = dict(META_AAPL, firstTradeDate=int(pd.Timestamp("2020-08-03").timestamp()))
        return (v.iloc[10:] if "period" in kw else v), meta

    monkeypatch.setattr(y, "_history", falso)
    monkeypatch.setattr(y, "HOLGURA_INICIO", pd.Timedelta(days=5))
    vista, _, avisos = y.descargar_vista("AAPL")
    assert llamadas[1] == {"start": "2020-08-03"}
    assert vista.index.min().tz_localize(None) == pd.Timestamp("2020-08-03")
    assert avisos and "reintento" in avisos[0]


def test_inicio_que_sigue_recortado_se_avisa(monkeypatch):
    v = _vista(_as_traded())
    meta = dict(META_AAPL, firstTradeDate=int(pd.Timestamp("2019-01-02").timestamp()))
    monkeypatch.setattr(y, "_history", lambda ticker, **kw: (v, meta))
    _, _, avisos = y.descargar_vista("AAPL")
    assert any("recortada" in a for a in avisos)


def test_calidad():
    p = _as_traded()
    p.loc[p["sesion"] == "2020-08-12", "close"] *= 2.0          # salto sin split
    p.loc[p["sesion"] == "2020-08-13", "close"] = p.loc[p["sesion"] == "2020-08-12", "close"].iloc[0]
    p.loc[p["sesion"] == "2020-08-17", "volume"] = 0.0
    p.loc[p["sesion"] == "2020-08-19", "dividendo"] = 200.0
    inc = calidad.incidencias_precios(p)
    tipos = set(zip(inc["sesion"].dt.strftime("%Y-%m-%d"), inc["tipo"]))
    assert ("2020-08-12", "salto") in tipos and ("2020-08-13", "cierre_repetido") in tipos
    assert ("2020-08-17", "volumen_cero") in tipos and ("2020-08-19", "dividendo_alto") in tipos
    assert ("2020-08-31", "salto") not in tipos                 # el split no cuenta como salto
    assert calidad.incidencias_precios(p, {"AAPL": "INDEX"}).query("tipo == 'volumen_cero'").empty
    res = calidad.resumen_calidad(p)
    assert res.loc["AAPL", "sesiones"] == len(p)


def test_interfaz_y_nucleo():
    assert isinstance(y.ProveedorYahoo(), ProveedorPrecios)
    assert len(y.ETF_PROPUESTA) == 42 and len(set(y.NUCLEO)) == len(y.NUCLEO)


@pytest.mark.live
def test_live_aapl_nvda_y_adj_close():
    if os.environ.get("INGESTA_LIVE") != "1":
        pytest.skip("INGESTA_LIVE=1 para tocar la red")
    aapl, _ = y.descargar("AAPL")
    a = aapl.set_index("sesion")
    assert a.loc["2020-08-28", "close"] == pytest.approx(499.23, abs=0.01)
    assert a.loc["2020-08-07", "dividendo"] == pytest.approx(0.82, abs=1e-6)
    nvda, _ = y.descargar("NVDA")
    assert nvda.set_index("sesion").loc["2024-06-07", "close"] == pytest.approx(1208.88, abs=0.01)
    # Adj Close de Yahoo leído al vuelo (nunca se guarda) frente al ajuste causal con fecha = hoy.
    vista, _, _ = y.descargar_vista("AAPL")
    adj = vista["Adj Close"].set_axis(pd.DatetimeIndex(vista.index).tz_localize(None).normalize())
    aj = timegate.ajustar_a_fecha(aapl, pd.Timestamp.now(tz="America/New_York").date())
    comun = aj.set_index("sesion")["close_aj_total"].loc[lambda s: s.index >= "2000-01-01"]
    rel = (comun / adj.reindex(comun.index) - 1.0).abs().dropna()
    assert len(rel) > 6000
    assert rel.median() < 1e-4 and rel.max() < 5e-3


def test_t3b_respetar_mercado_guardado_mismo_cierre() -> None:
    """Paso 3b: si Yahoo cambia de bolsa con el mismo cierre, se conserva el mercado guardado."""
    import pandas as pd

    from ingesta.mercados_series.proveedores.yahoo import respetar_mercado_guardado

    ses = pd.Series(pd.to_datetime(["2026-03-06", "2026-03-09", "2026-11-18"]))
    nuevo = pd.DataFrame({"ticker": "HLT", "sesion": ses, "mercado": "XNAS", "split": 1.0})
    guardado = pd.DataFrame({"ticker": "HLT", "sesion": ses[:1], "mercado": "XNYS", "split": 1.0})
    out, aviso = respetar_mercado_guardado(nuevo, guardado, declarados={})
    assert (out["mercado"] == "XNYS").all() and aviso
    # Declarado en el universo: manda lo declarado, no se toca.
    out2, aviso2 = respetar_mercado_guardado(nuevo, guardado, declarados={"HLT": "XNAS"})
    assert (out2["mercado"] == "XNAS").all() and aviso2 is None
    # Cierre distinto (Londres): no se toca.
    out3, aviso3 = respetar_mercado_guardado(nuevo, guardado.assign(mercado="XLON"), declarados={})
    assert (out3["mercado"] == "XNAS").all() and aviso3 is None


def test_t3b_lote_registra_el_mercado_guardado(tmp_path, monkeypatch) -> None:
    """Paso 3b: con ``respetar_mercado_guardado`` el registro del lote dice el mercado que se guarda (HLT: XNYS,
    no el XNAS de la descarga), y la última fila de cada ticker manda (``reanudar=False`` corrige un error)."""
    ses = pd.Series(pd.to_datetime(["2026-03-06", "2026-11-18"]))
    nuevo = pd.DataFrame({"ticker": "HLT", "sesion": ses, "mercado": "XNAS", "split": 1.0})
    guardado = pd.DataFrame({"ticker": "HLT", "sesion": ses[:1], "mercado": "XNYS", "split": 1.0})
    monkeypatch.setattr(y, "_ruta_registro", lambda etiqueta: tmp_path / f"yahoo_{etiqueta}.jsonl")
    monkeypatch.setattr(y, "descargar", lambda tk: (nuevo, {"ticker": tk, "mercado": "XNAS", "avisos": []}))
    monkeypatch.setattr(y, "mercados_declarados", lambda: {})
    monkeypatch.setattr(y.almacen, "ruta_precios", lambda prov, tk: tmp_path)   # existe
    monkeypatch.setattr(y.almacen, "leer_precios", lambda tk, prov: guardado)
    (tmp_path / "yahoo_3b1.jsonl").write_text('{"ticker": "HLT", "estado": "error", "descargado": "x"}\n',
                                               encoding="utf-8")
    reg = y.descargar_lote(["HLT"], etiqueta="3b1", reanudar=False, escribir=False, ritmo=1000.0)
    fila = reg.set_index("ticker").loc["HLT"]
    assert fila["estado"] == "ok" and fila["mercado"] == "XNYS" and "sustituido" in fila["avisos"][0]
    assert len(y.leer_registro("3b1")) == 2


@pytest.mark.parametrize("ex", ["NYS", "TEX", "PNK", "OQB", "OQX", "OID"])
def test_t3b2_exchange_de_eeuu_sin_respaldo_por_huso(ex, caplog) -> None:
    """3b-2: los exchangeName de EE. UU. que en el 3b-1 caían al huso (^NYA, NYSE Texas y OTC) van a XNYS por el
    mapa, sin el aviso «sin mapa», y con el mismo cierre que daba el huso (nada guardado cambia)."""
    meta = {"exchangeName": ex, "exchangeTimezoneName": "America/New_York"}
    with caplog.at_level("WARNING"):
        assert y.mercado_de("ZZZZ", meta) == "XNYS" == y.MAPA_HUSO["America/New_York"]
    assert "sin mapa" not in caplog.text


def test_t3b2_lotes_en_la_ficha() -> None:
    """Los lotes del 3b-2 entran en la ficha yahoo, cada uno con su lista y su cobertura."""
    for lote in ("3b2_universo", "3b2_ampliado"):
        assert y.LOTES_FICHA[lote] == f"logs/tickers_{lote}.csv"
        assert y.fichero_cobertura(lote) == f"yahoo_{lote}_cobertura.csv"


def test_t3b_cobertura_de_cada_lote_en_su_fichero() -> None:
    """La cobertura del refresco 3b-1 no pisa la del nivel ampliado."""
    assert y.fichero_cobertura("ampliado") == "yahoo_ampliado_cobertura.csv"
    assert y.fichero_cobertura("3b1") == "yahoo_3b1_cobertura.csv"


def test_baja_con_la_historia_borrada_no_deja_velas_sueltas(tmp_path, monkeypatch) -> None:
    """AES, 2026-12-28: Yahoo solo da la última vela; lo guardado sigue igual y queda el aviso."""
    from ingesta.mercados_series.proveedores import yahoo as y

    def velas(*dias: str) -> pd.DataFrame:
        return pd.DataFrame({"ticker": "AES", "sesion": pd.to_datetime(list(dias)), "mercado": "XNYS",
                             "split": 1.0})
    guardado = velas("2026-11-17", "2026-11-18")
    assert y.sin_enlazar(velas("2026-11-18", "2026-12-04"), guardado) is None        # enlaza
    assert y.sin_enlazar(velas("2026-11-25"), guardado) is None                      # hueco corto: lo rellena el curado
    assert y.sin_enlazar(velas("2026-12-04"), guardado.iloc[:0]) is None
    fichero = tmp_path / "AES.parquet"
    fichero.touch()
    monkeypatch.setattr(y, "_ruta_registro", lambda _e: tmp_path / "r.jsonl")
    monkeypatch.setattr(y, "descargar", lambda _tk: (velas("2026-12-04"), {}))
    monkeypatch.setattr(y.almacen, "ruta_precios", lambda *_a: fichero)
    monkeypatch.setattr(y.almacen, "leer_precios", lambda *_a: guardado)
    monkeypatch.setattr(y.almacen, "escribir_precios", lambda *_a, **_k: pytest.fail("no se escribe"))
    (fila,) = y.descargar_lote(["AES"], etiqueta="x", reanudar=False, ritmo=1000.0).itertuples()
    assert fila.estado == "ok" and y.AVISO_SIN_ENLAZAR in fila.avisos[0]


def _tabla_split(cierres, splits, volumen=100.0):
    ses = pd.DatetimeIndex(list(cierres))
    c = np.array(list(cierres.values()), dtype=float)
    return pd.DataFrame({"ticker": "X", "sesion": ses, "open": c, "high": c, "low": c, "close": c, "volume": volumen,
                         "dividendo": 0.0, "split": [splits.get(str(f.date()), 1.0) for f in ses]})


def test_split_que_yahoo_no_aplica_a_sus_precios():
    """IP 2026-12-07 e IB01.L 2021-07-26: la descarga deshecha multiplica toda la historia por un ajuste que no existía."""
    guardado = _tabla_split({"2026-11-17": 32.0, "2026-11-18": 32.5}, {})
    f = pd.Timestamp("2026-12-07")
    reales = {"2026-11-17": 32.0, "2026-11-18": 32.5, "2026-12-04": 32.73, "2026-12-07": 32.05}
    mala = _tabla_split({k: v * (1.118 if k < "2026-12-07" else 1.0) for k, v in reales.items()}, {"2026-12-07": 1.118})
    ok, aviso = y.sin_ajuste_fantasma(mala, guardado, {f: 1.118})
    assert np.allclose(ok["close"], list(reales.values())) and "confirmado" in aviso
    assert ok["split"].tolist() == [1.0, 1.0, 1.0, 1.118]                 # el evento, en su fecha y no antes
    assert ok["volume"].tolist() == pytest.approx([111.8, 111.8, 111.8, 100.0])
    for conf in (None, {f: 1.2}, {pd.Timestamp("2026-12-08"): 1.118}):    # sin confirmar: intacta, y el almacén la rechaza
        igual, aviso = y.sin_ajuste_fantasma(mala, guardado, conf)
        assert aviso is None and igual is mala

    # un split bien aplicado por Yahoo no se toca, ni un cambio de historia sin evento (000120.KS antes de su aviso)
    buena = _tabla_split(reales, {"2026-12-07": 1.118})
    assert y.sin_ajuste_fantasma(buena, guardado, {f: 1.118})[0] is buena
    movida = _tabla_split({k: v * 0.946 for k, v in reales.items()}, {})
    assert y.sin_ajuste_fantasma(movida, guardado)[0] is movida

    # evento falso en una sesión ya guardada sin split: se ignora, sin necesidad de confirmarlo
    g2 = _tabla_split({"2021-07-23": 102.0, "2021-07-26": 102.1}, {})
    falsa = _tabla_split({"2021-07-23": 102.0 * 0.05, "2021-07-26": 102.1, "2021-07-27": 102.2}, {"2021-07-26": 0.05})
    ok, aviso = y.sin_ajuste_fantasma(falsa, g2)
    assert np.allclose(ok["close"], [102.0, 102.1, 102.2]) and (ok["split"] == 1.0).all() and "ignorado" in aviso
    # si además cambia una vela guardada, no se arregla nada
    falsa.loc[1, "close"] = 103.0
    assert y.sin_ajuste_fantasma(falsa, g2)[1] is None

    # split bien aplicado con el factor redondeado (000120.KS): lo guardado manda; sin evento nuevo no se admite nada
    casi = buena.assign(**{c: buena[c] * np.where(buena["sesion"] < f, 1 + 3e-7, 1.0) for c in ("open", "high", "low", "close")})
    ok, aviso = y.sin_ajuste_fantasma(casi, guardado)
    assert ok["close"].tolist()[:2] == [32.0, 32.5] and ok["split"].iloc[-1] == 1.118 and "redondeo" in aviso
    assert y.sin_ajuste_fantasma(casi.assign(split=1.0), guardado)[1] is None
    lejos = buena.assign(close=buena["close"] * np.where(buena["sesion"] < f, 1 + 3e-6, 1.0))
    assert y.sin_ajuste_fantasma(lejos, guardado)[1] is None


def test_evento_falso_aplicado_o_no_por_yahoo():
    """IB01.L: Yahoo dio primero el split de 2021 sin aplicarlo y luego lo aplicó a sus precios. Se ignora igual."""
    g = _tabla_split({"2021-07-23": 102.0, "2021-07-26": 102.1}, {})
    aplicada = _tabla_split({"2021-07-23": 102.0, "2021-07-26": 102.1, "2021-07-27": 102.2}, {"2021-07-26": 0.05})
    ok, aviso = y.sin_ajuste_fantasma(aplicada, g)
    assert ok["close"].tolist() == [102.0, 102.1, 102.2] and (ok["split"] == 1.0).all() and "ignorado" in aviso
    # con un salto de precio como el del split, el que falta es el nuestro: no se toca y el almacén lo rechaza
    g2 = _tabla_split({"2021-07-23": 100.0, "2021-07-26": 50.0}, {})
    real = _tabla_split({"2021-07-23": 100.0, "2021-07-26": 50.0}, {"2021-07-26": 2.0})
    assert y.sin_ajuste_fantasma(real, g2) == (real, None)
    chico = _tabla_split({"2021-07-23": 102.0, "2021-07-26": 102.1}, {"2021-07-26": 1.05})      # no se distingue de un día normal
    assert y.sin_ajuste_fantasma(chico, g)[1] is None


@pytest.mark.parametrize("caso", ["sin aplicar (IP)", "redondeo (000120.KS)"])
def test_dos_pasadas_seguidas_con_el_split_ya_guardado(tmp_path, caso):
    """El split entra en una pasada y en las siguientes Yahoo sigue igual: el valor no se queda parado."""
    from ingesta.mercados_series import almacen
    f = pd.Timestamp("2026-12-07")
    reales = {"2026-11-17": 32.0, "2026-11-18": 32.5, "2026-12-04": 32.73, "2026-12-07": 32.05, "2026-12-08": 32.1,
              "2026-12-28": 33.0}
    mal = 1.118 if "IP" in caso else 1 + 3e-7
    def descarga(hasta):
        d = _tabla_split({k: v * (mal if k < "2026-12-07" else 1.0) for k, v in reales.items() if k <= hasta},
                         {"2026-12-07": 1.118} if hasta >= "2026-12-07" else {})
        return d
    guardado = _tabla_split({k: v for k, v in reales.items() if k <= "2026-11-18"}, {})
    ohlc = ["open", "high", "low", "close"]
    for hasta in ("2026-12-07", "2026-12-08", "2026-12-28", "2026-12-28"):
        d, aviso = y.sin_ajuste_fantasma(descarga(hasta), guardado, {f: 1.118})
        assert aviso and d["split"].tolist() == [1.118 if s == f else 1.0 for s in d["sesion"]]
        comunes = d["sesion"].isin(guardado["sesion"])
        assert np.allclose(d.loc[comunes, [*ohlc, "split"]], guardado[[*ohlc, "split"]], rtol=almacen.TOLERANCIA_PRECIOS, atol=0)
        assert np.allclose(d["close"], [v for k, v in reales.items() if k <= hasta], rtol=1e-6)
        guardado = d
    # ya guardado, no hace falta que siga confirmado; y un cambio de verdad en una vela se sigue rechazando
    assert y.sin_ajuste_fantasma(descarga("2026-12-28"), guardado)[1]
    roto = descarga("2026-12-28")
    roto.loc[1, "close"] *= 1.01
    assert y.sin_ajuste_fantasma(roto, guardado, {f: 1.118})[1] is None


def test_redondeo_solo_con_un_split_en_la_descarga():
    g = _tabla_split({"2026-11-17": 32.0, "2026-11-18": 32.5}, {})
    d = _tabla_split({"2026-11-17": 32.0 * (1 + 3e-7), "2026-11-18": 32.5, "2026-12-07": 33.0}, {})
    assert y.sin_ajuste_fantasma(d, g) == (d, None)
    # ni después del último split: ahí no hay ningún factor que redondear
    g = _tabla_split({"2026-11-17": 32.0, "2026-11-18": 16.0, "2026-11-19": 16.1}, {"2026-11-18": 2.0})
    d = _tabla_split({"2026-11-17": 32.0, "2026-11-18": 16.0, "2026-11-19": 16.1 * (1 + 3e-7)}, {"2026-11-18": 2.0})
    assert y.sin_ajuste_fantasma(d, g)[1] is None


def test_eventos_confirmados_llevan_fuente():
    import yaml
    d = yaml.safe_load((Path(y.__file__).parents[1] / "config" / "eventos_confirmados.yaml").read_text(encoding="utf-8"))
    assert all(e["fuente"].startswith("https://") and e["motivo"] and e["factor"] > 0 for ev in d.values() for e in ev)
    assert y.eventos_confirmados()["IP"] == {pd.Timestamp("2026-12-07"): 1.118}
