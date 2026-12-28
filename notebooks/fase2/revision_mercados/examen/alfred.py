"""Medidas de ALFRED para las 7 variables de EE. UU. (PRUEBA de revisión, no es el pipeline).

Pregunta de fondo: ¿la fecha que ALFRED pone a cada vintage es la fecha real de publicación, y qué deja el
tratamiento del repo (``vintage_exacto`` con la hora del publicador, «anterior a ALFRED», relleno de historia,
``calendario`` + excepciones) que pueda adelantar un dato (fuga) o retrasarlo (prudencia)?

Datos: ``muestra_eeuu`` (web pública de ALFRED, sin clave). Cada medida que admite ventana sale con las dos de
``contrato.ventanas()`` en la columna ``ventana`` ('completa' / 'backtest'). La ventana se aplica a la
``fecha_referencia`` en las medidas por periodo (c, d, e, g) y a la **fecha de la vintage** en las medidas por
vintage (a, b, f): una vintage de 2006 que revisa 2007 queda fuera de 'backtest' en (a).

Doble cálculo (lo que se puede calcular por dos caminos independientes se calcula dos veces):

- primera publicación: desde el tiempo real (``realtime_start`` de la primera fila con valor) y desde el fichero
  «Initial Release Only» de ALFRED (``contraste_primera``);
- instantáneas: formulario de descarga frente a ``alfredgraph.csv`` (``contraste_caminos``);
- excepciones de las diarias: recalculadas aquí frente a ``config/excepciones_publicacion.csv`` del repo
  (``contraste_excepciones``);
- calendario: ALFRED frente al archivo oficial de la Fed para el G.17 (``contraste_oficial_g17``). BLS (403,
  «Access Denied» a clientes automáticos) y BEA (``apps.bea.gov/histdata`` prohibido en su robots.txt) no se
  pudieron contrastar.

Ejecutar: ``python -m examen.alfred`` desde ``notebooks/fase2/revision_mercados`` (con ``REVISION_CACHE``).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

try:
    from . import caducidad, contrato, muestra_eeuu
except ImportError:  # ejecutado como script desde la carpeta examen/
    import caducidad  # type: ignore[no-redef]
    import contrato  # type: ignore[no-redef]
    import muestra_eeuu  # type: ignore[no-redef]

IDS = muestra_eeuu.IDS_EEUU
CORTE = contrato.CORTE_MUESTRA
DIAS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]

#: cómo se mide la variación de cada serie (dentro de una misma vintage): diferencia o % (los niveles de GDPC1 e
#: INDPRO cambian de año base entre vintages: solo las tasas son comparables entre vintages).
VARIACION = {"PAYEMS": "dif", "GDPC1": "pct", "CPIAUCSL": "pct", "INDPRO": "pct", "ICSA": "dif",
             "DGS10": "dif", "T10Y2Y": "dif"}
UNIDAD_VARIACION = {"dif": "diferencia en unidades de la serie", "pct": "% sobre el periodo anterior"}

#: patrón esperado del calendario del publicador (vintages que traen un periodo NUEVO).
PATRON = {
    "PAYEMS": "Employment Situation (BLS): viernes, normalmente el primero del mes",
    "ICSA": "Weekly Claims (DOL): jueves (miércoles si el jueves es festivo)",
    "CPIAUCSL": "CPI (BLS): mitad de mes (días 10-20)",
    "INDPRO": "G.17 (Fed): mitad de mes (días 14-19); contraste con el archivo oficial",
    "GDPC1": "PIB adelantado (BEA): 25-35 días tras el fin del trimestre",
    "DGS10": "H.15 (Fed): el dato del día D en la vintage del hábil siguiente",
    "T10Y2Y": "FRED: el dato de D en la vintage de D (desde 2019-06-21); antes, hábil siguiente (H.15)",
}

#: cierres del Gobierno federal (inicio, fin). Se mira la vintage hasta 75 días después del fin.
CIERRES = {
    "1995-96": (pd.Timestamp("1995-11-14"), pd.Timestamp("1996-01-06")),
    "2013": (pd.Timestamp("2013-10-01"), pd.Timestamp("2013-10-16")),
    "2018-19": (pd.Timestamp("2018-12-22"), pd.Timestamp("2019-01-25")),
    "2025": (pd.Timestamp("2025-10-01"), pd.Timestamp("2025-11-12")),
    # breve (31-ene a 3-feb de 2026); fechas inferidas del retraso que se ve en ALFRED (PAYEMS el 2026-02-11, miércoles)
    "2026": (pd.Timestamp("2026-01-31"), pd.Timestamp("2026-02-03")),
}

#: casos fijos del abanico de vintages
CASOS_ABANICO = {"PAYEMS": ["2008-11-01", "2008-09-01"], "GDPC1": ["2008-10-01", "2008-07-01"],
                 "CPIAUCSL": ["2025-09-01"], "INDPRO": ["2008-09-01"], "ICSA": ["2020-03-21"],
                 "DGS10": [], "T10Y2Y": []}


# --------------------------------------------------------------------------- #
# Datos (con caché en memoria)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=16)
def _tr(id_: str) -> pd.DataFrame:
    return muestra_eeuu.tiempo_real(id_, CORTE)


@lru_cache(maxsize=16)
def _vd(id_: str) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([v for v in muestra_eeuu.vintage_dates(id_) if v <= CORTE])


@lru_cache(maxsize=16)
def _tabla(id_: str) -> pd.DataFrame:
    return muestra_eeuu.cargar(id_, CORTE)


@lru_cache(maxsize=16)
def _entrada(id_: str) -> dict[str, Any]:
    return muestra_eeuu.entrada_catalogo(id_)


def _frecuencia(id_: str) -> str:
    return _entrada(id_)["frecuencia"]


def _fin_periodo(fechas: pd.Series, frecuencia: str) -> pd.Series:
    f = pd.to_datetime(pd.Series(fechas))
    if frecuencia == "mensual":
        return f + pd.offsets.MonthEnd(0)
    if frecuencia == "trimestral":
        return f + pd.offsets.QuarterEnd(0)
    return f


def _en_ventana(fechas: pd.Series, ventana: tuple) -> pd.Series:
    desde, hasta = ventana
    m = pd.Series(pd.to_datetime(fechas) <= hasta, index=getattr(fechas, "index", None))
    if desde is not None:
        m &= pd.to_datetime(fechas) >= desde
    return m


def _por_ventana(df: pd.DataFrame, col: str, fn) -> pd.DataFrame:
    """Aplica ``fn(sub_df) -> dict | DataFrame`` a cada ventana (filtrando por ``col``) y apila con ``ventana``."""
    partes = []
    for nombre, v in contrato.ventanas(CORTE).items():
        sub = df[_en_ventana(df[col], v).to_numpy()]
        r = fn(sub)
        r = pd.DataFrame([r]) if isinstance(r, dict) else r
        partes.append(r.assign(ventana=nombre))
    out = pd.concat(partes, ignore_index=True)
    return out[["ventana"] + [c for c in out.columns if c != "ventana"]]


@lru_cache(maxsize=4)
def _festivos(desde: int = 1900, hasta: int = 2030) -> frozenset:
    return frozenset(USFederalHolidayCalendar().holidays(f"{desde}-01-01", f"{hasta}-12-31"))


def _vigente(tr: pd.DataFrame, fechas: Any, instantes: Any) -> np.ndarray:
    """Valor de cada ``fecha`` (periodo) vigente en cada ``instante`` (vintage), desde el tiempo real. NaN si
    no existía o era ``'.'``."""
    fechas = pd.to_datetime(pd.Series(np.asarray(fechas))).astype("datetime64[ns]").reset_index(drop=True)
    inst = pd.to_datetime(pd.Series(np.asarray(instantes))).astype("datetime64[ns]").reset_index(drop=True)
    out = np.full(len(fechas), np.nan)
    q = pd.DataFrame({"date": fechas, "t": inst, "_i": np.arange(len(fechas))}).dropna()
    if q.empty:
        return out
    q = q.sort_values("t", kind="mergesort")
    r = tr[["date", "realtime_start", "realtime_end", "value"]].astype(
        {"date": "datetime64[ns]", "realtime_start": "datetime64[ns]", "realtime_end": "datetime64[ns]"})
    r = r.sort_values("realtime_start", kind="mergesort")
    m = pd.merge_asof(q, r, left_on="t", right_on="realtime_start", by="date", direction="backward")
    ok = m["realtime_start"].notna() & (m["realtime_end"].isna() | (m["realtime_end"] >= m["t"]))
    out[m.loc[ok, "_i"].to_numpy()] = m.loc[ok, "value"].to_numpy()
    return out


def _variacion(actual: np.ndarray, previo: np.ndarray, tipo: str) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return actual - previo if tipo == "dif" else 100 * (actual / previo - 1)


# --------------------------------------------------------------------------- #
# a) Calendario de las vintages
# --------------------------------------------------------------------------- #
def vintages_detalle(id_: str) -> pd.DataFrame:
    """Una fila por vintage (hasta el corte): ``serie, vintage, dia_semana, fin_semana, festivo, dia_mes,
    dia_1_o_15, dias_desde_anterior, n_nuevos, n_revisados, trae_nuevo, en_cierre``.

    ``n_nuevos``: periodos que aparecen por primera vez con valor; ``n_revisados``: periodos con un valor distinto
    del anterior. Una vintage solo de revisiones (benchmark, factores estacionales) tiene ``trae_nuevo`` False.
    ``en_cierre``: nombre del cierre del Gobierno si la vintage cae entre su inicio y 75 días después de su fin.
    """
    tr, vd = _tr(id_), _vd(id_)
    con_valor = tr[tr["value"].notna()]
    primera = con_valor.groupby("date")["realtime_start"].min()
    n_nuevos = primera.value_counts()
    n_rev = (con_valor[con_valor["realtime_start"] > con_valor["date"].map(primera)]
             .groupby("realtime_start").size())
    fest = _festivos()
    d = pd.DataFrame({"serie": id_, "vintage": vd})
    d["dia_semana"] = [DIAS[x] for x in vd.dayofweek]
    d["fin_semana"] = vd.dayofweek >= 5
    d["festivo"] = vd.isin(fest)
    d["dia_mes"] = vd.day
    d["dia_1_o_15"] = vd.day.isin([1, 15])
    d["dias_desde_anterior"] = pd.Series(vd).diff().dt.days.to_numpy()
    d["n_nuevos"] = n_nuevos.reindex(vd).fillna(0).astype(int).to_numpy()
    d["n_revisados"] = n_rev.reindex(vd).fillna(0).astype(int).to_numpy()
    d["trae_nuevo"] = d["n_nuevos"] > 0
    cierre = pd.Series(None, index=d.index, dtype=object)
    for nombre, (ini, fin) in CIERRES.items():
        cierre[(d["vintage"] >= ini) & (d["vintage"] <= fin + pd.Timedelta(days=75))] = nombre
    d["en_cierre"] = cierre
    return d


def calendario_vintages(id_: str) -> pd.DataFrame:
    """Calendario de las vintages por ventana y década: ``ventana, serie, decada, n_vintages, pct_lun..pct_dom,
    pct_fin_semana, pct_festivo, pct_dia_1_o_15, dia_modal, pct_dia_modal, mediana_dias_entre``.

    Cómo leerlo: una serie con publicador fijo (BLS viernes, DOL jueves) debería concentrar casi todo en un día;
    vintages en fin de semana o festivo, o en días 1 y 15 en masa, indican fechas aproximadas (carga de FRED o
    reconstrucción de ALFRED, típico de las décadas antiguas), no la publicación real.
    """
    d = vintages_detalle(id_)
    d["decada"] = (d["vintage"].dt.year // 10 * 10).astype(str) + "s"

    def resumen(g: pd.DataFrame) -> pd.DataFrame:
        filas = []
        for dec, h in list(g.groupby("decada")) + [("todas", g)]:
            if h.empty:
                continue
            f = {"serie": id_, "decada": dec, "n_vintages": len(h)}
            for k in DIAS:
                f[f"pct_{k}"] = round(100 * (h["dia_semana"] == k).mean(), 1)
            moda = h["dia_semana"].mode().iloc[0]
            f |= {"pct_fin_semana": round(100 * h["fin_semana"].mean(), 1),
                  "pct_festivo": round(100 * h["festivo"].mean(), 1),
                  "pct_dia_1_o_15": round(100 * h["dia_1_o_15"].mean(), 1),
                  "dia_modal": moda, "pct_dia_modal": round(100 * (h["dia_semana"] == moda).mean(), 1),
                  "mediana_dias_entre": h["dias_desde_anterior"].median()}
            filas.append(f)
        return pd.DataFrame(filas)

    return _por_ventana(d, "vintage", resumen)


# --------------------------------------------------------------------------- #
# b) Calendario del publicador y archivo oficial
# --------------------------------------------------------------------------- #
def _cumple_patron(id_: str, d: pd.DataFrame) -> pd.Series:
    """True si la vintage (con dato nuevo) sigue el patrón del publicador. Para las diarias, ver ``retraso``."""
    v = d["vintage"]
    if id_ == "PAYEMS":
        return v.dt.dayofweek == 4
    if id_ == "ICSA":
        jueves = v.dt.dayofweek == 3
        miercoles_festivo = (v.dt.dayofweek == 2) & (v + pd.Timedelta(days=1)).isin(_festivos())
        return jueves | miercoles_festivo
    if id_ == "CPIAUCSL":
        return v.dt.day.between(10, 20)
    if id_ == "INDPRO":
        return v.dt.day.between(14, 19)
    if id_ == "GDPC1":
        # días desde el fin del trimestre del periodo nuevo que trae la vintage
        tr = _tr(id_)
        prim = tr[tr["value"].notna()].groupby("date")["realtime_start"].min().reset_index()
        prim["fin"] = _fin_periodo(prim["date"], "trimestral")
        ult = prim.groupby("realtime_start")["fin"].max()
        dias = (v - v.map(ult)).dt.days
        return dias.between(25, 35)
    return ~(d["fin_semana"] | d["festivo"])


def contraste_calendario(id_: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Vintages que traen un periodo nuevo frente al patrón del publicador (``PATRON``).

    Devuelve ``(resumen, excepciones)``. Resumen por ventana: ``serie, patron, n_vintages_nuevo, n_cumple,
    pct_cumple, n_fuera_en_cierre, n_fuera_sin_cierre``. Excepciones: las vintages que no lo cumplen
    (``vintage, dia_semana, dia_mes, n_nuevos, en_cierre``). Se excluye la primera vintage (arranque).
    Un incumplimiento dentro de un cierre del Gobierno es esperado; fuera, hay que mirarlo (fecha
    aproximada de ALFRED, festivo o cambio del calendario del publicador).
    """
    d = vintages_detalle(id_)
    d = d[d["trae_nuevo"]].iloc[1:].copy()
    d["cumple"] = _cumple_patron(id_, d).to_numpy()

    def resumen(g: pd.DataFrame) -> dict:
        fuera = g[~g["cumple"]]
        return {"serie": id_, "patron": PATRON[id_], "n_vintages_nuevo": len(g), "n_cumple": int(g["cumple"].sum()),
                "pct_cumple": round(100 * g["cumple"].mean(), 1) if len(g) else np.nan,
                "n_fuera_en_cierre": int(fuera["en_cierre"].notna().sum()),
                "n_fuera_sin_cierre": int(fuera["en_cierre"].isna().sum())}

    exc = d.loc[~d["cumple"], ["serie", "vintage", "dia_semana", "dia_mes", "n_nuevos", "n_revisados", "en_cierre"]]
    return _por_ventana(d, "vintage", resumen), exc.reset_index(drop=True)


