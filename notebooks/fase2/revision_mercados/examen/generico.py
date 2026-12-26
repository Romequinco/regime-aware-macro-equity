"""Medidas genéricas del examen, iguales para las 10 variables (PRUEBA, solo lectura).

Todas reciben la tabla larga del contrato (``contrato.COLUMNAS``) y, donde tiene sentido, una ventana de
``contrato.ventanas()``. ``doble(fn, ...)`` calcula una medida con las dos ventanas y devuelve la comparación.

Vocabulario:

- **vista al corte**: lo que ve un agente el día del corte (por periodo, la última versión publicada hasta entonces).
- **primera publicación**: por periodo, la primera versión que se hizo visible.
- **fin del periodo**: último día del mes o trimestre; el propio día en diarias y semanales (la fecha de FRED de una
  semanal ya es el fin de la semana).
"""
from __future__ import annotations

from typing import Any, Callable

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from . import contrato

# --------------------------------------------------------------------------- #
# Vistas
# --------------------------------------------------------------------------- #


def vista_asof(df: pd.DataFrame, fecha: Any) -> pd.DataFrame:
    """Por periodo, la fila con mayor ``fecha_publicacion <= fecha`` (empate: mayor ``vintage``)."""
    t = pd.Timestamp(fecha)
    v = df[df["fecha_publicacion"] <= t]
    v = v.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"])
    return v.groupby("fecha_referencia", as_index=False).tail(1).reset_index(drop=True)


def primeras(df: pd.DataFrame) -> pd.DataFrame:
    """Por periodo, la primera versión publicada."""
    v = df.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"])
    return v.groupby("fecha_referencia", as_index=False).head(1).reset_index(drop=True)


def fin_periodo(fechas: pd.Series, frecuencia: str) -> pd.Series:
    f = pd.to_datetime(fechas)
    if frecuencia == "mensual":
        return f + pd.offsets.MonthEnd(0)
    if frecuencia == "trimestral":
        return f + pd.offsets.QuarterEnd(0)
    if frecuencia == "anual":
        return f + pd.offsets.YearEnd(0)
    return f


#: sesiones reales de la bolsa de EE. UU. (las de ^GSPC en la curada) para la serie que se examina, o None: calendario
#: federal. Lo fija ``examen_serie.examinar`` en las series de Yahoo; el federal contaba como hueco Viernes Santo, el
#: 11-S o el cierre bancario de 1933 (auditoría 2026-12-24)
SESIONES: pd.DatetimeIndex | None = None


def periodos_esperados(desde: pd.Timestamp, hasta: pd.Timestamp, frecuencia: str,
                       ejemplo: pd.Series | None = None) -> pd.DatetimeIndex:
    """Calendario teórico de periodos (diarias: hábiles de EE. UU. sin festivos federales, aproximado)."""
    if frecuencia == "mensual":
        return pd.date_range(desde, hasta, freq="MS")
    if frecuencia == "trimestral":
        return pd.date_range(desde, hasta, freq="QS")
    if frecuencia == "anual":
        return pd.date_range(desde, hasta, freq="YS")
    if frecuencia == "semanal":
        dia = pd.Timestamp(ejemplo.iloc[0]).day_name()[:3].upper() if ejemplo is not None and len(ejemplo) else "SAT"
        return pd.date_range(desde, hasta, freq=f"W-{dia}")
    if SESIONES is not None:
        return SESIONES[(SESIONES >= desde) & (SESIONES <= hasta)]
    festivos = USFederalHolidayCalendar().holidays(desde, hasta)
    return pd.bdate_range(desde, hasta).difference(festivos)


# --------------------------------------------------------------------------- #
# 1 · Cobertura y nulos
# --------------------------------------------------------------------------- #

def tipo_nulo(nota: Any) -> str:
    """Clasifica un valor nulo por su nota (los tipos del hallazgo N01 del saneado)."""
    n = str(nota or "").lower()
    if not n:
        return "sin nota (no debería existir)"
    if "retirad" in n or "ausente" in n:
        return "retirado en un vintage posterior"
    if "'.'" in n or "no publicado" in n or "hueco" in n:
        return "hueco de la fuente"
    if "festivo" in n or "cerrado" in n:
        return "festivo / mercado cerrado"
    return "otro: " + n[:60]


