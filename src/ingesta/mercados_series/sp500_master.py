"""S&P 500 histórico con precios de todos sus miembros (1990-2026), a partir de un fichero local de licencia por aclarar.

Solo funciona en el PC que tiene el fichero. Nada de él va al repositorio ni a S3: las tablas quedan en
``<corpus>/sp500_master/``, fuera de ``mercados_series/`` (lo único que sube ``nube.py``). Sin ellas, las tools usan la
composición de fja05680 y los precios de Yahoo, como siempre.

    python -m ingesta.mercados_series.sp500_master construir   # SP500_MASTER_ORIGEN = ruta del parquet
    python -m ingesta.mercados_series.sp500_master medir       # cobertura y sesgo, antes y después

Tablas
------
- ``miembros``: un tramo de pertenencia por fila (``id``, ``alta``, ``baja``) y, dentro, qué ticker se puede enseñar en
  cada fecha (``ticker``, ``ticker_desde``, ``ticker_hasta``; ticker nulo: cuenta, pero no se nombra).
- ``precios``: contrato de precios (as-traded, con ``split`` y ``dividendo``) y el ``id`` en la columna ``ticker``.
- ``equivalencias``: cada tramo de fja05680 con su empresa y la explicación. ``empresas``: símbolo, nombre y sector del
  proveedor. ``correcciones``: ajustes del proveedor que se sustituyen. Las tres son internas: hablan del futuro.

Qué se puede ver en cada fecha
------------------------------
- El símbolo del proveedor es el último de la empresa y lleva la fecha de su baja (``XXXQ-201203``); el nombre y el
  sector también son los finales. NO se enseñan nunca.
- El ticker sale de fja05680, que hasta 2019 pone a menudo el último. De 2007 a 2019 se corrige con listas públicas con
  fecha (``config/sp500_tickers_epoca.csv``). Se oculta si es de quiebra (sufijo Q), si entonces lo usaba otra empresa del
  fichero, si la empresa no está en fja05680 o si se sabe que cambió antes de 2007 (``ESTRENADOS_ANTES_DE_LISTAS``). Puede
  quedar algún cambio anterior a 2007 sin detectar: por eso va con aviso.
- Altas y bajas: si las dos fuentes difieren en unos días, vale la fecha posterior.
- Los precios ajustados del proveedor llevan dentro los dividendos futuros. Se deshacen y se guarda el evento en su
  sesión: ``timegate.ajustar_a_fecha`` solo aplica los ya publicados.

Empalme: el fichero acaba el ``FIN_ORIGEN``. Desde la sesión siguiente la composición es la de fja05680 (más
``estado_3b.CAMBIOS_SP500_POSTERIORES``) y los precios, los curados de Yahoo. Los dos son as-traded, así que no hay
salto; un ticker de Yahoo solo se une a una empresa si sus cierres coinciden con los del fichero antes del empalme.
"""
from __future__ import annotations

import argparse
import functools
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ingesta.comun.rutas import env
from ingesta.mercados_series import almacen, visibilidad
from ingesta.mercados_series.contrato import COLUMNAS_PRECIOS

log = logging.getLogger(__name__)

VARIABLE_ORIGEN = "SP500_MASTER_ORIGEN"
VARIABLE_FUENTE = "SP500_FUENTE"        # «fja» obliga a usar la fuente de siempre aunque estén las tablas
CARPETA = "sp500_master"
TABLAS = ("miembros", "precios", "equivalencias", "empresas", "correcciones")
RUTA_EPOCA = Path(__file__).resolve().parent / "config" / "sp500_tickers_epoca.csv"
COLUMNAS_ORIGEN = ("date", "symbol", "assetid", "security_name", "sector", "industry", "subsector", "in_sp500", "open",
                   "high", "low", "close", "volume", "unadjusted_close")
FUENTE = "sp500_master"
FIN_ORIGEN = pd.Timestamp("2026-01-30")
INICIO_FJA = pd.Timestamp("1996-01-02")
MAX_SUSPENSION = 3                      # sesiones sin cotizar que no cortan un tramo
HOLGURA = pd.Timedelta(days=10)         # diferencia de fechas entre fuentes que sigue siendo el mismo cambio
OCULTO = "M:"                           # clave interna de un miembro sin ticker enseñable
#: Listas públicas con las que se comprobaron los tickers.
LISTAS = pd.DatetimeIndex([
    "2007-05-31", "2008-06-20", "2008-12-31", "2009-06-10", "2009-12-31", "2010-05-08", "2010-12-07", "2011-06-29",
    "2011-12-31", "2012-06-30", "2012-12-29", "2013-06-18", "2013-12-29", "2014-07-01", "2014-12-29", "2015-07-01",
    "2015-12-28", "2016-07-01", "2017-01-01", "2017-06-20", "2017-12-23", "2018-06-29", "2019-01-01", "2019-07-01"])