def cierres_gobierno(id_: str) -> pd.DataFrame:
    """Qué pasó en cada cierre del Gobierno: ``serie, cierre, inicio, fin, vintages_en_cierre, primera_tras_fin,
    hueco_max_dias, hueco_normal_dias, periodos_nunca_publicados``. ``hueco_max_dias``: mayor separación entre
    vintages con dato nuevo entre 60 días antes del inicio y 75 después del fin; ``hueco_normal_dias``: mediana
    de toda la serie. ``periodos_nunca_publicados``: periodos con ``'.'`` en la última vintage (p. ej. IPC 2025-10).
    """
    d = vintages_detalle(id_)
    nuevos = d[d["trae_nuevo"]].copy()
    nuevos["hueco"] = nuevos["vintage"].diff().dt.days
    tr = _tr(id_)
    vig = tr[tr["realtime_end"].isna()]
    filas = []
    for nombre, (ini, fin) in CIERRES.items():
        if d["vintage"].min() > fin:
            continue
        m = (nuevos["vintage"] >= ini - pd.Timedelta(days=60)) & (nuevos["vintage"] <= fin + pd.Timedelta(days=75))
        tras = d.loc[d["vintage"] > fin, "vintage"]
        nunca = vig[vig["ausente"] & (vig["date"] >= ini - pd.Timedelta(days=120)) & (vig["date"] <= fin)]
        filas.append({"serie": id_, "cierre": nombre, "inicio": ini.date(), "fin": fin.date(),
                      "vintages_en_cierre": int(((d["vintage"] >= ini) & (d["vintage"] <= fin)).sum()),
                      "primera_tras_fin": tras.min().date() if len(tras) else None,
                      "hueco_max_dias": nuevos.loc[m, "hueco"].max(),
                      "hueco_normal_dias": nuevos["hueco"].median(),
                      "periodos_nunca_publicados": ", ".join(nunca["date"].dt.strftime("%Y-%m-%d")) or None})
    return pd.DataFrame(filas)


