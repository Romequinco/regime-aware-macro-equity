"""Medidas vectorizadas de ALFRED para las familias 1, 2 y 7 (PRUEBA, solo lectura).

Generalizan las de ``examen.alfred`` (que están atadas a las 7 variables del boceto y a su muestra) a cualquier
serie de FRED y a la tabla que se examina (la curada con corpus o la muestra pública): reciben el tiempo real de
ALFRED (``tr``: ``date, value, ausente, realtime_start, realtime_end``, ya recortado al corte), la tabla del contrato
y la entrada del catálogo. Nada de bucles por vintage: todo con ``merge_asof``, ``groupby`` y ``searchsorted``.

Ninguna función devuelve valores de la serie en las tablas de resumen: solo recuentos, fechas, días, % y tamaños
relativos (en desviaciones robustas de la variación del periodo).
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from .. import alfred as _alfred
from .. import contrato

NS = "datetime64[ns]"
UN_DIA = pd.Timedelta(days=1)


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def tipo_variacion(unidad: Any, valores: pd.Series | None = None) -> str:
    """``pct`` para niveles (índices con base, millones, USD, tipos de cambio, viviendas...) y ``dif`` para tasas, %,
    puntos, índices de difusión o en desviaciones, y para personas, despidos, vacantes y peticiones (PAYEMS e ICSA se
    publican como diferencias, como en el boceto). Un nivel con valores <= 0 pasa a ``dif``."""
    u = str(unidad or "").lower()
    nivel = any(k in u for k in ("millones", "miles", "= 100", "número", "usd", "cny", "jpy", "chf", "twd",
                                 "vehículos", "viviendas", "meses de oferta", "ratio", "horas"))
    if u.startswith("%") or "puntos" in u or "0/1" in u or "desviaciones" in u or "difusión" in u \
            or "de personas" in u or "de despidos" in u or "de vacantes" in u or "de peticiones" in u:
        # empleo, despidos, vacantes y peticiones de subsidio: la variación que se publica es la diferencia
        nivel = False
    if nivel and valores is not None and len(valores) and (pd.Series(valores).dropna() <= 0).any():
        nivel = False
    return "pct" if nivel else "dif"


def fin_periodo(fechas: pd.Series, frecuencia: str) -> pd.Series:
    f = pd.to_datetime(pd.Series(fechas)).reset_index(drop=True)
    if frecuencia == "mensual":
        return f + pd.offsets.MonthEnd(0)
    if frecuencia == "trimestral":
        return f + pd.offsets.QuarterEnd(0)
    if frecuencia == "anual":
        return f + pd.offsets.YearEnd(0)
    if frecuencia == "semanal":
        return f       # FRED fecha las semanales por su último día (sábado en ICSA): ya es el fin
    return f


def sd_robusta(x: pd.Series) -> float:
    x = pd.Series(x).dropna()
    if len(x) < 8:
        return np.nan
    q = x.quantile([.25, .75])
    s = (q.iloc[1] - q.iloc[0]) / 1.349
    if not s or not np.isfinite(s):       # series casi constantes (0/1, tipos administrados): MAD → sd clásica
        s = x.std()
    return float(s) if s and np.isfinite(s) else np.nan


def en_ventana(fechas: pd.Series, ventana: tuple) -> np.ndarray:
    desde, hasta = ventana
    f = pd.to_datetime(pd.Series(fechas))
    m = f <= hasta
    if desde is not None:
        m &= f >= desde
    return m.to_numpy()


def _r(x: Any, n: int = 2) -> Any:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), n)


# --------------------------------------------------------------------------- #
# Horas de publicación → sesión de decisión
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _publicadores() -> dict[str, Any]:
    from ingesta.mercados_series import visibilidad
    return visibilidad.cargar_publicaciones(catalogo=False)["publicadores"]


def decision_del_dia(dias: pd.Series, publicador: str | None) -> pd.Series:
    """Sesión de decisión (16:30 NY) de una publicación hecha el día ``dias`` a la hora del ``publicador`` (con su
    ``previo`` si lo tiene). Sin publicador (``lag_fijo``, cierres de mercado): el propio día (cota optimista para
    la referencia: una carga de ALFRED después de las 16:30 se vería al día siguiente)."""
    from ingesta.mercados_series import visibilidad
    from ingesta.mercados_series.contrato import primera_decision_vec
    dias = pd.to_datetime(pd.Series(dias)).reset_index(drop=True)
    if not publicador or publicador not in _publicadores():
        return dias.dt.normalize().astype(NS)
    pubs = _publicadores()
    cod, unicos = pd.factorize(dias)
    out = []
    for d in unicos:
        p = pubs[publicador]
        prev = p.get("previo")
        if prev is not None and pd.Timestamp(d).date() <= prev["hasta"]:
            p = pubs[prev["publicador"]]
        out.append(visibilidad.disponible_publicacion(d, p["hora"], p["huso"],
                                                      pd.Timedelta(minutes=int(p.get("margen_min") or 0))))
    disp = pd.Series(pd.DatetimeIndex(out, tz="UTC").take(cod), dtype="datetime64[ns, UTC]")
    if (cod < 0).any():
        disp[cod < 0] = pd.NaT
    return primera_decision_vec(disp).astype(NS).reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Primeras publicaciones en ALFRED y en el repo
# --------------------------------------------------------------------------- #
def periodos(tr: pd.DataFrame, frecuencia: str, proyecciones: str | None = None) -> pd.DataFrame:
    """Una fila por periodo de ALFRED: ``fecha_referencia, primera_vintage, fin_periodo, dias_retraso, clase``
    (``real`` / ``arranque`` (vino en la primera vintage) / ``relleno`` (añadido tarde a la historia) / ``nunca``)."""
    from ingesta.mercados_series.fuentes.alfred import relleno_historico
    v0 = tr["realtime_start"].min()
    con = tr[tr["value"].notna()]
    prim = con.groupby("date")["realtime_start"].min()
    if proyecciones == "recortar":
        # CBO (GDPPOT, NROU): un periodo previsto cuenta desde que empieza, si el informe que lo trae sigue vigente ese
        # día (``fuentes.alfred``); si no, desde la primera vintage posterior que le da valor
        fechas_p = prim.index.to_numpy()
        v1 = np.maximum(fechas_p, prim.to_numpy())
        vig = _alfred._vigente(tr, fechas_p, v1)
        despues = con[con["realtime_start"] >= con["date"]].groupby("date")["realtime_start"].min()
        # la vintage real (a esa hora ya estaba publicada); ``fechas`` pone el tope en el inicio del periodo
        prim = pd.Series(np.where(~np.isnan(vig), prim.to_numpy(), despues.reindex(prim.index).to_numpy()), index=prim.index)
        prim = prim.astype(NS)
    d = pd.DataFrame({"fecha_referencia": np.sort(tr["date"].unique())})
    d["primera_vintage"] = d["fecha_referencia"].map(prim)
    d["fin_periodo"] = fin_periodo(d["fecha_referencia"], frecuencia).to_numpy()
    d["dias_retraso"] = (d["primera_vintage"] - d["fin_periodo"]).dt.days
    d["clase"] = "real"
    d.loc[d["primera_vintage"].isna(), "clase"] = "nunca"
    d.loc[d["primera_vintage"] == v0, "clase"] = "arranque"
    ok = d["primera_vintage"].notna()
    rell = relleno_historico(d.loc[ok, ["fecha_referencia", "primera_vintage"]].rename(
        columns={"primera_vintage": "primera_publicacion"})).to_numpy()
    idx = d.index[ok][rell]
    d.loc[idx, "clase"] = np.where(d.loc[idx, "primera_vintage"] == v0, "arranque", "relleno")
    return d


def primera_repo(tabla: pd.DataFrame) -> pd.Series:
    """Primera ``fecha_publicacion`` con valor de cada periodo en la tabla examinada."""
    t = tabla[tabla["valor"].notna()]
    return pd.to_datetime(t["fecha_publicacion"]).groupby(pd.to_datetime(t["fecha_referencia"])).min()


def fechas(tr: pd.DataFrame, tabla: pd.DataFrame, e: dict[str, Any]) -> pd.DataFrame:
    """Por periodo: ALFRED (``primera_vintage`` y su sesión ``decision_ref`` a la hora del publicador) frente al
    repo (``fecha_repo``). ``dias`` = repo − referencia (negativo: el repo lo enseña ANTES que ALFRED)."""
    d = periodos(tr, e["frecuencia"], e.get("proyecciones"))
    d["decision_ref"] = decision_del_dia(d["primera_vintage"], e.get("publicador")).to_numpy()
    if e.get("proyecciones") == "recortar":
        # CBO: el contrato no admite previsiones; lo antes que puede verse un trimestre es su fecha de referencia. Las del
        # SEP van en su tabla aparte y se miden con la fecha en que se publicaron
        d["decision_ref"] = d[["decision_ref", "fecha_referencia"]].max(axis=1)
    rep = primera_repo(tabla)
    d = d.merge(rep.rename("fecha_repo"), left_on="fecha_referencia", right_index=True, how="outer")
    d["clase"] = d["clase"].fillna("sin_alfred")
    d["fin_periodo"] = d["fin_periodo"].fillna(pd.Series(fin_periodo(d["fecha_referencia"], e["frecuencia"]).to_numpy(),
                                                         index=d.index))
    d["dias"] = (d["fecha_repo"] - d["decision_ref"]).dt.days
    return d.sort_values("fecha_referencia").reset_index(drop=True)


# --------------------------------------------------------------------------- #
# H.15 oficial (las fechas de publicación que guarda ALFRED)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _h15() -> pd.DatetimeIndex:
    return _alfred.fechas_oficiales_h15()


#: publicaciones oficiales de la Fed cuyas fechas guarda ALFRED («Release Dates»): publicador → release id
RELEASES = {"fed_h15": 18, "fed_h10": 17}


def ruta_fechas_oficiales(rid: int):
    from .. import muestra_eeuu
    nombre = "h15_release_dates.txt" if rid == 18 else f"release_{rid}_dates.txt"
    return muestra_eeuu.carpeta("oficial") / nombre


def bajar_fechas_oficiales(rid: int) -> int:
    """Baja (o renueva) las fechas de publicación de la release ``rid`` que guarda ALFRED. Solo en ``descargar``."""
    from .. import caducidad, muestra_eeuu
    f = ruta_fechas_oficiales(rid)
    caducidad.fichero(f, lambda: muestra_eeuu._peticion(f"{muestra_eeuu.HOST}/release/downloaddates?rid={rid}&ff=txt"))
    fechas_oficiales.cache_clear()
    return len(fechas_oficiales(rid))


@lru_cache(maxsize=4)
def fechas_oficiales(rid: int) -> pd.DatetimeIndex | None:
    """Fechas oficiales de la release (sin red: None si no están en la caché)."""
    import re
    f = ruta_fechas_oficiales(rid)
    if not f.exists():
        return None
    return pd.DatetimeIndex(sorted(set(pd.to_datetime(re.findall(r"\d{4}-\d{2}-\d{2}", f.read_text(encoding="utf-8"))))))


H15_DIARIO_DESDE = pd.Timestamp("2014-03-31")   # antes, la edición oficial del H.15 era semanal


def _siguiente_habil(f: Any) -> np.ndarray:
    from pandas.tseries.holiday import USFederalHolidayCalendar
    fest = USFederalHolidayCalendar().holidays("1900-01-01", "2030-12-31").to_numpy().astype("datetime64[D]")
    x = pd.to_datetime(pd.Series(f)).to_numpy().astype("datetime64[D]")
    out = np.full(len(x), np.datetime64("NaT"), dtype="datetime64[D]")
    ok = ~np.isnat(x)
    out[ok] = np.busday_offset(x[ok], 1, roll="backward", holidays=fest)
    return out.astype(NS)


def h15_oficial(d: pd.DataFrame, rid: int = 18,
                tarde_publicacion: pd.Series | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Añade a ``fechas`` (de una serie del H.15) la publicación oficial (las «Release Dates» del H.15 que guarda
    ALFRED) y clasifica los días que el repo enseña ANTES que ALFRED (``dias < 0``):

    - ``va_tarde_estricto``: la edición oficial ya había salido en la fecha del repo (es ALFRED el que va tarde);
    - ``va_tarde_patron``: en un tramo en que la prueba de los viernes de
      ``alfred.contraste_publicacion_oficial_h15`` (el lunes de la edición semanal ya traía el dato del viernes)
      da ALFRED ≥ 1 día tarde (ventana móvil de 9 viernes: ≥ 75 % y ninguno antes; ``anio_alfred_tarde``), la vintage
      de ALFRED cae a más tardar el hábil siguiente al día del repo: el mismo día de retraso de ALFRED (inferido);
    - ``confirmado_oficial``: desde que la edición oficial es diaria (2014-03-31), la edición oficial es POSTERIOR a
      la fecha del repo: el repo se adelanta también a la publicación oficial (fuga confirmada por la segunda
      referencia).

    ``tarde_publicacion`` (``fecha_referencia`` → bool): el tramo «ALFRED tarde» medido con la serie de referencia de la
    publicación (DGS10 en el H.15). Es una propiedad de la carga de la release, no de cada serie: una serie corta
    (DED3, desde 2011) tiene pocos viernes para medirlo sola. Se suma (OR) al de la serie.

    Devuelve ``(d, viernes por trimestre)``; en la tabla, ``alfred_tarde`` es la fracción de días del trimestre en tramo «ALFRED tarde»."""
    rel = fechas_oficiales(rid) if rid != 18 else _h15()
    if rel is None:
        raise FileNotFoundError(f"fechas oficiales de la release {rid} sin descargar")
    d = d.copy()
    f = pd.DatetimeIndex(d["fecha_referencia"])
    k = rel.searchsorted(f, side="right")
    of = pd.Series(pd.NaT, index=d.index, dtype=NS)
    ok = k < len(rel)
    of[ok] = rel[k[ok]]
    d["h15_oficial"] = of
    antes = d["dias"] < 0
    d["va_tarde_estricto"] = antes & d["h15_oficial"].notna() & (d["fecha_repo"] >= d["h15_oficial"])
    regla = pd.Series(_siguiente_habil(f), index=d.index)
    real = (d["clase"] == "real") & d["primera_vintage"].notna()
    # la prueba de los viernes solo vale para el H.15 (edición semanal del lunes con el dato del viernes)
    viernes = real & (f.dayofweek == 4) & (d["h15_oficial"] == regla) & (rid == 18)
    dv = (d["primera_vintage"] - d["h15_oficial"]).dt.days
    d["trimestre"] = (f.year.astype(str) + "-T" + ((f.month - 1) // 3 + 1).astype(str)).to_numpy()
    g = pd.DataFrame({"trimestre": d["trimestre"], "viernes": viernes, "alfred_igual": viernes & (dv == 0),
                      "alfred_despues": viernes & (dv >= 1), "alfred_antes": viernes & (dv < 0)}).groupby(
        "trimestre").sum()
    g = g[g["viernes"] > 0]
    g["pct_alfred_despues"] = (100 * g["alfred_despues"] / g["viernes"]).round(1)
    # ventana móvil de 9 viernes limpios (centrada): ALFRED tarde si ≥ 75 % llegan ≥ 1 día después de la edición
    # oficial y ninguno antes. Cada día toma el valor del viernes limpio más cercano.
    fr = pd.DataFrame({"fecha_referencia": d.loc[viernes, "fecha_referencia"],
                       "tarde": (dv[viernes] >= 1).astype(float), "antes": (dv[viernes] < 0).astype(float)})
    fr = fr.sort_values("fecha_referencia")
    fr["frac"] = fr["tarde"].rolling(9, center=True, min_periods=5).mean()
    fr["n_antes"] = fr["antes"].rolling(9, center=True, min_periods=5).sum()
    fr["alfred_tarde"] = (fr["frac"] >= 0.75) & (fr["n_antes"] == 0)
    if len(fr):
        cerca = pd.merge_asof(d[["fecha_referencia"]].reset_index().sort_values("fecha_referencia"),
                              fr[["fecha_referencia", "alfred_tarde"]], on="fecha_referencia", direction="nearest",
                              tolerance=pd.Timedelta(days=10)).set_index("index")["alfred_tarde"]
        d["anio_alfred_tarde"] = cerca.reindex(d.index).astype("boolean").fillna(False).astype(bool)  # ventana móvil
    else:
        d["anio_alfred_tarde"] = False
    if tarde_publicacion is not None and len(tarde_publicacion):
        ext = d["fecha_referencia"].map(tarde_publicacion).astype("boolean").fillna(False).astype(bool)
        d["anio_alfred_tarde"] = d["anio_alfred_tarde"] | ext.to_numpy()
    g["alfred_tarde"] = d.groupby("trimestre")["anio_alfred_tarde"].mean().reindex(g.index).round(2)
    sig = pd.Series(_siguiente_habil(d["fecha_repo"]), index=d.index)
    d["va_tarde_patron"] = (antes & d["anio_alfred_tarde"] & ~d["va_tarde_estricto"]
                            & (d["primera_vintage"] <= sig))
    desde = H15_DIARIO_DESDE if rid == 18 else pd.Timestamp("1900-01-01")   # la H.10 es semanal: siempre vale
    d["confirmado_oficial"] = (antes & (d["fecha_referencia"] >= desde) & d["h15_oficial"].notna()
                               & (d["h15_oficial"] > d["fecha_repo"]))
    return d, g.reset_index()


# --------------------------------------------------------------------------- #
# Revisiones y fuga de valor
# --------------------------------------------------------------------------- #
def revisiones(tr: pd.DataFrame, per: pd.DataFrame, tipo: str, corte: pd.Timestamp) -> pd.DataFrame:
    """Por periodo con primera publicación (real, arranque o relleno): variación del periodo (dentro de cada vintage)
    en su primera vintage y al corte, y la revisión ``rev`` = última − primera (en las unidades de la variación)."""
    r = per[per["clase"].isin(["real", "arranque", "relleno"])].reset_index(drop=True)
    fechas_ = np.sort(tr["date"].unique())
    previa = pd.Series(np.r_[np.datetime64("NaT"), fechas_[:-1]], index=fechas_)
    prev = r["fecha_referencia"].map(previa)
    t0 = r["primera_vintage"]
    tc = pd.Series(corte, index=r.index)
    x0, xp0 = _alfred._vigente(tr, r["fecha_referencia"], t0), _alfred._vigente(tr, prev, t0)
    x1, xp1 = _alfred._vigente(tr, r["fecha_referencia"], tc), _alfred._vigente(tr, prev, tc)
    out = r[["fecha_referencia", "clase", "primera_vintage"]].copy()
    out["var_primera"] = _alfred._variacion(x0, xp0, tipo)
    out["var_ultima"] = _alfred._variacion(x1, xp1, tipo)
    out["rev"] = out["var_ultima"] - out["var_primera"]
    out["revisado"] = ~np.isclose(x0, x1, rtol=1e-12, atol=0, equal_nan=True)
    return out


#: la web de ALFRED redondea a 7 decimales y la API (la curada) no: medio dígito. Medido el 2026-12-24 en las 9 series
#: con más decimales: diferencia máxima 5,0e-8.
ATOL_REDONDEO_WEB = 5.1e-8


def fuga(tr: pd.DataFrame, tabla: pd.DataFrame, tipo: str, descargado: Any = None) -> pd.DataFrame:
    """Fuga de valor: en cada fecha en que el repo publica (o cambia) el valor de un periodo, el valor que sirve
    frente al que ALFRED tenía entonces. Se acepta el de ALFRED en ese día o en el anterior (la hora exacta de la carga
    de ALFRED no se conoce): un valor que no es ninguno de los dos es uno que ALFRED aún no tenía (fuga).

    Por periodo: ``medible`` (algún punto con valor en ALFRED), ``distinto`` (algún punto distinto), ``dif`` (la
    mayor diferencia, en unidades de la variación: puntos si ``dif``, % si ``pct``).

    ``descargado`` (día en que se bajó la referencia): lo publicado ese día o después no se juzga, porque esa copia de
    ALFRED no podía tenerlo (WEI y CCSA del 2026-12-24 frente a una referencia del 23).
    """
    if descargado is not None:
        tabla = tabla[pd.to_datetime(tabla["fecha_publicacion"]) < pd.Timestamp(descargado)]
    t = tabla[tabla["valor"].notna()][["fecha_referencia", "fecha_publicacion", "vintage", "valor"]].copy()
    t["fecha_referencia"] = pd.to_datetime(t["fecha_referencia"]).astype(NS)
    t["fecha_publicacion"] = pd.to_datetime(t["fecha_publicacion"]).astype(NS)
    t = (t.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"], kind="mergesort")
         .drop_duplicates(["fecha_referencia", "fecha_publicacion"], keep="last").reset_index(drop=True))
    a0 = _alfred._vigente(tr, t["fecha_referencia"], t["fecha_publicacion"])
    a1 = _alfred._vigente(tr, t["fecha_referencia"], t["fecha_publicacion"] - UN_DIA)
    v = t["valor"].to_numpy()

    def igual(a: np.ndarray) -> np.ndarray:
        return np.isclose(v, a, rtol=1e-9, atol=ATOL_REDONDEO_WEB) & ~np.isnan(a)

    medible = ~np.isnan(a0) | ~np.isnan(a1)
    dist = medible & ~igual(a0) & ~igual(a1)
    ref = np.where(np.isnan(a0), a1, a0)
    with np.errstate(divide="ignore", invalid="ignore"):
        dif = v - ref if tipo == "dif" else 100 * (v / ref - 1)
    t["medible"], t["distinto"], t["dif"] = medible, dist, np.where(dist, dif, 0.0)
    t["absdif"] = np.abs(t["dif"])
    g = t.groupby("fecha_referencia")
    out = pd.DataFrame({"medible": g["medible"].any(), "distinto": g["distinto"].any()})
    idx = t.loc[t.groupby("fecha_referencia")["absdif"].idxmax(), ["fecha_referencia", "dif"]].set_index(
        "fecha_referencia")["dif"]
    out["dif"] = idx.reindex(out.index)
    return out.reset_index()


# --------------------------------------------------------------------------- #
# Cambios de base entre vintages (sin matriz vintage × periodo)
# --------------------------------------------------------------------------- #
#: un cambio de base o de unidad: la razón nueva/anterior es casi la misma en toda la historia (p90 − p10 < 1 %)
DISPERSION_CAMBIO_BASE = 0.01


def cambios_base(tr: pd.DataFrame, umbral: float = 0.02) -> pd.DataFrame:
    """Por vintage (salvo la primera): ``vintage, n_comunes, n_revisados, pct_revisados, mediana_razon`` (nuevo /
    anterior en los comunes, contando los no revisados como 1) y ``cambio_base`` (> 90 % revisados y la razón mediana
    a más de ``umbral`` de 1). Igual que ``alfred.unidad_por_vintage``, pero sin la matriz completa."""
    t = tr[tr["value"].notna()].sort_values(["date", "realtime_start"], kind="mergesort").reset_index(drop=True)
    vd = np.sort(tr["realtime_start"].unique())
    if len(vd) < 2 or t.empty:
        return pd.DataFrame(columns=["vintage", "n_comunes", "n_revisados", "pct_revisados", "mediana_razon",
                                     "cambio_base"])
    rs = t["realtime_start"].to_numpy()
    re_ = t["realtime_end"].fillna(pd.Timestamp("2262-01-01")).to_numpy()
    # valores vigentes en cada vintage = empezados en o antes − terminados antes
    ini = np.sort(rs)
    fin = np.sort(re_)
    vigentes = np.searchsorted(ini, vd, side="right") - np.searchsorted(fin, vd, side="left")
    nuevos = t.groupby("date")["realtime_start"].min().value_counts()
    nuevos = pd.Series(vd).map(nuevos).fillna(0).to_numpy()
    comunes = vigentes - nuevos
    # revisiones: filas que empiezan en la vintage y continúan una fila anterior del mismo periodo
    mismo = t["date"].eq(t["date"].shift())
    contiguo = mismo & (t["realtime_end"].shift() + UN_DIA >= t["realtime_start"])
    r = t[contiguo].copy()
    with np.errstate(divide="ignore", invalid="ignore"):
        r["razon"] = (t["value"] / t["value"].shift())[contiguo]
    r = r[np.abs(r["razon"] - 1) > 1e-12]
    por_v = r.groupby("realtime_start")["razon"]
    n_rev = pd.Series(vd).map(por_v.size()).fillna(0).to_numpy()
    out = pd.DataFrame({"vintage": vd, "n_comunes": comunes.astype(int), "n_revisados": n_rev.astype(int)}).iloc[1:]
    out["pct_revisados"] = 100 * out["n_revisados"] / out["n_comunes"].where(out["n_comunes"] > 0)
    cand = out[out["pct_revisados"] > 90]
    med, dis = {}, {}
    for v in cand["vintage"]:
        x = por_v.get_group(v).to_numpy()
        n1 = max(int(out.loc[out["vintage"] == v, "n_comunes"].iloc[0]) - len(x), 0)
        todo = np.r_[x, np.ones(n1)]
        med[v] = float(np.median(todo))
        # dispersión de la razón: un cambio de base o de unidad multiplica TODA la historia por el mismo factor; una
        # revisión integral (benchmark, SIC → NAICS, metodología) cambia cada periodo de forma distinta
        dis[v] = float((np.quantile(todo, .9) - np.quantile(todo, .1)) / abs(med[v])) if med[v] else np.nan
    out["mediana_razon"] = out["vintage"].map(med)
    out["dispersion_razon"] = out["vintage"].map(dis)
    out["cambio_base"] = ((out["pct_revisados"] > 90) & ((out["mediana_razon"] - 1).abs() > umbral)
                          & (out["dispersion_razon"] < DISPERSION_CAMBIO_BASE))
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Cierres del Gobierno y abanicos
# --------------------------------------------------------------------------- #
def cierres(tr: pd.DataFrame) -> pd.DataFrame:
    """Qué pasó en cada cierre del Gobierno (``alfred.CIERRES``): vintages en el cierre, primera vintage tras el fin,
    hueco máximo entre vintages con dato nuevo (60 días antes → 75 después) y el normal (mediana). Solo fechas."""
    prim = tr[tr["value"].notna()].groupby("date")["realtime_start"].min()
    nuevas = pd.Series(np.sort(prim.unique()))
    hueco = nuevas.diff().dt.days
    vd = pd.Series(np.sort(tr["realtime_start"].unique()))
    filas = []
    for nombre, (a, b) in _alfred.CIERRES.items():
        if vd.min() > b:
            continue
        m = (nuevas >= a - pd.Timedelta(days=60)) & (nuevas <= b + pd.Timedelta(days=75))
        tras = vd[vd > b]
        filas.append({"cierre": nombre, "vintages_en_cierre": int(((vd >= a) & (vd <= b)).sum()),
                      "primera_tras_fin": tras.min().date().isoformat() if len(tras) else None,
                      "hueco_max_dias": _r(hueco[m].max(), 0), "hueco_normal_dias": _r(hueco.median(), 0)})
    return pd.DataFrame(filas)


def abanico(tr: pd.DataFrame, fecha_referencia: Any, tipo: str) -> pd.DataFrame:
    """Abanico de vintages de un periodo (como ``alfred.abanico``): ``fecha_referencia, vintage, valor, variacion,
    dias_desde_primera``. Con VALORES: solo para ``Referencia.valores`` (caché), nunca para ``resultados/``."""
    p = pd.Timestamp(fecha_referencia)
    fechas_ = np.sort(tr["date"].unique())
    k = np.searchsorted(fechas_, np.datetime64(p))
    prev = fechas_[k - 1] if k > 0 else None
    cambios = tr.loc[tr["date"].isin([p, prev]), "realtime_start"].drop_duplicates().sort_values()
    cambios = cambios[cambios >= tr.loc[tr["date"] == p, "realtime_start"].min()]
    x = _alfred._vigente(tr, [p] * len(cambios), cambios)
    xp = _alfred._vigente(tr, [prev] * len(cambios), cambios) if prev is not None else np.full(len(cambios), np.nan)
    out = pd.DataFrame({"fecha_referencia": p, "vintage": cambios.to_numpy(), "valor": x,
                        "variacion": _alfred._variacion(x, xp, tipo)})
    out = out[out["valor"].notna()].reset_index(drop=True)
    out["dias_desde_primera"] = (out["vintage"] - out["vintage"].min()).dt.days
    return out


# --------------------------------------------------------------------------- #
# Resúmenes por ventana (métricas estándar)
# --------------------------------------------------------------------------- #
def resumen_fechas(d: pd.DataFrame, ventana: tuple) -> dict[str, Any]:
    """``ref_periodos, ref_n_antes, ref_pct_antes, ref_va_tarde_n, retraso_*, prudencia_mediana_dias`` sobre los
    periodos ``real`` (publicados después de la primera vintage, sin rellenos) de la ventana."""
    g = d[en_ventana(d["fecha_referencia"], ventana)]
    r = g[(g["clase"] == "real") & g["fecha_repo"].notna()]
    antes = r["dias"] < 0
    m: dict[str, Any] = {"ref_periodos": int(len(r)), "ref_n_antes": int(antes.sum()),
                         "ref_pct_antes": _r(100 * antes.mean(), 3) if len(r) else None,
                         "retraso_real_mediana_dias": _r((r["primera_vintage"] - r["fin_periodo"]).dt.days.median(), 1),
                         "retraso_regla_mediana_dias": _r((r["fecha_repo"] - r["fin_periodo"]).dt.days.median(), 1),
                         "prudencia_mediana_dias": _r(r["dias"].median(), 1),
                         "x_prudencia_p90_dias": _r(r["dias"].quantile(.9), 1) if len(r) else None,
                         "x_dias_antes_max": int(-r.loc[antes, "dias"].min()) if antes.any() else 0}
    if "va_tarde_estricto" in r:
        est, pat = r["va_tarde_estricto"] & antes, r["va_tarde_patron"] & antes
        m["ref_va_tarde_n"] = int((est | pat).sum())
        m["x_va_tarde_estricto_n"] = int(est.sum())
        m["x_va_tarde_patron_n"] = int(pat.sum())
        m["x_confirmado_oficial_n"] = int((r["confirmado_oficial"] & antes).sum())
    else:
        m["ref_va_tarde_n"] = 0
    return m


def resumen_revisiones(rv: pd.DataFrame, ventana: tuple) -> dict[str, Any]:
    g = rv[en_ventana(rv["fecha_referencia"], ventana) & (rv["clase"] == "real").to_numpy()]
    ok = g["rev"].notna()
    sdr = sd_robusta(g["var_ultima"])
    x = (g.loc[ok, "rev"].abs() / sdr) if sdr and np.isfinite(sdr) else pd.Series(dtype=float)
    return {"rev_n": int(ok.sum()), "rev_pct_revisados": _r(100 * g.loc[ok, "revisado"].mean(), 2) if ok.any() else None,
            "rev_tam_mediana": _r(x.median(), 4) if len(x) else None,
            "rev_tam_p90": _r(x.quantile(.9), 4) if len(x) else None,
            "x_sd_robusta_variacion_n": int(g["var_ultima"].notna().sum())}


def resumen_fuga(fg: pd.DataFrame, sdr: float, ventana: tuple) -> dict[str, Any]:
    g = fg[en_ventana(fg["fecha_referencia"], ventana) & fg["medible"].to_numpy()]
    dist = g[g["distinto"]]
    rel = dist["dif"] / sdr if sdr and np.isfinite(sdr) else pd.Series(np.nan, index=dist.index)
    return {"fuga_n": int(len(g)), "fuga_pct": _r(100 * g["distinto"].mean(), 3) if len(g) else None,
            "fuga_tam_mediana": _r(rel.abs().median(), 4) if len(dist) else 0.0,
            "fuga_sesgo": _r(rel.mean(), 4) if len(dist) else 0.0,
            "x_fuga_n_distintos": int(len(dist))}
