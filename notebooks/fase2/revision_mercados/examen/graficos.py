"""Gráficos del examen (PRUEBA). Estáticos (matplotlib), fondo claro, paleta de referencia validada.

Colores por función: azul = el dato al corte; naranja = la primera publicación; aqua = tercera serie; rojo
(estado «crítico») solo para outliers, siempre con marcador propio y etiqueta en la leyenda; gris para nulos y
para la ventana del backtest sombreada.
"""
from __future__ import annotations

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import contrato, generico

AZUL, NARANJA, AQUA, AMARILLO, VIOLETA = "#257de0", "#f47230", "#00b894", "#f2a600", "#6a4ce2"
CRITICO = "#dc3c3d"
TEXTO, TEXTO2, REJILLA, EJE, SOMBRA = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#f2f2f2"
CATEGORICOS = [AZUL, NARANJA, AQUA, AMARILLO, "#ee7fac", "#008a17", VIOLETA, "#ec4647"]

plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 150, "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "bold",
    "axes.edgecolor": EJE, "axes.labelcolor": TEXTO2, "xtick.color": TEXTO2, "ytick.color": TEXTO2,
    "axes.grid": True, "axes.axisbelow": True, "grid.color": REJILLA, "grid.linewidth": 0.6, "axes.spines.top": False,
    "axes.spines.right": False, "legend.frameon": False, "text.color": TEXTO, "lines.linewidth": 1.6,
})


def _ventana_backtest(ax, corte):
    ax.axvspan(contrato.INICIO_BACKTEST, corte, color=SOMBRA, zorder=0, lw=0)


def _fechas(ax):
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=8))
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(ax.xaxis.get_major_locator()))


def panel_valor(ax, df: pd.DataFrame, corte: pd.Timestamp, outl: pd.DataFrame, titulo: str = "Valor"):
    """El dato al corte (azul) frente a la primera publicación (naranja), outliers y nulos."""
    v = generico.vista_asof(df, corte)
    p = generico.primeras(df)
    _ventana_backtest(ax, corte)
    ax.plot(v["fecha_referencia"], v["valor"], color=AZUL, label="al corte (lo que ve el agente hoy)", lw=1.2)
    unidad_vintage = df["nota"].fillna("").str.contains("unidad del vintage").any()
    if unidad_vintage:
        ax.text(.99, .03, "unidad por vintage: la primera publicación está en otra base y no se pinta",
                transform=ax.transAxes, ha="right", fontsize=7.5, color=TEXTO2)
    elif df["vintage"].nunique() > 1 and not np.allclose(p["valor"].to_numpy(), v["valor"].to_numpy(), equal_nan=True):
        ax.plot(p["fecha_referencia"], p["valor"], color=NARANJA, label="primera publicación", lw=1.0, alpha=.9)
    if len(outl):
        y = v.set_index("fecha_referencia")["valor"].reindex(outl["fecha_referencia"])
        ax.scatter(outl["fecha_referencia"], y, marker="X", s=40, color=CRITICO, zorder=5,
                   edgecolor="white", linewidth=.8, label=f"outlier |z|≥6 ({len(outl)})")
    nul = v[v["valor"].isna()]
    if len(nul):
        lo = ax.get_ylim()[0]
        ax.scatter(nul["fecha_referencia"], [lo] * len(nul), marker="|", s=60, color=TEXTO2,
                   label=f"nulo al corte ({len(nul)})", zorder=4)
    ax.set_title(titulo, loc="left")
    ax.legend(loc="best", fontsize=7.5)
    _fechas(ax)


def panel_retraso(ax, r: pd.DataFrame, corte: pd.Timestamp):
    """Días entre el fin del periodo y su primera publicación: puntos por periodo y mediana anual."""
    _ventana_backtest(ax, corte)
    b = r[r["carga_en_bloque"]]
    r = r[~r["carga_en_bloque"]]
    ax.scatter(r["fecha_referencia"], r["dias"], s=6, color=AZUL, alpha=.45, lw=0, label="periodo")
    if len(b):
        ax.text(.99, .97, f"{len(b)} periodos cargados en bloque (historia) fuera del gráfico", transform=ax.transAxes,
                ha="right", va="top", fontsize=7.5, color=TEXTO2)
    med = r.groupby(r["fecha_referencia"].dt.year)["dias"].median()
    ax.plot(pd.to_datetime(med.index.astype(str) + "-07-01"), med.values, color=TEXTO, lw=1.4, label="mediana anual")
    ax.set_ylabel("días tras el fin del periodo")
    ax.set_title("Retraso de publicación", loc="left")
    ax.legend(loc="upper left", fontsize=7.5)
    _fechas(ax)


def panel_metodos(ax, tab: pd.DataFrame):
    """% de periodos por año según su método de fecha (área apilada, 100 %)."""
    met = [c for c in tab.columns if not str(c).startswith("nota:")]
    x = tab.index.to_numpy()
    ax.stackplot(x, *(tab[c].to_numpy() for c in met), labels=met, colors=CATEGORICOS[:len(met)],
                 edgecolor="white", linewidth=.6)
    for c, col in zip([c for c in tab.columns if str(c).startswith("nota:")], [TEXTO, TEXTO2, VIOLETA, CRITICO]):
        ax.plot(x, tab[c].to_numpy(), color=col, lw=1.2, ls="--", label=c)
    ax.set_axisbelow(True)
    ax.set_ylim(0, 100)
    ax.set_ylabel("% de periodos")
    ax.set_title("Cómo se fechó cada periodo", loc="left")
    ax.legend(loc="lower left", fontsize=7, ncol=2)