def _g17_oficial() -> pd.DataFrame:
    """Fechas oficiales del G.17 (página de la Fed, 1997 → hoy): ``fecha_oficial, tipo`` (mensual / revision)."""
    f = muestra_eeuu.carpeta("oficial") / "g17_default.htm"

    def bajar() -> bytes:
        # federalreserve.gov rechaza (403) el User-Agent de urllib; con curl responde (sin robots.txt: 404)
        import subprocess
        return subprocess.run(["curl", "-sS", "-f", "--max-time", "120",
                               "https://www.federalreserve.gov/releases/g17/default.htm"],
                              check=True, capture_output=True).stdout
    caducidad.fichero(f, bajar)
    html = f.read_text(encoding="utf-8", errors="replace")
    filas = []
    for m in re.finditer(r'href="(Revisions/)?(\d{8})/(?:g17|g17rev)\.txt"', html):
        filas.append({"fecha_oficial": pd.Timestamp(m.group(2)), "tipo": "revision" if m.group(1) else "mensual"})
    # la edición vigente no lleva fecha en el enlace: la primera celda «Mes día» tras el primer año
    anio = re.search(r'<th colspan="5">(\d{4})</th>', html)
    cur = re.search(r'<td>([A-Z][a-z]+ \d{1,2})\*?</td>\s*<td[^>]*><a href="Current/', html)
    if anio and cur:
        filas.append({"fecha_oficial": pd.Timestamp(f"{cur.group(1)} {anio.group(1)}"), "tipo": "mensual"})
    return pd.DataFrame(filas).drop_duplicates("fecha_oficial").sort_values("fecha_oficial").reset_index(drop=True)


def contraste_oficial_g17(id_: str = "INDPRO") -> tuple[pd.DataFrame, pd.DataFrame]:
    """ALFRED (INDPRO) frente al archivo oficial de fechas del G.17 de la Fed (1997 → corte).

    Detalle por fecha oficial: ``fecha_oficial, tipo, vintage_alfred`` (la vintage más cercana, ±10 días),
    ``dias`` (ALFRED − oficial), ``estado``: ``igual``, ``alfred_despues`` (prudente), ``alfred_antes``
    (ALFRED fecha el dato ANTES de que existiera: fuga) o ``sin_vintage``. Resumen por ventana (fecha oficial):
    recuentos por estado y vintages de ALFRED sin fecha oficial (``vintages_sin_oficial``, desde 1997-12, y cuántas
    de ellas traen un mes nuevo: ``vintages_sin_oficial_con_dato_nuevo``).
    """
    of = _g17_oficial()
    of = of[of["fecha_oficial"] <= CORTE].copy()
    vd = pd.Series(_vd(id_))
    def cercana(f):
        dif = (vd - f).dt.days
        k = dif.abs().idxmin()
        return vd[k] if abs(dif[k]) <= 10 else pd.NaT
    of["vintage_alfred"] = of["fecha_oficial"].map(cercana)
    of["dias"] = (of["vintage_alfred"] - of["fecha_oficial"]).dt.days
    of["estado"] = np.select([of["vintage_alfred"].isna(), of["dias"] == 0, of["dias"] > 0],
                             ["sin_vintage", "igual", "alfred_despues"], "alfred_antes")
    sin_of = vd[(vd >= of["fecha_oficial"].min()) & ~vd.isin(of["vintage_alfred"])]
    det_v = vintages_detalle(id_).set_index("vintage")
    sin_of_nuevo = sin_of[det_v.reindex(sin_of)["trae_nuevo"].fillna(False).to_numpy()]

    def resumen(g: pd.DataFrame) -> dict:
        r = {"serie": id_, "n_oficiales": len(g)}
        for e in ("igual", "alfred_despues", "alfred_antes", "sin_vintage"):
            r[f"n_{e}"] = int((g["estado"] == e).sum())
        r["pct_igual"] = round(100 * (g["estado"] == "igual").mean(), 1)
        r["dias_despues_max"] = g.loc[g["dias"] > 0, "dias"].max()
        desde = g["fecha_oficial"].min()
        r["vintages_sin_oficial"] = int((sin_of >= desde).sum()) if len(g) else 0
        # una vintage sin fecha oficial que trae un mes NUEVO sería sospechosa; las de solo revisiones son las
        # revisiones anuales que la página no lista antes de 2016
        r["vintages_sin_oficial_con_dato_nuevo"] = int((sin_of_nuevo >= desde).sum()) if len(g) else 0
        return r

    return _por_ventana(of, "fecha_oficial", resumen), of.reset_index(drop=True).assign(serie=id_)


# --------------------------------------------------------------------------- #
# c) Retraso de publicación (y doble cálculo de la primera publicación)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=16)
def retraso(id_: str) -> pd.DataFrame:
    """Por periodo: ``serie, fecha_referencia, fin_periodo, primera_vintage`` (tiempo real: primera
    ``realtime_start`` con valor), ``dias_retraso`` (primera_vintage − fin del periodo), ``clase``
    (``real`` / ``arranque`` = vino en la primera vintage / ``relleno`` = añadido tarde a la historia /
    ``nunca`` = solo ``'.'``), ``fecha_publicacion_repo`` (primera ``fecha_publicacion`` de la tabla fechada con
    el código del repo) y ``dias_decision`` (fecha_publicacion_repo − primera_vintage: 0 = misma sesión de las
    16:30; 1 = sesión siguiente; negativo = el repo lo enseña ANTES que ALFRED).
    Solo las filas ``real`` sirven para medir el retraso del publicador.
    """
    from ingesta.mercados_series.fuentes.alfred import relleno_historico
    tr, frec = _tr(id_), _frecuencia(id_)
    v0 = tr["realtime_start"].min()
    con = tr[tr["value"].notna()]
    prim = con.groupby("date")["realtime_start"].min().rename("primera_vintage").reset_index()
    prim = prim.rename(columns={"date": "fecha_referencia"})
    todas = pd.DataFrame({"fecha_referencia": np.sort(tr["date"].unique())})
    d = todas.merge(prim, on="fecha_referencia", how="left")
    d["fin_periodo"] = _fin_periodo(d["fecha_referencia"], frec).to_numpy()
    d["dias_retraso"] = (d["primera_vintage"] - d["fin_periodo"]).dt.days
    rell = relleno_historico(d.dropna(subset=["primera_vintage"]).rename(
        columns={"primera_vintage": "primera_publicacion"}))
    d["clase"] = "real"
    d.loc[d["primera_vintage"].isna(), "clase"] = "nunca"
    d.loc[d["primera_vintage"] == v0, "clase"] = "arranque"
    idx = d.dropna(subset=["primera_vintage"]).index
    d.loc[idx[rell.to_numpy()], "clase"] = np.where(d.loc[idx[rell.to_numpy()], "primera_vintage"] == v0,
                                                    "arranque", "relleno")
    t = _tabla(id_)
    t = t[t["valor"].notna()]
    pub = t.groupby("fecha_referencia")["fecha_publicacion"].min()
    d["fecha_publicacion_repo"] = d["fecha_referencia"].map(pub)
    d["dias_decision"] = (d["fecha_publicacion_repo"] - d["primera_vintage"]).dt.days
    d.insert(0, "serie", id_)
    return d