#: Cambios de ticker públicos que las fechas no resuelven solas (ticker de fja05680 -> ticker posterior).
RENOMBRADOS = {"ABX": "B", "RDS.A": "SHEL", "ARNC": "HWM", "UTX": "RTX", "CCE": "CCEP", "KORS": "CPRI"}
#: Cambios de ticker posteriores a ``FIN_ORIGEN`` que fja05680 da como baja y alta (antiguo -> nuevo).
CAMBIOS_TRAS_EMPALME = {"SATS": "ECHO"}
#: Tickers que fja05680 pone desde 1996 y la empresa estrenó más tarde (o quizá más tarde), antes de la primera lista. Sin
#: una lista fechada no se sabe el día, así que no se enseñan hasta ``LISTAS[0]``.
ESTRENADOS_ANTES_DE_LISTAS = frozenset("""
ABI ACKH ADSK AEE AM ANV BCO BFO BIG BMC CAL CAR CBB CBS CE CEG CFC CMI CNP CNW COP COST COV CVS CVX EHC EIX EP ETFC
ETS EXC FBF FCN FE FHN FJ FL FO FWLT GX H HCA HES HET HOG HPQ HST IKN INCLF JNS JWN LMT MCO MEE MKG MNST MS MWI MWV
NAE NGH NLV OMX PAS PGN PHA PHB PKI PNU PTC PVN PZE RAI RDS-A RF RRD RSH RX RYI SAF SCHW SCI SFS SGID STJ SXCL TAP
TEN TGT THC THY TRV UCM USB VZ WLL WM WOR WYE XEL XOM YRCW
""".split())
_SUFIJO_BAJA = re.compile(r"-\d{6}$")
_QUIEBRA = re.compile(r"^([A-Z]{3,})Q$")
_EVENTO = 5e-6                          # el ruido del factor de ajuste no pasa de 1e-7
_SPLITS = np.unique([p / q for q in range(1, 6) for p in range(1, 101)] + [1 + k / 100 for k in range(1, 11)])


# --- Rutas y activación -------------------------------------------------------------------------
def carpeta() -> Path:
    return almacen.corpus_dir() / CARPETA


def ruta(tabla: str) -> Path:
    return carpeta() / f"{tabla}.parquet"


def ruta_origen() -> Path:
    valor = env(VARIABLE_ORIGEN)
    if not valor:
        raise FileNotFoundError(f"falta {VARIABLE_ORIGEN} (en .env o en el entorno): la ruta del parquet del S&P 500 "
                                f"histórico. Es un fichero local que no se reparte; sin él se sigue usando fja05680 y Yahoo")
    p = Path(valor)
    if not p.is_file():
        raise FileNotFoundError(f"{VARIABLE_ORIGEN} apunta a un fichero que no existe: {p}")
    return p


def activa() -> bool:
    """La fuente se usa si están sus tablas y ``SP500_FUENTE`` no dice «fja»."""
    if (os.environ.get(VARIABLE_FUENTE) or "").strip().lower() == "fja":
        return False
    return ruta("miembros").is_file() and ruta("precios").is_file()


# --- Tramos del fichero -------------------------------------------------------------------------
def base_simbolo(simbolo: str) -> str:
    """Símbolo del proveedor sin la fecha de baja y con el guion de Yahoo (``BF.B`` -> ``BF-B``)."""
    return _SUFIJO_BAJA.sub("", simbolo).replace(".", "-")


def tramos_miembro(dias: pd.DataFrame, sesiones: pd.DatetimeIndex) -> pd.DataFrame:
    """``id, sesion`` (días como miembro) -> ``id, alta, ultima, baja``.

    ``baja``: sesión siguiente a la última como miembro (nula si es la última del fichero). Un hueco de hasta
    ``MAX_SUSPENSION`` sesiones es una suspensión, no una salida."""
    d = dias.sort_values(["id", "sesion"], kind="mergesort")
    pos = pd.Series(sesiones.get_indexer(pd.DatetimeIndex(d["sesion"])), index=d.index)
    corte = d["id"].ne(d["id"].shift()) | (pos.diff() > MAX_SUSPENSION + 1)
    g = d.assign(t=corte.cumsum()).groupby("t", sort=True)
    out = pd.DataFrame({"id": g["id"].first(), "alta": g["sesion"].min(), "ultima": g["sesion"].max()})
    sig = sesiones.get_indexer(pd.DatetimeIndex(out["ultima"])) + 1
    out["baja"] = [sesiones[i] if i < len(sesiones) else pd.NaT for i in sig]
    return out.reset_index(drop=True)


# --- Cruce con fja05680 -------------------------------------------------------------------------
def _sin_q(t: str) -> str:
    m = _QUIEBRA.match(t)
    return m.group(1) if m else t


def _cerca(a: pd.Timestamp, b: pd.Timestamp) -> bool:
    return abs(a - b) <= HOLGURA