def panel_revision(ax, df: pd.DataFrame, corte: pd.Timestamp, frecuencia: str = "mensual"):
    """Revisión de la variación de cada periodo (hoy − primera publicación), comparable aunque cambie la base."""
    _ventana_backtest(ax, corte)
    ax.set_title("Revisión de la variación: hoy − primera publicación", loc="left")
    if df["vintage"].nunique() <= 1 or frecuencia == "diaria":
        ax.text(.5, .5, "Sin vintages en esta tabla (o diaria):\nla revisión no se mide aquí\n(ver la medida específica)",
                transform=ax.transAxes, ha="center", va="center", color=TEXTO2)
        return
    rev, unidad = generico.revision_variacion(df, corte)
    if rev.empty or (rev["revision"].abs() < 1e-12).all():
        ax.text(.5, .5, "Sin revisiones medibles", transform=ax.transAxes, ha="center", va="center", color=TEXTO2)
        return
    ax.vlines(rev["fecha_referencia"], 0, rev["revision"], color=AZUL, lw=.8)
    ax.axhline(0, color=EJE, lw=.8)
    ax.set_ylabel(unidad)
    pre = generico.primeras(df)
    pre = pre[pre["nota"].fillna("").str.lower().str.contains("anterior a alfred")]
    if len(pre):
        ax.axvspan(pre["fecha_referencia"].min(), pre["fecha_referencia"].max(), facecolor="none",
                   edgecolor=EJE, hatch="////", lw=0, zorder=1, label="anterior a ALFRED: su «primera publicación» es la primera vintage, no la original")
        ax.legend(loc="lower left", fontsize=7.5)
    _fechas(ax)


def ficha(df: pd.DataFrame, frecuencia: str, corte: pd.Timestamp, titulo: str):
    """La ficha de 4 paneles de una variable."""
    fig, axs = plt.subplots(2, 2, figsize=(12, 6.6), constrained_layout=True)
    outl, _ = generico.outliers(df, corte, contrato.ventanas(corte)["completa"])
    panel_valor(axs[0, 0], df, corte, outl)
    panel_retraso(axs[0, 1], generico.retraso(df, frecuencia), corte)
    panel_metodos(axs[1, 0], generico.metodos_por_anio(df))
    panel_revision(axs[1, 1], df, corte, frecuencia)
    fig.suptitle(f"{titulo}   ·   sombreado: ventana del backtest (2007 → corte {corte.date()})",
                 x=0.01, ha="left", fontsize=11, fontweight="bold")
    return fig


def abanico(vint: pd.DataFrame, periodos: list, titulo: str, eje_y: str = "valor", columna: str = "valor"):
    """Abanico de vintages: cómo cambió el valor de unos periodos concretos en cada publicación.

    ``vint``: tabla larga con ``fecha_referencia``, ``fecha_vintage`` (o ``vintage``) y ``valor``.
    """
    relativo = "dias_desde_primera" in vint.columns
    col = "dias_desde_primera" if relativo else ("fecha_vintage" if "fecha_vintage" in vint.columns else "vintage")
    fig, ax = plt.subplots(figsize=(9, 3.8), constrained_layout=True)
    for i, per in enumerate(periodos):
        g = vint[vint["fecha_referencia"] == pd.Timestamp(per)].sort_values(col)
        if g.empty:
            continue
        x = g[col] / 365.25 if relativo else pd.to_datetime(g[col])
        ax.step(x, g[columna], where="post", color=CATEGORICOS[i % 8], label=str(pd.Timestamp(per).date()))
        ax.scatter(x.iloc[:1], g[columna].iloc[:1], color=CATEGORICOS[i % 8], s=30, zorder=5)
    ax.axhline(0, color=EJE, lw=.8)
    ax.set_title(titulo, loc="left")
    ax.set_xlabel("años desde la primera publicación" if relativo else "fecha de la vintage (publicación)")
    ax.set_ylabel(eje_y)
    ax.legend(title="periodo (el punto: primera publicación)", fontsize=7.5)
    if not relativo:
        _fechas(ax)
    return fig


def mapa_cobertura(tablas: dict[str, pd.DataFrame], corte: pd.Timestamp, desde: int = 1990):
    """% de periodos visibles al corte por variable y año (secuencial, un solo tono)."""
    filas = {}
    for nombre, (df, frecuencia) in tablas.items():
        v = generico.vista_asof(df, corte)
        anios = range(desde, corte.year + 1)
        pct = []
        for a in anios:
            ultimo = v["fecha_referencia"].max()      # hasta el último periodo publicado, no hasta el corte
            esp = generico.periodos_esperados(pd.Timestamp(f"{a}-01-01"), min(pd.Timestamp(f"{a}-12-31"), ultimo),
                                              frecuencia, v["fecha_referencia"])
            vis = v[(v["fecha_referencia"].dt.year == a) & v["valor"].notna()]
            pct.append(100 * min(len(vis), len(esp)) / max(len(esp), 1))
        filas[nombre] = pct
    m = pd.DataFrame(filas, index=list(range(desde, corte.year + 1))).T
    fig, ax = plt.subplots(figsize=(12, 0.35 * len(m) + 1.2), constrained_layout=True)
    im = ax.imshow(m.to_numpy(), aspect="auto", cmap="Blues", vmin=0, vmax=100, interpolation="nearest")
    ax.set_yticks(range(len(m)), m.index)
    ax.set_xticks(range(0, m.shape[1], 2), m.columns[::2], rotation=90)
    ax.grid(False)
    ax.set_title("Cobertura al corte: % de periodos con valor, por año", loc="left")
    fig.colorbar(im, ax=ax, fraction=.02, label="%")
    return fig, m.round(0)