def resumen_retraso(id_: str) -> pd.DataFrame:
    """Retraso del publicador (solo periodos ``real``) por ventana y año: ``ventana, serie, anio, n, mediana,
    p10, p90, minimo, maximo`` (días desde el fin del periodo), más una fila ``anio='todos'``. Cómo leerlo:
    una cola alta (p90, máximo) en un año suelto suele ser un cierre del Gobierno o un cambio de calendario.
    """
    d = retraso(id_)
    d = d[d["clase"] == "real"].copy()
    d["anio"] = d["primera_vintage"].dt.year.astype(str)

    def resumen(g: pd.DataFrame) -> pd.DataFrame:
        filas = []
        for a, h in list(g.groupby("anio")) + [("todos", g)]:
            x = h["dias_retraso"]
            filas.append({"serie": id_, "anio": a, "n": len(x), "mediana": x.median(), "p10": x.quantile(.1),
                          "p90": x.quantile(.9), "minimo": x.min(), "maximo": x.max()})
        return pd.DataFrame(filas)

    return _por_ventana(d, "fecha_referencia", resumen)


def resumen_decision(id_: str) -> pd.DataFrame:
    """Cómo convierte el repo la vintage en sesión de decisión, por ventana: ``n, pct_misma_sesion, pct_d1,
    pct_mas, n_antes_que_alfred, clases`` (periodos por clase). ``n_antes_que_alfred`` > 0 es fuga (solo puede
    pasar en ``arranque``, donde la fecha la pone la regla previa, o en ``calendario``)."""
    d = retraso(id_).dropna(subset=["dias_decision"])

    def resumen(g: pd.DataFrame) -> dict:
        r = g[g["clase"] == "real"]["dias_decision"]
        return {"serie": id_, "n_real": len(r), "pct_misma_sesion": round(100 * (r == 0).mean(), 2) if len(r) else np.nan,
                "pct_d1": round(100 * (r == 1).mean(), 2) if len(r) else np.nan,
                "pct_mas_de_1": round(100 * (r > 1).mean(), 2) if len(r) else np.nan,
                "n_antes_que_alfred_real": int((r < 0).sum()),
                "n_antes_que_alfred_total": int((g["dias_decision"] < 0).sum()),
                "dias_antes_max": int(-g["dias_decision"].min()) if (g["dias_decision"] < 0).any() else 0,
                **{f"n_{c}": int((g["clase"] == c).sum()) for c in ("real", "arranque", "relleno", "nunca")}}

    return _por_ventana(d, "fecha_referencia", resumen)


def contraste_primera(id_: str) -> pd.DataFrame:
    """Doble cálculo de la primera publicación: tiempo real (``retraso``) frente al fichero «Initial Release Only»
    de ALFRED. Por ventana: ``n_comunes, n_misma_fecha, n_mismo_valor, n_solo_tiempo_real, n_solo_inicial,
    primera_inicial`` (primer periodo del fichero inicial). ALFRED no da «primera publicación» a los periodos que
    vinieron en la primera vintage (arranque): eso explica ``n_solo_tiempo_real``.
    """
    r = retraso(id_)
    tr = _tr(id_)
    r = r.dropna(subset=["primera_vintage"]).copy()
    r["valor_tr"] = _vigente(tr, r["fecha_referencia"], r["primera_vintage"])
    ini = muestra_eeuu.primera_publicacion_alfred(id_, CORTE)
    m = r.merge(ini, on="fecha_referencia", how="outer", indicator=True)

    def resumen(g: pd.DataFrame) -> dict:
        ambos = g[g["_merge"] == "both"]
        igual_v = np.isclose(ambos["valor_tr"], ambos["valor_inicial"], rtol=0, atol=1e-9, equal_nan=True)
        return {"serie": id_, "n_comunes": len(ambos),
                "n_misma_fecha": int((ambos["primera_vintage"] == ambos["vintage_inicial"]).sum()),
                "n_mismo_valor": int(igual_v.sum()),
                "n_solo_tiempo_real": int((g["_merge"] == "left_only").sum()),
                "n_solo_tiempo_real_no_arranque": int(((g["_merge"] == "left_only") & (g["clase"] != "arranque")).sum()),
                "n_solo_inicial": int((g["_merge"] == "right_only").sum()),
                "primera_inicial": ini["fecha_referencia"].min().date() if len(ini) else None}

    return _por_ventana(m, "fecha_referencia", resumen)


# --------------------------------------------------------------------------- #
# d) Revisiones
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=16)
def revisiones(id_: str) -> pd.DataFrame:
    """Por periodo con primera publicación real o de arranque: valor y variación en la primera vintage, a +1 mes,
    a +1 año y en la última (corte). Columnas: ``serie, fecha_referencia, clase, primera_vintage, valor_primera,
    valor_1m, valor_1a, valor_ultimo, var_primera, var_1m, var_1a, var_ultima, rev_var_1m, rev_var_1a,
    rev_var_ultima, rev_nivel_pct_ultima, n_valores``.

    La variación se calcula DENTRO de cada vintage (``VARIACION``: diferencia o %), así que es comparable entre
    vintages aunque cambie el año base; ``rev_nivel_pct_ultima`` (nivel último / primero − 1, en %) solo tiene
    sentido sin cambios de base. ``n_valores``: valores distintos que ha tenido el periodo.
    """
    tr, tipo = _tr(id_), VARIACION[id_]
    r = retraso(id_)
    r = r[r["clase"].isin(["real", "arranque", "relleno"])].reset_index(drop=True)
    fechas = np.sort(tr["date"].unique())
    previa = pd.Series(np.r_[np.datetime64("NaT"), fechas[:-1]], index=fechas)
    prev = r["fecha_referencia"].map(previa)
    t0 = r["primera_vintage"]
    horizontes = {"primera": t0, "1m": t0 + pd.DateOffset(months=1), "1a": t0 + pd.DateOffset(years=1),
                  "ultimo": pd.Series(CORTE, index=r.index)}
    out = r[["serie", "fecha_referencia", "clase", "primera_vintage"]].copy()
    for h, inst in horizontes.items():
        inst = inst.where(inst <= CORTE)
        x = _vigente(tr, r["fecha_referencia"], inst)
        xp = _vigente(tr, prev, inst)
        out[f"valor_{h}"] = x
        out[f"var_{h if h != 'ultimo' else 'ultima'}"] = _variacion(x, xp, tipo)
    for h in ("1m", "1a", "ultima"):
        out[f"rev_var_{h}"] = out[f"var_{h}"] - out["var_primera"]
    with np.errstate(divide="ignore", invalid="ignore"):
        out["rev_nivel_pct_ultima"] = 100 * (out["valor_ultimo"] / out["valor_primera"] - 1)
    nval = tr[tr["value"].notna()].groupby("date")["value"].nunique()
    out["n_valores"] = out["fecha_referencia"].map(nval).fillna(0).astype(int)
    return out


