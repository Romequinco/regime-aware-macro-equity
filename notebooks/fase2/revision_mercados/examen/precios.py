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