def cruzar(tramos: pd.DataFrame, empresas: pd.DataFrame, fja: pd.DataFrame) -> pd.DataFrame:
    """Une cada tramo de fja05680 con los tramos del fichero. Una fila por pareja (o por tramo sin pareja).

    1. Mismo ticker (sin la Q), se solapan y coincide el alta o la baja. Si casan varias empresas, el ticker lo usaron
       las dos: fja05680 las junta y le falta una.
    2. Los demás son cambios de ticker: el tramo encaja en el hueco que deja una única empresa.
    3. ``RENOMBRADOS`` para los que comparten fechas con otros.
    ``desde`` y ``hasta``: la parte común."""
    fin = FIN_ORIGEN + pd.Timedelta(days=1)
    base = empresas.set_index("id")["simbolo"].map(base_simbolo)
    m = tramos[tramos["baja"].fillna(fin) > INICIO_FJA].copy()
    m["ini"], m["fin"] = m["alta"].clip(lower=INICIO_FJA), m["baja"].fillna(fin)
    m["base"] = m["id"].map(base)
    f = fja[fja["alta"] <= FIN_ORIGEN].copy()
    f["tk"], f["fin"] = f["ticker"].str.replace(".", "-", regex=False), f["baja"].fillna(fin).clip(upper=fin)
    cubierto: dict[int, list[tuple[pd.Timestamp, pd.Timestamp]]] = {k: [] for k in m.index}
    filas: list[dict[str, Any]] = []

    def unir(r, k: int, tipo: str) -> None:
        a, b = max(r.alta, m.at[k, "ini"]), min(r.fin, m.at[k, "fin"])
        cubierto[k].append((a, b))
        filas.append({"ticker_fja": r.ticker, "alta_fja": r.alta, "baja_fja": r.baja, "id": m.at[k, "id"],
                      "simbolo": base_simbolo(m.at[k, "base"]), "alta": m.at[k, "alta"], "baja": m.at[k, "baja"],
                      "desde": a, "hasta": b, "tipo": tipo})

    def huecos(k: int) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
        a, out = m.at[k, "ini"], []
        for x, y in sorted(cubierto[k]):
            if x - a > HOLGURA:
                out.append((a, x))
            a = max(a, y)
        return out + ([(a, m.at[k, "fin"])] if m.at[k, "fin"] - a > HOLGURA else [])

    pendientes = []
    for r in f.itertuples():
        c = m[(m["ini"] < r.fin) & (m["fin"] > r.alta) & (m["base"].map(_sin_q) == _sin_q(r.tk))]
        c = c[[_cerca(a, r.alta) or _cerca(b, r.fin) for a, b in zip(c["ini"], c["fin"], strict=True)]]
        for k in c.index:
            unir(r, k, "mismo_ticker" if len(c) == 1 else "ticker_de_dos_empresas")
        if c.empty:
            pendientes.append(r)
    for r in list(pendientes):
        destino = RENOMBRADOS.get(r.ticker)
        c = [k for k in m.index[m["base"] == destino] if m.at[k, "ini"] < r.fin and m.at[k, "fin"] > r.alta]
        if destino and c:
            unir(r, c[0], "cambio_de_ticker")
            pendientes.remove(r)
    cambio = True
    while cambio:
        cambio = False
        for r in list(pendientes):
            libres = [(k, a, b) for k in m.index for a, b in huecos(k)]
            c = [k for k, a, b in libres if _cerca(a, r.alta) and _cerca(b, r.fin)]
            # Con un solo extremo, no vale el principio de fja05680 ni el final del fichero: los comparten cientos.
            c = c or [k for k, a, b in libres if (r.fin < fin and _cerca(b, r.fin) and a <= r.alta + HOLGURA)
                      or (r.alta > INICIO_FJA and _cerca(a, r.alta) and b >= r.fin - HOLGURA)]
            if len(c) == 1:
                unir(r, c[0], "cambio_de_ticker")
                pendientes.remove(r)
                cambio = True
    filas += [{"ticker_fja": r.ticker, "alta_fja": r.alta, "baja_fja": r.baja, "tipo": "solo_en_fja"} for r in pendientes]
    filas += [{"id": m.at[k, "id"], "simbolo": m.at[k, "base"], "alta": m.at[k, "alta"], "baja": m.at[k, "baja"],
               "desde": a, "hasta": b, "tipo": "falta_en_fja"} for k in m.index for a, b in huecos(k)]
    cols = ["ticker_fja", "alta_fja", "baja_fja", "id", "simbolo", "alta", "baja", "desde", "hasta", "tipo"]
    out = pd.DataFrame(filas, columns=cols)
    for c in ("alta_fja", "baja_fja", "alta", "baja", "desde", "hasta"):
        out[c] = pd.to_datetime(out[c])
    out["dias_alta"] = (out["alta_fja"] - out["alta"].clip(lower=INICIO_FJA)).dt.days
    out["dias_baja"] = (out["baja_fja"] - out["baja"]).dt.days
    return out


# --- Ticker enseñable ---------------------------------------------------------------------------
def leer_epoca() -> pd.DataFrame:
    d = pd.read_csv(RUTA_EPOCA, comment="#", dtype=str, keep_default_na=False)
    for c in ("alta_fja", "vista_desde", "vista_hasta", "visible_desde"):
        d[c] = pd.to_datetime(d[c].replace("", None))
    return d


def _primera_lista(desde: pd.Timestamp) -> pd.Timestamp:
    """Primera lista pública posterior a ``desde``; después de la última, un año de margen."""
    i = LISTAS.searchsorted(desde, side="right")
    return LISTAS[i] if i < len(LISTAS) else desde + pd.DateOffset(years=1)


