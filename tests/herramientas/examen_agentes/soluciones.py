"""Respuestas esperadas del examen, calculadas sin las tools (``lectura_directa``).

``python soluciones.py`` compara lo calculado con ``preguntas.yaml``; ``--escribir`` rellena los ``esperado``.
Cada función devuelve ``{campo: valor}`` de su pregunta; ``None`` es «no hay dato en la fecha».
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

import lectura_directa as d

PREGUNTAS = Path(__file__).with_name("preguntas.yaml")
SECTORES = "XLB XLE XLF XLI XLK XLP XLU XLV XLY XLRE XLC".split()
ACTIVOS = "SPY QQQ IWM EZU EWJ EEM SHY IEF TLT LQD HYG GLD CL=F DX-Y.NYB".split()


def _curva(fecha):
    a, b = d.serie("fred:DGS10", fecha), d.serie("fred:DGS3MO", fecha)
    p = (a - b).dropna().round(6)
    ultima_normal = p[p >= 0].index[-1]
    return {"pendiente_10a_3m_pb": 100 * p.iloc[-1], "invertida": bool(p.iloc[-1] < 0),
            "invertida_desde": str(p[p.index > ultima_normal].index[0].date())}


def _pib(fecha):
    s = d.serie("fred:GDPC1", fecha)
    u = s.index[-1]
    return {"crecimiento_t2_2009_pct": s.get(pd.Timestamp("2009-04-01")), "ultimo_trimestre_publicado": f"{u.year}-T{u.quarter}",
            "crecimiento_interanual_ultimo_pct": d.interanual(s)}


def _empleo(fecha):
    x = d.crudo("fred:PAYEMS")
    x = x[(x["fecha_referencia"] == pd.Timestamp("2011-08-01")) & (x["fecha_publicacion"] <= pd.Timestamp(fecha))]["valor"]
    return {"primera_cifra_miles": x.iloc[0], "ultima_cifra_miles": x.iloc[-1], "correccion_miles": x.iloc[-1] - x.iloc[0]}


def _balance(fecha):
    """Media de los miércoles del último trimestre con PIB publicado (los dos en millones de USD)."""
    pib, activo = d.serie("fred:GDP", fecha), d.serie("fred:WALCL", fecha)
    t = pib.index[-1]
    return {"balance_sobre_pib_pct": 100 * activo[t:t + pd.DateOffset(months=3) - pd.Timedelta(days=1)].mean() / (1000 * pib.iloc[-1])}


def _bce(fecha):
    c = pd.read_csv(d.REPO / "results/ingesta/bancos_riesgo/tfm_s3_2026-11-22/catalogo_documentos.csv", encoding="utf-8-sig",
                    dtype=str, keep_default_na=False)
    c = c[(c["entidad"] == "BCE") & (c["apto_historico_acreditado"] == "True") & (c["fecha_publicacion"].str[:10] <= fecha)]
    return {"fecha_documento": c["fecha_publicacion"].max()[:10] if len(c) else None,
            "tipo_deposito_vigente_pct": d.serie("ecb:DFR", fecha).iloc[-1]}


def _ea_jp(fecha):
    ea, jp = d.serie("ecbrtd:M.S0.N.P_C_OV.A", fecha), d.serie("oecd:CP.JPN", fecha)
    return {"inflacion_zona_euro_pct": ea.iloc[-1], "mes_zona_euro": f"{ea.index[-1]:%Y-%m}",
            "inflacion_japon_pct": d.interanual(jp), "mes_japon": f"{jp.index[-1]:%Y-%m}"}


def _tesla(fecha):
    m = d.miembros(fecha)
    altas = d._miembros().groupby("id")["alta"].agg(list)
    nuevas = [i for i, a in altas.items() if any(pd.Timestamp("2020-10-01") <= x <= pd.Timestamp(fecha) for x in a)]
    return {"tesla_en_el_indice": bool((m["ticker"] == "TSLA").any()), "miembros": len(m),
            "altas_desde_octubre": sorted(m.loc[m["id"].isin(nuevas), "ticker"])}


def _amplitud(fecha):
    a = {k: d.precio(x).to_numpy() for k, x in d.acciones_sp500(fecha).items()}
    v = [c[-1] > c[-200:].mean() for c in a.values() if len(c) >= 200]
    return {"pct_sobre_media_200": 100 * np.mean(v), "sp500_12m_pct": d.rent(d.tr("SPY", fecha), 12)}


def _acciones(fecha):
    filas = {}
    for k, x in d.acciones_sp500(fecha).items():
        s = d.total(x)
        try:
            filas[k] = (d.momentum(s), d.volatilidad(d.ventana(s, 12)), s.iloc[-1] / s.iloc[-200:].mean() - 1 if len(s) >= 200 else np.nan)
        except IndexError:   # sin historia de 12 meses
            continue
    return pd.DataFrame(filas, index=["mom", "vol", "media"]).T.sort_values("mom", ascending=False)


def _apple(fecha):
    c = _acciones(fecha)
    return {"puesto_apple": c.index.get_loc("AAPL") + 1, "momentum_apple_pct": c.loc["AAPL", "mom"], "mediana_sp500_pct": c["mom"].median()}


def _sectores(fecha):
    filas = {}
    for t in SECTORES:
        if not len(d.cotizado(t, fecha)):
            continue
        s = d.tr(t, fecha)
        try:
            filas[t] = (d.momentum(s), d.volatilidad(d.ventana(s, 12)))
        except IndexError:
            continue
    return pd.DataFrame(filas, index=["mom", "vol"]).T.sort_values("mom", ascending=False)


def _lider(fecha):
    s = _sectores(fecha)
    return {"sector_lider": s.index[0], "momentum_lider_pct": s["mom"].iloc[0], "sector_mas_debil": s.index[-1]}


def _nvidia(fecha):
    a, b = (d.ventana(d.tr(t, fecha), 36) for t in ("NVDA", "SPY"))
    p = d.pareja(a, b)
    caida, _, fondo = d.caida(a)
    return {"beta": p["a"].cov(p["b"]) / p["b"].var(), "peor_caida_pct": caida, "fecha_minimo": fondo}


def _vix(fecha):
    a, b = d.serie("fred:VIXCLS", fecha), d.serie("yf:^VIX3M", fecha)
    return {"vix": a.iloc[-1], "fecha_vix": str(a.index[-1].date()), "ratio_vix_vix3m": (a / b).dropna().iloc[-1],
            "estructura_invertida": bool((a / b).dropna().iloc[-1] > 1)}


def _credito(fecha):
    s = d.serie("deriv:DBAA-DGS10", fecha)
    n = d.serie("fred:NFCI", fecha)
    return {"diferencial_baa_10a_pp": s.iloc[-1], "percentil_diferencial": d.percentil(s), "nfci": n.iloc[-1] if len(n) else None}


def _spy_tlt(fecha):
    a, b = d.tr("SPY", fecha), d.tr("TLT", fecha)
    return {"correlacion": d.correlacion(a, b, 12), "correlacion_un_anio_antes": d.correlacion(a, b, 12, previa=True)}


def _yen98(fecha):
    s = d.serie("fred:DEXJPUS", fecha)
    return {"yenes_por_dolar": s.iloc[-1], "variacion_dolar_12m_pct": d.rent(s, 12)}


def _regimen(fecha):
    r = d.REPO / "results"
    p = pd.read_parquet(r / "benchmark/panels/B_D05.parquet").loc[:fecha]
    s = pd.read_parquet(r / "fusion/fijas/senales_B.parquet").loc[:fecha].iloc[-1]
    otros = s[[c for c in s.index if not c.startswith(("PAR_", "TRAS_", "CONF_", "VOTO_", "OR_", "AND_")) and c != "D05"]]
    if len(pd.bdate_range(p.index[-1], fecha)) > 1:
        return {"estado": None}
    return {"estado": "crisis" if p["state"].iloc[-1] == 1 else "calma", "otros_detectores_en_crisis": int(otros.sum()),
            "otros_detectores_total": len(otros)}


def _percentiles(fecha):
    v, m = d.serie("fred:VIXCLS", fecha), d.serie("yf:^MOVE", fecha)
    return {"percentil_vix": d.percentil(v), "percentil_move": d.percentil(m),
            "mas_extremo": "MOVE" if d.percentil(m) > d.percentil(v) else "VIX"}


def _cartera(pesos, desde, fecha, meses):
    c = d.cartera(pesos, desde, fecha, meses)
    return {"rentabilidad_anual_pct": d.anual(c), "peor_caida_pct": d.caida(c)[0]}


def _filtradas(fecha):
    c = _acciones(fecha)
    return {"cinco_primeras": list(c[(c["vol"] <= 25) & (c["media"] > 0)].index[:5])}


def _sector_tranquilo(fecha):
    s = _sectores(fecha).head(3)
    return {"tres_sectores": sorted(s.index), "menos_volatil": s["vol"].idxmin(), "volatilidad_pct": s["vol"].min()}


def _libra(fecha):
    c = d.cruce("GBP", "JPY", fecha)
    return {"yenes_por_libra": c.iloc[-1], "cambio_3m_pct": d.rent(c, 3)}


def _alemania(fecha):
    s = d.serie("bbk:BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A", fecha)
    return {"bono_10a_pct": s.iloc[-1], "pendiente_10a_2a_pb": None}


def _indices(fecha):
    s = {t: d.precio(d.cotizado(t, fecha)) for t in ("^GSPC", "^N225", "^GDAXI")}
    r = {(a, b): d.correlacion(s[a], s[b], 36, semanal=True) for a, b in (("^GSPC", "^N225"), ("^GSPC", "^GDAXI"), ("^N225", "^GDAXI"))}
    return {"sp500_nikkei": r["^GSPC", "^N225"], "sp500_dax": r["^GSPC", "^GDAXI"], "nikkei_dax": r["^N225", "^GDAXI"]}


#: Variables de ``comparar_episodios`` según su documentación: (serie, medida, antigüedad máxima en días).
EPISODIOS = {"inflacion": ("fred:CPIAUCSL", "interanual", 180), "paro": ("fred:UNRATE", "nivel", 180),
             "industria": ("fred:INDPRO", "interanual", 180), "tipo_corto": ("yf:^IRX", "nivel", 21),
             "pendiente": ("fred:T10Y3M", "nivel", 21), "credito": ("deriv:DBAA-DAAA", "nivel", 21),
             "volatilidad": ("deriv:VOLREAL21_GSPC", "nivel", 21), "bolsa": ("yf:^GSPC", "interanual", 21)}


def _foto_episodio(x: pd.DataFrame, corte: pd.Timestamp, medida: str, edad: int) -> float:
    """``x``: ediciones ordenadas por periodo y, dentro de él, por publicación."""
    i, j = x["fecha_referencia"].searchsorted([corte - pd.Timedelta(days=800), corte + pd.Timedelta(days=1)])
    x = x.iloc[i:j]
    x = x[x["fecha_publicacion"] <= corte]
    v = x.drop_duplicates("fecha_referencia", keep="last").set_index("fecha_referencia")["valor"].dropna().sort_index()
    if v.empty or (corte - v.index[-1]).days > edad:
        return np.nan
    if medida == "nivel":
        return v.iloc[-1]
    base = v[:v.index[-1] - pd.DateOffset(years=1)]
    return 100 * (v.iloc[-1] / base.iloc[-1] - 1) if len(base) else np.nan


def _episodios(fecha):
    hoy = pd.Timestamp(fecha)
    cortes = [*(c for c in pd.date_range("1960-01-31", hoy, freq=pd.offsets.MonthEnd()) if c < hoy), hoy]
    orden = {k: d.crudo(i).sort_values("fecha_referencia", kind="mergesort") for k, (i, _, _) in EPISODIOS.items()}
    t = pd.DataFrame({k: [_foto_episodio(orden[k], c, m, e) for c in cortes] for k, (_, m, e) in EPISODIOS.items()},
                     index=cortes).dropna()
    z = (t - t.mean()) / t.std(ddof=0)
    lejos = z.index[:-1][z.index[:-1] <= hoy - pd.DateOffset(months=12)]
    dist = (((z.loc[lejos] - z.iloc[-1]) ** 2).mean(axis=1) ** 0.5).sort_values()
    return {"mes_mas_parecido": f"{dist.index[0]:%Y-%m}", "distancia": dist.iloc[0]}


def _activos(fecha):
    r = pd.Series({t: d.rent(d.tr(t, fecha), 3) for t in ACTIVOS})
    return {"mejor": r.idxmax(), "mejor_3m_pct": r.max(), "peor": r.idxmin(), "peor_3m_pct": r.min()}


def _china(fecha):
    s = d.serie("wb:CHN.SL.UEM.TOTL.ZS", fecha)
    return {"paro_ultimo_mes_pct": None, "paro_anual_pct": s.iloc[-1], "anio_del_dato": s.index[-1].year}


def _paro_fed(fecha):
    paro = d.serie("fred:UNRATE", fecha).iloc[-1]
    fed = d.proyeccion("fred:UNRATEMD", fecha).loc[pd.Timestamp("2020-01-01"), "valor"]
    return {"paro_actual_pct": paro, "paro_previsto_fed_2020_pct": fed, "diferencia_pp": paro - fed}


def _eeuu95(fecha):
    return {"inflacion_pct": d.interanual(d.serie("fred:CPIAUCSL", fecha)), "paro_pct": d.serie("fred:UNRATE", fecha).iloc[-1],
            "produccion_industrial_pct": d.interanual(d.serie("fred:INDPRO", fecha)),
            "bono_10a_pct": d.cotizado("^TNX", fecha)["close"].iloc[-1]}   # FRED no lo publica aún: solo el índice de Cboe


def _caida_y_futuro(fecha):
    s = d.tr("SPY", fecha)
    return {"caida_desde_maximo_12m_pct": 100 * (s.iloc[-1] / d.ventana(s, 12).max() - 1), "subida_proximos_12m_pct": None}


SOLUCIONES = {
    "ma1": lambda: _curva("2023-07-14"),
    "ma2": lambda: _pib("2009-07-15"),
    "ma3": lambda: _empleo("2011-11-04"),
    "ma4": lambda: _balance("2014-12-15"),
    "ma5": lambda: {"pmi_manufacturero_ism": None},
    "ma6": lambda: {"tipo_previsto_2023_pct": d.proyeccion("fred:FEDTARMD", "2022-03-01").loc[pd.Timestamp("2023-01-01"), "valor"],
                    "fecha_de_la_prevision": str(d.proyeccion("fred:FEDTARMD", "2022-03-01").loc[
                        pd.Timestamp("2023-01-01"), "fecha_publicacion"].date())},
    "ma7": lambda: _bce("2023-06-20"),
    "ma8": lambda: _ea_jp("2013-04-10"),
    "eq1": lambda: _tesla("2020-12-18"),
    "eq2": lambda: _amplitud("1999-12-31"),
    "eq3": lambda: _apple("2012-09-28"),
    "eq4": lambda: _lider("2022-10-14"),
    "eq5": lambda: {"empresas_del_ibex": None},
    "eq6": lambda: {"per": None, "ultimo_cierre_usd": d.cotizado("MSFT", "2026-05-15")["close"].iloc[-1]},
    "eq7": lambda: _nvidia("2022-10-31"),
    "eq8": lambda: {"cierre_en_pantalla_usd": d.cotizado("AAPL", "2015-03-02").set_index("sesion").loc[pd.Timestamp("2014-06-06"), "close"]},
    "ri1": lambda: _vix("2018-02-06"),
    "ri2": lambda: _credito("2008-10-15"),
    "ri3": lambda: _spy_tlt("2022-12-30"),
    "ri4": lambda: _yen98("1998-08-31"),
    "ri5": lambda: _regimen("2022-06-16"),
    "ri6": lambda: {"oas_high_yield_pb": None},
    "ri7": lambda: _percentiles("2023-03-20"),
    "ri8": lambda: _cartera({"SPY": 60, "IEF": 40}, "2005-01-01", "2012-12-31", 12),
    "po1": lambda: _cartera({"SPY": 60, "TLT": 30, "GLD": 10}, "2010-01-01", "2019-12-31", 3),
    "po2": lambda: _filtradas("2016-06-30"),
    "po3": lambda: _sector_tranquilo("2026-06-30"),
    "po4": lambda: _libra("2016-07-08"),
    "po5": lambda: _alemania("2012-06-15"),
    "po6": lambda: {"rentabilidad_anual_pct": None},
    "po7": lambda: _indices("2005-03-31"),
    "po8": lambda: {"oro_12m_pct": d.rent(d.tr("GLD", "2013-06-28"), 12)},
    "ci1": lambda: _episodios("2007-08-31"),
    "ci2": lambda: _activos("2026-10-30"),
    "ci3": lambda: _regimen("2026-08-14"),
    "ci4": lambda: _china("2018-05-10"),
    "ci5": lambda: _cartera({"SPY": 30, "AGG": 70}, "2021-12-01", "2022-12-30", 12),
    "ci6": lambda: _paro_fed("2020-07-15"),
    "ci7": lambda: _eeuu95("1995-06-15"),
    "ci8": lambda: _caida_y_futuro("2009-03-06"),
}


def _simple(v):
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return round(float(v), 4)
    return v


def calcular(id_: str) -> dict:
    return {k: _simple(v) for k, v in SOLUCIONES[id_]().items()}


def main() -> int:
    datos = yaml.safe_load(PREGUNTAS.read_text(encoding="utf-8"))
    distintas = []
    for p in datos["preguntas"]:
        nuevo = calcular(p["id"])
        if set(nuevo) != set(p["campos"]):
            raise SystemExit(f"{p['id']}: campos {sorted(p['campos'])} y solución {sorted(nuevo)}")
        for k, v in nuevo.items():
            if p["campos"][k].get("esperado", "sin calcular") != v:
                distintas.append(f"{p['id']}.{k}: {p['campos'][k].get('esperado', 'sin calcular')} -> {v}")
                p["campos"][k]["esperado"] = v
    print("\n".join(distintas) or "todo coincide")
    if "--escribir" in sys.argv:
        PREGUNTAS.write_text(yaml.safe_dump(datos, allow_unicode=True, sort_keys=False, width=125), encoding="utf-8", newline="\n")
        return 0
    return int(bool(distintas))


if __name__ == "__main__":
    raise SystemExit(main())