def resumen_revisiones(id_: str) -> pd.DataFrame:
    """Tamaño de las revisiones por ventana (solo periodos ``real``) y horizonte: ``ventana, serie, horizonte,
    n, pct_revisados, mediana_abs, p90_abs, sd_var_ultima, ratio_mediana_sd, sd_robusta, ratio_mediana_sd_robusta,
    pct_cambio_signo, unidad``. ``sd_robusta`` = IQR/1,349 (no la infla un 2020: en PAYEMS la sd clásica del
    backtest la domina abril de 2020).

    ``ratio_mediana_sd``: |revisión de la variación| típica en unidades de la desviación típica de la variación
    (última vintage). 0,1 = ruido pequeño; > 0,3 = la primera publicación cuenta una historia distinta.
    ``pct_cambio_signo``: % de periodos en que la variación cambia de signo entre la primera y el horizonte.
    """
    rv = revisiones(id_)
    rv = rv[rv["clase"] == "real"]

    def resumen(g: pd.DataFrame) -> pd.DataFrame:
        sd = g["var_ultima"].std()
        q = g["var_ultima"].quantile([.25, .75])
        sdr = (q.iloc[1] - q.iloc[0]) / 1.349
        filas = []
        for h in ("1m", "1a", "ultima"):
            ok = g[f"rev_var_{h}"].notna() & g["var_primera"].notna()
            x = g.loc[ok, f"rev_var_{h}"].abs()
            signo = (np.sign(g.loc[ok, "var_primera"]) != np.sign(g.loc[ok, f"var_{h}"])) & \
                    (g.loc[ok, "var_primera"] != 0)
            filas.append({"serie": id_, "horizonte": h, "n": int(ok.sum()),
                          "pct_revisados": round(100 * (x > 1e-9).mean(), 1) if len(x) else np.nan,
                          "mediana_abs": x.median(), "p90_abs": x.quantile(.9), "sd_var_ultima": sd,
                          "ratio_mediana_sd": x.median() / sd if sd else np.nan,
                          "sd_robusta": sdr, "ratio_mediana_sd_robusta": x.median() / sdr if sdr else np.nan,
                          "pct_cambio_signo": round(100 * signo.mean(), 1) if len(x) else np.nan,
                          "unidad": UNIDAD_VARIACION[VARIACION[id_]]})
        return pd.DataFrame(filas)

    return _por_ventana(rv, "fecha_referencia", resumen)


def abanico(id_: str, fecha_referencia: Any) -> pd.DataFrame:
    """Abanico de vintages de un periodo: ``serie, fecha_referencia, vintage, valor, variacion, dias_desde_primera``
    (una fila por vintage en que el valor del periodo o del anterior cambió). ``variacion`` dentro de la vintage."""
    tr = _tr(id_)
    p = pd.Timestamp(fecha_referencia)
    fechas = np.sort(tr["date"].unique())
    k = np.searchsorted(fechas, np.datetime64(p))
    prev = fechas[k - 1] if k > 0 else None
    cambios = tr.loc[tr["date"].isin([p, prev]), "realtime_start"].drop_duplicates().sort_values()
    cambios = cambios[cambios >= tr.loc[tr["date"] == p, "realtime_start"].min()]
    x = _vigente(tr, [p] * len(cambios), cambios)
    xp = _vigente(tr, [prev] * len(cambios), cambios) if prev is not None else np.full(len(cambios), np.nan)
    out = pd.DataFrame({"serie": id_, "fecha_referencia": p, "vintage": cambios.to_numpy(), "valor": x,
                        "variacion": _variacion(x, xp, VARIACION[id_])})
    out = out[out["valor"].notna()].reset_index(drop=True)
    out["dias_desde_primera"] = (out["vintage"] - out["vintage"].min()).dt.days
    return out


def casos_abanico(id_: str, n_extra: int = 2) -> list[pd.Timestamp]:
    """Periodos para el abanico: los fijos (``CASOS_ABANICO``) más los ``n_extra`` de mayor |revisión de la
    variación| relativa a su sd en la ventana del backtest."""
    fijos = [pd.Timestamp(x) for x in CASOS_ABANICO.get(id_, [])]
    rv = revisiones(id_)
    rv = rv[(rv["clase"] == "real") & (rv["fecha_referencia"] >= contrato.INICIO_BACKTEST)]
    extra = rv.assign(a=rv["rev_var_ultima"].abs()).nlargest(n_extra + len(fijos), "a")["fecha_referencia"]
    return fijos + [e for e in extra if e not in fijos][:n_extra]


# --------------------------------------------------------------------------- #
# e) Anterior a ALFRED
# --------------------------------------------------------------------------- #
def anterior_alfred(id_: str) -> pd.DataFrame:
    """Periodos cuyo primer valor visible NO es una publicación real, por ventana: ``serie, metodo_repo,
    primer_vintage, n_periodos, n_arranque, pct_arranque, n_arranque_regla_antes`` (el repo los enseña, con la
    regla previa, antes de la primera vintage: valor del primer vintage con fecha antigua = posible fuga de
    revisiones), ``dias_adelanto_mediana`` (primer vintage − fecha del repo), ``desde, hasta`` (periodos
    afectados), ``rev_tipica_1a_pct`` (|revisión del nivel a 1 año| mediana de los periodos reales, en %: orden
    de magnitud de lo que puede llevar «de más» el valor del primer vintage).

    En las ``calendario`` (DGS10, T10Y2Y) no hay arranque en el repo: la fecha es la regla; los periodos
    anteriores a la primera vintage simplemente no se pueden medir (``n_sin_medir``).
    """
    r = retraso(id_)
    rv = revisiones(id_)
    real = rv[rv["clase"] == "real"]
    with np.errstate(divide="ignore", invalid="ignore"):
        rev1a = (100 * (real["valor_1a"] / real["valor_primera"] - 1)).abs()
    v0 = _tr(id_)["realtime_start"].min()
    metodo = _entrada(id_)["metodo"]

    def resumen(g: pd.DataFrame) -> dict:
        arr = g[g["clase"] == "arranque"]
        antes = arr[arr["fecha_publicacion_repo"] < v0]
        sub = rev1a[_en_ventana(real["fecha_referencia"], (g["fecha_referencia"].min(), CORTE)).to_numpy()]
        return {"serie": id_, "metodo_repo": metodo, "primer_vintage": v0.date(), "n_periodos": len(g),
                "n_arranque": len(arr), "pct_arranque": round(100 * len(arr) / len(g), 2) if len(g) else np.nan,
                "n_arranque_regla_antes": len(antes),
                "pct_regla_antes": round(100 * len(antes) / len(g), 2) if len(g) else np.nan,
                "dias_adelanto_mediana": (v0 - antes["fecha_publicacion_repo"]).dt.days.median() if len(antes) else np.nan,
                "desde": arr["fecha_referencia"].min().date() if len(arr) else None,
                "hasta": arr["fecha_referencia"].max().date() if len(arr) else None,
                "n_sin_medir": int((g["fecha_referencia"] < v0).sum()) if metodo == "calendario" else len(arr),
                "rev_tipica_1a_pct": sub.median()}

    return _por_ventana(r[r["clase"] != "nunca"], "fecha_referencia", resumen)


# --------------------------------------------------------------------------- #
# f) Unidad por vintage
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=8)
def matriz_vintages(id_: str) -> pd.DataFrame:
    """Instantánea completa de cada vintage (filas = vintages hasta el corte, columnas = periodos), desde el tiempo
    real. NaN = el periodo no existía o era ``'.'`` en esa vintage. No usar con las diarias (miles × miles)."""
    tr, vd = _tr(id_), _vd(id_)
    fechas = np.sort(tr["date"].unique())
    f = np.tile(fechas, len(vd))
    v = np.repeat(vd.to_numpy(), len(fechas))
    x = _vigente(tr, f, v)
    return pd.DataFrame(x.reshape(len(vd), len(fechas)), index=vd, columns=pd.DatetimeIndex(fechas))