def tickers_visibles(tramos: pd.DataFrame, empresas: pd.DataFrame, cruce: pd.DataFrame,
                     epoca: pd.DataFrame) -> pd.DataFrame:
    """``id, ticker, desde, hasta``: el ticker que se puede enseñar de cada empresa en cada fecha (ver el docstring).

    ``empresas`` lleva ``primera`` y ``ultima`` (sesiones con precio). Los días sin ninguna fila son «sin ticker»."""
    base = empresas.assign(base=empresas["simbolo"].map(base_simbolo),
                           retirado=empresas["simbolo"].str.contains(_SUFIJO_BAJA))
    filas: list[tuple[str, str, pd.Timestamp, pd.Timestamp | None]] = []
    por_epoca = {k: g.sort_values("vista_desde") for k, g in epoca.groupby(["ticker_fja", "alta_fja"])}
    casados = cruce[cruce["id"].notna() & cruce["ticker_fja"].notna()].sort_values(["id", "desde"])
    primero: dict[str, tuple[str, pd.Timestamp]] = {}
    for r in casados.itertuples():
        hasta = None if r.hasta > FIN_ORIGEN else r.hasta
        if hasta is not None and pd.notna(r.baja_fja) and _cerca(hasta, r.baja_fja):
            hasta = max(hasta, r.baja_fja)
        tk, desde = r.ticker_fja.replace(".", "-"), r.desde
        g = por_epoca.get((r.ticker_fja, r.alta_fja))
        if g is not None:
            propio = g["visible_desde"].iloc[0]
            viejos = g[g["ticker_epoca"] != ""]
            limites = [*viejos["vista_desde"].iloc[1:], propio] if len(viejos) else []
            a = desde
            for v, b in zip(viejos.itertuples(), limites, strict=True):
                b = hasta if pd.isna(b) else b if hasta is None else min(b, hasta)
                if b is None or b > a:
                    filas.append((r.id, v.ticker_epoca.replace(".", "-"), a, b))
                    a = b
            if len(viejos):
                primero.setdefault(r.id, (viejos["ticker_epoca"].iloc[0].replace(".", "-"), r.desde))
            if pd.isna(propio):
                continue
            desde = max(desde, propio)
        primero.setdefault(r.id, (tk, r.desde))
        if (hasta is None or hasta > desde) and not _posterior(tk):
            filas.append((r.id, tk, desde, hasta))
    # Antes de 1996 vale el ticker con que empieza fja05680, no uno que aparezca después. Quien no está en fja05680 no se nombra: solo se conoce su último
    # símbolo, que puede ser posterior.
    for t in tramos.itertuples():
        if t.id in primero:
            tk, tope = primero[t.id]
            if t.alta < tope <= INICIO_FJA + HOLGURA and not _posterior(tk):
                filas.append((t.id, tk, t.alta, tope if pd.isna(t.baja) else min(tope, t.baja)))
    # Un ticker que entonces usaba otra empresa del fichero no era el de esta. Si las dos acabaron con el mismo, lo
    # tuvo antes la que dejó de cotizar antes.
    limpias = []
    duenos, propias = base.groupby("base"), base.set_index("id")
    for id_, tk, a, b in filas:
        if tk in ESTRENADOS_ANTES_DE_LISTAS:
            a = max(a, LISTAS[0])
        for o in (duenos.get_group(tk).itertuples() if tk in duenos.groups else ()):
            antes = o.ultima < propias.at[id_, "ultima"] or propias.at[id_, "base"] != tk
            if o.id != id_ and antes and o.retirado and o.primera < (b or FIN_ORIGEN) and o.ultima >= a:
                a = max(a, _primera_lista(o.ultima))
        if b is None or a < b:
            limpias.append((id_, tk, a, b))
    out = pd.DataFrame(limpias, columns=["id", "ticker", "desde", "hasta"]).sort_values(["ticker", "desde"])
    out["hasta"] = pd.to_datetime(out["hasta"])
    # Dos empresas con el mismo ticker a la vez: manda la que lo estrena después.
    sig = out.groupby("ticker")["desde"].shift(-1)
    otro = out.groupby("ticker")["id"].shift(-1).ne(out["id"]) & sig.notna()
    out.loc[otro, "hasta"] = np.fmin(out.loc[otro, "hasta"].fillna(pd.Timestamp.max.normalize()), sig[otro])
    return out[out["hasta"].isna() | (out["hasta"] > out["desde"])].sort_values(["id", "desde"]).reset_index(drop=True)


def _posterior(ticker: str) -> bool:
    from ingesta.mercados_series.fuentes import constituyentes as c

    return ticker not in c.TICKERS_Q_DE_EPOCA and bool(c.PATRON_TICKER_POSTERIOR.match(ticker))


def fechas_prudentes(tramos: pd.DataFrame, cruce: pd.DataFrame) -> pd.DataFrame:
    """Altas y bajas con la fecha posterior de las dos fuentes cuando difieren en pocos días."""
    out = tramos.copy()
    for r in cruce[cruce["id"].notna() & cruce["ticker_fja"].notna()].itertuples():
        k = out.index[(out["id"] == r.id) & (out["alta"] == r.alta)][0]
        if r.alta >= INICIO_FJA and _cerca(r.alta, r.alta_fja):
            out.at[k, "alta"] = max(out.at[k, "alta"], r.alta_fja)
        if pd.notna(r.baja) and pd.notna(r.baja_fja) and _cerca(r.baja, r.baja_fja):
            out.at[k, "baja"] = max(out.at[k, "baja"], r.baja_fja)
    return out


