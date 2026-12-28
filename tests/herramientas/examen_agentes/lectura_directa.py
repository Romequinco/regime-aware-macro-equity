"""Lectura directa de los Parquet del corpus para calcular las soluciones del examen.

Camino independiente de las tools: aquí no se importa nada de ``herramientas`` ni de ``ingesta``. Solo pandas y pyarrow
sobre ``INGESTA_CORPUS_DIR`` (solo lectura) y sobre ``results/`` del repo.

Regla única de fecha: una fila cuenta si ``fecha_publicacion <= fecha``; por periodo, la última edición visible.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[3]
CORPUS = Path(os.environ.get("INGESTA_CORPUS_DIR", "D:/tfm_corpus"))
MS = CORPUS / "mercados_series"
SP = CORPUS / "sp500_master"


# --- Series -------------------------------------------------------------------------------------
@lru_cache(maxsize=None)
def crudo(serie: str) -> pd.DataFrame:
    """Todas las ediciones de una serie de la base curada."""
    d = pq.read_table(MS / "series" / "base_curada.parquet", filters=[("serie", "=", serie)],
                      columns=["fecha_referencia", "fecha_publicacion", "vintage", "valor", "unidad"]).to_pandas()
    return d.sort_values(["fecha_publicacion", "vintage", "fecha_referencia"], kind="mergesort").reset_index(drop=True)


def foto(serie: str, fecha: str) -> pd.DataFrame:
    """Lo que se veía de ``serie`` en ``fecha``: una fila por periodo, la última edición publicada, solo con valor."""
    d = crudo(serie)
    d = d[d["fecha_publicacion"] <= pd.Timestamp(fecha)].drop_duplicates("fecha_referencia", keep="last")
    return d[d["valor"].notna()].sort_values("fecha_referencia").reset_index(drop=True)


def serie(id_: str, fecha: str) -> pd.Series:
    d = foto(id_, fecha)
    return pd.Series(d["valor"].to_numpy(), index=pd.DatetimeIndex(d["fecha_referencia"]))


def publicado(id_: str, fecha: str) -> str:
    """Día en que se publicó el último dato visible."""
    return str(foto(id_, fecha)["fecha_publicacion"].iloc[-1].date())


def interanual(s: pd.Series) -> float:
    return 100.0 * (s.iloc[-1] / s[s.index[-1] - pd.DateOffset(years=1)] - 1.0)


def percentil(s: pd.Series) -> float:
    return 100.0 * float((s <= s.iloc[-1]).mean())


def hace(s: pd.Series, meses: int, tolerancia: int = 31) -> float:
    """Último valor de hace ``meses`` meses de calendario."""
    objetivo = s.index[-1] - pd.DateOffset(months=meses)
    previos = s[(s.index <= objetivo) & (s.index >= objetivo - pd.Timedelta(days=tolerancia))]
    return float(previos.iloc[-1])


def proyeccion(id_: str, fecha: str) -> pd.DataFrame:
    """Última edición visible por año proyectado."""
    p = pd.read_parquet(MS / "series" / "proyecciones.parquet")
    p = p[(p["serie"] == id_) & (p["fecha_publicacion"] <= pd.Timestamp(fecha))].sort_values("fecha_publicacion")
    return p.drop_duplicates("fecha_referencia", keep="last").set_index("fecha_referencia")


# --- Precios ------------------------------------------------------------------------------------
@lru_cache(maxsize=None)
def _yahoo(ticker: str) -> pd.DataFrame:
    fichero = "".join(c if c.isalnum() or c in "._-" else f"~{ord(c):02X}" for c in ticker)   # '^' en disco es '~5E'
    return pd.read_parquet(MS / "precios_curados" / "yahoo" / f"{fichero}.parquet").sort_values("sesion")


@lru_cache(maxsize=None)
def _miembros() -> pd.DataFrame:
    return pd.read_parquet(SP / "miembros.parquet")


def miembros(fecha: str) -> pd.DataFrame:
    """Empresas del S&P 500 en ``fecha`` (``id`` y su ticker de ese día)."""
    m, f = _miembros(), pd.Timestamp(fecha)
    m = m[(m["alta"] <= f) & (m["baja"].isna() | (m["baja"] > f))]
    con_ticker = m[(m["ticker_desde"].isna() | (m["ticker_desde"] <= f)) & (m["ticker_hasta"].isna() | (m["ticker_hasta"] > f))]
    return pd.concat([con_ticker, m[~m["id"].isin(con_ticker["id"])]]).drop_duplicates("id")


@lru_cache(maxsize=None)
def _maestro(ids: tuple[str, ...], desde: str, hasta: str) -> pd.DataFrame:
    return pq.read_table(SP / "precios_empresa.parquet", filters=[
        ("ticker", "in", list(ids)), ("sesion", ">=", pd.Timestamp(desde)), ("sesion", "<=", pd.Timestamp(hasta))],
        columns=["ticker", "sesion", "open", "close", "volume", "dividendo", "split", "fecha_publicacion"]).to_pandas()


def cotizado(ticker: str, fecha: str) -> pd.DataFrame:
    """Sesiones publicadas de un ticker de Yahoo, tal como se vieron."""
    d = _yahoo(ticker)
    return d[d["fecha_publicacion"] <= pd.Timestamp(fecha)]


def total(d: pd.DataFrame) -> pd.Series:
    """Índice de rentabilidad total: cada día, (cierre + dividendo) * split / cierre anterior. Acaba en el último cierre."""
    d = d[d["close"] > 0].sort_values("sesion")
    c, div, split = (d[x].to_numpy(float) for x in ("close", "dividendo", "split"))
    split = np.where((split > 0) & np.isfinite(split), split, 1.0)
    r = np.ones(len(d))
    r[1:] = (c[1:] + np.nan_to_num(div[1:])) * split[1:] / c[:-1]
    v = np.cumprod(r)
    return pd.Series(v / v[-1] * c[-1], index=pd.DatetimeIndex(d["sesion"]))


def precio(d: pd.DataFrame) -> pd.Series:
    """Cierre ajustado solo por splits."""
    return total(d.assign(dividendo=0.0))


def tr(ticker: str, fecha: str) -> pd.Series:
    return total(cotizado(ticker, fecha))


def rent(s: pd.Series, meses: int) -> float:
    return 100.0 * (s.iloc[-1] / hace(s, meses) - 1.0)


def momentum(s: pd.Series) -> float:
    return 100.0 * (hace(s, 1) / hace(s, 12) - 1.0)


def ventana(s: pd.Series, meses: int) -> pd.Series:
    """Cierres de los últimos ``meses`` más el anterior al inicio (base de la primera rentabilidad)."""
    inicio = s.index[-1] - pd.DateOffset(months=meses)
    return pd.concat([s[s.index <= inicio].tail(1), s[s.index > inicio]])


def volatilidad(s: pd.Series) -> float:
    return 100.0 * float(np.log(s).diff().dropna().std()) * 252 ** 0.5


def caida(s: pd.Series) -> tuple[float, str, str]:
    """Peor caída en %, con las fechas del máximo y del mínimo."""
    x = s / s.cummax() - 1.0
    fondo = x.idxmin()
    return 100.0 * float(x.min()), str(s[:fondo].idxmax().date()), str(fondo.date())


def pareja(a: pd.Series, b: pd.Series, *, semanal: bool = False) -> pd.DataFrame:
    p = pd.concat([a, b], axis=1, join="inner", keys=["a", "b"]).dropna()
    return (p.groupby(p.index.to_period("W-FRI")).last() if semanal else p).pct_change().dropna()


def correlacion(a: pd.Series, b: pd.Series, meses: int, *, semanal: bool = False, previa: bool = False) -> float:
    fin = min(a.index[-1], b.index[-1])
    if previa:
        fin = fin - pd.DateOffset(months=meses)
    a, b = (ventana_hasta(x, fin, meses) for x in (a, b))
    p = pareja(a, b, semanal=semanal)
    return float(p["a"].corr(p["b"]))


def ventana_hasta(s: pd.Series, fin: pd.Timestamp, meses: int) -> pd.Series:
    s, inicio = s[s.index <= fin], fin - pd.DateOffset(months=meses)
    return pd.concat([s[s.index <= inicio].tail(1), s[s.index > inicio]])


def acciones_sp500(fecha: str) -> dict[str, pd.DataFrame]:
    """Precios vivos de los miembros de ``fecha``: 15 meses hasta ese día, por ticker de entonces."""
    m = miembros(fecha)
    d = _maestro(tuple(m["id"]), str((pd.Timestamp(fecha) - pd.Timedelta(days=470)).date()), fecha)
    d = d[d["fecha_publicacion"] <= pd.Timestamp(fecha)]
    nombre = {i: (t if isinstance(t, str) and t else i) for i, t in zip(m["id"], m["ticker"], strict=True)}
    return {nombre[i]: g.sort_values("sesion") for i, g in d.groupby("ticker")
            if (pd.Timestamp(fecha) - g["sesion"].max()).days <= 7}


# --- Divisas ------------------------------------------------------------------------------------
def por_euro(divisa: str, fecha: str) -> pd.Series:
    """Unidades de ``divisa`` por 1 EUR (fixing del BCE)."""
    return serie(f"ecb:EXR.D.{divisa}.EUR", fecha)


def cruce(base: str, cotizada: str, fecha: str) -> pd.Series:
    """Unidades de ``cotizada`` por 1 ``base``."""
    lados = pd.concat([por_euro(cotizada, fecha) if cotizada != "EUR" else por_euro(base, fecha) * 0 + 1,
                       por_euro(base, fecha) if base != "EUR" else por_euro(cotizada, fecha) * 0 + 1], axis=1, join="inner")
    return (lados.iloc[:, 0] / lados.iloc[:, 1]).dropna()


# --- Cartera ------------------------------------------------------------------------------------
def cartera(pesos: dict[str, float], desde: str, fecha: str, meses_rebalanceo: int | None) -> pd.Series:
    """Valor diario de una cartera sin costes: se decide un fin de mes y se compra en la apertura siguiente.

    La compra a la apertura reparte el valor al cierre de la víspera por (apertura + dividendo) * split / cierre anterior."""
    datos = {t: cotizado(t, fecha).set_index("sesion") for t in pesos}
    cierres = pd.concat({t: tr(t, fecha) for t in pesos}, axis=1, join="inner")
    aperturas = pd.DataFrame({t: cierres[t] * datos[t]["open"] / datos[t]["close"] for t in pesos}).reindex(cierres.index)
    inicio = pd.offsets.BMonthEnd().rollforward(max(pd.Timestamp(desde), *(d.index[0] for d in datos.values())))
    controles = [inicio]
    while meses_rebalanceo and controles[-1] < pd.Timestamp(fecha):
        siguiente = inicio + pd.DateOffset(months=meses_rebalanceo * len(controles))
        controles.append(pd.offsets.BMonthEnd().rollforward(siguiente.replace(day=1)))
    w = pd.Series(pesos) / sum(pesos.values())
    valor, unidades, curva = 1.0, None, {}
    pendientes = [cierres.index[cierres.index > c][0] for c in controles if (cierres.index > c).any()]
    for dia in cierres.index[cierres.index >= pendientes[0]]:
        if dia in pendientes:
            if unidades is not None:
                valor = float((unidades * aperturas.loc[dia]).sum())
            unidades = valor * w / aperturas.loc[dia]
        curva[dia] = float((unidades * cierres.loc[dia]).sum())
    s = pd.Series(curva)
    return pd.concat([pd.Series({inicio: 1.0}), s])


def anual(curva: pd.Series) -> float:
    anios = (curva.index[-1] - curva.index[0]).days / 365.25
    return 100.0 * ((curva.iloc[-1] / curva.iloc[0]) ** (1.0 / anios) - 1.0)