def cobertura(df: pd.DataFrame, frecuencia: str, corte: pd.Timestamp,
              ventana: tuple[pd.Timestamp | None, pd.Timestamp]) -> dict[str, Any]:
    """Qué ve un agente al corte dentro de la ventana: periodos, huecos de calendario y nulos."""
    v = contrato.recortar(vista_asof(df, corte), ventana)
    filas = contrato.recortar(df, ventana)
    if v.empty:
        return {"periodos_visibles": 0}
    desde = ventana[0] if ventana[0] is not None else v["fecha_referencia"].min()
    desde = max(pd.Timestamp(desde), v["fecha_referencia"].min())
    esperados = periodos_esperados(desde, v["fecha_referencia"].max(), frecuencia, v["fecha_referencia"])
    presentes = pd.DatetimeIndex(v["fecha_referencia"])
    faltan = esperados.difference(presentes)
    nulos = v["valor"].isna()
    return {
        "desde": v["fecha_referencia"].min().date(), "hasta": v["fecha_referencia"].max().date(),
        "periodos_visibles": len(v), "periodos_esperados": len(esperados),
        "huecos_calendario": len(faltan), "pct_huecos": round(100 * len(faltan) / max(len(esperados), 1), 2),
        "nulos_vista": int(nulos.sum()), "pct_nulos_vista": round(100 * nulos.mean(), 2),
        "filas": len(filas), "filas_nulas": int(filas["valor"].isna().sum()),
        "vintages": filas["vintage"].nunique(),
    }


def huecos(df: pd.DataFrame, frecuencia: str, corte: pd.Timestamp,
           ventana: tuple[pd.Timestamp | None, pd.Timestamp], minimo: int = 1) -> pd.DataFrame:
    """Rachas de periodos que faltan en la vista al corte (``minimo`` periodos seguidos o más)."""
    v = contrato.recortar(vista_asof(df, corte), ventana)
    if v.empty:
        return pd.DataFrame(columns=["desde", "hasta", "periodos"])
    desde = max(pd.Timestamp(ventana[0] or v["fecha_referencia"].min()), v["fecha_referencia"].min())
    esp = periodos_esperados(desde, v["fecha_referencia"].max(), frecuencia, v["fecha_referencia"])
    falta = pd.Series(~esp.isin(pd.DatetimeIndex(v["fecha_referencia"])), index=esp)
    grupo = (falta != falta.shift()).cumsum()
    out = [(g.index[0], g.index[-1], len(g)) for _, g in falta[falta].groupby(grupo[falta])]
    r = pd.DataFrame(out, columns=["desde", "hasta", "periodos"])
    return r[r["periodos"] >= minimo].sort_values("periodos", ascending=False).reset_index(drop=True)


def nulos_por_tipo(df: pd.DataFrame, corte: pd.Timestamp,
                   ventana: tuple[pd.Timestamp | None, pd.Timestamp]) -> pd.DataFrame:
    """Nulos de todas las filas y de la vista al corte, por tipo (según su nota)."""
    filas = contrato.recortar(df, ventana)
    vista = contrato.recortar(vista_asof(df, corte), ventana)
    a = filas.loc[filas["valor"].isna(), "nota"].map(tipo_nulo).value_counts().rename("en_filas")
    b = vista.loc[vista["valor"].isna(), "nota"].map(tipo_nulo).value_counts().rename("en_vista_al_corte")
    return pd.concat([a, b], axis=1).fillna(0).astype(int).rename_axis("tipo").reset_index()


# --------------------------------------------------------------------------- #
# 2 · Outliers
# --------------------------------------------------------------------------- #

