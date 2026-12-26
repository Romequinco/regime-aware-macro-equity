"""Precios y sesgo de supervivencia en agregado (PRUEBA, solo lectura).

Sin el corpus solo se leen las tablas de metadatos versionadas del Tema 1 (recuentos, fechas y %, ningún precio):
``results/ingesta/mercados_series/tablas/``. Con el corpus, la pasada final añadirá las medidas sobre las velas.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from . import graficos as gr

TABLAS = Path(__file__).resolve().parents[4] / "results" / "ingesta" / "mercados_series" / "tablas"


def leer(nombre: str) -> pd.DataFrame:
    return pd.read_csv(TABLAS / nombre)


def verificaciones() -> pd.DataFrame:
    """Las verificaciones del curado de precios y de series (todas deberían dar 0 fallos)."""
    p = leer("precios_curados_verificaciones.csv")[["verificacion", "estado", "n_fallos", "detalle"]]
    s = leer("curada_verificaciones.csv").rename(columns={"filas_fallan": "n_fallos"})
    s["detalle"] = s["descripcion"] + " → " + s["detalle"].astype(str)
    s["estado"] = s["n_fallos"].map(lambda n: "ok" if n == 0 else "falla")
    return pd.concat([p.assign(tabla="precios"), s[["verificacion", "estado", "n_fallos", "detalle"]].assign(tabla="series")])


def curado_resumen() -> pd.Series:
    """Qué hizo el curado con las velas: rellenos, picos corregidos, splits registrados, aperturas anuladas."""
    r = leer("precios_curados_resumen.csv")
    return pd.Series({
        "tickers curados": len(r), "sesiones curadas": int(r["sesiones_despues"].sum()),
        "velas de relleno quitadas": int(r["velas_quitadas"].sum()),
        "aperturas anuladas": int(r["aperturas_anuladas"].sum()),
        "huecos ≤ 5 sesiones rellenados": int(r["rellenos_ffill"].sum()),
        "picos aislados corregidos": int(r["picos_corregidos"].sum()),
        "splits no registrados añadidos": int(r["splits_registrados"].sum()),
        "inicio mediano": pd.to_datetime(r["desde"]).median().date(),
    })


def saltos() -> pd.DataFrame:
    """Saltos de más del 50 % sin split, por tipo (pico corregido, split, movimiento real) y década."""
    s = leer("precios_curados_saltos.csv")
    s["decada"] = (pd.to_datetime(s["sesion"]).dt.year // 10 * 10).astype(str) + "s"
    return pd.crosstab(s["decada"], s["tipo"], margins=True, margins_name="total")


def avisos() -> pd.DataFrame:
    a = leer("precios_curados_avisos.csv")
    return a.groupby("tipo").agg(tickers=("ticker", "nunique"), casos=("n", "sum"), accion=("accion", "first")) \
            .sort_values("tickers", ascending=False)


def supervivencia() -> tuple[pd.DataFrame, plt.Figure]:
    """Cobertura del S&P 500 punto en el tiempo y sesgo de supervivencia, por año (las dos ventanas)."""
    t = leer("sp500_sesgo_supervivencia.csv")
    t = t[t["periodo"].astype(str).str.fullmatch(r"\d{4}")].copy()
    t["anio"] = t["periodo"].astype(int)
    fig, axs = plt.subplots(1, 2, figsize=(12, 3.6), constrained_layout=True)
    ax = axs[0]
    ax.axvspan(2007, t["anio"].max() + .5, color=gr.SOMBRA, lw=0, zorder=0)
    ax.plot(t["anio"], t["pct_cobertura_media"], color=gr.AZUL, marker="o", ms=3, label="miembros con precio")
    ax.set_ylim(0, 100)
    ax.set_ylabel("% de los miembros del S&P 500")
    ax.set_title("Cobertura punto en el tiempo (sombreado: 2007 →)", loc="left")
    ax.legend(loc="lower right")
    ax = axs[1]
    ax.axvspan(2007, t["anio"].max() + .5, color=gr.SOMBRA, lw=0, zorder=0)
    ax.bar(t["anio"], t["dif_supervivientes_menos_ew_pp"], color=gr.NARANJA, width=.7)
    ax.axhline(0, color=gr.EJE, lw=.8)
    ax.set_ylabel("p. p. al año")
    ax.set_title("Sesgo: supervivientes − miembros con precio (equiponderadas)", loc="left")
    resumen = pd.DataFrame({
        "completa": [t["pct_cobertura_media"].mean(), t["dif_supervivientes_menos_ew_pp"].mean()],
        "2007–corte": [t.loc[t["anio"] >= 2007, "pct_cobertura_media"].mean(),
                       t.loc[t["anio"] >= 2007, "dif_supervivientes_menos_ew_pp"].mean()],
    }, index=["cobertura media (%)", "sesgo medio (p. p./año)"]).round(2)
    resumen["diferencia"] = (resumen["2007–corte"] - resumen["completa"]).round(2)
    return resumen, fig


# =========================================================================== #
# Examen completo (familia 8): una fila por ticker y agregados (solo metadatos)
# =========================================================================== #
#
# Criterio del semáforo por ticker (``motivos.color``): un motivo es «conocido» si lo declara una limitación L1–L6 o
# L14–L17 del README del tema, el ``aviso`` de ``lista_curada.yaml`` o los ``avisos`` del catálogo de los agentes (que
# salen de la lista curada). Las limitaciones que valen para TODOS los tickers (L1 una sola fuente, L4 composición de
# hoy fuera de EE. UU., L15 metadatos de hoy, L16, L17 D10 abierta) no se apuntan ticker a ticker: teñirían de ámbar
# todo el universo; van en ``agregados()``. Los saltos de la COVID (2020-03 → 2020-12) no generan motivo.

import os
import re as _re
from functools import lru_cache

import numpy as np
import yaml

from .motivos import Motivo, color as _color, texto as _texto

#: sesión curada más reciente esperada (corte G2 2026-11-13; FX, futuros y cripto se publican en D+1)
CORTE_PRECIOS = pd.Timestamp("2026-11-13")
ULTIMA_MINIMA = pd.Timestamp("2026-11-12")
COVID = (pd.Timestamp("2020-03-01"), pd.Timestamp("2020-12-31"))
#: índices de tipos (rentabilidad en %) y de volatilidad: un salto > 50 % no es raro cerca de cero o en una crisis
SIN_SALTOS = _re.compile(r"^\^(IRX|FVX|TNX|TYX|VIX\w*|VVIX|VXN|MOVE|SKEW)$")
RAZON_ROJA = 10.0          # un salto ×10 (o ÷10) en algo que no es una acción: casi seguro un error de unidad o dato
DIVIDENDO_ALTO_MIN = 5     # dividendos «altos» repetidos en un ticker: posible error de Yahoo en el ajuste total
SP500_L3 = {"KVUE", "WBD", "PSKY"}   # L3: siguen como miembros abiertos (sin cambios tras el 2026-08-18)
CLASES_INVERTIBLES = {"etf", "etp", "accion", "fondo", "cripto"}

_RAIZ = Path(__file__).resolve().parents[4]


@lru_cache(maxsize=1)
def _lista_precios() -> dict:
    ruta = _RAIZ / "src" / "ingesta" / "mercados_series" / "config" / "lista_curada.yaml"
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))["precios"]


def _saltos_por_ticker() -> pd.DataFrame:
    s = leer("precios_curados_saltos.csv")
    s["sesion"] = pd.to_datetime(s["sesion"])
    s["covid"] = s["sesion"].between(*COVID)
    s["no_persiste"] = s["nota"].fillna("").str.contains("no persiste|sin sesiones para confirmar")
    s["log_razon"] = np.log10(s["razon"].clip(lower=0.01)).abs()   # razón <= 0 (cierre negativo): ×100
    r = s[s["tipo"] == "real"]
    g = pd.DataFrame({
        "saltos_pico": s[s["tipo"] == "pico"].groupby("ticker").size(),
        "saltos_split": s[s["tipo"] == "split"].groupby("ticker").size(),
        "saltos_real": r.groupby("ticker").size(),
        "saltos_real_fuera_covid": r[~r["covid"]].groupby("ticker").size(),
        "saltos_real_no_persiste": r[~r["covid"] & r["no_persiste"]].groupby("ticker").size(),
        "salto_real_max_log10": r[~r["covid"]].groupby("ticker")["log_razon"].max().round(2),
        "salto_real_razon_max": r[~r["covid"]].groupby("ticker")["razon"].max(),
        "salto_real_razon_min": r[~r["covid"]].groupby("ticker")["razon"].min(),
        "salto_real_primero": r[~r["covid"]].groupby("ticker")["sesion"].min().dt.date.astype(str),
    })
    return g


def _avisos_por_ticker() -> pd.DataFrame:
    a = leer("precios_curados_avisos.csv")
    n = a.pivot_table(index="ticker", columns="tipo", values="n", aggfunc="sum")
    cols = {"cierre_repetido": "n_cierre_repetido", "volumen_cero": "n_volumen_cero",
            "dividendo_alto": "n_dividendo_alto", "contrasplit": "n_contrasplit",
            "split_fraccionario": "n_split_fraccionario", "sesion_fuera_calendario": "n_fuera_calendario",
            "sesion_fuera_calendario_relleno": "n_fuera_calendario_quitadas", "hueco_largo": "n_huecos_largos",
            "no_llega_corte": "n_sesiones_sin_llegar_corte", "sin_apertura": "n_sin_apertura",
            "mercado_corregido": "n_mercado_corregido", "relleno_con_evento": "n_relleno_con_evento"}
    out = n.reindex(columns=list(cols)).rename(columns=cols)
    out["n_tipos_aviso"] = a.groupby("ticker")["tipo"].nunique()
    return out


def _sp500() -> pd.DataFrame:
    sc = leer("supervivencia_cobertura.csv")
    act = sc[sc["grupo"] == "actual"].drop_duplicates("ticker_yahoo").set_index("ticker_yahoo")
    sal = sc[sc["grupo"] == "salido"]
    sal_g = sal.groupby("ticker_yahoo").agg(sp500_tramos_salidos=("ticker", "size"),
                                            sp500_salido_clase=("clase", lambda x: "|".join(sorted(set(x)))),
                                            sp500_salido_sospecha=("sospecha",
                                                                   lambda x: "|".join(sorted(set(x.dropna())))))
    out = pd.DataFrame({"sp500_actual": True, "sp500_alta": act["alta"], "sp500_fraccion": act["fraccion"],
                        "sp500_clase": act["clase"], "sp500_sospecha": act["sospecha"],
                        "sp500_en_estimacion": act["en_estimacion"]})
    out = out.join(sal_g, how="outer")
    out["sp500_actual"] = out["sp500_actual"].eq(True)
    return out


def _ucits() -> pd.DataFrame:
    u = leer("universo_ucits_verificacion.csv")
    u["ticker"] = u["id"].str.replace("yf:", "", regex=False)
    u = u.set_index("ticker")
    return pd.DataFrame({"ucits": True, "ucits_isin": u["isin"],
                         "ucits_verificado": (u["estado"] == 200) & u["nombre_justetf"].notna(),
                         "ucits_lanzamiento": u["lanzamiento_justetf"]})


def _x(v) -> float:
    return 0.0 if v is None or (isinstance(v, float) and np.isnan(v)) or pd.isna(v) else float(v)


def _n(v) -> int:
    return int(_x(v))


def _motivos_ticker(f: pd.Series) -> list[Motivo]:
    """Motivos de un ticker (fila de ``tabla_tickers`` antes de colorear)."""
    av = f"{f.get('avisos') or ''} {f.get('aviso_lista') or ''}"
    sospechosa = "sospechosa" in av
    ms: list[Motivo] = []

    def m(codigo, gravedad, texto, lim=""):
        ms.append(Motivo(codigo, gravedad, texto, conocido=bool(lim), limitacion=lim))

    clase, tk = str(f.get("clase")), str(f["id"])
    # saltos > 50 % sin split que el curado dejó como «reales» (fuera de la COVID)
    n_real = _n(f.get("saltos_real_fuera_covid"))
    if n_real and not SIN_SALTOS.match(tk) and clase not in ("volatilidad",):
        mx = _x(f.get("salto_real_max_log10"))
        if clase != "accion":
            grave = mx >= np.log10(RAZON_ROJA)
            m("PICO_AISLADO", "rojo" if grave else "ámbar",
              f"{n_real} saltos > 50 % sin split que el curado mantiene como reales en un {clase} (razón del cierre "
              f"entre {_x(f.get('salto_real_razon_min')):g} y {_x(f.get('salto_real_razon_max')):g}, el primero el "
              f"{f.get('salto_real_primero')}): implausible fuera de una acción; posible error de unidad o de dato",
              "lista curada" if sospechosa else "")
        elif _n(f.get("saltos_real_no_persiste")):
            m("PICO_AISLADO", "ámbar",
              f"{int(f['saltos_real_no_persiste'])} saltos > 50 % que no persisten y se mantienen (posible pico sin "
              f"corregir)", "lista curada" if sospechosa else "")
    if bool(f.get("serie_sospechosa")):
        m("OTRO", "ámbar", f"serie sospechosa del EDA: {f.get('motivo_sospecha')}", "lista curada" if sospechosa else "")
    if _n(f.get("n_huecos_largos")):
        m("HUECOS", "ámbar", f"{_n(f['n_huecos_largos'])} sesiones en huecos de más de 5 sin rellenar",
          "lista curada" if "hueco" in av else "")
    hasta = pd.to_datetime(f.get("hasta"), errors="coerce")
    if pd.notna(hasta) and hasta < ULTIMA_MINIMA:
        m("ESTANCADA", "ámbar", f"última sesión curada {hasta.date()} (corte {CORTE_PRECIOS.date()})",
          "lista curada" if _re.search(r"no llega al corte|atrasad", av) else "")
    if "historia recortada" in av:
        m("OTRO", "ámbar", "UCITS con la historia recortada por Yahoo", "L5")
    if "correlación semanal baja" in av:
        m("OTRO", "ámbar", "alias UCITS con correlación semanal baja con su ETF de EE. UU.", "lista curada")
    if bool(f.get("ucits")) and not bool(f.get("ucits_verificado")):
        m("CATALOGO", "ámbar", "UCITS sin verificar en justETF (ISIN o nombre)", "")
    divisa = str(f.get("divisa") or "")
    desde = pd.to_datetime(f.get("desde"), errors="coerce")
    if divisa and divisa != "USD" and pd.notna(desde) and desde < pd.Timestamp("1999-01-04"):
        m("OTRO", "ámbar", f"en {divisa} desde {desde.year}: en USD sale NaN antes de 1999", "L6")
    if bool(f.get("sp500_actual")) and str(f.get("sp500_clase")) != "completa":
        lim = "L3" if tk in SP500_L3 else "L2"
        m("OTRO", "ámbar", f"miembro actual del S&P 500 con cobertura {f.get('sp500_clase')} de su tramo "
          f"({float(f.get('sp500_fraccion') or 0):.0%}; {f.get('sp500_sospecha') or 'sin sospecha'})", lim)
    elif tk in SP500_L3:
        m("OTRO", "ámbar", "S&P 500: sigue como miembro abierto (sin cambios tras el 2026-08-18)", "L3")
    if str(f.get("sp500_salido_sospecha") or "") and "parcial" in str(f.get("sp500_salido_clase") or ""):
        m("OTRO", "ámbar", f"tramo salido del S&P 500 con precio parcial ({f['sp500_salido_sospecha']}): puede ser "
          "otra empresa con el mismo ticker", "L2")
    if _n(f.get("n_dividendo_alto")) >= DIVIDENDO_ALTO_MIN:
        m("OTRO", "ámbar", f"{_n(f['n_dividendo_alto'])} dividendos «altos» (solo aviso del curado): revisar el "
          "ajuste total", "")
    pa = _x(f.get("pct_aperturas_anuladas"))
    if pa > 50 and clase in CLASES_INVERTIBLES and "no invertible" not in av:
        m("OTRO", "ámbar", f"{pa:.0f} % de aperturas anuladas: la ejecución en t+1 cae al cierre",
          "lista curada" if ("sin apertura" in av or sospechosa) else "")
    return ms


def _importancia(t: pd.DataFrame) -> pd.Series:
    capa = t["capa"].fillna("")
    return (4 * t["en_universo"].eq(True) + 2 * capa.isin(["estrategica", "baseline"])
            + 2 * t["sp500_actual"].eq(True) + t["ucits"].eq(True)
            + (pd.to_datetime(t["desde"], errors="coerce") <= "2007-01-01").astype(int))


def tabla_tickers(corpus: bool = False) -> pd.DataFrame:
    """UNA fila por ticker curado (1.488) con sus métricas de metadatos, ``semaforo``, ``motivos`` y
    ``motivos_nuevos``. Sin precios: recuentos, fechas y %.

    Con ``corpus=True`` y ``INGESTA_CORPUS_DIR``, añade las medidas sobre las velas curadas (``medidas_corpus``:
    huecos, saltos, ajuste a fecha), leyendo ``precios_curados`` en solo lectura. Ese camino está escrito pero NO
    se ha probado (en la nube no hay corpus).
    """
    from . import universo as uni
    base = uni.precios()[["id", "nombre", "clase", "divisa", "zona", "desde", "avisos", "licencia", "indices",
                          "agentes", "alias"]].copy()
    res = leer("precios_curados_resumen.csv").rename(columns={"ticker": "id", "desde": "desde_curado",
                                                              "sesiones_despues": "sesiones"})
    t = base.merge(res, on="id", how="left")
    t["desde"] = t["desde_curado"].fillna(t["desde"])
    inv = leer("inventario_precios.csv").rename(columns={"ticker": "id", "divisa": "divisa_yahoo"})
    t = t.merge(inv[["id", "mercado", "divisa_yahoo", "bucket", "capa", "en_universo", "equivalente_ucits",
                     "deslistado", "pct_huecos_lv", "max_hueco_dias"]], on="id", how="left")
    eda = leer("eda_precios.csv").rename(columns={"ticker": "id"})
    t = t.merge(eda[["id", "calendario", "serie_sospechosa", "motivo_sospecha", "caso_conocido",
                     "pct_cierre_repetido", "pct_apertura_igual_cierre_desde_2000", "sesiones_faltantes"]],
                on="id", how="left")
    t = t.merge(_saltos_por_ticker(), left_on="id", right_index=True, how="left")
    t = t.merge(_avisos_por_ticker(), left_on="id", right_index=True, how="left")
    t = t.merge(_sp500(), left_on="id", right_index=True, how="left")
    t = t.merge(_ucits(), left_on="id", right_index=True, how="left")
    lp = _lista_precios()
    t["aviso_lista"] = t["id"].map(lambda i: (lp.get(i) or {}).get("aviso"))
    t["alias_de"] = t["id"].map(lambda i: (lp.get(i) or {}).get("alias_de"))
    t["decision_lista"] = t["id"].map(lambda i: (lp.get(i) or {}).get("decision"))
    for c in ("ucits", "sp500_actual", "serie_sospechosa", "en_universo", "ucits_verificado"):
        t[c] = t[c].eq(True)
    t["pct_aperturas_anuladas"] = (100 * t["aperturas_anuladas"] / t["sesiones"].where(t["sesiones"] > 0)).round(2)
    t["pct_rellenos"] = (100 * t["rellenos_ffill"] / t["sesiones"].where(t["sesiones"] > 0)).round(3)
    t["ucits_dias_recorte"] = (pd.to_datetime(t["desde"], errors="coerce")
                               - pd.to_datetime(t["ucits_lanzamiento"], errors="coerce")).dt.days
    t["miembro_sp500"] = np.where(t["sp500_actual"], "actual",
                                  np.where(t["sp500_tramos_salidos"].notna(), "salido", "no"))
    t["licencia_corta"] = t["licencia"].fillna("").str.extract(r"^Términos de (\w+)", expand=False)
    t["importancia"] = _importancia(t)
    if corpus:
        med = medidas_corpus(t[["id", "proveedor"]])
        if med is not None:
            t = t.merge(med, on="id", how="left")
    ms = [_motivos_ticker(f) for _, f in t.iterrows()]
    t["semaforo"] = [_color(x) for x in ms]
    t["motivos"] = [_texto(x) for x in ms]
    t["motivos_nuevos"] = [_texto(x, solo_nuevos=True) for x in ms]
    t["n_motivos"] = [len(x) for x in ms]
    t["n_motivos_nuevos"] = [sum(not y.conocido for y in x) for x in ms]
    primero = ["id", "nombre", "semaforo", "motivos_nuevos", "clase", "mercado", "divisa", "proveedor", "desde",
               "hasta", "sesiones", "rellenos_ffill", "pct_rellenos", "velas_quitadas", "aperturas_anuladas",
               "pct_aperturas_anuladas", "picos_corregidos", "splits_registrados", "saltos_pico", "saltos_split",
               "saltos_real", "saltos_real_fuera_covid", "saltos_real_no_persiste", "salto_real_max_log10",
               "n_tipos_aviso", "avisos", "aviso_lista", "ucits", "ucits_verificado", "ucits_lanzamiento",
               "ucits_dias_recorte", "miembro_sp500", "sp500_clase", "sp500_fraccion", "sp500_sospecha",
               "licencia_corta", "importancia", "motivos", "n_motivos", "n_motivos_nuevos"]
    resto = [c for c in t.columns if c not in primero]
    return t[primero + resto].sort_values(["importancia", "id"], ascending=[False, True]).reset_index(drop=True)


def medidas_corpus(tickers: pd.DataFrame) -> pd.DataFrame | None:
    """Medidas sobre las velas curadas (solo con ``INGESTA_CORPUS_DIR``): por ticker, huecos
    de más de 5 días hábiles entre sesiones, saltos |Δlog cierre| > log(1,5), sesiones con cierre <= 0 y el ajuste a
    fecha (``timegate.ajustar_a_fecha`` al corte: avisos de dividendos no aplicables, factor de dividendos mínimo y si
    el cierre ajustado de la última sesión coincide con el cierre). Lee ``precios_curados`` en solo lectura."""
    if not os.environ.get("INGESTA_CORPUS_DIR"):
        return None
    from ingesta.mercados_series import curada_precios, timegate
    filas = []
    for _, r in tickers.iterrows():
        tk = str(r["id"])
        fila: dict = {"id": r["id"]}
        try:
            p = curada_precios.leer_precios_curados(tk, str(r.get("proveedor") or "yahoo"))
            if p.empty:
                fila["corpus_estado"] = "sin fichero"
                filas.append(fila)
                continue
            p = p.sort_values("sesion")
            ses = pd.to_datetime(p["sesion"])
            habiles = np.busday_count(ses.values[:-1].astype("datetime64[D]"), ses.values[1:].astype("datetime64[D]"))
            dl = np.log(p["close"].where(p["close"] > 0)).diff().abs()
            aj = timegate.ajustar_a_fecha(p, pd.Timestamp(CORTE_PRECIOS).normalize(), avisar=False)
            ult = aj.iloc[-1]
            fila |= {"corpus_estado": "ok", "corpus_sesiones": int(len(p)),
                     "corpus_huecos_mas_5": int((habiles > 6).sum()),
                     "corpus_hueco_max_habiles": int(habiles.max()) if len(habiles) else 0,
                     "corpus_saltos_50": int((dl > np.log(1.5)).sum()),
                     "corpus_cierres_no_positivos": int((p["close"] <= 0).sum()),
                     "corpus_avisos_ajuste": len(aj.attrs.get("avisos", [])),
                     "corpus_factor_div_min": float(aj["factor_dividendos"].min()),
                     "corpus_ajuste_ultimo_igual": bool(np.isclose(ult["close_aj_total"], ult["close"]))}
        except Exception as e:  # noqa: BLE001 — se apunta y se sigue
            fila["corpus_estado"] = f"error: {type(e).__name__}: {e}"[:160]
        filas.append(fila)
    out = pd.DataFrame(filas)
    mal = out[out["corpus_estado"] != "ok"]
    if len(mal):   # nunca en silencio: sin velas no hay examen de precios
        raise RuntimeError(f"{len(mal)} tickers sin medir con sus velas; p. ej. {mal.iloc[0].to_dict()}")
    return out


def agregados(tickers: pd.DataFrame | None = None) -> dict[str, pd.DataFrame]:
    """Tablas agregadas de la familia 8 (sin precios): cobertura por mercado y clase, saltos por tipo y década,
    ajuste a fecha (si hay medidas del corpus), UCITS, curva de supervivencia, semáforo y excepciones."""
    t = tickers if tickers is not None else tabla_tickers()
    out: dict[str, pd.DataFrame] = {}
    d = pd.to_datetime(t["desde"], errors="coerce")
    g = t.assign(_d2000=d <= "2000-01-31", _d2007=d <= "2007-01-31", _sesiones=t["sesiones"].fillna(0))
    out["cobertura"] = g.groupby(["mercado", "clase"], dropna=False).agg(
        tickers=("id", "size"), sesiones=("_sesiones", "sum"), desde_mediana=("desde", lambda x: pd.to_datetime(
            x, errors="coerce").median().date().isoformat() if x.notna().any() else None),
        pct_desde_2000=("_d2000", lambda x: round(100 * x.mean(), 1)),
        pct_desde_2007=("_d2007", lambda x: round(100 * x.mean(), 1)),
        rellenos=("rellenos_ffill", "sum"), aperturas_anuladas=("aperturas_anuladas", "sum"),
        rojo=("semaforo", lambda x: int((x == "rojo").sum())), ambar=("semaforo", lambda x: int((x == "ámbar").sum())),
    ).reset_index().sort_values("tickers", ascending=False)
    s = leer("precios_curados_saltos.csv")
    s["decada"] = (pd.to_datetime(s["sesion"]).dt.year // 10 * 10).astype(str) + "s"
    s["covid"] = pd.to_datetime(s["sesion"]).between(*COVID)
    out["saltos"] = (s.groupby(["decada", "tipo"]).agg(saltos=("ticker", "size"), tickers=("ticker", "nunique"),
                                                       en_covid=("covid", "sum"))
                     .reset_index())
    if "corpus_estado" in t.columns:
        a = t[t["corpus_estado"] == "ok"]
        out["ajuste"] = pd.DataFrame([{
            "tickers_medidos": int(len(a)), "con_avisos_de_ajuste": int((a["corpus_avisos_ajuste"] > 0).sum()),
            "ultimo_cierre_ajustado_distinto": int((~a["corpus_ajuste_ultimo_igual"].astype(bool)).sum()),
            "con_huecos_mas_5": int((a["corpus_huecos_mas_5"] > 0).sum()),
            "con_cierres_no_positivos": int((a["corpus_cierres_no_positivos"] > 0).sum())}])
    u = t[t["ucits"]]
    out["ucits"] = u[["id", "nombre", "mercado", "divisa", "desde", "ucits_lanzamiento", "ucits_dias_recorte",
                      "ucits_verificado", "aviso_lista", "semaforo"]].sort_values("ucits_dias_recorte",
                                                                                ascending=False)
    sv = leer("sp500_sesgo_supervivencia.csv")
    sv = sv[sv["periodo"].astype(str).str.fullmatch(r"\d{4}")].copy()
    sv["anio"] = sv["periodo"].astype(int)
    out["supervivencia"] = sv[["anio", "miembros_medio", "con_precio_medio", "pct_cobertura_media",
                               "pct_cobertura_min", "dif_supervivientes_menos_ew_pp", "dif_ew_menos_gspc_pp"]]
    sc = leer("supervivencia_cobertura.csv")
    out["supervivencia_tramos"] = sc.groupby(["grupo", "clase"]).agg(
        tramos=("ticker", "size"), fraccion_media=("fraccion", lambda x: round(float(x.mean()), 3)),
        en_estimacion=("en_estimacion", "sum")).reset_index()
    out["semaforo"] = pd.crosstab(t["clase"], t["semaforo"], margins=True, margins_name="total").reset_index()
    cod = []
    for _, f in t.iterrows():
        for parte in str(f["motivos"] or "").split(" | "):
            if parte:
                c = parte.split(":", 1)[0]
                cod.append({"codigo": c, "conocido": parte.endswith("]"), "id": f["id"]})
    cd = pd.DataFrame(cod, columns=["codigo", "conocido", "id"])
    out["motivos"] = cd.groupby(["codigo", "conocido"]).agg(tickers=("id", "nunique")).reset_index()
    exc = t[t["semaforo"].isin(["rojo", "ámbar"])].copy()
    exc["_orden"] = exc["semaforo"].map({"rojo": 0, "ámbar": 1})
    out["excepciones"] = exc.sort_values(["_orden", "importancia", "id"], ascending=[True, False, True]).head(40)[
        ["id", "nombre", "clase", "mercado", "semaforo", "motivos_nuevos", "importancia", "desde", "hasta",
         "aviso_lista"]].reset_index(drop=True)
    out["limitaciones_universales"] = pd.DataFrame([
        {"limitacion": "L1", "texto": "precios solo de Yahoo (2 de Coinbase): solo local, sin segunda fuente",
         "tickers": int(t["licencia_corta"].eq("Yahoo").sum())},
        {"limitacion": "L4", "texto": "fuera de EE. UU., solo la composición de hoy (sesgo de supervivencia total)",
         "tickers": int(((t["clase"] == "accion") & (t["zona"].fillna("") != "US")).sum())},
        {"limitacion": "L15", "texto": "metadatos con la foto de hoy (nombres, avisos)", "tickers": int(len(t))},
        {"limitacion": "L17", "texto": "D10 abierta: ningún ticker sale por inicio ni volumen", "tickers": int(len(t))},
    ])
    out["verificaciones"] = verificaciones()
    return out
