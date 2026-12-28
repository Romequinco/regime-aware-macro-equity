"""Medidas de referencia de las familias 3, 4 y 5 (PRUEBA, solo lectura): ``referencia_rtd``, ``referencia_oecd`` y
``referencia_otras``. Todo vectorizado (``merge_asof``): una serie tarda segundos con la caché llena.

Unidades (``familias.METRICAS``): días naturales; revisiones y fugas en DESVIACIONES ROBUSTAS de la variación del
periodo (1,4826 · MAD de la variación de la vista al corte; ``examen_serie._sd_robusta``). «Distinto» = diferencia de al
menos media unidad del último decimal con que publica la fuente (``_tolerancia``: 0,05 en una serie con un decimal).

Cómo se lee una fecha «antes de la referencia» (``ref_n_antes``):

- **exacta** (nota de prensa de ``lags.yaml``) o **cota inferior** de calendario (lo más pronto que ha publicado nunca
  la fuente, ``bce_rtd_verificacion.COTA_INFERIOR_DIAS``; para la OCDE, el día 1 del mes de su edición): visible antes
  = fuga de fecha segura → ``LA_REF_ANTES`` rojo;
- **ALFRED** (primer ``realtime_start``): cota SUPERIOR (FRED carga el día de la nota o después). Visible antes de
  ALFRED cuenta en ``ref_n_antes``; ``ref_va_tarde_n`` son los que una segunda referencia demuestra que es ALFRED el
  que va tarde (nota de prensa exacta anterior o igual a la fecha del repo; en la OCDE, la propia edición, cargada en
  ALFRED en un mes posterior). Los demás (``x_antes_sin_confirmar_n``) quedan en el detalle, sin motivo, salvo que
  caigan además antes de la cota inferior (entonces son fuga segura).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from .. import caducidad, contrato, muestra_eeuu, universo
from .. import muestra_no_eeuu as mu
from ..examen_serie import _sd_robusta, revision_variacion
from ..motivos import Motivo
from . import Referencia
from . import oficiales_fuentes as of

FIN = {"mensual": pd.offsets.MonthEnd(0), "trimestral": pd.offsets.QuarterEnd(0), "anual": pd.offsets.YearEnd(0)}
UMBRAL_PRUDENCIA = 30          # días de mediana por detrás de la publicación real → PRUDENCIA (ámbar)
UMBRAL_FUGA_ROJO = 50          # % de periodos con fuga y ≥ 0,2 sd de mediana → rojo (como el boceto)
CORTE_CATALOGO = pd.Timestamp("2026-11-13")
EPISODIOS_ABANICO = (pd.Timestamp("2008-10-01"), pd.Timestamp("2020-04-01"))

# --- Equivalentes en ALFRED (copias en FRED) --------------------------------------------------------------
#: id → [(alfred_id, transformación para llevarla a la unidad del repo, zona/nota)]
_ALFRED: dict[str, list[tuple[str, str, str]]] = {
    "deriv:PIB_EA_VINTAGES": [("CLVMNACSCAB1GQEA19", "yoy4", "EA19, nivel → interanual por vintage")],
    "ecbrtd:Q.S0.S.G_GDPM_TO_C.E": [("CLVMNACSCAB1GQEA19", "fechas", "EA19, nivel (solo fechas: otro año base)")],
    "ecbrtd:M.S0.N.P_C_OV.A": [("CP0000EZ19M086NEST", "yoy12", "EA19, índice → tasa anual por vintage")],
    "ecbrtd:M.S0.S.L_UNETO.F": [("LRHUTTTTEZM156S", "fechas", "EA19, copia de la OCDE (solo fechas)")],
    "oecd:UNEMP.DEU": [("LRHUTTTTDEM156S", "fechas", "copia de la OCDE en FRED")],
    "oecd:CP.DEU": [("CPALTT01DEM661N", "fechas", "copia de la OCDE en FRED")],
}
for _iso3, _iso2 in (("DEU", "DE"), ("FRA", "FR"), ("ITA", "IT"), ("GBR", "GB"), ("JPN", "JP"), ("CAN", "CA"),
                     ("CHN", "CN")):
    _ALFRED[f"oecd:LI_AA.{_iso3}"] = [(f"{_iso3}LOLITOAASTSAM", "fechas", "CLI de la OCDE en FRED")]
for _g in ("DE", "FR", "IT"):
    _ALFRED[f"eurostat:HICP_EMP.{_g}"] = [(f"CP0000{_g}M086NEST", "yoy12", "índice HICP → tasa anual por vintage")]
    _ALFRED[f"eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.{_g}"] = [(f"CLVMNACSCAB1GQ{_g}", "yoy4",
                                                                  "nivel → interanual por vintage")]
_ALFRED["eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.UK"] = [("CLVMNACSCAB1GQUK", "yoy4", "nivel → interanual")]
for _p in ("CA", "CN", "DE", "FR", "GB", "IT", "JP", "XM"):
    _ALFRED[f"bis:WS_EER.M.R.B.{_p}"] = [(f"RB{_p}BIS", "nivel", "índice del BIS copiado en FRED")]
for _iso in ("USA", "DEU", "FRA", "GBR", "ITA", "JPN", "CAN", "CHN"):
    _ALFRED[f"wb:{_iso}.FP.CPI.TOTL.ZG"] = [(f"FPCPITOTLZG{_iso}", "igual", "IPC del Banco Mundial copiado en FRED")]

#: notas de prensa exactas de lags.yaml que valen para la serie (misma nota de Eurostat)
_LAGS_EXACTAS = {"deriv:PIB_EA_VINTAGES": "EUROSTAT_PIB", "ecbrtd:Q.S0.S.G_GDPM_TO_C.E": "EUROSTAT_PIB",
                 "ecbrtd:M.S0.S.L_UNETO.F": "EUROSTAT_PARO",
                 "eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EU27_2020": "EUROSTAT_PIB"}
for _g in ("EU27_2020", "DE", "FR", "IT"):
    _LAGS_EXACTAS[f"eurostat:une_rt_m.M.SA.TOTAL.PC_ACT.T.{_g}"] = "EUROSTAT_PARO"

_CORTO_RTD = {"deriv:PIB_EA_VINTAGES": "PIB_EA", "ecbrtd:Q.S0.S.G_GDPM_TO_C.E": "PIB_EA",
              "ecbrtd:M.S0.N.P_C_OV.A": "HICP_EA", "ecbrtd:M.S0.S.L_UNETO.F": "PARO_EA"}


def equivalentes_alfred(id_: str) -> list[str]:
    return [a for a, _, _ in _ALFRED.get(id_, [])]


@lru_cache(maxsize=64)
def alfred_versiones(alfred_id: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """ALFRED (formulario público, ``muestra_eeuu.tiempo_real``, caché ``alfred/<ID>/`` compartida):
    ``fecha_referencia, fecha_vintage, valor`` y ``attrs['inicio']`` (primera vintage: carga la historia)."""
    tr = muestra_eeuu.tiempo_real(alfred_id, corte)
    tr = tr[~tr["ausente"]]
    v = pd.DataFrame({"fecha_referencia": tr["date"].to_numpy(), "fecha_vintage": tr["realtime_start"].to_numpy(),
                      "valor": tr["value"].to_numpy(float)})
    v.attrs["inicio"] = tr["realtime_start"].min()
    return v


def _transformar(v: pd.DataFrame, transf: str) -> pd.DataFrame:
    if transf == "nivel":      # índices: se compara la variación del periodo dentro de cada vintage (sin año base)
        return mu._tasa_por_vintage(v, 1)
    if transf == "yoy4":
        return mu._tasa_por_vintage(v, 4)
    if transf == "yoy12":
        return mu._tasa_por_vintage(v, 12)
    return v


# --- Ayudas -------------------------------------------------------------------------------------------------
def _ventanas(corte: pd.Timestamp) -> dict[str, tuple]:
    return contrato.ventanas(corte)


def _en(df: pd.DataFrame, ventana: tuple, col: str = "fecha_referencia") -> pd.DataFrame:
    desde, hasta = ventana
    m = df[col] <= hasta
    if desde is not None:
        m &= df[col] >= desde
    return df[m]


def _primeras(tabla: pd.DataFrame) -> pd.DataFrame:
    t = tabla.dropna(subset=["valor"]).sort_values(["fecha_referencia", "fecha_publicacion", "vintage"])
    return t.drop_duplicates("fecha_referencia", keep="first").reset_index(drop=True)


def _fin(ref: pd.Series, frecuencia: str) -> pd.Series:
    return pd.to_datetime(ref) + FIN[frecuencia] if frecuencia in FIN else pd.to_datetime(ref)


def _decimales(x: pd.Series) -> int:
    """Decimales con que publica la fuente (percentil 90 de los decimales significativos, máximo 4)."""
    x = pd.Series(x).dropna().astype(float)
    if x.empty:
        return 2
    x = x.sample(min(len(x), 400), random_state=0)
    d = [len(f"{abs(v):.6f}".rstrip("0").split(".")[1]) if "." in f"{abs(v):.6f}".rstrip("0") else 0 for v in x]
    return int(min(4, np.percentile(d, 90)))


def _tolerancia(a: pd.Series, b: pd.Series) -> float:
    return 0.5 * 10 ** (-min(_decimales(a), _decimales(b))) - 1e-9


def _sd_var(tabla: pd.DataFrame, corte: pd.Timestamp) -> float:
    from .. import generico
    v = generico.vista_asof(tabla.dropna(subset=["valor"]), corte)
    return _sd_robusta(v.set_index("fecha_referencia")["valor"].astype(float).diff())


def _q(x: pd.Series, q: float) -> float | None:
    x = pd.Series(x).dropna()
    return None if x.empty else round(float(x.quantile(q)), 3)


def _mediana(x: pd.Series) -> float | None:
    return _q(x, 0.5)


def _asof(consultas: pd.DataFrame, ref: pd.DataFrame, col_fecha: str) -> pd.Series:
    """Valor de ``ref`` (``fecha_referencia, fecha_vintage, valor``) vigente ANTES del día ``consultas[col_fecha]``
    (vintage estrictamente anterior: una vintage del mismo día podría ser posterior a la hora del repo)."""
    q = consultas[["fecha_referencia", col_fecha]].copy()
    q["_t"] = pd.to_datetime(q[col_fecha]).dt.normalize() - pd.Timedelta(microseconds=1)
    q["_i"] = np.arange(len(q))
    q["fecha_referencia"] = pd.to_datetime(q["fecha_referencia"]).astype("datetime64[ns]")
    r = ref[["fecha_referencia", "fecha_vintage", "valor"]].dropna().copy()
    r["fecha_referencia"] = pd.to_datetime(r["fecha_referencia"]).astype("datetime64[ns]")
    r["fecha_vintage"] = pd.to_datetime(r["fecha_vintage"]).astype("datetime64[ns]")
    q["_t"] = q["_t"].astype("datetime64[ns]")
    m = pd.merge_asof(q.sort_values("_t"), r.sort_values("fecha_vintage"), left_on="_t", right_on="fecha_vintage",
                      by="fecha_referencia", direction="backward")
    return m.set_index("_i")["valor"].reindex(np.arange(len(q))).set_axis(consultas.index)


def _fuga(tabla: pd.DataFrame, ref: pd.DataFrame, corte: pd.Timestamp, *, relativa: bool = False,
          holgura: float = 0.0) -> pd.DataFrame:
    """Por periodo: el valor que el repo enseña cuando lo deja ver por primera vez frente al que tenía la referencia
    ANTES de ese día. ``inicio`` de la referencia en ``ref.attrs`` (periodos anteriores: ``anterior_ref``)."""
    p = _primeras(tabla)[["fecha_referencia", "fecha_publicacion", "valor"]]
    if relativa:   # índices: variación del periodo (%) con el periodo anterior tal como lo sirve el repo hoy
        vista = tabla.dropna(subset=["valor"]).sort_values(["fecha_referencia", "fecha_publicacion"]).drop_duplicates(
            "fecha_referencia", keep="last").set_index("fecha_referencia")["valor"]
        var = 100.0 * (vista / vista.shift() - 1.0)
        p["valor"] = p["fecha_referencia"].map(var)
    p["valor_ref"] = _asof(p, ref, "fecha_publicacion")
    inicio = ref.attrs.get("inicio", ref["fecha_vintage"].min() if len(ref) else pd.NaT)
    p["anterior_ref"] = p["fecha_publicacion"] < inicio if pd.notna(inicio) else False
    p["cambio_base"] = False
    if relativa:   # variación de un índice publicado con 2 decimales: ±0,01 en un nivel ~100 es ±0,01 % de variación
        tol = 0.02
    else:
        tol = _tolerancia(p["valor"], ref["valor"]) + holgura
    p["dif"] = p["valor"].round(4) - p["valor_ref"].round(4)
    p["distinto"] = (p["dif"].abs() >= tol).where(p["dif"].notna())
    # ¿el valor del repo es el de una vintage ANTERIOR de la referencia? Entonces va atrasado (fecha prudente), no es
    # una fuga: la fuga es ver un valor que la referencia aún no tenía.
    r = ref[["fecha_referencia", "fecha_vintage", "valor"]].dropna().rename(columns={"valor": "_v"})
    r["fecha_referencia"] = pd.to_datetime(r["fecha_referencia"]).astype("datetime64[ns]")
    c = p[["fecha_referencia", "fecha_publicacion", "valor"]].reset_index().merge(r, on="fecha_referencia")
    c = c[pd.to_datetime(c["fecha_vintage"]) < c["fecha_publicacion"].dt.normalize()]
    previo = c[(c["valor"].round(4) - c["_v"].round(4)).abs() < tol].groupby("index").size()
    p["atrasado"] = p["distinto"].astype("boolean").fillna(False).astype(bool) & p.index.isin(previo.index)
    p["fuga"] = (p["distinto"].astype("boolean") & ~p["atrasado"]).where(p["dif"].notna())
    # control de la referencia: ¿su ÚLTIMA vintage coincide con lo que sirve hoy el repo? (si no, es otra serie o la
    # referencia falla, y la «fuga» no se puede atribuir al repo)
    hoy = r.sort_values("fecha_vintage").drop_duplicates("fecha_referencia", keep="last").set_index("fecha_referencia")
    if relativa:
        p["valor_hoy"] = p["valor"]
    else:
        vista = tabla.dropna(subset=["valor"]).sort_values(["fecha_referencia", "fecha_publicacion"]).drop_duplicates(
            "fecha_referencia", keep="last").set_index("fecha_referencia")["valor"]
        p["valor_hoy"] = p["fecha_referencia"].map(vista)
    dh = p["valor_hoy"].round(4) - p["fecha_referencia"].map(hoy["_v"]).round(4)
    p["igual_hoy"] = (dh.abs() < tol).where(dh.notna())
    p.attrs["tol"] = tol
    return p


def _metricas_fuga(f: pd.DataFrame, sd: float, ventana: tuple) -> dict[str, Any]:
    g = _en(f, ventana)
    medible = g[g["dif"].notna()]
    if "igual_hoy" in medible and medible["igual_hoy"].notna().any():
        # solo los periodos en que la última vintage de la referencia es lo que sirve hoy el repo: así la diferencia
        # es de vintages, no de definición (p. ej. ECOICOP v1 frente a v2, EA19 frente a la zona euro cambiante)
        crudo = medible
        medible = medible[medible["igual_hoy"].fillna(False).astype(bool)]
        if len(crudo) != len(medible):
            fu0 = crudo["fuga"].astype(bool)
            out_crudo = {"x_fuga_sin_control_n": int(len(crudo)), "x_fuga_sin_control_pct": round(100 * float(fu0.mean()), 1)}
        else:
            out_crudo = {}
    else:
        out_crudo = {}
    out = {"fuga_n": int(len(medible)), "anterior_ref_n": int(g["anterior_ref"].sum()),
           "anterior_ref_pct": round(100 * float(g["anterior_ref"].mean()), 1) if len(g) else None}
    if len(medible):
        d = medible["dif"] / sd if sd and sd == sd else medible["dif"]
        fu = medible["fuga"].astype(bool)
        out |= {"fuga_pct": round(100 * float(fu.mean()), 1),
                "fuga_tam_mediana": round(float(d.abs()[fu].median()), 3) if fu.any() else 0.0,
                "fuga_sesgo": round(float(d.mean()), 3),
                "x_atrasado_n": int(medible["atrasado"].sum())}
    out |= out_crudo
    ih = g["igual_hoy"].dropna()
    if len(ih):
        out["x_ref_hoy_igual_pct"] = round(100 * float(ih.astype(bool).mean()), 1)
    if g["cambio_base"].any():
        out["x_fuga_cambio_base_n"] = int(g["cambio_base"].sum())
    return out


def _revisiones(tabla: pd.DataFrame, corte: pd.Timestamp, ventana: tuple, rv: pd.DataFrame) -> dict[str, Any]:
    if rv.empty:
        return {"rev_n": 0}
    sd = _sd_robusta(rv["var_corte"])
    g = _en(rv, ventana)
    if g.empty:
        return {"rev_n": 0}
    tol = _tolerancia(tabla["valor"], tabla["valor"])
    rev = g["revision"]
    sdr = (rev / sd).abs() if sd and sd == sd else rev.abs()
    return {"rev_n": int(len(g)), "rev_pct_revisados": round(100 * float((rev.abs() >= tol).mean()), 1),
            "rev_tam_mediana": round(float(sdr.median()), 3), "rev_tam_p90": round(float(sdr.quantile(0.9)), 3)}


def _detalle_rev(rv: pd.DataFrame) -> pd.DataFrame:
    if rv.empty:
        return pd.DataFrame(columns=["fecha_referencia", "revision_sd"])
    sd = _sd_robusta(rv["var_corte"])
    return pd.DataFrame({"fecha_referencia": rv["fecha_referencia"],
                         "revision_sd": (rv["revision"] / sd).round(3) if sd and sd == sd else np.nan})


def _muestras_lags(clave: str | None) -> pd.Series:
    from ingesta.mercados_series.fuentes import bce_rtd_verificacion as V
    return V._muestras(clave) if clave else pd.Series(dtype="datetime64[ns]")


def _primera_alfred(alfred_id: str) -> pd.Series:
    """Primer ``realtime_start`` de cada periodo en ALFRED, sin los de la primera vintage (carga la historia)."""
    v = alfred_versiones(alfred_id)
    p = v.groupby("fecha_referencia")["fecha_vintage"].min()
    return p[p > v.attrs["inicio"]]


def _fechas(p: pd.DataFrame, frecuencia: str, *, exacta: pd.Series, alfred: pd.Series,
            cota: pd.Series | None, nombre_alfred: str = "ALFRED") -> pd.DataFrame:
    """Detalle de fechas por periodo (sin valores): repo, exacta, ALFRED, cota inferior y días."""
    d = p[["fecha_referencia", "fecha_publicacion"]].copy()
    d["fin_periodo"] = _fin(d["fecha_referencia"], frecuencia)
    d["exacta"] = d["fecha_referencia"].map(exacta) if len(exacta) else pd.NaT
    d["alfred"] = d["fecha_referencia"].map(alfred) if len(alfred) else pd.NaT
    d["cota_inferior"] = cota.to_numpy() if cota is not None else pd.NaT
    for c in ("exacta", "alfred", "cota_inferior"):
        d[c] = pd.to_datetime(d[c])
    pub = d["fecha_publicacion"].dt.normalize()
    d["dias_exacta"] = (pub - d["exacta"]).dt.days
    d["dias_alfred"] = (pub - d["alfred"]).dt.days
    d["dias_cota"] = (pub - d["cota_inferior"]).dt.days
    from ..generico import BLOQUE
    d["en_bloque"] = d.groupby("fecha_publicacion")["fecha_referencia"].transform("size") > BLOQUE.get(frecuencia, 3)
    d["real"] = d["exacta"].fillna(d["alfred"])
    d["real_metodo"] = np.where(d["exacta"].notna(), "nota de prensa", np.where(d["alfred"].notna(), nombre_alfred, None))
    return d


def _metricas_fechas(d: pd.DataFrame, ventana: tuple, etiqueta: str) -> tuple[dict[str, Any], list[Motivo]]:
    g = _en(d, ventana)
    out: dict[str, Any] = {"ref_fuente": etiqueta, "ref_periodos": int(len(g))}
    mot: list[Motivo] = []
    if g.empty:
        return out, mot
    antes_ex = (g["dias_exacta"] < 0).fillna(False)
    antes_al = (g["dias_alfred"] < 0).fillna(False)
    antes_cota = (g["dias_cota"] < 0).fillna(False)
    va_tarde = antes_al & (g["dias_exacta"] >= 0).fillna(False)
    sin_conf = antes_al & ~va_tarde & ~antes_cota
    n_al = int(g["alfred"].notna().sum())
    out |= {"ref_n_antes": int(antes_al.sum()) + int((antes_ex & ~antes_al).sum()),
            "ref_va_tarde_n": int(va_tarde.sum()), "x_exactas_n": int(g["exacta"].notna().sum()),
            "x_exactas_antes_n": int(antes_ex.sum()), "x_alfred_n": n_al, "x_alfred_antes_n": int(antes_al.sum()),
            "x_antes_sin_confirmar_n": int(sin_conf.sum())}
    if g["cota_inferior"].notna().any():
        out["x_cota_inferior_antes_n"] = int(antes_cota.sum())
    base = max(n_al, int(g["exacta"].notna().sum()))
    out["ref_pct_antes"] = round(100 * out["ref_n_antes"] / base, 1) if base else None
    real = g["real"].notna() & ~g["en_bloque"]
    vivo = g[~g["en_bloque"]]
    out["retraso_regla_mediana_dias"] = _mediana((vivo["fecha_publicacion"].dt.normalize() - vivo["fin_periodo"]).dt.days)
    if real.any():
        out["retraso_real_mediana_dias"] = _mediana((g.loc[real, "real"] - g.loc[real, "fin_periodo"]).dt.days)
        out["prudencia_mediana_dias"] = _mediana((g.loc[real, "fecha_publicacion"].dt.normalize()
                                                  - g.loc[real, "real"]).dt.days)
        out["x_real_metodo"] = ", ".join(f"{k} {v}" for k, v in g.loc[real, "real_metodo"].value_counts().items())
    fuga_fecha = antes_ex | antes_cota
    if fuga_fecha.any():
        ej = ", ".join(str(x.date()) for x in g.loc[fuga_fecha, "fecha_referencia"].head(4))
        mot.append(Motivo("LA_REF_ANTES", "rojo", f"{int(fuga_fecha.sum())} periodos visibles antes de la nota de "
                                                  f"prensa exacta o de la cota inferior de calendario (p. ej. {ej})"))
    return out, mot


# --------------------------------------------------------------------------- #
# Familia 3 · RTD del BCE
# --------------------------------------------------------------------------- #

def _versiones_rtd_propias(id_: str, corte: pd.Timestamp) -> pd.DataFrame:
    """Parseo propio de la revisión (``muestra_no_eeuu.rtd_versiones``, independiente del cargador), en la unidad del
    repo: tasa del HICP y del paro, nivel del PIB, y la interanual del PIB dentro de cada vintage."""
    if id_ == mu.ID_PIB_RTD:
        v = mu.vintages_referencia(id_, "rtd", corte)
        out = v[["fecha_referencia", "fecha_vintage", "valor"]].copy()
    else:
        v = mu.rtd_versiones(id_, corte)
        v = v.assign(fecha_vintage=v["valid_from"].dt.tz_convert("Europe/Berlin").dt.tz_localize(None).dt.normalize())
        out = v.sort_values("valid_from").drop_duplicates(["fecha_referencia", "fecha_vintage"], keep="last")[
            ["fecha_referencia", "fecha_vintage", "valor"]]
    out.attrs["inicio"] = out["fecha_vintage"].min()
    return out


def _relleno_eurostat() -> pd.DataFrame | None:
    """Vintages de Eurostat del relleno del paro (``ei_lm_m_vtg``, EA) del crudo de la descarga:
    ``fecha_referencia, fecha_vintage (revdate), valor``."""
    from ingesta.mercados_series.fuentes import bce_rtd
    r = mu.crudo_rtd_pipeline().get(bce_rtd.CLAVE_RELLENO)
    if r is None:
        return None
    return pd.DataFrame({"fecha_referencia": pd.to_datetime(r["fecha_referencia"]),
                         "fecha_vintage": pd.to_datetime(r["vintage"]), "valor": r["valor"].astype(float)})


def _metricas_relleno(p: pd.DataFrame, rel: pd.DataFrame, ventana: tuple, mot: list[Motivo]) -> dict[str, Any]:
    """Relleno del paro: cuántos periodos se ven por primera vez con una vintage de Eurostat, y la fecha ``revdate`` de
    TODAS las vintages de Eurostat frente a las notas de prensa exactas de ``lags.yaml`` (¿revdate es la publicación?)."""
    exacta = _muestras_lags("EUROSTAT_PARO")
    primera_rev = rel.groupby("fecha_referencia")["fecha_vintage"].min()
    primera_rev = primera_rev[primera_rev > rel["fecha_vintage"].min()]     # sin la carga inicial de la base
    comun = exacta.index.intersection(primera_rev.index)
    dias = (primera_rev[comun] - exacta[comun]).dt.days
    usados = p[p["relleno"]]
    out = {"x_relleno_periodos_n": int(len(usados)),
           "x_relleno_desde": str(usados["fecha_referencia"].min().date()) if len(usados) else None,
           "x_relleno_hasta": str(usados["fecha_referencia"].max().date()) if len(usados) else None,
           "x_relleno_vintages_eurostat_n": int(rel["fecha_vintage"].nunique()),
           "x_revdate_vs_nota_n": int(len(dias)), "x_revdate_antes_de_nota_n": int((dias < 0).sum()),
           "x_revdate_menos_nota_mediana_dias": _mediana(dias)}
    if len(usados) and usados["exacta"].notna().any():
        out["x_relleno_antes_de_nota_n"] = int((usados["dias_exacta"] < 0).sum())
    if (dias < 0).any():
        mot.append(Motivo("LA_REF_ANTES", "rojo", f"{int((dias < 0).sum())} vintages de Eurostat (ei_lm_m_vtg) con "
                                                  f"revdate anterior a la nota de prensa de lags.yaml: el relleno podría "
                                                  f"verse antes de publicarse"))
    return out


def referencia_rtd(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp) -> Referencia:
    from ingesta.mercados_series.fuentes import bce_rtd_verificacion as V
    meta = universo.meta(id_)
    fr = meta["frecuencia"]
    corto = _CORTO_RTD[id_]
    r = Referencia()
    t = tabla[tabla["fecha_publicacion"] <= corte]
    p_todas = _primeras(t)
    v0 = t["vintage"].min()
    p = p_todas[p_todas["vintage"] != v0].reset_index(drop=True)        # sin la carga inicial (2001-01-03)
    exacta = _muestras_lags(_LAGS_EXACTAS.get(id_))
    aid = equivalentes_alfred(id_)[0]
    try:
        alfred = _primera_alfred(aid)
        err_alfred = None
    except Exception as e:  # noqa: BLE001
        alfred, err_alfred = pd.Series(dtype="datetime64[ns]"), repr(e)[:150]
    cota = V._cota_inferior(corto, p["fecha_referencia"], fr)
    d = _fechas(p, fr, exacta=exacta, alfred=alfred, cota=cota)
    etiqueta = (f"notas de prensa de lags.yaml + ALFRED {aid} (cota superior) + cota inferior de calendario; valor: "
                f"parseo propio de la RTD")
    rv, _ = revision_variacion(t, corte)
    sd = _sd_var(t, corte)
    relleno = t["nota"].fillna("").astype(str).str.contains("ei_lm_m_vtg", regex=False)
    p["relleno"] = p.merge(t.assign(_r=relleno.to_numpy())[["fecha_referencia", "vintage", "_r"]],
                           on=["fecha_referencia", "vintage"], how="left")["_r"].fillna(False).astype(bool).to_numpy()
    d["relleno"] = p["relleno"].to_numpy()
    rel_ref = _relleno_eurostat() if id_ == "ecbrtd:M.S0.S.L_UNETO.F" else None
    try:
        ref = _versiones_rtd_propias(id_, corte)
        if rel_ref is not None and len(rel_ref):   # el relleno se contrasta con la propia vintage de Eurostat
            ref = pd.concat([ref, rel_ref[["fecha_referencia", "fecha_vintage", "valor"]]], ignore_index=True)
            ref.attrs["inicio"] = ref["fecha_vintage"].min()
        fuga = _fuga(t, ref, corte)
    except Exception as e:  # noqa: BLE001
        fuga, ref = None, None
        r.detalle["error"] = pd.DataFrame({"error": [repr(e)[:200]]})
    llegadas = pd.Series(sorted(p["fecha_publicacion"].unique()))
    for nombre, ventana in _ventanas(corte).items():
        m, mot = _metricas_fechas(d, ventana, etiqueta)
        if err_alfred:
            m["x_alfred_error"] = err_alfred
        m |= _revisiones(t, corte, ventana, rv)
        if fuga is not None:
            fv = _metricas_fuga(fuga[fuga["fecha_publicacion"] >= ref.attrs["inicio"]], sd, ventana)
            fv["anterior_ref_n"] = int(len(_en(p_todas[p_todas["vintage"] == v0], ventana)))
            fv["anterior_ref_pct"] = round(100 * fv["anterior_ref_n"] / max(len(_en(p_todas, ventana)), 1), 1)
            m |= fv
            if (fv.get("fuga_pct") or 0) > 1:
                mot.append(Motivo("FUGA_VALOR", "rojo", f"{fv['fuga_pct']} % de los periodos con un valor distinto del "
                                                        f"que tenía la RTD ese día (sesgo {fv.get('fuga_sesgo')} sd)"))
        # hueco: tramo más largo sin periodos nuevos (como bce_rtd_verificacion.huecos), dentro de la ventana
        lv = llegadas[(llegadas >= (ventana[0] or llegadas.min()))] if len(llegadas) else llegadas
        salto = lv.diff().dt.days
        if salto.notna().any():
            k = int(salto.idxmax())
            m |= {"x_hueco_max_dias": int(salto.max()), "x_hueco_desde": str(lv[k - 1].date()),
                  "x_hueco_hasta": str(lv[k].date())}
            umbral = {"mensual": 180, "trimestral": 270}.get(fr, 365)
            if salto.max() > umbral:
                mot.append(Motivo("ESTANCADA", "ámbar", f"sin periodos nuevos en {int(salto.max())} días "
                                                        f"({lv[k - 1].date()} → {lv[k].date()})"))
        if rel_ref is not None:
            m |= _metricas_relleno(_en(d, ventana), rel_ref, ventana, mot)
        r.metricas[nombre], r.motivos[nombre] = m, mot
    r.detalle["fechas"] = d.drop(columns=["real"]).assign(serie=id_)
    r.detalle["revisiones"] = _detalle_rev(rv).assign(serie=id_)
    if id_ == mu.ID_PIB_RTD:
        a = t[t["fecha_referencia"].isin(EPISODIOS_ABANICO)][["fecha_referencia", "vintage", "fecha_publicacion",
                                                              "valor"]]
        r.valores["abanico"] = a.sort_values(["fecha_referencia", "fecha_publicacion"]).reset_index(drop=True)
    return r


# --------------------------------------------------------------------------- #
# Familia 4 · OCDE
# --------------------------------------------------------------------------- #

def _ediciones_ancho(id_: str) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import oecd
    area, medida = of._oecd_par(id_)
    c = oecd._filtrar_medida(of.crudo_oecd(id_)[lambda x: x["area"] == area], medida)
    return c.pivot_table(index="periodo", columns="edicion", values="valor", aggfunc="last").sort_index()


def referencia_oecd(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp) -> Referencia:
    r = Referencia()
    t = tabla[tabla["fecha_publicacion"] <= corte]
    a = _ediciones_ancho(id_)
    a = a.loc[:, a.columns + pd.offsets.MonthEnd(0) <= corte]
    eds = pd.DatetimeIndex(a.columns)
    ed_primera = a.notna().idxmax(axis=1)                                   # primera edición de cada periodo
    en_vivo = ed_primera > eds.min()
    p_todas = _primeras(t)
    p_todas["ed_primera"] = p_todas["fecha_referencia"].map(ed_primera)
    p = p_todas[p_todas["fecha_referencia"].map(en_vivo).fillna(False).astype(bool)].reset_index(drop=True)
    # cota inferior: el día 1 del mes de la edición (una edición no sale antes de su mes)
    cota = pd.to_datetime(p["ed_primera"])
    aids = equivalentes_alfred(id_)
    alfred, err = pd.Series(dtype="datetime64[ns]"), None
    if aids:
        try:
            alfred = _primera_alfred(aids[0])
        except Exception as e:  # noqa: BLE001
            err = repr(e)[:150]
    d = _fechas(p, "mensual", exacta=pd.Series(dtype="datetime64[ns]"), alfred=alfred, cota=cota)
    d["edicion"] = p["ed_primera"].dt.strftime("%Y-%m").to_numpy()
    # ALFRED cargado en un mes POSTERIOR al de la edición que trae el periodo: es ALFRED el que va tarde
    fin_ed = pd.to_datetime(p["ed_primera"]) + pd.offsets.MonthEnd(0)
    alfred_tarde = (d["alfred"] > fin_ed.to_numpy()).fillna(False)
    d["alfred_otro_mes"] = alfred_tarde.to_numpy()
    d.loc[alfred_tarde, "real"] = pd.NaT
    # la referencia de la fecha real es ALFRED solo en el mes de la edición
    # fuga: valor servido en su primera visibilidad frente al de la edición (segundo camino del cargador)
    ref = a.stack().rename("valor").reset_index()
    ref.columns = ["fecha_referencia", "fecha_vintage", "valor"]
    ref["fecha_vintage"] = pd.to_datetime(ref["fecha_vintage"]) + pd.offsets.MonthEnd(0)   # visible desde el día 1
    ref.attrs["inicio"] = ref["fecha_vintage"].min()
    fuga = _fuga(t, ref, corte)
    fuga["dif"] = np.where(fuga["anterior_ref"], np.nan, fuga["dif"])
    rv, _ = revision_variacion(t, corte)
    sd = _sd_var(t, corte)
    # revisiones por edición (% de periodos comunes que cambian), sin valores
    dif = a.diff(axis=1).abs() > 1e-9
    comunes = a.notna() & a.shift(axis=1).notna()
    pct_ed = (100 * (dif & comunes).sum() / comunes.sum().replace(0, np.nan)).iloc[1:]
    meses = pd.period_range(eds.min().to_period("M"), eds.max().to_period("M"), freq="M")
    faltan = sorted(set(meses) - set(eds.to_period("M")))
    etiqueta = "ediciones de la OCDE (DF_STES_REVISIONS, crudo propio)" + (f" + ALFRED {aids[0]}" if aids else "")
    for nombre, ventana in _ventanas(corte).items():
        m, mot = _metricas_fechas(d.assign(dias_alfred=np.where(d["alfred_otro_mes"], np.nan, d["dias_alfred"])),
                                  ventana, etiqueta)
        g = _en(d, ventana)
        tarde = int((g["alfred_otro_mes"] & (g["dias_alfred"] < 0)).sum())
        m["ref_n_antes"] = int(m.get("ref_n_antes", 0)) + tarde
        m["ref_va_tarde_n"] = int(m.get("ref_va_tarde_n", 0)) + tarde
        m["x_alfred_otro_mes_n"] = int(g["alfred_otro_mes"].sum())
        n_al = int(g["alfred"].notna().sum())
        m["ref_pct_antes"] = round(100 * m["ref_n_antes"] / n_al, 1) if n_al else None
        if err:
            m["x_alfred_error"] = err
        m |= _revisiones(t, corte, ventana, rv)
        fv = _metricas_fuga(fuga, sd, ventana)
        fv["anterior_ref_n"] = int(len(_en(p_todas, ventana)) - len(_en(p, ventana)))
        fv["anterior_ref_pct"] = round(100 * fv["anterior_ref_n"] / max(len(_en(p_todas, ventana)), 1), 1)
        m |= fv
        if (fv.get("fuga_pct") or 0) > 0:
            mot.append(Motivo("DISTINTO_REF", "ámbar", f"{fv['fuga_pct']} % de los periodos con un valor distinto del "
                                                       f"de su edición en el crudo de la OCDE"))
        desde = ventana[0] or eds.min()
        e_v = pct_ed[pct_ed.index >= desde]
        f_v = [x for x in faltan if x.to_timestamp() >= desde]
        m |= {"x_ediciones_n": int((eds >= desde).sum()), "x_ediciones_sin_publicar_n": len(f_v),
              "x_ediciones_sin_publicar": ", ".join(str(x) for x in f_v[:12]) + (" …" if len(f_v) > 12 else ""),
              "x_pct_revisados_por_edicion_mediana": _mediana(e_v), "x_pct_revisados_por_edicion_p90": _q(e_v, .9),
              "x_primera_edicion": str(eds.min().date())[:7]}
        racha = _racha_max(f_v)
        if racha >= 3:
            mot.append(Motivo("HUECOS", "ámbar", f"{racha} meses seguidos sin edición de la OCDE"))
        r.metricas[nombre], r.motivos[nombre] = m, mot
    r.detalle["fechas"] = d.drop(columns=["real"]).assign(serie=id_)
    r.detalle["revisiones"] = _detalle_rev(rv).assign(serie=id_)
    r.detalle["ediciones"] = pd.DataFrame({"edicion": pct_ed.index.strftime("%Y-%m"),
                                           "pct_revisados": pct_ed.round(1).to_numpy(),
                                           "ultimo_periodo": [a[c].last_valid_index() for c in pct_ed.index]
                                           }).assign(serie=id_)
    return r


def _racha_max(meses: list) -> int:
    if not meses:
        return 0
    n = mejor = 1
    for a, b in zip(meses, meses[1:]):
        n = n + 1 if (b - a).n == 1 else 1
        mejor = max(mejor, n)
    return mejor


# --------------------------------------------------------------------------- #
# Familia 5 · otras oficiales
# --------------------------------------------------------------------------- #

def _catalogo(id_: str, tabla: pd.DataFrame, meta: dict) -> list[Motivo]:
    """Metadatos del catálogo de los agentes frente a lo que hace el pipeline (como ``no_eeuu.metadatos``)."""
    from ..no_eeuu import _retraso_tipico
    out = []
    avisos = str(meta.get("avisos") or "")
    if "vintages exactos de ALFRED" in avisos and not id_.startswith("fred:"):
        out.append(Motivo("CATALOGO", "ámbar", "el catálogo avisa «vintages exactos de ALFRED» en una serie que no es "
                                               "de FRED"))
    con_vintages = (tabla["vintage"].astype(str) != "unico").any() and tabla["fuente"].iloc[0] == "worldbank"
    if con_vintages and re.search(r"posible fuga|revisable sin vintages", avisos):
        n = tabla["vintage"].nunique()
        out.append(Motivo("CATALOGO", "ámbar", f"el catálogo avisa «posible fuga de revisiones» y lag_fijo, pero el "
                                               f"pipeline la sirve con {n} ediciones del archivo del WDI (P23)"))
    try:
        med = _retraso_tipico(tabla, CORTE_CATALOGO)
        cat = float(meta.get("retraso_tipico_dias"))
        if med == med and cat == cat and abs(med - cat) > max(3.0, 0.1 * abs(cat)):
            out.append(Motivo("CATALOGO", "ámbar", f"retraso típico del catálogo {cat:.0f} días; medido en la muestra "
                                                   f"con la fórmula de catalogo_agentes {med:.0f}"))
    except (TypeError, ValueError):
        pass
    return out


def _segundo_camino(id_: str, tabla: pd.DataFrame) -> dict[str, Any] | None:
    """Mismo dato por dos caminos públicos: el objetivo del BoC (diario) a fin de mes frente al tipo oficial del BIS."""
    if id_ != "bis:WS_CBPOL.M.CA":
        return None
    try:
        boc = of.tabla_banco("boc:V39079").dropna(subset=["valor"])
    except Exception:  # noqa: BLE001
        return None
    fm = boc.set_index("fecha_referencia")["valor"].resample("ME").last().dropna()
    fm.index = fm.index.to_period("M").to_timestamp()
    b = _primeras(tabla).set_index("fecha_referencia")["valor"]
    c = pd.concat([fm.rename("boc"), b.rename("bis")], axis=1).dropna()
    if c.empty:
        return None
    dist = (c["boc"] - c["bis"]).abs() >= 0.005
    return {"x_segundo_camino": "boc:V39079 a fin de mes", "x_segundo_camino_n": int(len(c)),
            "x_segundo_camino_distintos_n": int(dist.sum()),
            "x_segundo_camino_ej": ", ".join(str(x.date())[:7] for x in c.index[dist][:5])}


def referencia_otras(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp) -> Referencia:
    meta = universo.meta(id_)
    fr, fuente = meta["frecuencia"], meta["fuente"]
    revisable = bool(meta.get("revisable"))
    r = Referencia()
    t = tabla[tabla["fecha_publicacion"] <= corte]
    p = _primeras(t)
    sd = _sd_var(t, corte)
    # --- referencias de valor (ALFRED, archivo del WDI) y de fecha (notas de prensa, ALFRED, WDI)
    refs_valor: list[tuple[str, pd.DataFrame, bool, float, pd.Timestamp | None]] = []
    alfred_fechas = pd.Series(dtype="datetime64[ns]")
    errores = []
    for aid, transf, nota in _ALFRED.get(id_, []):
        try:
            v = alfred_versiones(aid)
            alfred_fechas = _primera_alfred(aid)
            if transf != "fechas":
                vv = _transformar(v[["fecha_referencia", "fecha_vintage", "valor"]], transf)
                vv.attrs["inicio"] = v.attrs["inicio"]
                # tasa recalculada con un índice redondeado a 2 decimales: hasta una unidad del último decimal de
                # diferencia con la tasa oficial es redondeo, no revisión
                refs_valor.append((f"ALFRED {aid} ({nota})", vv, transf == "nivel", 0.1 if transf == "yoy12" else 0.0,
                                   muestra_eeuu.descargada(aid)))
        except Exception as e:  # noqa: BLE001 — sin copia en ALFRED: se informa
            errores.append(f"ALFRED {aid}: {e!r}"[:150])
    wdi = None
    if fuente == "worldbank":
        w = of.wdi_versiones_largas(id_)
        if len(w):
            w.attrs["inicio"] = w["fecha_vintage"].min()
            refs_valor.insert(0, ("archivo del WDI (ediciones, fecha = día 1 del mes siguiente)", w, False, 0.0,
                                  of.dia_versiones_wdi()))
            wdi = w.groupby("fecha_referencia")["fecha_vintage"].min()
            wdi = wdi[wdi > w["fecha_vintage"].min()]
    exacta = _muestras_lags(_LAGS_EXACTAS.get(id_))
    fecha_ref = wdi if wdi is not None and len(wdi) else alfred_fechas
    nombre_fecha = "archivo del WDI" if wdi is not None and len(wdi) else "ALFRED"
    d = _fechas(p, fr, exacta=exacta, alfred=fecha_ref, cota=None, nombre_alfred=nombre_fecha) if fr in FIN else None
    # lo publicado desde que se bajó cada referencia no se juzga con ella: se cuenta
    fugas = [(nombre, _fuga(t if bajada is None else t[t["fecha_publicacion"] < bajada], ref, corte, relativa=rel, holgura=h))
             for nombre, ref, rel, h, bajada in refs_valor]
    if any(rel for _, _, rel, _, _ in refs_valor):   # la fuga de un índice va en variación: sd de esa variación
        sd = _sd_robusta(fugas[0][1]["valor"])
    camino = _segundo_camino(id_, t)
    cat = _catalogo(id_, t, meta)
    metodo = str(meta.get("metodo") or "")
    for nombre, ventana in _ventanas(corte).items():
        m: dict[str, Any] = {}
        mot: list[Motivo] = []
        if d is not None and (d["exacta"].notna().any() or d["alfred"].notna().any()):
            etiqueta = " + ".join(x for x in ("notas de prensa de lags.yaml" if len(exacta) else "",
                                              ("archivo del WDI" if wdi is not None and len(wdi) else
                                               "ALFRED (cota superior)") if len(fecha_ref) else "") if x)
            m, mot = _metricas_fechas(d, ventana, etiqueta)
        elif d is not None:
            g = _en(d, ventana)
            g = g[~g["en_bloque"]]
            m["retraso_regla_mediana_dias"] = _mediana((g["fecha_publicacion"].dt.normalize() - g["fin_periodo"]).dt.days)
        if fugas:
            nombre_ref, f = fugas[0]
            m["ref_fuente"] = (m.get("ref_fuente", "") + "; valor: " if m.get("ref_fuente") else "valor: ") + nombre_ref
            fv = _metricas_fuga(f, sd, ventana)
            m |= fv
            bajada = refs_valor[0][-1]
            m |= caducidad.metricas(caducidad.sin_juzgar(t, bajada, corte), bajada, ventana)
            mot += caducidad.motivo(m)
            if len(fugas) > 1:     # segunda referencia de valor: el mismo cálculo, con prefijo
                fv2 = _metricas_fuga(fugas[1][1], sd, ventana)
                m |= {f"x2_{k}": v for k, v in fv2.items()} | {"x2_ref": fugas[1][0]}
            if (fv.get("fuga_pct") or 0) > 0:
                grave = fv["fuga_pct"] >= UMBRAL_FUGA_ROJO and (fv.get("fuga_tam_mediana") or 0) >= 0.2
                mot.append(Motivo("FUGA_VALOR", "rojo" if grave else "ámbar",
                                  f"{fv['fuga_pct']} % de {fv['fuga_n']} periodos con el valor de hoy y no el que tenía "
                                  f"{nombre_ref.split(' (')[0]} ese día (mediana {fv.get('fuga_tam_mediana')} sd, sesgo "
                                  f"{fv.get('fuga_sesgo')} sd)"))
            if (fv.get("anterior_ref_pct") or 0) > 5 and revisable:
                mot.append(Motivo("ANTERIOR_REF", "ámbar", f"{fv['anterior_ref_n']} periodos visibles antes de la "
                                                           f"primera vintage de la referencia ({fv['anterior_ref_pct']} %)"))
        elif revisable:
            mot.append(Motivo("REF_NO_MEDIBLE", "ámbar", "revisable sin vintages propias ni copia con vintages en ALFRED "
                                                         "o el WDI: la fuga de valor no se puede medir"))
        if metodo == "lag_fijo" and not (d is not None and (d["exacta"].notna().any() or d["alfred"].notna().any())):
            mot.append(Motivo("REF_NO_MEDIBLE", "ámbar", "fecha por regla (lag_fijo) sin nota de prensa ni vintages con "
                                                         "que medirla"))
        if metodo == "calendario" and not revisable:
            m.setdefault("ref_fuente", "calendario del publicador (config/publicaciones.yaml); dato de mercado sin "
                                       "revisiones: sin referencia externa de fecha")
        pr = m.get("prudencia_mediana_dias")
        if pr is not None and pr > UMBRAL_PRUDENCIA:
            mot.append(Motivo("PRUDENCIA", "ámbar", f"el agente ve el dato {pr:.0f} días (mediana) después de la "
                                                    f"publicación real ({m.get('x_real_metodo')})"))
        if errores:
            m["x_alfred_error"] = "; ".join(errores)[:200]
        if camino:
            m |= camino
            if camino["x_segundo_camino_distintos_n"]:
                mot.append(Motivo("DISTINTO_REF", "ámbar", f"{camino['x_segundo_camino_distintos_n']} de "
                                                           f"{camino['x_segundo_camino_n']} meses distintos de "
                                                           f"{camino['x_segundo_camino']} (p. ej. "
                                                           f"{camino['x_segundo_camino_ej']})"))
        mot += [Motivo(x.codigo, x.gravedad, x.texto) for x in cat]
        r.metricas[nombre], r.motivos[nombre] = m, mot
    if d is not None and (d["exacta"].notna().any() or d["alfred"].notna().any()):
        r.detalle["fechas"] = d.drop(columns=["real"]).assign(serie=id_)
    if fugas:
        f = fugas[0][1]
        r.detalle["fuga"] = pd.DataFrame({
            "fecha_referencia": f["fecha_referencia"], "fecha_publicacion": f["fecha_publicacion"],
            "anterior_ref": f["anterior_ref"], "distinto": f["distinto"], "atrasado": f["atrasado"], "fuga": f["fuga"],
            "dif_sd": (f["dif"] / sd).round(3) if sd and sd == sd else np.nan}).assign(serie=id_, ref=fugas[0][0])
    return r