def transformar(v: pd.DataFrame) -> tuple[pd.Series, str]:
    """Variación que se examina: log-diferencia si el nivel es siempre positivo y no es una tasa; si no, diferencia."""
    x = v.set_index("fecha_referencia")["valor"].astype(float)
    unidad = str(v["unidad"].iloc[-1]).lower() if "unidad" in v.columns and len(v) else ""
    es_tasa = "%" in unidad or "porcentaje" in unidad or "percent" in unidad
    if (x.dropna() > 0).all() and not es_tasa and x.dropna().max() / max(x.dropna().min(), 1e-12) > 3:
        return np.log(x).diff(), "log-diferencia"
    return x.diff(), "diferencia"


VENTANA_ESCALA = {"diaria": 1260, "semanal": 260, "mensual": 60, "trimestral": 20, "anual": 10}


def _frecuencia_de(idx: pd.DatetimeIndex) -> str:
    dias = float(np.median(np.diff(idx.values).astype("timedelta64[D]").astype(float))) if len(idx) > 2 else 30
    return "diaria" if dias < 5 else "semanal" if dias < 10 else "mensual" if dias < 40 else \
        "trimestral" if dias < 120 else "anual"


def outliers(df: pd.DataFrame, corte: pd.Timestamp, ventana: tuple[pd.Timestamp | None, pd.Timestamp],
             umbral: float = 6.0, revisados: dict[str, str] | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Saltos robustos en la vista al corte: z = (Δ − mediana local) / (1,4826 · MAD local) con |z| ≥ ``umbral``.

    La escala (mediana y MAD) se calcula **dentro de la ventana**, así que un mismo salto puede ser outlier en
    2007–2026 y no en toda la historia (o al revés): por eso se compara. ``revisados``: picos ya revisados a mano
    como movimientos reales (fecha → motivo); se listan con su motivo y no cuentan como picos.
    """
    completa = vista_asof(df, corte).dropna(subset=["valor"])
    _, como = transformar(completa)            # la transformación se decide con toda la historia, igual en las dos
    v = contrato.recortar(completa, ventana)
    x = v.set_index("fecha_referencia")["valor"].astype(float)
    d = (np.log(x).diff() if como == "log-diferencia" else x.diff()).dropna()
    if len(d) < 10:
        return pd.DataFrame(columns=["fecha_referencia", "variacion", "z"]), {"transformacion": como, "n": len(d)}
    # escala LOCAL: mediana y MAD móviles centradas (unos 5 años), para no marcar como outlier toda una época de
    # volatilidad alta (los tipos de 1980-81); con poca historia, la escala global de la ventana
    w = VENTANA_ESCALA.get(_frecuencia_de(d.index), 60)
    med = d.rolling(w, center=True, min_periods=max(10, w // 3)).median().fillna(d.median())
    mad = 1.4826 * (d - med).abs().rolling(w, center=True, min_periods=max(10, w // 3)).median()
    glob = 1.4826 * (d - d.median()).abs().median()
    # una dispersión de 1e-15 (serie que casi no cambia) es ruido de coma flotante, no una escala: da z de 1e13
    ruido = 1e-6 * float(d.std() or 0)
    mad = mad.fillna(glob).where(lambda m: m > ruido, glob if glob > ruido else d.std())
    z = (d - med) / mad
    sel = z[z.abs() >= umbral]
    # pico aislado: salto extremo que se deshace en el periodo siguiente (firma típica de un error de dato)
    zs = z.shift(-1)
    pico = (z.abs() >= umbral) & (zs.abs() >= umbral) & (np.sign(z) != np.sign(zs)) \
        & ((d + d.shift(-1)).abs() <= 0.25 * d.abs())
    rev = {pd.Timestamp(k): v for k, v in (revisados or {}).items()}
    pico &= ~pico.index.isin(list(rev))
    tipo = np.where(pico[sel.index], "pico aislado (se deshace): revisar a mano", "movimiento")
    tipo = [f"revisado a mano: {rev[f]}" if f in rev else t for f, t in zip(sel.index, tipo)]
    out = pd.DataFrame({"fecha_referencia": sel.index, "variacion": d[sel.index].values, "z": sel.values,
                        "tipo": tipo})
    n_pico = int(pico.sum())
    return out.sort_values("z", key=np.abs, ascending=False).reset_index(drop=True), {
        "transformacion": como, "n": len(d), "outliers": len(out), "pct_outliers": round(100 * len(out) / len(d), 3),
        "picos_aislados": n_pico, "pct_picos": round(100 * n_pico / len(d), 3),
        "z_max": round(float(z.abs().max()), 1)}


def rachas_planas(df: pd.DataFrame, corte: pd.Timestamp, ventana: tuple[pd.Timestamp | None, pd.Timestamp],
                  minimo: int) -> pd.DataFrame:
    """Tramos de ``minimo`` periodos o más con el mismo valor exacto (dato congelado o relleno)."""
    v = contrato.recortar(vista_asof(df, corte), ventana).dropna(subset=["valor"]).reset_index(drop=True)
    if v.empty:
        return pd.DataFrame(columns=["desde", "hasta", "periodos", "valor"])
    g = (v["valor"] != v["valor"].shift()).cumsum()
    r = v.groupby(g).agg(desde=("fecha_referencia", "first"), hasta=("fecha_referencia", "last"),
                         periodos=("valor", "size"), valor=("valor", "first"))
    return r[r["periodos"] >= minimo].sort_values("periodos", ascending=False).reset_index(drop=True)


def revision_variacion(df: pd.DataFrame, corte: pd.Timestamp) -> tuple[pd.DataFrame, str]:
    """Revisión de la VARIACIÓN de cada periodo: la de hoy menos la de su primera publicación.

    La variación de la primera publicación se calcula con el periodo anterior tal como se veía ese mismo día (la
    misma vintage y, por tanto, la misma base), así que es comparable aunque la serie cambie de año base. En
    log-diferencias se expresa en %; en diferencias, en la unidad de la serie.
    """
    vista = vista_asof(df, corte).dropna(subset=["valor"]).set_index("fecha_referencia")["valor"]
    _, como = transformar(vista_asof(df, corte).dropna(subset=["valor"]))
    f = (lambda a, b: 100 * np.log(a / b)) if como == "log-diferencia" else (lambda a, b: a - b)
    var_corte = pd.Series(f(vista.to_numpy()[1:], vista.to_numpy()[:-1]), index=vista.index[1:])
    p = primeras(df).dropna(subset=["valor"])
    filas = []
    for pub, g in p.groupby("fecha_publicacion"):
        ver = vista_asof(df, pub).dropna(subset=["valor"]).set_index("fecha_referencia")["valor"]
        idx = ver.index
        for t, val in zip(g["fecha_referencia"], g["valor"]):
            k = idx.searchsorted(t)
            if k == 0 or k > len(idx) or idx[k - 1] >= t:
                continue
            filas.append((t, f(val, ver.iloc[k - 1])))
    prim = pd.Series(dict(filas), dtype=float).sort_index()
    out = pd.DataFrame({"var_primera": prim, "var_corte": var_corte}).dropna()
    out["revision"] = out["var_corte"] - out["var_primera"]
    return out.rename_axis("fecha_referencia").reset_index(), ("puntos de % de variación" if como == "log-diferencia"
                                                               else "unidades de la serie")


# --------------------------------------------------------------------------- #
# 3 · Fechas: retraso, métodos y look-ahead
# --------------------------------------------------------------------------- #

BLOQUE = {"diaria": 10, "semanal": 3, "mensual": 3, "trimestral": 2, "anual": 2}


def retraso(df: pd.DataFrame, frecuencia: str) -> pd.DataFrame:
    """Días desde el fin del periodo hasta su primera publicación visible, periodo a periodo.

    ``carga_en_bloque``: la publicación que trae el periodo trae también otros muchos periodos nuevos a la vez (la
    historia cargada de golpe al arrancar la serie o al rellenarla). Su «retraso» no es un retraso de publicación:
    se enseña aparte y no entra en el resumen.
    """
    p = primeras(df)
    fin = fin_periodo(p["fecha_referencia"], frecuencia)
    nuevos = p.groupby("fecha_publicacion")["fecha_referencia"].transform("size")
    return pd.DataFrame({"fecha_referencia": p["fecha_referencia"], "fin_periodo": fin,
                         "primera_publicacion": p["fecha_publicacion"],
                         "dias": (p["fecha_publicacion"] - fin).dt.days,
                         "carga_en_bloque": nuevos > BLOQUE.get(frecuencia, 3),
                         "metodo": p["metodo_publicacion"], "nota": p["nota"]})


def ediciones_raras(df: pd.DataFrame, ventana: tuple[pd.Timestamp | None, pd.Timestamp], minimo: int = 30,
                    umbral: float = 0.5) -> list[str]:
    """Ediciones que revisan ``minimo`` periodos o más y cuyos valores nuevos casi no se parecen a los que sustituyen
    (correlación < ``umbral``) y que la edición siguiente deshace (vuelve más cerca de lo de antes): historia desplazada
    o de otra magnitud (auditoría 2026-12-24, fred:BBKMGDP). Una revisión anual grande que se queda no cuenta."""
    t = contrato.recortar(df, ventana).dropna(subset=["valor"]).sort_values(
        ["fecha_referencia", "fecha_publicacion", "vintage"], kind="mergesort")
    g = t.groupby("fecha_referencia")["valor"]
    t = t.assign(previo=g.shift(), siguiente=g.shift(-1)).dropna(subset=["previo"])
    out = []
    for v, g in t.groupby(t["vintage"].astype(str)):
        if len(g) >= minimo and g["valor"].std() > 0 and g["previo"].std() > 0 \
                and np.corrcoef(g["valor"], g["previo"])[0, 1] < umbral:
            s = g.dropna(subset=["siguiente"])
            if s.empty or (s["siguiente"] - s["previo"]).abs().mean() < (s["siguiente"] - s["valor"]).abs().mean():
                out.append(str(v))
    return out


def retraso_resumen(r: pd.DataFrame, ventana: tuple[pd.Timestamp | None, pd.Timestamp]) -> dict[str, Any]:
    rr = contrato.recortar(r, ventana)
    x = rr.loc[~rr["carga_en_bloque"], "dias"]
    # con todos los meses, también los que llegan juntos en una edición anual (French): lo que espera de verdad un agente
    todos = {"mediana_dias_todos": float(rr["dias"].median()), "max_dias_todos": int(rr["dias"].max())} if len(rr) else {}
    if x.empty:
        return {"periodos_en_bloque": int(rr["carga_en_bloque"].sum())} | todos
    return todos | {"mediana_dias": float(x.median()), "p10_dias": float(x.quantile(.1)), "p90_dias": float(x.quantile(.9)),
            "max_dias": int(x.max()), "min_dias": int(x.min()), "periodos_en_bloque": int(rr["carga_en_bloque"].sum())}


ETIQUETAS_NOTA = {
    "posible fuga de revisiones": "posible fuga de revisiones",
    "anterior a alfred": "anterior a ALFRED",
    "no medible": "fecha no medible",
    "conservador": "tramo conservador",
    "re-estimad": "re-estimado entero",
    "unidad del vintage": "unidad por vintage",
}


def metodos_por_anio(df: pd.DataFrame) -> pd.DataFrame:
    """% de periodos por año según cómo se fechó su primera publicación (método y marcas de la nota)."""
    p = primeras(df).copy()
    p["anio"] = p["fecha_referencia"].dt.year
    tab = pd.crosstab(p["anio"], p["metodo_publicacion"], normalize="index") * 100
    nota = p["nota"].fillna("").str.lower()
    for clave, etiqueta in ETIQUETAS_NOTA.items():
        m = nota.str.contains(clave, regex=False)
        if m.any():
            tab["nota: " + etiqueta] = m.groupby(p["anio"]).mean() * 100
    return tab.fillna(0).round(1)


def marcas_resumen(df: pd.DataFrame, ventana: tuple[pd.Timestamp | None, pd.Timestamp]) -> dict[str, float]:
    """% de filas de la ventana con cada método y cada marca de fiabilidad de la nota."""
    f = contrato.recortar(df, ventana)
    if f.empty:
        return {}
    out = {f"metodo {k}": round(100 * v, 2) for k, v in f["metodo_publicacion"].value_counts(normalize=True).items()}
    nota = f["nota"].fillna("").str.lower()
    for clave, etiqueta in ETIQUETAS_NOTA.items():
        out[f"nota {etiqueta}"] = round(100 * nota.str.contains(clave, regex=False).mean(), 2)
    return out


def _a_contrato_repo(df: pd.DataFrame) -> pd.DataFrame:
    """La tabla con las columnas que pide ``ingesta.mercados_series.tools.get_serie`` para una base en memoria."""
    t = df.drop(columns=["origen"]).copy()
    d = pd.to_datetime(t["disponible_utc"])
    t["disponible_utc"] = d.dt.tz_localize("UTC") if d.dt.tz is None else d.dt.tz_convert("UTC")
    if "unidad" not in t:
        t["unidad"] = "sin unidad (muestra)"
    if "divisa" not in t:
        t["divisa"] = None
    t["nota"] = t["nota"].where(t["nota"].notna() | t["valor"].notna(), "hueco (muestra)")
    return t


def lookahead(df: pd.DataFrame, id_: str, frecuencia: str, corte: pd.Timestamp, *,
              n_fechas: int = 60, semilla: int = 0) -> pd.DataFrame:
    """Invariantes del TimeGate, una fila por comprobación (``fallan`` = 0 es lo bueno).

    1-3 miran la tabla; 4-6 llaman a la tool real ``get_serie`` del Tema 1 con la tabla como base en memoria, en
    ``n_fechas`` fechas al azar más los días clave (Lehman, COVID), y la comparan con un cálculo propio.
    """
    filas = []
    fin = fin_periodo(df["fecha_referencia"], frecuencia)
    m = df["fecha_publicacion"] < df["fecha_referencia"]
    filas.append(("publicación ≥ fecha de referencia", len(df), int(m.sum()), "contrato del Tema 1"))
    m = (df["fecha_publicacion"] <= fin) & df["valor"].notna()
    filas.append(("publicación > fin del periodo (nada visible antes de que acabe)", len(df), int(m.sum()),
                  "más estricta que el contrato; en diarias, el mismo día cuenta como fallo"))
    disp = df["disponible_utc"].dropna()
    if len(disp):
        from ingesta.mercados_series import visibilidad
        dec = disp.map(visibilidad.primera_decision)
        m = dec > df.loc[disp.index, "fecha_publicacion"]
        filas.append(("disponible_utc coherente (primera decisión ≤ fecha_publicacion)", len(disp), int(m.sum()),
                      f"{len(disp)} filas con hora"))
    m = df["fecha_publicacion"] > corte
    filas.append(("nada publicado después del corte", len(df), int(m.sum()), f"corte {corte.date()}"))

    from ingesta.mercados_series import tools
    base = _a_contrato_repo(df)
    rng = np.random.default_rng(semilla)
    lo = max(df["fecha_publicacion"].min(), pd.Timestamp("1990-01-01"))
    dias = pd.to_datetime(rng.integers(lo.value // 86_400_000_000_000, corte.value // 86_400_000_000_000,
                                       n_fechas), unit="D")
    fechas = sorted(set(dias.normalize()) | {pd.Timestamp("2008-09-15"), pd.Timestamp("2020-03-16"), corte})
    futuras = distintas = err = 0
    for t in fechas:
        try:
            r = tools.get_serie(id_, t.date().isoformat(), base=base, alias={})
        except KeyError:
            continue
        except Exception:  # noqa: BLE001 — se cuenta como fallo de la comprobación
            err += 1
            continue
        datos = r.datos
        if "fecha_publicacion" in datos and (pd.to_datetime(datos["fecha_publicacion"]) > t).any():
            futuras += 1
        propia = vista_asof(df, t)
        a = pd.to_numeric(datos["valor"], errors="coerce").to_numpy()
        b = propia["valor"].to_numpy()
        if len(a) != len(b) or not np.allclose(a, b, equal_nan=True):
            distintas += 1
    filas.append(("get_serie no devuelve nada publicado después de la fecha", len(fechas), futuras,
                  "tool real del Tema 1, base en memoria"))
    filas.append(("get_serie = cálculo propio de la vista as-of", len(fechas), distintas, "mismo número de periodos y valores"))
    filas.append(("get_serie responde sin error", len(fechas), err, ""))

    # el pasado no se pierde: lo visible en t1 sigue visible (con algún valor o nota) en t2 > t1
    perdidos = 0
    for t1, t2 in zip(fechas[:-1], fechas[1:]):
        a = set(vista_asof(df, t1)["fecha_referencia"])
        b = set(vista_asof(df, t2)["fecha_referencia"])
        perdidos += len(a - b)
    filas.append(("solo crece: ningún periodo visible deja de serlo", len(fechas) - 1, perdidos, "pares de fechas seguidas"))
    return pd.DataFrame(filas, columns=["comprobacion", "comprobadas", "fallan", "detalle"])


# --------------------------------------------------------------------------- #
# 4 · Doble ventana y semáforo
# --------------------------------------------------------------------------- #

def doble(fn: Callable[..., dict[str, Any]], *args, corte: pd.Timestamp, **kw) -> pd.DataFrame:
    """Calcula ``fn(..., ventana=...)`` con las dos ventanas y las pone lado a lado (con la diferencia si es numérica)."""
    v = contrato.ventanas(corte)
    a = fn(*args, ventana=v["completa"], **kw)
    b = fn(*args, ventana=v["backtest"], **kw)
    t = pd.DataFrame({"completa": pd.Series(a, dtype=object), "2007–corte": pd.Series(b, dtype=object)})

    def _dif(fila):
        x, y = fila["completa"], fila["2007–corte"]
        if isinstance(x, (int, float, np.number)) and isinstance(y, (int, float, np.number)) and not isinstance(x, bool):
            return round(float(y) - float(x), 3)
        return "" if x == y else "cambia"
    t["diferencia"] = t.apply(_dif, axis=1)
    return t


def semaforo(c: dict, o: dict, la: pd.DataFrame, marcas: dict, extra_rojo: list[str] | None = None,
             extra_ambar: list[str] | None = None) -> tuple[str, list[str]]:
    """Verde / ámbar / rojo de una variable en una ventana, con los motivos.

    Rojo: algún invariante de look-ahead falla, o > 5 % de huecos de calendario o de nulos.
    Ámbar: > 1 % de huecos o nulos, algún pico aislado (salto extremo que se deshace al periodo siguiente: los
    movimientos extremos que no se deshacen, como la COVID, se listan pero no cuentan), > 5 % de filas con posible fuga de revisiones
    o con fecha no medible, o lo que añada la medida específica (ALFRED, fuera de EE. UU.).
    """
    rojo, ambar = list(extra_rojo or []), list(extra_ambar or [])
    fallan = la[la["fallan"] > 0]
    fin = fallan[fallan["comprobacion"].str.startswith("publicación > fin del periodo")]
    fallan = fallan[~fallan["comprobacion"].str.startswith("publicación > fin del periodo")]
    if len(fallan):
        rojo.append("look-ahead: " + "; ".join(fallan["comprobacion"]))
    for f in fin.itertuples():   # visible antes de que acabe su periodo: rojo si pasa del 1 % de las filas
        (rojo if f.fallan > 0.01 * f.comprobadas else ambar).append(
            f"{f.fallan} filas visibles antes de que acabe su periodo")
    for k, nombre in (("pct_huecos", "huecos de calendario"), ("pct_nulos_vista", "nulos al corte")):
        x = c.get(k, 0) or 0
        if x > 5:
            rojo.append(f"{nombre} {x} %")
        elif x > 1:
            ambar.append(f"{nombre} {x} %")
    if (o.get("picos_aislados") or 0) > 0:
        ambar.append(f"{o['picos_aislados']} picos aislados (salto que se deshace)")
    for k in ("nota posible fuga de revisiones", "nota fecha no medible"):
        if (marcas.get(k) or 0) > 5:
            ambar.append(f"{k[5:]} {marcas[k]} % de filas")
    color = "rojo" if rojo else ("ámbar" if ambar else "verde")
    return color, rojo + ambar
