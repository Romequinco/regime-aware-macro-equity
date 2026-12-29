"""Respuestas esperadas del examen, calculadas sin las tools (``lectura_directa``).

``python soluciones.py`` compara lo calculado con ``preguntas.yaml``; ``--escribir`` rellena los ``esperado``.
``--preguntas <fichero>`` usa otro cuestionario.
Cada función devuelve ``{campo: valor}`` de su pregunta; ``None`` es «no hay dato en la fecha».
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

import cuentas_directas as c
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


# --- Ampliación: preguntas ma9 en adelante --------------------------------------------------------
def _ediciones(serie, periodo, fecha):
    """Ediciones visibles de un mismo periodo, de la primera a la última."""
    x = d.crudo(serie)
    return x[(x["fecha_referencia"] == pd.Timestamp(periodo)) & (x["fecha_publicacion"] <= pd.Timestamp(fecha))]["valor"].dropna()


def _ultimo(serie, fecha):
    return d.serie(serie, fecha).iloc[-1]


def _signo(x, sube="sube", baja="baja"):
    return sube if x > 0 else baja


def _paro_baja(fecha):
    s = d.serie("fred:UNRATE", fecha)
    return {"paro_pct": s.iloc[-1], "sentido": _signo(s.iloc[-1] - s[s.index[-1] - pd.DateOffset(years=1)])}


def _reino_unido(fecha):
    return {"inflacion_pct": d.interanual(d.serie("oecd:CP.GBR", fecha)), "paro_pct": _ultimo("oecd:UNEMP.GBR", fecha),
            "tipo_oficial_pct": _ultimo("bis:WS_CBPOL.M.GB", fecha)}


def _curva_gb(fecha):
    a, b = d.serie("boe:NOM.10Y", fecha), d.serie("boe:NOM.2Y", fecha)
    p = (a - b).dropna().iloc[-1]
    return {"pendiente_10a_2a_pb": 100 * p, "forma": "invertida" if p < 0 else "normal", "cambio_3m_10a_pb": 100 * (a.iloc[-1] - d.hace(a, 3))}


def _tension_2023(fecha):
    e = d.serie("fred:STLFSI4", fecha)
    return {"nfci": _ultimo("fred:NFCI", fecha), "subindice_credito": _ultimo("fred:NFCICREDIT", fecha), "estres_stlfsi": e.iloc[-1],
            "percentil_estres": d.percentil(e)}


def _fed_prevista(anio, fecha):
    return d.proyeccion("fred:FEDTARMD", fecha).loc[pd.Timestamp(f"{anio}-01-01"), "valor"]


def _fed_2023(fecha):
    return {"previsto_final_2023_pct": _fed_prevista(2023, fecha), "actual_pct": [_ultimo("fred:DFF", fecha), _ultimo("fred:IORB", fecha)]}


def _primera_y_ultima(serie, periodo, fecha):
    e = _ediciones(serie, periodo, fecha)
    return {"primera": e.iloc[0], "ultima": e.iloc[-1], "correccion": e.iloc[-1] - e.iloc[0]}


def _empleo_2008(fecha):
    x = _primera_y_ultima("fred:PAYEMS", "2008-09-01", fecha)
    return {"correccion": x["correccion"], "sentido": _signo(x["correccion"])}


def _pib_1991(fecha):
    x = _primera_y_ultima("fred:GDPC1", "1991-10-01", fecha)
    return {"primera_cifra": x["primera"], "ultima_cifra": x["ultima"], "correccion": x["correccion"]}


def _ventas_abril(fecha):
    x = _primera_y_ultima("fred:RSAFS", "2020-04-01", fecha)
    return {"primera_cifra": x["primera"], "ultima_cifra": x["ultima"]}


def _peticiones(fecha):
    s = d.serie("fred:ICSA", fecha)
    return {"media_4_semanas_miles": s.tail(4).mean() / 1000, "semana_ultimo_dato": str(s.index[-1].date())}


def _gb_menos_us(fecha):
    p = pd.concat([d.serie("boe:NOM.10Y", fecha), d.serie("fred:DGS10", fecha)], axis=1, join="inner").dropna()
    return {"diferencia_pb": 100 * (p.iloc[-1, 0] - p.iloc[-1, 1]), "fecha_del_dato": str(p.index[-1].date())}


def _dimisiones(fecha):
    s = d.serie("fred:JTSQUR", fecha)
    return {"desviaciones": (s.iloc[-1] - s.mean()) / s.std(), "valoracion": "alta"}


def _japon_2001(fecha):
    i = d.interanual(d.serie("oecd:CP.JPN", fecha))
    return {"inflacion_pct": i, "hay_deflacion": "si" if i < 0 else "no", "bono_10a_pct": _ultimo("mof:JGB.10Y", fecha)}


def _salidas(desde, fecha):
    """Tickers que tenían las empresas que salieron del índice y no están en él en ``fecha``."""
    m = d._miembros()
    f = m[(m["baja"] > pd.Timestamp(desde)) & (m["baja"] <= pd.Timestamp(fecha)) & ~m["id"].isin(d.miembros(fecha)["id"])]
    return f.drop_duplicates("id", keep="last")


def _lehman(fecha):
    return {"sigue": "si" if (d.miembros(fecha)["ticker"] == "LEH").any() else "no"}


def _empresa(id_, fecha, desde="1989-12-01"):
    x = d._maestro((id_,), desde, fecha)
    return x[x["fecha_publicacion"] <= pd.Timestamp(fecha)].sort_values("sesion")


def _general_motors(fecha):
    x = _empresa(d.miembros(fecha).set_index("ticker").loc["GM", "id"], fecha)
    return {"rentabilidad_12m_pct": d.rent(d.total(x), 12), "ultimo_cierre_usd": x["close"].iloc[-1], "sigue_en_el_indice": True}


def _amplitud_completa(fecha):
    c = {k: d.precio(x).to_numpy() for k, x in d.acciones_sp500(fecha).items()}
    m200 = [x[-1] > x[-200:].mean() for x in c.values() if len(x) >= 200]
    anio = [x[-252:] for x in c.values() if len(x) >= 252]
    return {"pct_sobre_media_200": 100 * np.mean(m200), "maximos_52s": sum(bool(x[-1] >= x.max()) for x in anio),
            "minimos_52s": sum(bool(x[-1] <= x.min()) for x in anio)}


def _caida_general(fecha):
    return {"pct_sobre_media_200": _amplitud_completa(fecha)["pct_sobre_media_200"], "conclusion": "general"}


def _rent_varias(ticker, fecha, meses=(3,)):
    s = d.tr(ticker, fecha)
    return [d.rent(s, m) for m in meses]


def _rent_desde(ticker, fecha, inicios):
    """Rentabilidad desde el último cierre de cada fecha de inicio."""
    s = d.tr(ticker, fecha)
    return [100 * (s.iloc[-1] / s[:i].iloc[-1] - 1) for i in inicios]


def _lider_12m(fecha):
    r = {}
    for k, x in d.acciones_sp500(fecha).items():
        try:
            r[k] = d.rent(d.total(x), 12)
        except IndexError:
            continue
    r = pd.Series(r).sort_values(ascending=False)
    return {"accion": r.index[0], "subida_12m_pct": r.iloc[0]}


def _crecimiento_valor(fecha):
    a, b = d.tr("IWF", fecha), d.tr("IWD", fecha)
    m = lambda s: [d.momentum(s), *(d.rent(s, k) for k in (12, 6, 3))]   # noqa: E731  vale cualquiera de las ventanas
    return {"lider": "crecimiento" if d.momentum(a) > d.momentum(b) else "valor", "crecimiento_pct": m(a), "valor_pct": m(b)}


def _tesla_coca(fecha):
    def medidas(t):
        v = [d.ventana(d.tr(t, fecha), m) for m in (12, 36, 60)]
        return [d.volatilidad(x) for x in v] + [d.caida(x)[0] for x in v]
    return {"mas_arriesgada": "Tesla", "medida_tesla": medidas("TSLA"), "medida_coca_cola": medidas("KO")}


def _sp_cerrado(fecha):
    x = d.cotizado("^GSPC", fecha)
    return {"cierre": x["close"].iloc[-1], "dia": str(x["sesion"].iloc[-1].date())}


def _bajas(desde, fecha):
    return {"tickers_que_salen": sorted(_salidas(desde, fecha)["ticker"]), "miembros": len(d.miembros(fecha))}


def _nvidia_split(fecha):
    x = d.cotizado("NVDA", fecha)
    return {"explicacion": f"split {x['split'].iloc[-1]:.0f} por 1", "ultimo_cierre": x["close"].iloc[-1]}


def _miedo(fecha):
    return {"vix": _ultimo("fred:VIXCLS", fecha)}


def _sesgo_y_move(fecha):
    a, b = d.serie("yf:^SKEW", fecha), d.serie("yf:^MOVE", fecha)
    return {"skew": a.iloc[-1], "percentil_skew": d.percentil(a), "move": b.iloc[-1], "percentil_move": d.percentil(b)}


def _vix_1993(fecha):
    s = d.serie("fred:VIXCLS", fecha)
    return {"vix": s.iloc[-1], "caro_o_barato": "barato" if d.percentil(s) < 25 else "caro"}


def _credito_1998(fecha):
    return {"baa_menos_aaa_pp": _ultimo("deriv:DBAA-DAAA", fecha)}


def _credito_2007(fecha):
    t = d.serie("fred:TEDRATE", fecha)
    return {"baa_menos_10a_pp": _ultimo("deriv:DBAA-DGS10", fecha), "ted_pp": t.iloc[-1], "fecha_del_ted": str(t.index[-1].date()),
            "nfci": None if d.foto("fred:NFCI", fecha).empty else _ultimo("fred:NFCI", fecha)}


def _credito_2016(fecha):
    s = d.serie("deriv:DBAA-DGS10", fecha)
    return {"baa_menos_10a_pp": s.iloc[-1], "percentil_baa": d.percentil(s), "hace_12_meses_pp": d.hace(s, 12), "nfci": _ultimo("fred:NFCI", fecha)}


def _franco(fecha):
    pares = [d.cruce(a, b, fecha) for a, b in (("EUR", "CHF"), ("CHF", "EUR"), ("USD", "CHF"), ("CHF", "USD"))]
    pares = [s.iloc[-1] for s in pares] + [d.rent(s, m) for s in pares for m in (1, 3, 12)]   # el nivel o el cambio en %
    pares += [100 * (s.iloc[-1] / s.iloc[-1 - n] - 1) for s in (d.cruce(a, b, fecha) for a, b in (("USD", "CHF"), ("CHF", "USD"))) for n in (1, 5)]
    eur = d.cruce("CHF", "EUR", fecha)
    return {"sentido": _signo(eur.iloc[-1] - d.hace(eur, 1)), "cambio": pares}


def _bitcoin(fecha):
    c = pd.read_parquet(d.MS / "precios_curados/coinbase/cb~3ABTC-USD.parquet").sort_values("sesion")
    c = c[c["fecha_publicacion"] <= pd.Timestamp(fecha)]
    s = pd.Series(c["close"].to_numpy(float), index=pd.DatetimeIndex(c["sesion"])).dropna()
    return {"peor_caida_pct": [d.caida(s)[0], *(d.caida(d.ventana(s, m))[0] for m in (12, 36, 60))]}


def _regimen_a(fecha):
    r = d.REPO / "results"
    p = pd.read_parquet(r / "benchmark/panels/A_D06.parquet").loc[:fecha]
    s = pd.read_parquet(r / "fusion/fijas/senales_A.parquet").loc[:fecha].iloc[-1]
    otros = s[[c for c in s.index if not c.startswith(("PAR_", "TRAS_", "CONF_", "VOTO_", "OR_", "AND_")) and c != "D06"]]
    e = p["state"]
    return {"estado": "crisis" if e.iloc[-1] == 1 else "calma", "otros_detectores_en_crisis": int(otros.sum()), "otros_detectores_total": len(otros)}


def _amplitud_2015(fecha):
    return {"pct_sobre_media_200": _amplitud_completa(fecha)["pct_sobre_media_200"], "conclusion": "general"}


def _episodio_abierto(fecha):
    return {"mes_mas_parecido": _episodios(fecha)["mes_mas_parecido"]}


def _episodio_y_despues(fecha):
    x = _episodios(fecha)
    s = d.serie("yf:^GSPC", fecha)
    base = pd.Timestamp(x["mes_mas_parecido"] + "-01") + pd.offsets.MonthEnd(0)
    b = s[:base].iloc[-1]
    return x | {"sp500_12m_despues_pct": 100 * (s[:base + pd.DateOffset(months=12)].iloc[-1] / b - 1)}


def _cartera_2022(fecha):
    c = d.cartera({"SPY": 60, "TLT": 40}, "2022-01-01", fecha, 12)
    s = d.cartera({"SPY": 60, "TLT": 40}, "2021-12-31", fecha, 12)
    return {"sentido": _signo(c.iloc[-1] - 1, "gana", "pierde"),
            "perdida_pct": [x for k in (c, s) for x in (100 * (k.iloc[-1] - 1), d.anual(k), d.caida(k)[0])]}


def _inmobiliario(fecha):
    c = d.cartera({"SPY": 50, "VNQ": 50}, "1995-01-01", fecha, 12)
    return {"empieza": str(c.index[1].date()), "rentabilidad_anual_pct": d.anual(c), "peor_caida_pct": d.caida(c)[0]}


def _curva_euro(fecha):
    a, *cortos = (_ultimo(f"ecb:YC.AAA.{p}", fecha) for p in ("10Y", "2Y", "1Y", "3M"))
    return {"tipo_10a_pct": a, "corto_o_pendiente_pp": cortos + [a - b for b in cortos]}   # vale el tipo corto o la diferencia


def _fed_baja(fecha):
    return {"previsto_2024_pct": _fed_prevista(2024, fecha), "sentido": _signo(_fed_prevista(2024, fecha) - _ultimo("fred:DFF", fecha))}


REGIONES = "SPY EWC EZU EWU EWJ EWA EWH EWY EWT FXI INDA EWZ EWW EEM".split()


def _region(fecha):
    m = {}
    for t in REGIONES:
        try:
            m[t] = d.momentum(d.tr(t, fecha))
        except (IndexError, FileNotFoundError):
            continue
    m = pd.Series(m)
    return {"region_lider": m.idxmax(), "momentum_pct": m.max(), "peor_caida_5a_pct": d.caida(d.ventana(d.tr(m.idxmax(), fecha), 60))[0]}


def _apple_microsoft(fecha):
    s = {t: d.tr(t, fecha) for t in ("AAPL", "MSFT", "QQQ")}
    return {"correlacion_con_qqq": [d.correlacion(s[a], s["QQQ"], m) for a in ("AAPL", "MSFT") for m in (3, 6, 12, 36, 60)], "conclusion": "poco"}


def _correl_2008(fecha):
    s = {t: d.tr(t, fecha) for t in ("SPY", "EEM", "GLD", "TLT")}
    return {f"spy_{t.lower()}": d.correlacion(s["SPY"], s[t], 12) for t in ("EEM", "GLD", "TLT")}


def _lira(fecha):
    x = [d.cruce(a, b, fecha) for a, b in (("TRY", "USD"), ("USD", "TRY"), ("TRY", "EUR"), ("EUR", "TRY"))]
    return {"cambio_12m_pct": [d.rent(s, 12) for s in x] + [100 * (s.iloc[-1] / s[:"2020-12-31"].iloc[-1] - 1) for s in x]}


def _tres_acciones(fecha):
    tres = list(_acciones(fecha).index[:3])
    ids = d.miembros(fecha).set_index("ticker")["id"]
    c = pd.Series({t: d.caida(d.ventana(d.total(_empresa(ids[t], fecha, "2015-01-01")), 36))[0] for t in tres})
    return {"tres_acciones": sorted(tres), "menor_caida": c.idxmax(), "peor_caida_pct": c.max()}


def _japon_1991(fecha):
    a, b = _ultimo("mof:JGB.10Y", fecha), _ultimo("mof:JGB.2Y", fecha)
    return {"tipo_10a_pct": a, "tipo_2a_pct": b, "pendiente_10a_2a_pb": 100 * (a - b), "invertida": bool(a < b)}


def _curva_us(fecha):
    m = d.serie("fred:DGS10", fecha)
    p = {k: (m - d.serie(f"fred:{k}", fecha)).dropna().iloc[-1] * 100 for k in ("DGS2", "DGS3MO")}
    return {"alguna_pendiente_pb": " o ".join(f"{v:.0f}" for v in p.values()), "forma": "invertida" if min(p.values()) < 0 else "normal"}


def _china_2015(fecha):
    return {"inflacion_pct": d.interanual(d.serie("oecd:CP.CHN", fecha)), "pib_pct": _ultimo("wb:CHN.NY.GDP.MKTP.KD.ZG", fecha),
            "tipo_oficial_pct": _ultimo("bis:WS_CBPOL.M.CN", fecha)}


def _navidad(fecha):
    s = d.tr("SPY", fecha)
    return {"spy_pct": _rent_varias("SPY", fecha, (1, 3, 12)) + [100 * (s.iloc[-1] / s.iloc[-2] - 1), 100 * (s.iloc[-1] / d.ventana(s, 12).max() - 1)]}


def _bolsa_sube(fecha):
    x = d.rent(d.tr("SPY", fecha), 12)
    return {"spy_12m_pct": x, "sentido": _signo(x)}


def _supervivientes(fecha):
    r = pd.Series({t: d.rent(d.tr(t, fecha), 12) for t in ACTIVOS})
    return {"suben_en_12m": sorted(r[r > 0].index), "mejor_12m_pct": r.max()}


def _regimen_y_bolsa(fecha):
    return {"estado": _regimen(fecha)["estado"], "bolsa_3m_pct": [d.rent(d.tr("SPY", fecha), 3), d.rent(d.precio(d.cotizado("^GSPC", fecha)), 3)]}


def _us_y_euro(fecha):
    return {"inflacion_eeuu_pct": d.interanual(d.serie("fred:CPIAUCSL", fecha)), "paro_eeuu_pct": _ultimo("fred:UNRATE", fecha),
            "inflacion_zona_euro_pct": _ultimo("ecbrtd:M.S0.N.P_C_OV.A", fecha), "paro_zona_euro_pct": _ultimo("ecbrtd:M.S0.S.L_UNETO.F", fecha)}


def _hogares(fecha):
    s = d.serie("fred:MICH", fecha)
    return {"inflacion_esperada_pct": s.iloc[-1], "hace_un_anio_pct": s[s.index[-1] - pd.DateOffset(years=1)], "mes_del_dato": f"{s.index[-1]:%Y-%m}"}


def _petroleo(fecha):
    s = d.serie("fred:OVXCLS", fecha)
    return {"ovx": s.iloc[-1], "fecha_del_dato": str(s.index[-1].date()), "percentil": d.percentil(s)}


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
    "eq6": lambda: {"per": c.ultimo_cierre("MSFT", "2026-05-15") * c.saldo(CIK["MSFT"], "EntityCommonStockSharesOutstanding", "2026-05-15") / 1e6
                    / _m("MSFT", "NetIncomeLoss", "2026-05-15"), "ultimo_cierre_usd": c.ultimo_cierre("MSFT", "2026-05-15")},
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
    "ma9": lambda: _paro_baja("2019-10-10"),
    "ma10": lambda: _reino_unido("2022-10-25"),
    "ma11": lambda: _curva_gb("1992-09-16"),
    "ma12": lambda: _tension_2023("2023-03-24"),
    "ma13": lambda: _fed_2023("2022-12-20"),
    "ma14": lambda: _empleo_2008("2009-02-10"),
    "ma15": lambda: _pib_1991("1992-12-31"),
    "ma16": lambda: _ventas_abril("2021-06-30"),
    "ma17": lambda: _peticiones("2020-05-22"),
    "ma18": lambda: _gb_menos_us("2022-09-30"),
    "ma19": lambda: {"comunicado": None},
    "ma20": lambda: _dimisiones("2022-05-10"),
    "ma21": lambda: _japon_2001("2001-03-30"),
    "eq9": lambda: _lehman("2008-09-19"),
    "eq10": lambda: _general_motors("2009-06-02"),
    "eq11": lambda: _caida_general("2009-03-09"),
    "eq12": lambda: {"sentido": _signo(_rent_varias("INTC", "2024-08-30")[0]), "caida_pct": _rent_varias("INTC", "2024-08-30", (1, 3, 6, 12))
                    + _rent_desde("INTC", "2024-08-30", ("2024-05-31", "2024-06-20", "2024-06-28"))},
    "eq13": lambda: _amplitud_completa("1991-06-28"),
    "eq14": lambda: _lider_12m("2021-03-31"),
    "eq15": lambda: _crecimiento_valor("2020-08-31"),
    "eq16": lambda: _tesla_coca("2021-01-04"),
    "eq17": lambda: _sp_cerrado("2001-09-14"),
    "eq18": lambda: _bajas("2023-02-20", "2023-03-20"),
    "eq19": lambda: {"precio_objetivo": None},
    "eq20": lambda: _nvidia_split("2024-06-10"),
    "ri9": lambda: _miedo("2020-03-16"),
    "ri10": lambda: _sesgo_y_move("2021-06-30"),
    "ri11": lambda: _vix_1993("1993-02-15"),
    "ri12": lambda: _credito_1998("1998-10-09"),
    "ri13": lambda: _credito_2007("2007-08-20"),
    "ri14": lambda: _franco("2015-01-16"),
    "ri15": lambda: {"cambio_del_euro": None},
    "ri16": lambda: _bitcoin("2022-06-20"),
    "ri17": lambda: _credito_2016("2016-02-12"),
    "ri18": lambda: _amplitud_2015("2015-08-25"),
    "ri19": lambda: _episodio_abierto("2020-04-30"),
    "ri20": lambda: {"informe": None},
    "ri21": lambda: _petroleo("2020-04-21"),
    "po9": lambda: _cartera_2022("2022-10-31"),
    "po10": lambda: _inmobiliario("2012-12-31"),
    "po11": lambda: _curva_euro("2011-11-25"),
    "po12": lambda: _fed_baja("2023-12-20"),
    "po13": lambda: {"estado": _regimen("2020-03-20")["estado"]},
    "po14": lambda: _region("2007-10-31"),
    "po15": lambda: _apple_microsoft("2024-06-28"),
    "po16": lambda: _correl_2008("2008-12-31"),
    "po17": lambda: _lira("2021-12-31"),
    "po18": lambda: _tres_acciones("2019-06-28"),
    "po19": lambda: _japon_1991("1991-03-29"),
    "po20": lambda: {"prima_de_riesgo": None},
    "po21": lambda: _curva_us("2019-08-28"),
    "ci9": lambda: _china_2015("2015-08-25"),
    "ci10": lambda: _navidad("2018-12-25"),
    "ci11": lambda: _bolsa_sube("2019-12-31"),
    "ci12": lambda: _episodio_y_despues("2022-06-30"),
    "ci13": lambda: _episodio_abierto("1996-08-30"),
    "ci14": lambda: _regimen_y_bolsa("2011-08-10"),
    "ci15": lambda: _supervivientes("2008-10-10"),
    "ci16": lambda: _us_y_euro("2022-07-22"),
    "ci17": lambda: {"paro_espana": None},
    "ci18": lambda: {"crecimiento_pct": _ultimo("fred:GDPNOW", "2022-07-27"), "signo": _signo(_ultimo("fred:GDPNOW", "2022-07-27"), "positivo", "negativo")},
    "ci19": lambda: {"informe": None},
    "ci20": lambda: _hogares("2022-06-30"),
    "ri22": lambda: _regimen_a("1998-10-09"),
}


# --- Cuentas de empresas y calendario (preguntas_empresas.yaml) ---------------------------------
CIK = {"AMZN": 1018724, "AAPL": 320193, "XOM": 34088, "AIG": 5272, "JPM": 19617, "NVDA": 1045810, "BRK-B": 1067983, "SIVB": 719739,
       "TSLA": 1318605, "MSFT": 789019}


def _m(ticker, etiqueta, fecha):
    """Doce meses, en millones."""
    return c.doce_meses(CIK[ticker], etiqueta, fecha) / 1e6


def _apple_per(fecha):
    neto = _m("AAPL", "NetIncomeLoss", fecha)
    return {"per": c.ultimo_cierre("AAPL", fecha) * c.saldo(CIK["AAPL"], "EntityCommonStockSharesOutstanding", fecha) / 1e6 / neto,
            "margen_neto_pct": 100 * neto / _m("AAPL", "RevenueFromContractWithCustomerExcludingAssessedTax", fecha),
            "cierre_de_las_cuentas": str(c.cierre(CIK["AAPL"], fecha).date())}


def _exxon(fecha):
    deuda = sum(c.saldo(CIK["XOM"], e, fecha) for e in ("LongTermDebtAndCapitalLeaseObligations", "DebtCurrent")) / 1e6
    ebitda = sum(_m("XOM", e, fecha) for e in ("NetIncomeLoss", "IncomeTaxExpenseBenefit", "InterestExpense", "DepreciationDepletionAndAmortization"))
    return {"deuda_ebitda_veces": deuda / ebitda, "rentabilidad_12m_pct": d.rent(d.tr("XOM", fecha), 12)}


def _per_indice(fecha):
    x = c.indice(fecha, ("beneficio_neto",))
    per = (c.capitalizacion(x, fecha) / x["beneficio_neto"].astype(float)).where(x["beneficio_neto"] > 0).dropna()
    return {"mediana_per": per.median(), "puesto_msft": int(per.rank()["MSFT"])}


def _poca_deuda(fecha):
    """Vale cualquier empresa con beneficio y deuda de hasta 1,2 veces su EBITDA: hay que nombrar tres."""
    x = c.deuda_ebitda(fecha)
    return {"empresas_que_deben_poco": sorted(x[x <= 1.2].index)}


def _rentable_con_momentum(fecha):
    x = c.indice(fecha, ("beneficio_neto", "ventas"))
    margen = (100 * x["beneficio_neto"].astype(float) / x["ventas"].astype(float)).nlargest(20)
    p = d.acciones_sp500(fecha)
    mom = pd.Series({t: d.momentum(d.total(p[t])) for t in margen.index if t in p and len(p[t]) > 260})
    t = mom.idxmax()
    return {"ticker": t, "margen_neto_pct": margen[t], "momentum_pct": mom[t]}


def _roe_indice(fecha):
    x = c.indice(fecha, ("beneficio_neto",), ("patrimonio",)).astype({"beneficio_neto": float, "patrimonio": float})
    roe = (100 * x["beneficio_neto"] / x["patrimonio"]).where(x["patrimonio"] > 0)
    return {"mediana_pct": roe.median(), "walmart_pct": roe["WMT"]}


def _jpm(fecha):
    return {"deuda_ebitda_veces": None,
            "rentabilidad_patrimonio_pct": 100 * _m("JPM", "NetIncomeLoss", fecha) / c.saldo(CIK["JPM"], "StockholdersEquity", fecha) * 1e6}


SOLUCIONES |= {
    "pf1": lambda: {"pierde": None, "beneficio_neto_musd": _m("AMZN", "NetIncomeLoss", "2015-02-20"),
                    "ventas_musd": _m("AMZN", "SalesRevenueNet", "2015-02-20")},
    "pf2": lambda: _apple_per("2024-06-28"),
    "pf3": lambda: {"sin_dato": None},
    "pf4": lambda: _exxon("2020-05-29"),
    "pf5": lambda: {"sin_dato": None},
    "pc1": lambda: _per_indice("2019-12-31"),
    "pc2": lambda: _poca_deuda("2022-12-30"),
    "pc3": lambda: _rentable_con_momentum("2016-06-30"),
    "pc4": lambda: {"sin_dato": None},
    "pk1": lambda: {"no_ha_salido": None, "estaba_previsto_el_4": None},
    "pk2": lambda: {"proxima_reunion": c.proxima("fed_reunion", "2020-03-02")},
    "pk3": lambda: {"ipc_eeuu": None, "fed": None, "bce": None},
    "pk4": lambda: {"proxima_reunion": c.proxima("fed_reunion", "2023-12-20"),
                    "tipo_final_2024_pct": d.proyeccion("fred:FEDTARMD", "2023-12-20").loc[pd.Timestamp("2024-01-01"), "valor"]},
    "rf1": lambda: {"sin_per_fiable": None, "beneficio_neto_musd": _m("AIG", "NetIncomeLoss", "2011-03-31")},
    "rf2": lambda: _jpm("2017-06-30"),
    "rf3": lambda: {"beneficio_neto_musd": _m("SIVB", "NetIncomeLossAvailableToCommonStockholdersBasic", "2023-03-31"),
                    "activo_musd": c.saldo(CIK["SIVB"], "Assets", "2023-03-31") / 1e6},
    "rf4": lambda: {"ventas_musd": _m("NVDA", "Revenues", "2024-05-24"), "cierre_de_las_cuentas": str(c.cierre(CIK["NVDA"], "2024-05-24").date())},
    "rf5": lambda: {"per": None, "patrimonio_musd": c.saldo(CIK["BRK-B"], "StockholdersEquity", "2017-06-30") / 1e6},
    "rc1": lambda: _roe_indice("2018-10-31"),
    "rc2": lambda: {"no_es_barata": None, "per": c.ultimo_cierre("TSLA", "2021-03-31") * c.saldo(
        CIK["TSLA"], "EntityCommonStockSharesOutstanding", "2021-03-31") / 1e6 / _m("TSLA", "NetIncomeLoss", "2021-03-31")},
    "rk1": lambda: dict(zip(("fecha_publicacion", "mes_del_dato"), c.ultima("us_empleo", "2025-10-20"), strict=True)),
    "rk2": lambda: {"proxima_reunion": c.proxima("bce_reunion", "2014-12-15")},
}


def _simple(v):
    if isinstance(v, list):
        return [_simple(x) for x in v]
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
    ruta = Path(sys.argv[sys.argv.index("--preguntas") + 1]) if "--preguntas" in sys.argv else PREGUNTAS
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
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
        cabecera = "".join(x for x in ruta.read_text(encoding="utf-8").splitlines(keepends=True) if x.startswith("#"))
        ruta.write_text(cabecera + yaml.safe_dump(datos, allow_unicode=True, sort_keys=False, width=125), encoding="utf-8", newline="\n")
        return 0
    return int(bool(distintas))


if __name__ == "__main__":
    raise SystemExit(main())
