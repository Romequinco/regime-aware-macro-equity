"""``referencia`` de las familias 1, 2 y 7: métricas estándar, motivos y detalle (PRUEBA, solo lectura).

Familias 1 y 2 (``referencia_fred``): ALFRED como referencia de fechas y valores; en las del H.15, además, la fecha
oficial de publicación del H.15 (por si es ALFRED el que va tarde). Familia 7 (``referencia_derivada``): la derivada
recalculada aquí con los componentes de la muestra, la serie equivalente que calcula FRED y las fechas de ALFRED de
los componentes.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .. import alfred as _alfred
from .. import caducidad, contrato, universo
from ..motivos import Motivo
from . import Pendiente, Referencia
from . import fred as F
from . import fred_medidas as M

FUENTE_ALFRED = "ALFRED (formulario público, tiempo real)"
#: abanicos que se guardan para el notebook (con valores: solo en la caché)
ABANICOS = {"fred:PAYEMS": "mensual", "fred:GDPC1": "trimestral"}
ANIO_ABANICO = 2008
PRUDENCIA_DIAS = 30
UMBRAL_PCT = 1.0
#: una fuga de valor es roja si afecta a más del 1 % de los periodos Y su tamaño típico es al menos 0,1 sd de la
#: variación (por debajo es redondeo o una corrección menor de la fuente: ámbar)
FUGA_TAM_ROJO = 0.1
MAX_FILAS_DETALLE = 60


def _ventanas(corte: pd.Timestamp) -> dict[str, tuple]:
    return contrato.ventanas(corte)


def _es_h15(e: dict[str, Any]) -> pd.Timestamp | None:
    """Fecha hasta la que la serie sale de una release oficial con fechas en ALFRED (H.15 o H.10; None si nunca):
    su publicador siempre; las calculadas por FRED con ``previo: fed_h15`` (T10Y2Y, T10Y3M...) hasta su ``hasta``."""
    p = e.get("publicador")
    if p in M.RELEASES:
        return pd.Timestamp("2262-01-01")
    prev = (M._publicadores().get(p) or {}).get("previo") if p else None
    if prev and prev.get("publicador") in M.RELEASES:
        return pd.Timestamp(prev["hasta"])
    return None


def _rid(e: dict[str, Any]) -> int:
    p = e.get("publicador")
    if p in M.RELEASES:
        return M.RELEASES[p]
    return M.RELEASES[(M._publicadores().get(p) or {}).get("previo", {}).get("publicador")]


def _nombre_release(rid: int) -> str:
    return {18: "el H.15 oficial", 17: "la H.10 oficial"}[rid]


def _medida_repo() -> dict[str, dict]:
    """``tablas/publicacion_alfred_medida.csv`` del repo (solo fechas), por serie."""
    f = universo.TABLAS / "publicacion_alfred_medida.csv"
    if not f.exists():
        return {}
    t = pd.read_csv(f)
    return {r["serie"]: r for r in t.to_dict("records")}


def _anuales(d: pd.DataFrame) -> pd.DataFrame:
    """Fechas por año del periodo (solo días, recuentos y %), para ``detalle``."""
    r = d[(d["clase"] == "real") & d["fecha_repo"].notna()].copy()
    if r.empty:
        return pd.DataFrame()
    r["anio"] = r["fecha_referencia"].dt.year
    r["antes"] = r["dias"] < 0
    agg = {"n_real": ("fecha_referencia", "size"), "n_antes": ("antes", "sum"),
           "prudencia_mediana_dias": ("dias", "median"), "retraso_real_mediana_dias": ("dias_retraso", "median")}
    if "va_tarde_estricto" in r:
        r["va_tarde_patron"] = r["va_tarde_patron"].astype(bool)
        r["va_tarde"] = r["antes"] & (r["va_tarde_estricto"] | r["va_tarde_patron"])
        agg["n_va_tarde"] = ("va_tarde", "sum")
        agg["n_confirmado_oficial"] = ("confirmado_oficial", "sum")
    g = r.groupby("anio").agg(**agg).reset_index()
    g["pct_antes"] = (100 * g["n_antes"] / g["n_real"]).round(2)
    return g


def _detalle_antes(d: pd.DataFrame) -> pd.DataFrame:
    a = d[(d["clase"] == "real") & (d["dias"] < 0)]
    if "va_tarde_estricto" in a:
        a = a.assign(explicado=a["va_tarde_estricto"] | a["va_tarde_patron"])
    cols = [c for c in ("fecha_referencia", "primera_vintage", "decision_ref", "fecha_repo", "dias", "h15_oficial",
                        "explicado", "confirmado_oficial") if c in a]
    out = a[cols].head(MAX_FILAS_DETALLE).copy()
    for c in ("fecha_referencia", "primera_vintage", "decision_ref", "fecha_repo", "h15_oficial"):
        if c in out:
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.attrs["recortado"] = len(a) > MAX_FILAS_DETALLE
    return out.reset_index(drop=True)


def _anterior(d: pd.DataFrame, ventana: tuple, v0: pd.Timestamp) -> dict[str, Any]:
    g = d[M.en_ventana(d["fecha_referencia"], ventana) & d["fecha_repo"].notna().to_numpy()]
    ant = g[g["fecha_repo"] < v0]
    return {"anterior_ref_n": int(len(ant)),
            "anterior_ref_pct": M._r(100 * len(ant) / len(g), 2) if len(g) else None,
            "x_anterior_ref_hasta": ant["fecha_referencia"].max().date().isoformat() if len(ant) else None,
            "x_primera_vintage": v0.date().isoformat() if pd.notna(v0) else None,
            "x_periodos_visibles": int(len(g))}


def _motivo_antes(m: dict[str, Any], quien: str = "ALFRED") -> list[Motivo]:
    n = (m.get("ref_n_antes") or 0) - (m.get("ref_va_tarde_n") or 0)
    if n <= 0:
        return []
    pct = 100 * n / max(m["ref_periodos"], 1)
    txt = (f"{n} periodos visibles antes que en {quien} ({pct:.2f} % de {m['ref_periodos']}; hasta "
           f"{m.get('x_dias_antes_max', 0)} días)")
    por = m.get("x_ref_tarde_por", "el H.15 oficial")
    if m.get("x_confirmado_oficial_n"):
        txt += (f"; {m['x_confirmado_oficial_n']} de ellos también antes que la segunda referencia ({por}): fuga "
                "confirmada")
    if m.get("ref_va_tarde_n"):
        txt += (f"; otros {m['ref_va_tarde_n']} los explica {por} (ALFRED cargaba tarde: "
                f"{m.get('x_va_tarde_estricto_n', 0)} probados día a día y {m.get('x_va_tarde_patron_n', 0)} por el "
                "patrón de los viernes)")
    return [Motivo("LA_REF_ANTES", "rojo" if pct > UMBRAL_PCT else "ámbar", txt)]


def _motivo_fuga(m: dict[str, Any]) -> list[Motivo]:
    n = m.get("x_fuga_n_distintos") or 0
    if n <= 0:
        return []
    pct = m["fuga_pct"] or 0
    grave = pct > UMBRAL_PCT and (m.get("fuga_tam_mediana") or 0) >= FUGA_TAM_ROJO
    return [Motivo("FUGA_VALOR", "rojo" if grave else "ámbar",
                   f"{n} periodos ({pct:.2f} % de {m['fuga_n']}) con un valor en su fecha que ALFRED aún no tenía "
                   f"(|dif.| mediana {m['fuga_tam_mediana']} sd de la variación, sesgo {m['fuga_sesgo']:+})")]


def _motivo_prudencia(m: dict[str, Any]) -> list[Motivo]:
    p = m.get("prudencia_mediana_dias")
    if p is not None and p > PRUDENCIA_DIAS:
        return [Motivo("PRUDENCIA", "ámbar", f"la fecha va {p:.0f} días (mediana) por detrás de la primera vintage "
                                             f"de ALFRED")]
    return []


# --------------------------------------------------------------------------- #
# Familias 1 y 2
# --------------------------------------------------------------------------- #
from functools import lru_cache as _lru_esc  # noqa: E402


@_lru_esc(maxsize=1)
def _escaladas_curada() -> frozenset:
    """Series cuyos vintages antiguos reescala la curada a la unidad vigente (``escalas_por_vintage``)."""
    from ingesta.mercados_series import preprocesado
    return frozenset(e["serie"] for e in preprocesado.cargar_plan()["escalas_por_vintage"]["series"] or [])


SERIE_RELEASE = {18: "fred:DGS10"}   # serie de referencia de cada release para el tramo «ALFRED tarde»


def _tarde_release(rid: int, id_: str, corte: pd.Timestamp) -> pd.Series | None:
    """Tramo «ALFRED tarde» de la release, medido con su serie de referencia (``SERIE_RELEASE``)."""
    ref = SERIE_RELEASE.get(rid)
    if ref is None or ref == id_:
        return None
    return _tarde_release_cache(rid, ref, pd.Timestamp(corte))


from functools import lru_cache as _lru  # noqa: E402


@_lru(maxsize=4)
def _tarde_release_cache(rid: int, ref: str, corte: pd.Timestamp) -> pd.Series | None:
    try:
        e = F._cat()[ref]
        d = M.fechas(F._tr(ref, corte), F.cargar_muestra(ref, corte), e)
        d, _ = M.h15_oficial(d, rid)
        return d.set_index("fecha_referencia")["anio_alfred_tarde"]
    except Exception:  # noqa: BLE001 — sin la serie de referencia, cada serie se mide sola
        return None


def referencia_fred(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp) -> Referencia:
    e = F._cat()[id_]
    fam = universo.meta(id_)["familia"] if id_ in set(universo.series()["id"]) else (1 if e["metodo"] ==
                                                                                       "vintage_exacto" else 2)
    tr = F._tr(id_, corte)
    ref = Referencia()
    if tr.empty or tr["value"].notna().sum() == 0:
        for v in ref.motivos:
            ref.metricas[v]["ref_fuente"] = FUENTE_ALFRED
            ref.motivos[v].append(Motivo("REF_NO_MEDIBLE", "ámbar", "ALFRED no tiene vintages con valor hasta el corte"))
        return ref
    tipo = M.tipo_variacion(e.get("unidad"), tr["value"])
    v0 = tr["realtime_start"].min()
    d = M.fechas(tr, tabla, e)
    hasta_h15 = _es_h15(e)
    if hasta_h15 is not None and fam == 2 and M.fechas_oficiales(_rid(e)) is None and _rid(e) != 18:
        hasta_h15 = None          # fechas oficiales sin descargar: sin segunda referencia
    if hasta_h15 is not None and fam == 2:
        d, h15_viernes = M.h15_oficial(d, _rid(e), _tarde_release(_rid(e), id_, corte))
        fuera = d["fecha_referencia"] > hasta_h15
        d.loc[fuera, ["va_tarde_estricto", "va_tarde_patron", "confirmado_oficial"]] = False
    por = _nombre_release(_rid(e)) if "h15_oficial" in d else None
    if e["metodo"] == "cierre_mercado":
        # el dato es el cierre del mercado (público a la hora de cierre de ``mercados.yaml``): una vintage de ALFRED
        # posterior es la carga de FRED, no la publicación. Segunda referencia: la sesión de decisión tras el cierre.
        from ingesta.mercados_series import visibilidad
        cierre = visibilidad.fecha_publicacion_cierre_serie(d["fecha_referencia"], e["mercado"])
        d["decision_cierre"] = pd.to_datetime(pd.Series(cierre).to_numpy())
        d["va_tarde_estricto"] = (d["dias"] < 0) & (d["fecha_repo"] >= d["decision_cierre"])
        d["va_tarde_patron"] = False
        d["confirmado_oficial"] = (d["dias"] < 0) & (d["fecha_repo"] < d["decision_cierre"])
        por = "la hora de cierre del mercado"
    # la regla SIN las excepciones medidas (como ``publicacion_alfred_medida.csv``): cuántas veces se adelantaría
    if fam == 2 and e["metodo"] in ("lag_fijo", "calendario"):
        from ingesta.mercados_series.fuentes import fred as ffred
        ok = d["fecha_referencia"].notna()
        d.loc[ok, "fecha_regla"] = ffred._fecha_regla(e, d.loc[ok, "fecha_referencia"]).to_numpy()
    medida = _medida_repo().get(id_)
    rv = M.revisiones(tr, d, tipo, corte)
    bajada = F._descargado(id_)
    fg, pendientes = M.fuga(tr, tabla, tipo, bajada), caducidad.sin_juzgar(tabla, bajada, corte)
    # cambio de base: solo en niveles positivos (la razón nuevo/anterior no tiene sentido en %, puntos, índices en
    # desviaciones o de difusión, que oscilan alrededor de 0)
    u = str(e.get("unidad") or "").lower()
    nivel = (not u.startswith("%") and not any(k in u for k in ("puntos", "desviaciones", "difusión", "0/1"))
             and bool((tr["value"].dropna() > 0).all()))
    cb = M.cambios_base(tr) if fam == 1 and not e.get("proyecciones") and nivel else None
    # marcada: unidad por vintage, índice re-estimado, escalada en la curada o proyección (cada vintage es otra previsión)
    marcada = bool(e.get("unidad_por_vintage") or e.get("reestimada") or e.get("proyecciones")
                   or id_ in _escaladas_curada())
    for nombre, ven in _ventanas(corte).items():
        sdr = M.sd_robusta(rv.loc[M.en_ventana(rv["fecha_referencia"], ven), "var_ultima"])
        m: dict[str, Any] = {"ref_fuente": FUENTE_ALFRED + (f" + {por}" if por else "")}
        m |= M.resumen_fechas(d, ven)
        m |= M.resumen_revisiones(rv, ven)
        m |= M.resumen_fuga(fg, sdr, ven) | caducidad.metricas(pendientes, bajada, ven)
        m |= _anterior(d, ven, v0)
        if por:
            m["x_ref_tarde_por"] = por
        if "fecha_regla" in d:
            g = d[M.en_ventana(d["fecha_referencia"], ven) & (d["clase"] == "real").to_numpy()]
            m["x_regla_sin_excepciones_n_antes"] = int((g["fecha_regla"] < g["decision_ref"]).sum())
            m["x_excepciones_aplicadas_n"] = int((g["fecha_repo"] > g["fecha_regla"]).sum())
        if medida is not None:
            m["x_medida_repo_n_fugas"] = medida.get("n_fugas")
            m["x_medida_repo_primera_vintage"] = medida.get("primera_vintage")
        m["x_tipo_variacion"] = tipo
        m["x_vintages"] = int(tr.loc[M.en_ventana(tr["realtime_start"], ven), "realtime_start"].nunique())
        mot = _motivo_antes(m) + _motivo_fuga(m) + _motivo_prudencia(m) + caducidad.motivo(m)
        if m["anterior_ref_n"]:
            pct = m["anterior_ref_pct"]
            if fam == 1:
                mot.append(Motivo("ANTERIOR_REF", "ámbar",
                                  f"{m['anterior_ref_n']} periodos anteriores a la primera vintage de ALFRED "
                                  f"({m['x_primera_vintage']}) con el valor de esa vintage, ya revisado ({pct} %)"))
            else:
                mot.append(Motivo("REF_NO_MEDIBLE", "ámbar",
                                  f"{m['anterior_ref_n']} periodos antes de la primera vintage de ALFRED "
                                  f"({m['x_primera_vintage']}): fecha por regla, sin medir ({pct} %)"))
        if m["ref_periodos"] == 0 and m["x_periodos_visibles"] > m["anterior_ref_n"]:
            mot.append(Motivo("REF_NO_MEDIBLE", "ámbar", "ningún periodo publicado después de la primera vintage de "
                                                         "ALFRED en la ventana: la fecha no se puede contrastar"))
        if cb is not None and len(cb):
            c = cb[M.en_ventana(cb["vintage"], ven) & cb["cambio_base"].to_numpy()]
            m["x_n_cambio_base"] = int(len(c))
            m["x_cambio_base_marcado"] = marcada
            if len(c) and not marcada:
                mot.append(Motivo("CAMBIO_BASE", "ámbar",
                                  f"{len(c)} vintages reescalan toda la historia (> 90 % de los periodos revisados y "
                                  "razón mediana a más del 2 %: año base, encadenado o revisión integral; "
                                  f"{', '.join(c['vintage'].dt.strftime('%Y-%m-%d').head(6))}) y el catálogo no la "
                                  "marca como unidad por vintage: los niveles de vintages distintos no son comparables"))
        ref.metricas[nombre] = m
        ref.motivos[nombre] = mot
    # detalle (sin valores)
    ref.detalle["fechas_anuales"] = _anuales(d)
    an = _detalle_antes(d)
    if len(an):
        ref.detalle["antes_que_ref"] = an
    if "h15_oficial" in d and _rid(e) == 18:
        ref.detalle["h15_viernes"] = h15_viernes
    if fam == 1:
        if cb is not None and cb["cambio_base"].any():
            c = cb[cb["cambio_base"]].copy()
            c["vintage"] = c["vintage"].dt.strftime("%Y-%m-%d")
            c["pct_revisados"] = c["pct_revisados"].round(1)
            c["mediana_razon"] = c["mediana_razon"].round(4)
            ref.detalle["cambios_base"] = c.assign(marcada=marcada)
        if e["frecuencia"] in ("mensual", "semanal", "trimestral"):
            ci = M.cierres(tr)
            if len(ci):
                ref.detalle["cierres"] = ci
    if id_ in ABANICOS:
        rv08 = rv[rv["fecha_referencia"].dt.year == ANIO_ABANICO]
        ref.valores["abanico_2008"] = pd.concat([M.abanico(tr, p, tipo) for p in rv08["fecha_referencia"]],
                                                ignore_index=True).assign(serie=id_, tipo_variacion=tipo)
    return ref


# --------------------------------------------------------------------------- #
# Familia 7
# --------------------------------------------------------------------------- #
def _recalculo(comp: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """A − B en las fechas comunes con valor y fecha = máxima de las primeras publicaciones (cálculo propio, sin el
    código del repo)."""
    (a, ta), (b, tb) = comp.items()
    def prim(t):
        t = t[t["valor"].notna()].sort_values(["fecha_referencia", "fecha_publicacion"], kind="mergesort")
        return t.drop_duplicates("fecha_referencia", keep="first").set_index("fecha_referencia")
    pa, pb = prim(ta), prim(tb)
    c = pa.index.intersection(pb.index)
    return pd.DataFrame({"fecha_referencia": c, "valor": (pa.loc[c, "valor"] - pb.loc[c, "valor"]).to_numpy(),
                         "fecha_publicacion": np.maximum(pa.loc[c, "fecha_publicacion"].to_numpy(),
                                                         pb.loc[c, "fecha_publicacion"].to_numpy())})


def referencia_derivada(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp) -> Referencia:
    a, b = F.componentes(id_)
    comp = {c: F.cargar_muestra(c, corte) for c in (a, b)}
    rec = _recalculo(comp)
    t = tabla[tabla["valor"].notna()].sort_values(["fecha_referencia", "fecha_publicacion"]).drop_duplicates(
        "fecha_referencia", keep="first")[["fecha_referencia", "valor", "fecha_publicacion"]]
    # con versiones (correcciones de ALFRED, A3) el VALOR se compara al corte: la última versión de la derivada frente
    # a la diferencia de las últimas versiones de sus componentes (y frente a la serie de FRED de hoy); la FECHA, con
    # la primera publicación
    ult = tabla[tabla["valor"].notna()].sort_values(["fecha_referencia", "fecha_publicacion", "vintage"]).drop_duplicates(
        "fecha_referencia", keep="last").set_index("fecha_referencia")["valor"]
    rec_ult = _recalculo({c: x.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"]).drop_duplicates(
        "fecha_referencia", keep="last") for c, x in comp.items()}).set_index("fecha_referencia")["valor"]
    t_ult = t.assign(valor=t["fecha_referencia"].map(ult).to_numpy())          # solo para comparar valores al corte
    rec = rec.assign(valor=rec["fecha_referencia"].map(rec_ult).to_numpy())
    tope = min(t["fecha_publicacion"].max(), rec["fecha_publicacion"].max())
    x = t_ult.merge(rec, on="fecha_referencia", how="outer", suffixes=("", "_rec"), indicator=True)
    x = x[(x["fecha_publicacion"].fillna(x["fecha_publicacion_rec"]) <= tope)]
    ambos = x["_merge"] == "both"
    x["valor_distinto"] = ambos & ~np.isclose(x["valor"], x["valor_rec"], rtol=0, atol=1e-6)
    x["dias_fecha"] = (x["fecha_publicacion"] - x["fecha_publicacion_rec"]).dt.days
    # serie de FRED equivalente (vigente al corte) y su primera vintage
    eq = F.EQUIVALENTE_FRED.get(id_)
    fred_eq = None
    if eq:
        try:
            tr_eq = F._tr(eq, corte)
            vig = tr_eq[tr_eq["realtime_end"].isna() & tr_eq["value"].notna()].drop_duplicates("date", keep="last")
            prim = tr_eq[tr_eq["value"].notna()].groupby("date")["realtime_start"].min()
            fred_eq = pd.DataFrame({"fecha_referencia": vig["date"].to_numpy(), "valor_fred": vig["value"].to_numpy()})
            fred_eq["primera_vintage_fred"] = fred_eq["fecha_referencia"].map(prim).to_numpy()
            fred_eq["v0_fred"] = tr_eq["realtime_start"].min()
        except Pendiente:
            fred_eq = None
    # fechas de ALFRED de los componentes (como la familia 2) frente a la fecha de la derivada
    dfs = {}
    for c in (a, b):
        e = F._cat()[c]
        dc = M.fechas(F._tr(c, corte), comp[c], e)
        if _es_h15(e) is not None and (_rid(e) == 18 or M.fechas_oficiales(_rid(e)) is not None):
            dc, _ = M.h15_oficial(dc, _rid(e))
        dfs[c] = dc.set_index("fecha_referencia")
    fechas_ = t.set_index("fecha_referencia")["fecha_publicacion"]
    d = pd.DataFrame({"fecha_referencia": fechas_.index, "fecha_repo": fechas_.to_numpy()})
    real = np.ones(len(d), bool)
    antes_any = np.zeros(len(d), bool)
    sin_expl = np.zeros(len(d), bool)
    dec = []
    for c, dc in dfs.items():
        r = dc.reindex(d["fecha_referencia"])
        real &= (r["clase"] == "real").to_numpy()
        dd = (d["fecha_repo"].to_numpy() - r["decision_ref"].to_numpy()) / np.timedelta64(1, "D")
        antes = dd < 0
        expl = np.zeros(len(d), bool)
        if "h15_oficial" in r:
            expl = (r["h15_oficial"].notna().to_numpy() & (d["fecha_repo"].to_numpy() >= r["h15_oficial"].to_numpy()))
            sig = M._siguiente_habil(d["fecha_repo"])
            expl |= (r["anio_alfred_tarde"].fillna(False).to_numpy().astype(bool)
                     & (r["primera_vintage"].to_numpy() <= sig))
        antes_any |= antes
        sin_expl |= antes & ~expl
        dec.append(r["decision_ref"].to_numpy())
    d["decision_ref"] = np.max(np.vstack(dec), axis=0) if dec else pd.NaT
    d["real"], d["antes"], d["sin_explicar"] = real, antes_any, sin_expl
    d["dias"] = (d["fecha_repo"] - d["decision_ref"]).dt.days
    v0 = max(F._tr(c, corte)["realtime_start"].min() for c in (a, b))
    # fuga de valor: A − B que tenía ALFRED en la fecha de la derivada (o el día antes)
    va = {c: [_alfred._vigente(F._tr(c, corte), t["fecha_referencia"], t["fecha_publicacion"] - k * M.UN_DIA)
              for k in (0, 1)] for c in (a, b)}
    v = t["valor"].to_numpy()
    alf0, alf1 = va[a][0] - va[b][0], va[a][1] - va[b][1]
    med = ~np.isnan(alf0) | ~np.isnan(alf1)
    bajada = F._descargado(a, b)
    pendientes = caducidad.sin_juzgar(t, bajada, corte)
    if bajada is not None:
        med &= (t["fecha_publicacion"] < bajada).to_numpy()
    ig = lambda z: np.isclose(v, z, rtol=0, atol=1e-6) & ~np.isnan(z)  # noqa: E731
    fg = pd.DataFrame({"fecha_referencia": t["fecha_referencia"].to_numpy(), "medible": med,
                       "distinto": med & ~ig(alf0) & ~ig(alf1),
                       "dif": np.where(med & ~ig(alf0) & ~ig(alf1), v - np.where(np.isnan(alf0), alf1, alf0), 0.0)})
    var = pd.Series(v, index=t["fecha_referencia"]).diff()
    ref = Referencia()
    for nombre, ven in _ventanas(corte).items():
        xv = x[M.en_ventana(x["fecha_referencia"], ven)]
        dv = d[M.en_ventana(d["fecha_referencia"], ven)]
        r = dv[dv["real"]]
        sdr = M.sd_robusta(var[M.en_ventana(var.index.to_series(), ven)])
        m: dict[str, Any] = {"ref_fuente": "recálculo propio con los componentes + fechas de ALFRED de los componentes"
                                           + (f" + {eq} (FRED)" if fred_eq is not None else "")}
        n_antes, n_se = int(r["antes"].sum()), int(r["sin_explicar"].sum())
        m |= {"ref_periodos": int(len(r)), "ref_n_antes": n_antes,
              "ref_pct_antes": M._r(100 * n_antes / len(r), 3) if len(r) else None,
              "ref_va_tarde_n": n_antes - n_se, "prudencia_mediana_dias": M._r(r["dias"].median(), 1),
              "x_dias_antes_max": int(-r.loc[r["antes"], "dias"].min()) if n_antes else 0}
        m |= M.resumen_fuga(fg, sdr, ven) | caducidad.metricas(pendientes, bajada, ven)
        ant = dv[dv["fecha_repo"] < v0]
        m |= {"anterior_ref_n": int(len(ant)), "anterior_ref_pct": M._r(100 * len(ant) / len(dv), 2) if len(dv) else None,
              "x_primera_vintage": v0.date().isoformat()}
        b_ = xv["_merge"] == "both"
        m |= {"x_rec_comunes": int(b_.sum()), "x_rec_valor_distinto": int(xv["valor_distinto"].sum()),
              "x_rec_fecha_distinta": int((b_ & (xv["dias_fecha"] != 0)).sum()),
              "x_rec_fecha_antes": int((b_ & (xv["dias_fecha"] < 0)).sum()),
              "x_rec_solo_repo": int((xv["_merge"] == "left_only").sum()),
              "x_rec_solo_recalculo": int((xv["_merge"] == "right_only").sum())}
        mot: list[Motivo] = []
        if m["x_rec_valor_distinto"]:
            pct = 100 * m["x_rec_valor_distinto"] / max(m["x_rec_comunes"], 1)
            mot.append(Motivo("DISTINTO_REF", "rojo" if pct > UMBRAL_PCT else "ámbar",
                              f"{m['x_rec_valor_distinto']} fechas con valor distinto del recálculo A − B ({pct:.2f} %)"))
        if m["x_rec_fecha_antes"]:
            mot.append(Motivo("LA_REF_ANTES", "rojo", f"{m['x_rec_fecha_antes']} fechas visibles antes que el máximo de "
                                                      "las fechas de sus componentes"))
        if m["x_rec_solo_repo"] or m["x_rec_solo_recalculo"]:
            mot.append(Motivo("DISTINTO_REF", "ámbar", f"fechas solo en el repo: {m['x_rec_solo_repo']}; solo en el "
                                                       f"recálculo: {m['x_rec_solo_recalculo']}"))
        if fred_eq is not None:
            y = t_ult.merge(fred_eq, on="fecha_referencia", how="inner")
            y = y[M.en_ventana(y["fecha_referencia"], ven)]
            dist = ~np.isclose(y["valor"], y["valor_fred"], rtol=0, atol=1e-6)
            real_f = y["primera_vintage_fred"] > y["v0_fred"]
            adel = (y.loc[real_f, "primera_vintage_fred"] - y.loc[real_f, "fecha_publicacion"]).dt.days
            solo_r = int(len(set(t.loc[M.en_ventana(t["fecha_referencia"], ven), "fecha_referencia"])
                             - set(fred_eq["fecha_referencia"])))
            m |= {"x_fred_comunes": int(len(y)), "x_fred_valor_distinto": int(dist.sum()),
                  "x_fred_fechas_distintas": ", ".join(y.loc[dist, "fecha_referencia"].dt.strftime("%Y-%m-%d").head(8))
                  or None, "x_fred_solo_derivada": solo_r,
                  "x_fred_primera_vintage_menos_derivada_mediana_dias": M._r(adel.median(), 1)}
            if dist.any():
                mot.append(Motivo("DISTINTO_REF", "ámbar",
                                  f"{int(dist.sum())} de {len(y)} fechas distintas de {eq} de FRED "
                                  f"({m['x_fred_fechas_distintas']})"))
        if n_se:
            pct = 100 * n_se / max(len(r), 1)
            mot.append(Motivo("LA_REF_ANTES", "rojo" if pct > UMBRAL_PCT else "ámbar",
                              f"{n_se} fechas visibles antes que la primera vintage de ALFRED de algún componente "
                              f"({pct:.2f} %; {n_antes - n_se} más los explica el H.15 oficial)"))
        mot += _motivo_fuga(m) + caducidad.motivo(m)
        if m["anterior_ref_n"]:
            mot.append(Motivo("REF_NO_MEDIBLE", "ámbar",
                              f"{m['anterior_ref_n']} fechas antes de la primera vintage de ALFRED de sus componentes "
                              f"({m['x_primera_vintage']}): fecha por regla, sin medir ({m['anterior_ref_pct']} %)"))
        ref.metricas[nombre], ref.motivos[nombre] = m, mot
    # detalle por año (sin valores)
    dd = d[d["real"]].assign(anio=lambda z: z["fecha_referencia"].dt.year)
    if len(dd):
        ref.detalle["fechas_anuales"] = dd.groupby("anio").agg(
            n_real=("fecha_referencia", "size"), n_antes=("antes", "sum"), n_sin_explicar=("sin_explicar", "sum"),
            prudencia_mediana_dias=("dias", "median")).reset_index()
    return ref