# --- Precios ------------------------------------------------------------------------------------
def eventos(d: pd.DataFrame) -> pd.DataFrame:
    """``split`` y ``dividendo`` a partir de ``factor`` (ajustado / sin ajustar) y el cierre as-traded de cada empresa.

    ``d``: ``id, close, factor``, ordenado por empresa y sesión.

    El factor salta en la sesión ex: ``g = split / (1 - dividendo · split / cierre previo)``. Es split si baja, si es
    una razón simple o si pasa del 10 % (escisiones y repartos extraordinarios: un ajuste de capital); si no, dividendo.
    La rentabilidad total sale igual con cualquiera de los dos."""
    previo = d.groupby("id", sort=False, observed=True)[["factor", "close"]].shift()
    g = (d["factor"] / previo["factor"]).to_numpy(float)
    g = np.where(np.isfinite(g) & (np.abs(g - 1) > _EVENTO), g, 1.0)
    cerca = _SPLITS[np.clip(np.searchsorted(_SPLITS, g), 1, len(_SPLITS) - 1)]
    abajo = _SPLITS[np.clip(np.searchsorted(_SPLITS, g) - 1, 0, len(_SPLITS) - 1)]
    simple = (np.abs(g / cerca - 1) < 2e-5) | (np.abs(g / abajo - 1) < 2e-5)
    es_split = (g != 1.0) & ((g < 1.0) | simple | (g > 1.1))
    split = np.where(es_split, g, 1.0)
    div = np.where(es_split | (g == 1.0), 0.0, previo["close"].to_numpy(float) * (1.0 - 1.0 / g))
    return pd.DataFrame({"split": split, "dividendo": np.nan_to_num(div)}, index=d.index)