def unidad_por_vintage(id_: str, umbral: float = 0.02) -> pd.DataFrame:
    """Cambios de escala entre vintages consecutivas, comparando sus instantáneas completas. Por vintage: ``serie,
    vintage, n_obs, n_comunes`` (periodos con valor en esta y en la anterior), ``n_revisados, pct_revisados,
    mediana_razon`` (mediana de nuevo/anterior en los comunes, contando los no revisados como 1),
    ``dispersion_log`` (IQR de log(nuevo/anterior) en los revisados), ``n_desaparecen`` (con valor en la anterior
    y sin él en esta), ``cambio_base``.

    ``cambio_base``: se revisa > 90 % de los periodos comunes y la razón mediana se aleja de 1 más que ``umbral``
    (2 %): toda la historia se reescala (año base nuevo, dólares encadenados de otro año). Una revisión normal
    toca pocos periodos o los mueve poco. ``n_desaparecen`` grande = vintage parcial (ALFRED guarda a veces una
    vintage con solo los trimestres recientes y la historia completa al día siguiente: GDPC1 1999-10-28/29).
    """
    m = matriz_vintages(id_)
    a = m.to_numpy()
    filas = []
    for k in range(1, len(m)):
        prev, cur = a[k - 1], a[k]
        com = ~np.isnan(prev) & ~np.isnan(cur)
        with np.errstate(divide="ignore", invalid="ignore"):
            raz = cur[com] / prev[com]
        rev = np.abs(raz - 1) > 1e-12
        lr = np.log(raz[rev & (raz > 0)])
        n_c = int(com.sum())
        filas.append({"serie": id_, "vintage": m.index[k], "n_obs": int((~np.isnan(cur)).sum()), "n_comunes": n_c,
                      "n_revisados": int(rev.sum()),
                      "pct_revisados": round(100 * rev.mean(), 1) if n_c else np.nan,
                      "mediana_razon": float(np.median(raz)) if n_c else np.nan,
                      "dispersion_log": float(np.subtract(*np.percentile(lr, [75, 25]))) if len(lr) > 3 else np.nan,
                      "n_desaparecen": int((~np.isnan(prev) & np.isnan(cur)).sum())})
    d = pd.DataFrame(filas)
    d["cambio_base"] = (d["pct_revisados"] > 90) & ((d["mediana_razon"] - 1).abs() > umbral)
    return d


def resumen_unidad(id_: str) -> pd.DataFrame:
    """Por ventana (fecha de la vintage): ``serie, n_vintages, n_cambio_base, vintages_cambio_base, razones,
    marcada_en_catalogo`` (``unidad_por_vintage`` del catálogo del repo)."""
    d = unidad_por_vintage(id_)
    marca = bool(_entrada(id_).get("unidad_por_vintage"))

    def resumen(g: pd.DataFrame) -> dict:
        c = g[g["cambio_base"]]
        return {"serie": id_, "n_vintages": len(g), "n_cambio_base": len(c),
                "n_vintages_parciales": int((g["n_desaparecen"] > 0.2 * g["n_comunes"].clip(lower=1)).sum()),
                "vintages_cambio_base": ", ".join(c["vintage"].dt.strftime("%Y-%m-%d")) or None,
                "razones": ", ".join(f"{x:.3f}" for x in c["mediana_razon"]) or None,
                "marcada_en_catalogo": marca}

    return _por_ventana(d, "vintage", resumen)


# --------------------------------------------------------------------------- #
# g) Relleno de historia
# --------------------------------------------------------------------------- #
def relleno_historia(id_: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Periodos antiguos que ALFRED añadió más tarde (``fuentes.alfred.relleno_historico``: su primera vintage es
    posterior a la de un periodo más reciente). Devuelve ``(resumen por ventana, por vintage que rellena)``.
    Resumen: ``serie, n_relleno, desde, hasta, n_vintages_que_rellenan, retraso_mediano_anios``. Por vintage:
    ``vintage, n_periodos, desde, hasta``. El repo los fecha en la vintage que los añadió (prudente) y los
    excluye de las medidas de retraso.
    """
    r = retraso(id_)
    rel = r[r["clase"] == "relleno"]
    por_v = rel.groupby("primera_vintage").agg(n_periodos=("fecha_referencia", "size"),
                                                desde=("fecha_referencia", "min"),
                                                hasta=("fecha_referencia", "max")).reset_index()
    por_v = por_v.rename(columns={"primera_vintage": "vintage"}).assign(serie=id_)

    def resumen(g: pd.DataFrame) -> dict:
        h = g[g["clase"] == "relleno"]
        return {"serie": id_, "n_relleno": len(h), "pct_relleno": round(100 * len(h) / len(g), 2) if len(g) else np.nan,
                "desde": h["fecha_referencia"].min().date() if len(h) else None,
                "hasta": h["fecha_referencia"].max().date() if len(h) else None,
                "n_vintages_que_rellenan": h["primera_vintage"].nunique(),
                "retraso_mediano_anios": round(h["dias_retraso"].median() / 365.25, 1) if len(h) else np.nan}

    return _por_ventana(r[r["clase"] != "nunca"], "fecha_referencia", resumen), por_v


# --------------------------------------------------------------------------- #
# h) Horas asumidas por publicador
# --------------------------------------------------------------------------- #
def horas_publicador(ids: list[str] | None = None) -> pd.DataFrame:
    """Hora que el repo asume para cada vintage (``config/publicaciones.yaml``) y qué no se puede verificar.

    Columnas: ``serie, publicador, hora, huso, dia, verificado, previo, mismo_dia`` (la vintage se ve en la sesión
    de las 16:30 del mismo día), ``margen_min`` (minutos entre la hora asumida y las 16:30 NY: cuánto podría
    equivocarse la hora sin cambiar la sesión de decisión; negativo = ya pasa al día siguiente),
    ``pct_vintages_no_habiles`` (vintages en fin de semana o festivo, donde la hora asumida no es una hora de
    publicación real), ``no_verificable``.
    """
    from ingesta.mercados_series import visibilidad
    from ingesta.mercados_series.fuentes import alfred as falfred
    pubs = visibilidad.cargar_publicaciones(catalogo=False)["publicadores"]
    filas = []
    for i in ids or IDS:
        e = _entrada(i)
        clave = e["publicador"]
        p = pubs[clave]
        hora = p["hora"] if isinstance(p["hora"], str) else p["hora"].strftime("%H:%M")
        hh, mm = map(int, hora.split(":"))
        margen = (16 * 60 + 30) - (hh * 60 + mm) - int(p.get("margen_min") or 0)
        try:
            mismo = falfred.hora_publicacion(e)["mismo_dia"]
        except (ValueError, KeyError):
            mismo = None
        d = vintages_detalle(i)
        filas.append({"serie": i, "metodo": e["metodo"], "publicador": clave, "hora": hora, "huso": p["huso"],
                      "dia": p["dia"], "verificado": bool(p.get("verificado")),
                      "previo": (p.get("previo") or {}).get("publicador"), "mismo_dia": mismo,
                      "margen_min": margen if p["dia"] == "mismo" else None,
                      "pct_vintages_no_habiles": round(100 * (d["fin_semana"] | d["festivo"]).mean(), 2),
                      "no_verificable": ("ALFRED solo da el DÍA de cada vintage, nunca la hora: la hora es la del "
                                         "publicador hoy aplicada hacia atrás"
                                         + ("" if p.get("verificado") else "; sin contrastar con la fuente oficial"))})
    return pd.DataFrame(filas)


# --------------------------------------------------------------------------- #
# Diarias del H.15: ¿quién tiene razón, la regla o ALFRED? (publicación oficial semanal)
# --------------------------------------------------------------------------- #
URL_FECHAS_H15 = "https://alfred.stlouisfed.org/release/downloaddates?rid=18&ff=txt"


def fechas_oficiales_h15() -> pd.DatetimeIndex:
    """Fechas de publicación del H.15 que guarda ALFRED («Release Dates»: la fecha que da la fuente). Hasta
    2014-03 el H.15 oficial era SEMANAL (lunes, o martes tras festivo) y traía los datos diarios de la semana
    anterior; desde 2014-03-31, diario."""
    f = muestra_eeuu.carpeta("oficial") / "h15_release_dates.txt"
    caducidad.fichero(f, lambda: muestra_eeuu._peticion(URL_FECHAS_H15))
    return pd.DatetimeIndex(sorted(set(pd.to_datetime(re.findall(r"\d{4}-\d{2}-\d{2}", f.read_text(encoding="utf-8"))))))


def hora_publicacion_es_h15(id_: str) -> bool:
    return _entrada(id_).get("publicador") == "fed_h15"


def contraste_publicacion_oficial_h15(id_: str) -> pd.DataFrame:
    """Prueba de quién acierta en las diarias del H.15 (DGS10, DTB3...): regla del repo o vintage de ALFRED.

    Los VIERNES cuya publicación oficial semanal cae el hábil siguiente (el lunes) son un caso limpio: ese lunes
    el H.15 oficial ya traía el dato, así que la regla del repo («hábil siguiente») es la publicación. Si ALFRED lo
    registra el martes, ALFRED va un día por detrás de la publicación (su ayuda dice que añade los datos
    «typically within one business day»), no la regla por delante. Una fila por tramo: ``n_viernes``,
    ``alfred_igual``, ``alfred_1_dia_despues``, ``alfred_2_o_mas_despues``, ``alfred_antes`` (ALFRED antes que la
    publicación oficial: sería imposible) y ``veredicto``.
    """
    from pandas.tseries.holiday import USFederalHolidayCalendar
    from pandas.tseries.offsets import CustomBusinessDay
    bd = CustomBusinessDay(calendar=USFederalHolidayCalendar())
    rel = fechas_oficiales_h15()
    tr = _tr(id_)
    tr = tr[tr["value"].notna() & ~tr["ausente"].astype(bool)]
    p = pd.to_datetime(tr.groupby("date")["realtime_start"].min())
    p.index = pd.to_datetime(p.index)
    p = p[p.index >= p.min() + pd.Timedelta(days=10)]          # fuera la carga inicial
    regla = pd.Series(p.index + bd, index=p.index)
    oficial = pd.Series(rel[rel.searchsorted(p.index, side="right").clip(max=len(rel) - 1)], index=p.index)
    filas = []
    for tramo, a, b in [("2005-07 → 2012-03 (patrón de ALFRED + 1 día)", "2005-07-01", "2012-03-07"),
                        ("2012-07 → 2014-03 (ALFRED al día)", "2012-07-01", "2014-03-28")]:
        m = (p.index >= a) & (p.index <= b) & (p.index.dayofweek == 4) & (oficial.values == regla.values)
        d = (p[m] - oficial[m]).dt.days
        n = int(m.sum())
        filas.append({"serie": id_, "tramo": tramo, "n_viernes": n, "alfred_igual": int((d == 0).sum()),
                      "alfred_1_dia_despues": int((d == 1).sum()), "alfred_2_o_mas_despues": int((d >= 2).sum()),
                      "alfred_antes": int((d < 0).sum()),
                      "pct_alfred_despues": round(100 * (d >= 1).mean(), 1) if n else None})
    out = pd.DataFrame(filas)
    lento = out.iloc[0]
    out["veredicto"] = ("ALFRED va un día por detrás de la publicación oficial: la regla del repo es la correcta"
                        if lento["n_viernes"] and lento["pct_alfred_despues"] >= 90 and lento["alfred_antes"] == 0
                        else "sin veredicto: revisar")
    return out


# --------------------------------------------------------------------------- #
# Diarias: regla del repo frente a ALFRED (doble cálculo de las excepciones)
# --------------------------------------------------------------------------- #
def contraste_excepciones(id_: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Solo ``calendario`` (DGS10, T10Y2Y). Para cada dato posterior a la primera vintage: día que da la regla
    del publicador (``visibilidad.disponible_publicador``, el día de publicación), día de la primera vintage de
    ALFRED que lo trae, y si el repo tiene excepción (``config/excepciones_publicacion.csv``).

    Detalle: ``fecha_referencia, dia_regla, primera_vintage, dias`` (ALFRED − regla: > 0 ALFRED más tarde, < 0
    ALFRED antes), ``excepcion_repo, fecha_publicacion_repo, fecha_publicacion_alfred`` (sesión de decisión si se
    fechara con ALFRED a la hora del publicador). Resumen por ventana: ``n, n_igual, n_alfred_mas_tarde,
    n_alfred_antes, n_mas_tarde_sin_excepcion`` (fuga potencial: el repo enseña el dato antes de que ALFRED lo
    tuviera) y ``n_excepcion_sin_retraso``.
    """
    from ingesta.mercados_series import catalogo, visibilidad
    from ingesta.mercados_series.contrato import primera_decision_vec
    e = _entrada(id_)
    if e["metodo"] != "calendario":
        raise ValueError(f"{id_}: solo para series 'calendario'")
    r = retraso(id_)
    r = r[r["clase"] == "real"].copy()
    clave = e["publicador"]
    unicos = r["fecha_referencia"].drop_duplicates()
    disp = {d: visibilidad.disponible_publicador(clave, d) for d in unicos}
    r["disponible_regla"] = r["fecha_referencia"].map(disp)
    r["dia_regla"] = pd.to_datetime(r["disponible_regla"].dt.tz_convert("America/New_York").dt.date)
    r["dias"] = (r["primera_vintage"] - r["dia_regla"]).dt.days
    exc = catalogo.cargar_excepciones()
    exc = exc[exc["serie"] == f"fred:{id_}"]
    r["excepcion_repo"] = r["fecha_referencia"].isin(pd.to_datetime(exc["fecha_referencia"]))
    pubs = visibilidad.cargar_publicaciones(catalogo=False)["publicadores"]
    p = pubs[clave]
    hora_v = r["primera_vintage"].map(lambda d: visibilidad.disponible_publicacion(
        d, p["hora"], p["huso"], pd.Timedelta(minutes=int(p.get("margen_min") or 0))))
    alf = primera_decision_vec(pd.Series(pd.to_datetime(hora_v, utc=True)))
    r["fecha_publicacion_alfred"] = np.maximum(alf.to_numpy(), primera_decision_vec(r["disponible_regla"]).to_numpy())
    r["fecha_publicacion_alfred"] = pd.to_datetime(r["fecha_publicacion_alfred"])
    det = r[["serie", "fecha_referencia", "dia_regla", "primera_vintage", "dias", "excepcion_repo",
             "fecha_publicacion_repo", "fecha_publicacion_alfred"]].reset_index(drop=True)

    def resumen(g: pd.DataFrame) -> dict:
        tarde = g["dias"] > 0
        return {"serie": id_, "publicador": clave, "n": len(g), "n_igual": int((g["dias"] == 0).sum()),
                "n_alfred_mas_tarde": int(tarde.sum()), "n_alfred_antes": int((g["dias"] < 0).sum()),
                "n_excepciones_repo": int(g["excepcion_repo"].sum()),
                "n_mas_tarde_sin_excepcion": int((tarde & ~g["excepcion_repo"]).sum()),
                "n_repo_antes_que_alfred": int((g["fecha_publicacion_repo"] < g["fecha_publicacion_alfred"]).sum()),
                "n_excepcion_sin_retraso": int((~tarde & g["excepcion_repo"]).sum()),
                "dias_tarde_max": g.loc[tarde, "dias"].max()}

    return _por_ventana(det, "fecha_referencia", resumen), det


# --------------------------------------------------------------------------- #
# Doble camino de descarga
# --------------------------------------------------------------------------- #
def contraste_caminos(id_: str, n: int = 24, semilla: int = 0) -> pd.DataFrame:
    """Formulario de descarga (tiempo real) frente a ``alfredgraph.csv`` en una muestra de ``n`` vintages: la
    mitad de los 2 últimos años (1 en las diarias) y la mitad repartida desde la primera. En las diarias cada instantánea se recorta
    a los 30 días previos a la vintage (``cosd``/``coed``) para no bajar miles de filas por vintage.
    Por vintage: ``serie, vintage, n_graph, n_tiempo_real, n_comunes, n_distintos, dif_max``.
    """
    tr, vd = _tr(id_), _vd(id_)
    rng = np.random.default_rng(semilla)
    diaria = _frecuencia(id_) == "diaria"
    # diarias: las recientes dentro de un año (caben en una sola petición recortada con cosd/coed)
    recientes = vd[vd >= CORTE - pd.DateOffset(years=1 if diaria else 2)]
    a = rng.choice(recientes, size=min(n // 2, len(recientes)), replace=False) if len(recientes) else []
    b = vd[np.linspace(0, len(vd) - 1, n - len(a)).round().astype(int)]
    muestra = sorted(set(pd.DatetimeIndex(a)) | set(b))
    tam = muestra_eeuu.MAX_VINTAGES_GRAPH
    tandas: list[tuple[list, str | None, str | None]] = []
    if not diaria:
        tandas = [(muestra[k:k + tam], None, None) for k in range(0, len(muestra), tam)]
    else:
        # tandas de hasta 12 vintages con una sola ventana de observación [primera − 30 días, última];
        # si la tanda abarca más de 400 días, cada vintage va sola con su ventana
        for k in range(0, len(muestra), tam):
            g = muestra[k:k + tam]
            if (g[-1] - g[0]).days > 400:
                tandas += [([v], (v - pd.Timedelta(days=30)).strftime("%Y-%m-%d"), v.strftime("%Y-%m-%d")) for v in g]
            else:
                tandas.append((g, (g[0] - pd.Timedelta(days=30)).strftime("%Y-%m-%d"), g[-1].strftime("%Y-%m-%d")))
    pares = [(g, muestra_eeuu.vintages_graph(id_, g, cosd=c, coed=e), c, e) for g, c, e in tandas]
    out = []
    for g, gr, cosd, coed in pares:
        for v in g:
            x = gr[gr["vintage"] == v].set_index("fecha_referencia")["valor"]
            y = muestra_eeuu.instantanea(tr, v)
            if cosd:
                y = y[(y.index >= pd.Timestamp(cosd)) & (y.index <= pd.Timestamp(coed))]
            comunes = x.index.intersection(y.index)
            dx = (x.reindex(comunes) - y.reindex(comunes)).abs()
            ambos_nan = x.reindex(comunes).isna() & y.reindex(comunes).isna()
            distintos = (dx > 1e-9) | (x.reindex(comunes).isna() ^ y.reindex(comunes).isna())
            out.append({"serie": id_, "vintage": v, "n_graph": int(x.notna().sum()), "n_tiempo_real": int(y.notna().sum()),
                        "n_comunes": len(comunes), "n_distintos": int((distintos & ~ambos_nan).sum()),
                        "dif_max": float(dx.max()) if dx.notna().any() else 0.0})
    return pd.DataFrame(out)


# --------------------------------------------------------------------------- #
# i) Contraste con el corpus
# --------------------------------------------------------------------------- #
def contraste_corpus(id_: str) -> pd.DataFrame | None:
    """Base curada del corpus frente a la muestra pública (si existe ``INGESTA_CORPUS_DIR`` con
    ``mercados_series/series/base_curada.parquet``; si no, None). Por ventana: ``n_curada, n_muestra, n_comunes``
    (clave periodo + vintage), ``n_fecha_distinta``, ``n_valor_distinto``, ``dif_valor_max``, ``n_solo_curada``,
    ``n_solo_muestra`` (filas publicadas hasta el menor de los dos máximos de ``fecha_publicacion``)."""
    corpus = os.environ.get("INGESTA_CORPUS_DIR")
    if not corpus:
        return None
    ruta = Path(corpus) / "mercados_series" / "series" / "base_curada.parquet"
    if not ruta.is_file():
        return None
    import pyarrow.parquet as pq
    sid = f"fred:{id_}"
    cur = pq.read_table(ruta, filters=[("serie", "=", sid)]).to_pandas()
    if cur.empty:
        return None
    for c in ("fecha_referencia", "fecha_publicacion"):
        cur[c] = pd.to_datetime(cur[c])
    mue = _tabla(id_)
    tope = min(cur["fecha_publicacion"].max(), mue["fecha_publicacion"].max())
    cur, mue = cur[cur["fecha_publicacion"] <= tope], mue[mue["fecha_publicacion"] <= tope]
    m = cur.merge(mue, on=["fecha_referencia", "vintage"], how="outer", suffixes=("_cur", "_mue"), indicator=True)

    def resumen(g: pd.DataFrame) -> dict:
        b = g[g["_merge"] == "both"]
        dv = (b["valor_cur"] - b["valor_mue"]).abs()
        return {"serie": id_, "tope_publicacion": tope.date(), "n_curada": int((g["_merge"] != "right_only").sum()),
                "n_muestra": int((g["_merge"] != "left_only").sum()), "n_comunes": len(b),
                "n_fecha_distinta": int((b["fecha_publicacion_cur"] != b["fecha_publicacion_mue"]).sum()),
                "n_valor_distinto": int(((dv > 1e-9) | (b["valor_cur"].isna() ^ b["valor_mue"].isna())).sum()),
                "dif_valor_max": float(dv.max()) if dv.notna().any() else 0.0,
                "n_solo_curada": int((g["_merge"] == "left_only").sum()),
                "n_solo_muestra": int((g["_merge"] == "right_only").sum())}

    return _por_ventana(m, "fecha_referencia", resumen)


# --------------------------------------------------------------------------- #
# Todo junto
# --------------------------------------------------------------------------- #
def medir(id_: str, red: bool = True) -> dict[str, Any]:
    """Todas las medidas de una variable en un diccionario de DataFrames. ``red=False`` omite las que piden
    descargas nuevas (``contraste_caminos``, G.17 oficial) si no están en caché."""
    res: dict[str, Any] = {
        "calendario": calendario_vintages(id_),
        "contraste_calendario": contraste_calendario(id_)[0],
        "excepciones_calendario": contraste_calendario(id_)[1],
        "cierres": cierres_gobierno(id_),
        "retraso": resumen_retraso(id_),
        "decision": resumen_decision(id_),
        "contraste_primera": contraste_primera(id_),
        "revisiones": resumen_revisiones(id_),
        "abanicos": pd.concat([abanico(id_, p) for p in casos_abanico(id_)], ignore_index=True)
        if _frecuencia(id_) != "diaria" else pd.DataFrame(),
        "anterior_alfred": anterior_alfred(id_),
        "unidad": resumen_unidad(id_) if _frecuencia(id_) != "diaria" else pd.DataFrame(),
        "relleno": relleno_historia(id_)[0],
        "corpus": contraste_corpus(id_),
    }
    if _entrada(id_)["metodo"] == "calendario":
        res["excepciones_diarias"] = contraste_excepciones(id_)[0]
        if hora_publicacion_es_h15(id_):
            res["h15_oficial"] = contraste_publicacion_oficial_h15(id_)
    if red:
        res["caminos"] = contraste_caminos(id_)
        if id_ == "INDPRO":
            res["g17_oficial"] = contraste_oficial_g17(id_)[0]
    return res


def _imprimir(titulo: str, df: pd.DataFrame | None, cols: list[str] | None = None) -> None:
    print(f"\n--- {titulo}")
    if df is None or (isinstance(df, pd.DataFrame) and df.empty):
        print("(nada)")
        return
    print((df[cols] if cols else df).to_string(index=False))


if __name__ == "__main__":
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_colwidth", 70)
    print(muestra_eeuu.descargar_todo())
    _imprimir("h) horas asumidas", horas_publicador())
    for i in IDS:
        print(f"\n================ {i} ({_entrada(i)['metodo']}, {_frecuencia(i)}) ================")
        r = medir(i)
        cal = r["calendario"]
        _imprimir("a) calendario de vintages (todas las décadas)", cal[cal["decada"] == "todas"])
        _imprimir("b) patrón del publicador", r["contraste_calendario"])
        _imprimir("b) cierres del Gobierno", r["cierres"])
        if "g17_oficial" in r:
            _imprimir("b) G.17 oficial frente a ALFRED", r["g17_oficial"])
        ret = r["retraso"]
        _imprimir("c) retraso (todos los años)", ret[ret["anio"] == "todos"])
        _imprimir("c) sesión de decisión del repo frente a la vintage", r["decision"])
        _imprimir("c) doble cálculo de la primera publicación", r["contraste_primera"])
        _imprimir("d) revisiones de la variación", r["revisiones"])
        if len(r["abanicos"]):
            ab = r["abanicos"].groupby("fecha_referencia").agg(n=("vintage", "size"), primera=("variacion", "first"),
                                                              ultima=("variacion", "last")).reset_index()
            _imprimir("d) abanicos (variación en la primera y en la última vintage)", ab)
        _imprimir("e) anterior a ALFRED", r["anterior_alfred"])
        _imprimir("f) unidad por vintage", r["unidad"])
        _imprimir("g) relleno de historia", r["relleno"])
        if "excepciones_diarias" in r:
            _imprimir("diarias: regla frente a ALFRED", r["excepciones_diarias"])
        c = r["caminos"]
        print(f"\n--- doble camino (formulario vs alfredgraph): {len(c)} vintages, {int(c['n_distintos'].sum())} "
              f"valores distintos, dif. máx. {c['dif_max'].max():.6g}")
        _imprimir("i) contraste con el corpus", r["corpus"])