def corregir_factor(d: pd.DataFrame, rent_yahoo: pd.Series | None) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Ajustes no simples (> 10 %) que discrepan más de 5 puntos de Yahoo: se queda la rentabilidad más pequeña.

    El proveedor aplica dos veces alguna escisión. ``d``: ``sesion, close, factor`` de una empresa, ordenado."""
    if rent_yahoo is None or rent_yahoo.empty:
        return d, []
    g = (d["factor"] / d["factor"].shift()).to_numpy(float)
    r = g * (d["close"] / d["close"].shift()).to_numpy(float) - 1.0
    y = rent_yahoo.reindex(pd.DatetimeIndex(d["sesion"])).to_numpy(float)
    with np.errstate(invalid="ignore"):
        malos = np.flatnonzero((np.abs(g - 1) > 0.1) & (np.abs(r - y) > 0.05) & (np.abs(y) < np.abs(r)))
    if not len(malos):
        return d, []
    f, notas = d["factor"].to_numpy(float).copy(), []
    for i in malos:
        f[:i] *= (1.0 + r[i]) / (1.0 + y[i])      # mueve lo anterior: solo cambia el salto de ese día
        notas.append({"sesion": d["sesion"].iloc[i], "rentabilidad_origen": r[i], "rentabilidad_yahoo": y[i]})
    return d.assign(factor=f), notas


def _contrato_precios(d: pd.DataFrame, disponible: pd.Series, publicacion: pd.Series, ahora: pd.Timestamp) -> pd.DataFrame:
    s = d["sesion"]
    return d.assign(mercado="XNYS", divisa="USD", descargado=ahora,
                    fecha_publicacion=s.map(publicacion), disponible_utc=s.map(disponible))[list(COLUMNAS_PRECIOS)]


# --- Empalme ------------------------------------------------------------------------------------
def fja_hasta_corte(fja: pd.DataFrame) -> pd.DataFrame:
    """fja05680 con los cambios oficiales posteriores a su última revisión."""
    from ingesta.mercados_series.estado_3b import CAMBIOS_SP500_POSTERIORES

    d = fja[["ticker", "alta", "baja"]].copy()
    for dia, altas, bajas in CAMBIOS_SP500_POSTERIORES:
        f = pd.Timestamp(dia)
        if (d["alta"].isin([f]) & d["ticker"].isin(altas)).any():
            continue        # la fuente ya lo recoge
        d.loc[d["ticker"].isin(bajas) & d["baja"].isna(), "baja"] = f
        d = pd.concat([d, pd.DataFrame({"ticker": list(altas), "alta": f, "baja": pd.NaT})], ignore_index=True)
    return d


def mismo_precio(propios: pd.Series, yahoo: pd.DataFrame, minimo: int = 15) -> bool:
    """Los últimos cierres as-traded del fichero son los de Yahoo (misma empresa, sin salto en el empalme)."""
    if yahoo is None or yahoo.empty:
        return False
    y = yahoo.set_index("sesion")["close"].reindex(propios.index[-20:])
    ok = (propios.iloc[-20:] / y - 1).abs() < 1e-3
    return bool(ok.sum() >= minimo and ok.iloc[-1])


def empalmar(miembros: pd.DataFrame, visibles: pd.DataFrame, cruce: pd.DataFrame, fja: pd.DataFrame,
             empresas: pd.DataFrame, cierres, leer_yahoo) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, str]]:
    """Añade la composición posterior a ``FIN_ORIGEN``. Devuelve ``(miembros, visibles, {id: ticker de Yahoo})``.

    ``cierres(id)``: cierres as-traded del fichero por sesión; ``leer_yahoo(ticker)``: precios curados o None."""
    f = fja.assign(tk=fja["ticker"].str.replace(".", "-", regex=False))
    mie, vis = miembros.copy(), visibles.copy()
    base = empresas.set_index("id")["simbolo"].map(base_simbolo)
    enlaces: dict[str, str] = {}
    vivos = {r.ticker_fja: r.id for r in cruce[cruce["id"].notna() & cruce["baja"].isna()
                                               & (cruce["hasta"] > FIN_ORIGEN)].itertuples()}
    abiertos = f[(f["alta"] <= FIN_ORIGEN) & (f["baja"].isna() | (f["baja"] > FIN_ORIGEN))]
    for r in abiertos.itertuples():
        id_ = vivos.get(r.ticker)
        if id_ is None:
            raise ValueError(f"{r.ticker}: miembro de fja05680 el {FIN_ORIGEN:%Y-%m-%d} sin empresa en el fichero")
        if mismo_precio(cierres(id_), leer_yahoo(r.tk)):
            enlaces[id_] = r.tk
        if pd.notna(r.baja):
            mie.loc[(mie["id"] == id_) & mie["baja"].isna(), "baja"] = r.baja
            vis.loc[(vis["id"] == id_) & vis["hasta"].isna(), "hasta"] = r.baja
    for r in f[f["alta"] > FIN_ORIGEN].sort_values("alta").itertuples():
        y = leer_yahoo(CAMBIOS_TRAS_EMPALME.get(r.tk, r.tk))
        salen = mie.index[mie["baja"] == r.alta]
        anterior = next((k for k in salen if CAMBIOS_TRAS_EMPALME.get(str(mie.at[k, "id"])[2:]) == r.tk or (
            not str(mie.at[k, "id"]).startswith("Y:") and mismo_precio(cierres(mie.at[k, "id"]), y))), None)
        if anterior is not None:                                  # solo cambia el ticker
            id_ = mie.at[anterior, "id"]
            mie.at[anterior, "baja"] = r.baja
        else:
            id_ = next((i for i in base.index[base == r.tk] if mismo_precio(cierres(i), y)), f"Y:{r.tk}")
            mie = pd.concat([mie, pd.DataFrame({"id": [id_], "alta": [r.alta], "baja": [r.baja]})], ignore_index=True)
        if y is not None and not y.empty:
            enlaces[id_] = CAMBIOS_TRAS_EMPALME.get(r.tk, r.tk)
        vis = pd.concat([vis, pd.DataFrame({"id": [id_], "ticker": [r.tk], "desde": [r.alta], "hasta": [r.baja]})],
                        ignore_index=True)
    return mie, vis, enlaces


# --- Construcción -------------------------------------------------------------------------------
def tabla_miembros(tramos: pd.DataFrame, visibles: pd.DataFrame) -> pd.DataFrame:
    """Un tramo por fila y ticker enseñable; los trozos sin ticker llevan ``ticker`` nulo."""
    filas = []
    for t in tramos.sort_values(["id", "alta"]).itertuples():
        a, fin = t.alta, t.baja
        v = visibles[(visibles["id"] == t.id) & (visibles["hasta"].isna() | (visibles["hasta"] > a))]
        for x in v.sort_values("desde").itertuples():
            if pd.notna(fin) and x.desde >= fin:
                break
            if x.desde > a:
                filas.append((t.id, t.alta, fin, None, a, x.desde))
            a2 = max(a, x.desde)
            b = fin if pd.isna(x.hasta) else x.hasta if pd.isna(fin) else min(fin, x.hasta)
            filas.append((t.id, t.alta, fin, x.ticker, a2, b))
            a = b
            if pd.isna(a):
                break
        if pd.notna(a) and (pd.isna(fin) or a < fin):
            if a > t.alta and filas[-1][3] and pd.notna(fin) and fin - a <= HOLGURA:   # las fuentes difieren en días
                filas[-1] = (*filas[-1][:5], fin)
            else:
                filas.append((t.id, t.alta, fin, None, a, fin))
    out = pd.DataFrame(filas, columns=["id", "alta", "baja", "ticker", "ticker_desde", "ticker_hasta"])
    for c in ("alta", "baja", "ticker_desde", "ticker_hasta"):
        out[c] = pd.to_datetime(out[c]).astype("datetime64[ns]")
    return out


def construir(origen: Path | None = None) -> dict[str, Any]:
    """Lee el fichero y escribe las tablas. Tarda alrededor de un minuto."""
    import duckdb

    from ingesta.mercados_series import supervivencia

    origen = Path(origen) if origen else ruta_origen()
    con = duckdb.connect()
    con.execute("set threads=4")
    con.execute("set preserve_insertion_order=false")
    faltan = set(COLUMNAS_ORIGEN) - {f[0] for f in con.execute("describe select * from read_parquet(?)",
                                                              [str(origen)]).fetchall()}
    if faltan:
        raise ValueError(f"{origen.name}: faltan columnas {sorted(faltan)}")
    con.execute("""create table o as select 'M' || assetid as id, date::date::timestamp_ns as sesion, symbol, security_name,
        sector, industry, subsector, in_sp500 = 1 as dentro, open::double open, high::double high, low::double low,
        close::double caj, volume::double volume, unadjusted_close::double close from read_parquet(?)""", [str(origen)])
    malas = con.execute("""select count(*) - count(distinct (id, sesion)), count(*) filter (where not (close > 0 and caj > 0)),
        max(sesion) from o""").fetchone()
    if malas[0] or malas[1]:
        raise ValueError(f"{origen.name}: {malas[0]} filas repetidas y {malas[1]} cierres no positivos")
    if pd.Timestamp(malas[2]) != FIN_ORIGEN:
        raise ValueError(f"{origen.name}: acaba el {malas[2]} y no el {FIN_ORIGEN:%Y-%m-%d}; revisa FIN_ORIGEN y el empalme")
    empresas = con.execute("""select id, any_value(symbol) simbolo, any_value(security_name) nombre_final,
        any_value(sector) sector_final, any_value(industry) industria_final, any_value(subsector) subsector_final,
        min(sesion) primera, max(sesion) ultima from o group by id order by id""").df()
    sesiones = pd.DatetimeIndex(con.execute("select distinct sesion from o order by 1").df()["sesion"])
    tramos = tramos_miembro(con.execute("select id, sesion from o where dentro").df(), sesiones)
    log.info("fichero leído")
    fja = fja_hasta_corte(supervivencia.cargar_tramos())
    cruce = cruzar(tramos, empresas, fja)
    visibles = tickers_visibles(tramos, empresas, cruce, leer_epoca())
    prudentes = fechas_prudentes(tramos, cruce)

    log.info("cruce hecho")
    curados = set(almacen.tickers_guardados("yahoo", curada=True))

    @functools.lru_cache(maxsize=None)
    def yahoo(tk: str) -> pd.DataFrame | None:
        if tk not in curados:
            return None
        return pd.read_parquet(almacen.ruta_precios("yahoo", tk, curada=True))

    ultimos = con.execute("select id, sesion, close from o where sesion > ?::timestamp - interval 45 day order by 1, 2",
                          [FIN_ORIGEN]).df()
    por_id = {k: g.set_index("sesion")["close"] for k, g in ultimos.groupby("id")}
    vacio = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    mie, vis, enlaces = empalmar(prudentes, visibles, cruce, fja, empresas,
                                 lambda i: por_id.get(i, vacio), yahoo)

    ahora = pd.Timestamp(datetime.now(timezone.utc))
    todas = pd.Series(sesiones.union(supervivencia.sesiones_nyse(FIN_ORIGEN, ahora.tz_localize(None))))
    log.info("empalme hecho")
    disponible = pd.Series(visibilidad.disponible_cierre_serie(todas, "XNYS").to_numpy(), index=pd.DatetimeIndex(todas))
    disponible = pd.Series(pd.DatetimeIndex(disponible).tz_localize("UTC") if disponible.dt.tz is None else disponible,
                           index=pd.DatetimeIndex(todas))
    publicacion = pd.Series(visibilidad.fecha_publicacion_cierre_serie(todas, "XNYS").to_numpy(),
                            index=pd.DatetimeIndex(todas))
    crudos = con.execute("""select id, sesion, open * close / caj as open, high * close / caj as high, low * close / caj as low,
        close, volume * caj / close as volume, caj / close as factor from o order by id, sesion""").df()
    con.close()
    crudos["id"] = crudos["id"].astype("category")
    g = (crudos["factor"] / crudos.groupby("id", sort=False, observed=True)["factor"].shift()).sub(1).abs()
    simbolos = empresas.set_index("id")["simbolo"].map(base_simbolo)
    log.info("precios sin ajustar")
    retiradas = set(empresas.loc[empresas["simbolo"].str.contains(_SUFIJO_BAJA), "id"])
    correcciones = []
    sitio = crudos.groupby("id", sort=False, observed=True).indices
    for id_ in crudos.loc[g > 0.1, "id"].unique():
        tk = enlaces.get(id_) or (simbolos[id_] if id_ not in retiradas else None)   # el de una retirada es de otra
        if tk is None or (y := yahoo(tk)) is None:
            continue
        k = sitio[id_]
        rent = supervivencia.rentabilidad_total_precios(y).set_index("sesion")["rentabilidad"]
        bien, notas = corregir_factor(crudos.iloc[k[0]:k[-1] + 1][["sesion", "close", "factor"]], rent)
        if notas:
            crudos.loc[bien.index, "factor"] = bien["factor"]
            correcciones += [{"id": id_, **n} for n in notas]
    crudos[["split", "dividendo"]] = eventos(crudos)
    crudos["id"] = crudos["id"].astype(object)
    cols = ["sesion", "open", "high", "low", "close", "volume", "split", "dividendo"]
    log.info("ajustes hechos")
    partes = [crudos[["id", *cols]].rename(columns={"id": "ticker"}).assign(fuente=FUENTE)]
    for id_, tk in enlaces.items():
        desde = sesiones[0] - pd.Timedelta(days=1) if id_.startswith("Y:") else FIN_ORIGEN
        y = yahoo(tk)
        partes.append(y.loc[y["sesion"] > desde, cols].assign(ticker=id_, fuente="yahoo"))
    precios = _contrato_precios(pd.concat(partes, ignore_index=True), disponible, publicacion, ahora)
    log.info("contrato")
    if precios["fecha_publicacion"].isna().any():
        raise ValueError("hay sesiones fuera del calendario de NYSE")
    precios = precios.sort_values(["fecha_publicacion", "ticker"], kind="mergesort").reset_index(drop=True)

    carpeta().mkdir(parents=True, exist_ok=True)
    corr = pd.DataFrame(correcciones, columns=["id", "sesion", "rentabilidad_origen", "rentabilidad_yahoo"])
    salidas = {"empresas": empresas, "equivalencias": cruce, "correcciones": corr, "precios": precios,
               "miembros": tabla_miembros(mie, vis)}
    for nombre, tabla in salidas.items():
        tmp = ruta(nombre).with_suffix(".tmp")
        tabla.to_parquet(tmp, index=False, row_group_size=100_000)
        os.replace(tmp, ruta(nombre))
    log.info("tablas escritas en %s", carpeta())
    resumen = {"origen": origen.name, "bytes": origen.stat().st_size, "creado_utc": ahora.isoformat(),
               "fin_origen": f"{FIN_ORIGEN:%Y-%m-%d}", "filas": {k: len(v) for k, v in salidas.items()},
               "cruce": cruce["tipo"].value_counts().to_dict(), "enlaces_yahoo": len(enlaces)}
    (carpeta() / "manifiesto.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    return resumen


# --- Lectura para las tools ---------------------------------------------------------------------
@functools.lru_cache(maxsize=2)
def _miembros(p: str, firma: tuple[int, int]) -> pd.DataFrame:
    return pd.read_parquet(p)


def leer_tabla_miembros() -> pd.DataFrame:
    p = ruta("miembros")
    e = p.stat()
    return _miembros(str(p), (e.st_mtime_ns, e.st_size))


def tramos_en(fecha: Any) -> pd.DataFrame:
    """Tramos conocidos en ``fecha``: ``id, clave, desde, hasta``. Las bajas futuras no se ven.

    ``clave``: el ticker que se podía enseñar en ``fecha`` (o el día de la salida) o, si no hay, ``M:<id>``."""
    f = pd.Timestamp(fecha)
    d = leer_tabla_miembros()
    d = d[d["ticker_desde"] <= f].sort_values(["id", "alta", "ticker_desde"], kind="mergesort")
    u = d.drop_duplicates(["id", "alta"], keep="last")
    hasta = u["baja"].where(u["baja"] <= f)
    clave = u["ticker"].where(u["ticker"].notna(), OCULTO + u["id"])
    return pd.DataFrame({"id": u["id"], "clave": clave, "desde": u["alta"], "hasta": hasta}).reset_index(drop=True)


def es_oculto(clave: str) -> bool:
    return clave.startswith(OCULTO)


def leer_ventana(ids: list[str], fecha: Any, dias: int) -> dict[str, pd.DataFrame]:
    """``{id: precios}`` publicados en los ``dias`` días hasta ``fecha`` (el futuro no sale del disco)."""
    import pyarrow.parquet as pq

    f = pd.Timestamp(fecha)
    d = pq.read_table(ruta("precios"), columns=list(COLUMNAS_PRECIOS), filters=[
        ("fecha_publicacion", "<=", f.to_datetime64()),
        ("fecha_publicacion", ">", (f - pd.Timedelta(days=dias)).to_datetime64()), ("ticker", "in", ids)]).to_pandas()
    return {str(k): g.reset_index(drop=True) for k, g in d.groupby("ticker", sort=False)}


# --- Medición -----------------------------------------------------------------------------------
def rentabilidades(solo_origen: bool = False) -> dict[str, pd.DataFrame]:
    """``{id: sesion, rentabilidad}`` total diaria (split y dividendo en su sesión)."""
    p = pd.read_parquet(ruta("precios"), columns=["ticker", "sesion", "close", "split", "dividendo"])
    if solo_origen:
        p = p[p["sesion"] <= FIN_ORIGEN]
    p = p.sort_values(["ticker", "sesion"], kind="mergesort").reset_index(drop=True)
    previo = p.groupby("ticker", sort=False)["close"].shift()
    p["rentabilidad"] = p["close"] * p["split"] / (previo - p["dividendo"] * p["split"]) - 1.0
    return {str(k): g[["sesion", "rentabilidad"]] for k, g in p.groupby("ticker", sort=False)}


def medir(desde: Any = "1996-01-02") -> pd.DataFrame:
    """La medida de ``supervivencia.medir_sesgo_curado`` con esta fuente (mismo cálculo, mismas columnas)."""
    from ingesta.mercados_series import supervivencia as s

    r = rentabilidades()
    m = leer_tabla_miembros().drop_duplicates(["id", "alta"])
    t = pd.DataFrame({"ticker": m["id"], "alta": m["alta"], "baja": m["baja"]})
    spy = s.lector_curado()("SPY").set_index("sesion")["rentabilidad"]
    return s.medir_sesgo_curado(t, desde=desde, lector=r.get, spy=spy, excluir=set())[1]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series.sp500_master", description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("construir", "medir"))
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        if a.accion == "construir":
            print(json.dumps(construir(), ensure_ascii=False, indent=1))
        else:
            print(medir().to_string(index=False))
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
