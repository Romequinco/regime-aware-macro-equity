"""Presentación del examen completo (PRUEBA): solo LEE ``resultados/`` (y la caché, para dibujar valores) y dibuja.

Nada se calcula aquí que no sea agregar o filtrar tablas ya hechas por ``examen.ejecutar``. En modo «público»
(``REVISION_MODO=publico``, el de defecto) solo se pintan valores de series con licencia publicable
(``universo.publicable``); las demás salen en gris con «solo métricas».
"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from IPython.display import HTML, Markdown, display

from . import contrato, graficos as gr, motivos, resultados, universo

COLOR = {"rojo": gr.CRITICO, "ámbar": gr.NARANJA, "ámbar conocido": "#e8c547", "verde": gr.AQUA,
         "pendiente": gr.EJE}
ORDEN = ["rojo", "ámbar", "ámbar conocido", "verde", "pendiente"]
VENTANA = "backtest"          # la del backtest manda en las listas; la completa va como columna


# --------------------------------------------------------------------------- #
# Carga
# --------------------------------------------------------------------------- #

def cargar() -> dict[str, pd.DataFrame]:
    R = {}
    for f in sorted(resultados.carpeta().glob("*.csv")):
        R[f.stem] = pd.read_csv(f, low_memory=False)
    s = R.get("examen_series", pd.DataFrame())
    if len(s):
        s["publicable"] = s["publicable"].astype(str).str.lower().eq("true")
        s["clave"] = s["clave"].astype(str).str.lower().eq("true")
        R["examen_series"] = s
    return R


def ancho(R) -> pd.DataFrame:
    """Una fila por serie: la ventana del backtest, con el semáforo y algunas cifras de la completa al lado."""
    s = R["examen_series"]
    b = s[s["ventana"] == "backtest"].set_index("serie")
    c = s[s["ventana"] == "completa"].set_index("serie")
    b = b.copy()
    b["semaforo_completa"] = c["semaforo"].reindex(b.index)
    for k in ("pct_huecos", "ref_n_antes", "rev_pct_revisados", "fuga_pct", "picos_aislados"):
        if k in c:
            b[k + "_completa"] = c[k].reindex(b.index)
    return b.reset_index()


def origen_valores(R) -> str:
    e = R.get("examen_ejecucion")
    return str(e["origen"].iloc[0]) if e is not None and len(e) else "muestra_publica"


def _t(df: pd.DataFrame, n: int | None = None, **kw):
    if df is None or len(df) == 0:
        display(Markdown("*Nada que enseñar.*"))
        return
    display(df.head(n) if n else df)


# --------------------------------------------------------------------------- #
# §0 y §1
# --------------------------------------------------------------------------- #

def portada(R) -> None:
    e = R.get("examen_ejecucion", pd.DataFrame())
    fila = e.iloc[0].to_dict() if len(e) else {}
    origen = fila.get("origen", "?")
    txt = {"muestra_publica": "**muestra pública** (sin corpus: ALFRED, RTD del BCE, Eurostat, OCDE, BIS, Banco Mundial "
                              "y demás APIs abiertas, fechadas con el código del repo). No es la base curada",
           "corpus_curada": "**base curada del corpus** (lo que ven los agentes), contrastada con las referencias "
                            "públicas"}.get(origen, origen)
    display(Markdown(
        f"**Origen de los datos:** {txt} · **corte:** {fila.get('corte', '?')} · **ejecutado:** "
        f"{fila.get('ejecutado_utc', '?')} UTC · **modo de dibujo:** `{resultados.modo()}` · series: "
        f"{fila.get('series', '?')} ({fila.get('examinadas', '?')} examinadas, {fila.get('pendientes', '?')} "
        f"pendientes del corpus, {fila.get('errores', '?')} con error)"))


def recuento(R) -> pd.DataFrame:
    """Semáforo: número de series por color en las dos ventanas."""
    s = R["examen_series"]
    t = pd.crosstab(s["semaforo"], s["ventana"]).reindex(ORDEN).fillna(0).astype(int)
    t = t.rename(columns={"backtest": "2007 → corte", "completa": "historia completa"})
    t.index = [motivos.ICONO[i] for i in t.index]
    return t[["2007 → corte", "historia completa"]]


def hallazgos(R) -> pd.DataFrame:
    h = R.get("examen_hallazgos", pd.DataFrame())
    if not len(h):
        return h
    return h.set_index("id")


# --------------------------------------------------------------------------- #
# §2 El dataset de un vistazo
# --------------------------------------------------------------------------- #

def fig_dataset(R):
    s = ancho(R)
    fig, axs = plt.subplots(1, 4, figsize=(14, 4.2), constrained_layout=True)
    for ax, col, titulo, n in ((axs[0], "tema", "Por tema", 19), (axs[1], "zona", "Por zona (12 primeras)", 12),
                               (axs[2], "fuente", "Por fuente", 24), (axs[3], "metodo", "Por método de fecha", 8)):
        v = s[col].fillna("—").value_counts().head(n)[::-1]
        ex = s[s["estado"] == "examinada"][col].fillna("—").value_counts().reindex(v.index).fillna(0)
        ax.barh(v.index, v.values, color=gr.EJE, label="total")
        ax.barh(v.index, ex.values, color=gr.AZUL, label="examinadas aquí")
        ax.set_title(titulo, loc="left")
        ax.tick_params(axis="y", labelsize=7)
        ax.grid(axis="y", visible=False)
    axs[0].legend(loc="lower right", fontsize=7)
    fig.suptitle(f"Las {len(s)} series del Tema 1 (las de la curada y las 3 proyecciones del SEP): en azul, las "
                 "examinadas con datos en esta pasada", x=.01, ha="left", fontsize=10, fontweight="bold")
    return fig


def fig_mapa_cobertura(R, desde: int = 1950):
    """Todas las series × año, ordenadas por tema: % de periodos con valor al corte (blanco: nada; gris: pendiente)."""
    s = ancho(R).sort_values(["tema", "familia", "importancia"], ascending=[True, True, False]).reset_index(drop=True)
    cob = R.get("examen_cobertura_anual", pd.DataFrame(columns=["serie", "anio", "pct"]))
    anios = list(range(desde, pd.Timestamp(contrato.CORTE_MUESTRA).year + 1))
    m = cob.pivot_table(index="serie", columns="anio", values="pct", aggfunc="max").reindex(index=s["serie"],
                                                                                             columns=anios)
    z = m.to_numpy(float)
    pend = (s["estado"] != "examinada").to_numpy()
    rgb = plt.get_cmap("Blues")(np.nan_to_num(z, nan=0) / 100 * .85 + .15)
    rgb[np.isnan(z)] = (1, 1, 1, 1)
    rgb[pend] = (.86, .86, .86, 1)
    fig, ax = plt.subplots(figsize=(13, 9), constrained_layout=True)
    ax.imshow(rgb, aspect="auto", interpolation="nearest")
    cortes = s.groupby("tema").indices
    ticks, etiquetas = [], []
    for tema, idx in sorted(cortes.items(), key=lambda kv: kv[1].min()):
        ax.axhline(idx.max() + .5, color="white", lw=1.2)
        ticks.append(idx.mean())
        etiquetas.append(f"{tema} ({len(idx)})")
    ax.set_yticks(ticks, etiquetas, fontsize=7.5)
    ax.set_xticks(range(0, len(anios), 5), anios[::5], rotation=90, fontsize=7.5)
    k = anios.index(2007)
    ax.axvline(k - .5, color=gr.CRITICO, lw=1, ls="--")
    ax.grid(False)
    ax.set_title(f"Cobertura al corte de las {len(s)} series (una fila cada una): azul = % de periodos con valor; "
                 "gris = pendiente del corpus; línea roja: 2007", loc="left")
    return fig


# --------------------------------------------------------------------------- #
# §3 Semáforo
# --------------------------------------------------------------------------- #

def semaforo_familia(R) -> pd.DataFrame:
    s = ancho(R)
    t = pd.crosstab(s["familia"].map(lambda f: f"{f} · {universo.FAMILIAS[int(f)]}"), s["semaforo"])
    t = t.reindex(columns=[c for c in ORDEN if c in t.columns]).fillna(0).astype(int)
    t.columns = [motivos.ICONO[c] for c in t.columns]
    t.loc["total"] = t.sum()
    t.index.name = "familia"
    return t


def excepciones(R, n: int = 40, solo_nuevas: bool = True) -> pd.DataFrame:
    """Rojos y ámbar NUEVOS (no declarados), por importancia: claves y del backtest primero."""
    s = ancho(R)
    s = s[s["semaforo"].isin(["rojo", "ámbar"])].copy()
    s["_o"] = s["semaforo"].map({"rojo": 0, "ámbar": 1})
    s = s.sort_values(["clave", "backtest", "_o", "importancia"], ascending=[False, False, True, False])
    cols = ["corto", "nombre", "familia", "zona", "frecuencia", "semaforo", "semaforo_completa", "motivos_nuevos"]
    out = s[[c for c in cols if c in s]].head(n).copy()
    out["semaforo"] = out["semaforo"].map(motivos.ICONO)
    out["semaforo_completa"] = out["semaforo_completa"].map(lambda c: motivos.ICONO.get(c, c))
    out["motivos_nuevos"] = out["motivos_nuevos"].fillna("").astype(str).str.slice(0, 220)
    return out.rename(columns={"semaforo": "2007→", "semaforo_completa": "completa"}).reset_index(drop=True)


def motivos_por_codigo(R) -> pd.DataFrame:
    m = R.get("examen_motivos", pd.DataFrame())
    if not len(m):
        return m
    m = m[m["ventana"] == VENTANA]
    m["conocido"] = m["conocido"].astype(str).str.lower().eq("true")
    t = m.groupby(["codigo", "conocido"])["serie"].nunique().unstack(fill_value=0)
    t = t.rename(columns={True: "series (conocido)", False: "series (nuevo)"})
    t["qué es"] = t.index.map(motivos.CODIGOS)
    return t.sort_values(t.columns[0] if "series (nuevo)" not in t else "series (nuevo)", ascending=False)


# --------------------------------------------------------------------------- #
# §4 Look-ahead de fecha
# --------------------------------------------------------------------------- #

def invariantes(R) -> pd.DataFrame:
    s = ancho(R)
    s = s[s["estado"] == "examinada"]
    g = s.groupby("familia_nombre")
    t = pd.DataFrame({
        "series": g.size(),
        "comprobaciones de invariantes": g["la_comprobaciones"].sum().astype(int),
        "fallan (get_serie, solo crece, corte, disponible_utc)": g["la_fallos"].sum().astype(int),
        "filas visibles antes de acabar su periodo": g["la_antes_fin_periodo"].sum().astype(int),
        "series con alguna": g["la_antes_fin_periodo"].apply(lambda x: int((x > 0).sum())),
    })
    t.loc["total"] = t.sum()
    return t


def referencias(R) -> pd.DataFrame:
    """Contraste de fechas con la referencia de cada familia (ventana del backtest)."""
    s = ancho(R)
    s = s[s["estado"] == "examinada"].copy()
    if "ref_periodos" not in s:
        return pd.DataFrame()
    for c in ("ref_periodos", "ref_n_antes", "ref_va_tarde_n"):
        if c not in s:
            s[c] = np.nan
    s["fuga_fecha"] = (s["ref_n_antes"].fillna(0) - s["ref_va_tarde_n"].fillna(0)) > 0
    g = s.groupby(["familia_nombre", s["ref_fuente"].fillna("sin referencia")])
    t = pd.DataFrame({
        "series": g.size(),
        "con referencia medida": g["ref_periodos"].apply(lambda x: int((x.fillna(0) > 0).sum())),
        "periodos comparados": g["ref_periodos"].sum().astype(int),
        "visibles antes que la referencia": g["ref_n_antes"].sum().astype(int),
        "… de ellos, la referencia va tarde": g["ref_va_tarde_n"].sum().astype(int),
        "series con fuga de fecha": g["fuga_fecha"].sum().astype(int),
        "retraso real (mediana de medianas, días)": g["retraso_real_mediana_dias"].median().round(0)
        if "retraso_real_mediana_dias" in s else np.nan,
        "prudencia (mediana, días)": g["prudencia_mediana_dias"].median().round(0)
        if "prudencia_mediana_dias" in s else np.nan,
    })
    return t


def fig_retraso(R):
    """Retraso real (referencia) frente al de la regla del repo, una serie por punto."""
    s = ancho(R)
    if "retraso_real_mediana_dias" not in s:
        return None
    s = s.dropna(subset=["retraso_real_mediana_dias"])
    regla = s["retraso_regla_mediana_dias"].fillna(s["retraso_mediana_dias"]) if "retraso_regla_mediana_dias" in s \
        else s["retraso_mediana_dias"]
    fig, ax = plt.subplots(figsize=(7.5, 5), constrained_layout=True)
    for k, (f, g) in enumerate(s.groupby("familia_nombre")):
        ax.scatter(g["retraso_real_mediana_dias"].clip(lower=0) + 1, regla.loc[g.index].clip(lower=0) + 1, s=22,
                   color=gr.CATEGORICOS[k % 8], label=f"{f} ({len(g)})", alpha=.8, edgecolor="white", lw=.4)
    lim = [1, max(400, float(regla.max() or 1) + 1)]
    ax.plot(lim, lim, color=gr.TEXTO2, lw=.8, ls="--")
    ax.fill_between(lim, [1, 1], lim, color=gr.CRITICO, alpha=.05, lw=0)
    ax.text(.97, .05, "debajo de la diagonal: el repo enseña el dato\nANTES que la publicación real (fuga)",
            transform=ax.transAxes, ha="right", fontsize=7.5, color=gr.CRITICO)
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xlabel("retraso real según la referencia (días tras el fin del periodo, +1, mediana)")
    ax.set_ylabel("retraso que pone el repo (días, +1, mediana)")
    ax.set_title("Retraso real frente al de la regla (2007 → corte)", loc="left")
    ax.legend(fontsize=7, loc="upper left")
    return fig


def fugas_fecha(R) -> pd.DataFrame:
    s = ancho(R)
    if "ref_n_antes" not in s:
        return pd.DataFrame()
    s["neto"] = s["ref_n_antes"].fillna(0) - s.get("ref_va_tarde_n", pd.Series(0, index=s.index)).fillna(0)
    f = s[(s["ref_n_antes"].fillna(0) > 0)].sort_values(["neto", "importancia"], ascending=False)
    cols = ["corto", "familia_nombre", "ref_fuente", "ref_periodos", "ref_n_antes", "ref_pct_antes", "ref_va_tarde_n",
            "ref_n_antes_completa", "semaforo"]
    return f[[c for c in cols if c in f]].reset_index(drop=True)


# --------------------------------------------------------------------------- #
# §5 Look-ahead de valor
# --------------------------------------------------------------------------- #

def _rev(s: pd.DataFrame) -> pd.DataFrame:
    s = s.copy()
    s["pct_rev"] = s["rev_pct_revisados"] if "rev_pct_revisados" in s else np.nan
    s["tam_rev"] = s["rev_tam_mediana"] if "rev_tam_mediana" in s else np.nan
    s["pct_rev"] = s["pct_rev"].fillna(s.get("rev_tabla_pct_revisados"))
    s["tam_rev"] = s["tam_rev"].fillna(s.get("rev_tabla_tam_mediana"))
    return s


def fig_revisiones(R):
    """Las revisables: % de periodos revisados frente al tamaño mediano de la revisión."""
    s = _rev(ancho(R))
    s = s[(s["estado"] == "examinada") & s["pct_rev"].notna() & s["tam_rev"].notna() & (s["pct_rev"] > 0)
          & (s["tam_rev"] > 0)]
    fig, ax = plt.subplots(figsize=(10, 5), constrained_layout=True)
    for k, (f, g) in enumerate(s.groupby("familia_nombre")):
        ax.scatter(g["pct_rev"], g["tam_rev"].clip(lower=1e-3), s=np.where(g["clave"], 46, 16),
                   color=gr.CATEGORICOS[k % 8], label=f"{f} ({len(g)})", alpha=.75, edgecolor="white", lw=.4)
    top = s.sort_values("tam_rev", ascending=False).head(5)
    for r in top.itertuples():
        ax.annotate(r.corto, (r.pct_rev, max(r.tam_rev, 1e-3)), fontsize=6.5, color=gr.TEXTO2,
                    xytext=(3, 2), textcoords="offset points")
    ax.set_yscale("log")
    ax.set_xlabel("% de periodos cuyo valor de hoy difiere de su primera publicación")
    ax.set_ylabel("|revisión| mediana (desviaciones robustas de la variación)")
    ax.set_title("Cuánto se revisan las series revisables (2007 → corte; grande = serie clave)", loc="left")
    ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1.01, 1), title="familia")
    return fig


def fuga_medida(R) -> pd.DataFrame:
    s = ancho(R)
    if "fuga_pct" not in s:
        return pd.DataFrame()
    f = s[s["fuga_n"].fillna(0) > 0].copy()
    cols = ["corto", "familia_nombre", "ref_fuente", "fuga_n", "fuga_pct", "fuga_tam_mediana", "fuga_sesgo",
            "fuga_pct_completa", "semaforo"]
    f = f.sort_values(["familia", "fuga_pct"], ascending=[True, False])
    return f[[c for c in cols if c in f]].reset_index(drop=True)


def fig_fuga(R):
    """Un punto por serie: % de periodos con el valor de hoy distinto del que se veía entonces (fuga medida)."""
    f = fuga_medida(R)
    if not len(f):
        return None
    fams = sorted(f["familia_nombre"].unique())
    fig, ax = plt.subplots(figsize=(9, 0.55 * len(fams) + 1.8), constrained_layout=True)
    rng = np.random.default_rng(0)
    for k, fam in enumerate(fams):
        g = f[f["familia_nombre"] == fam]
        y = k + rng.uniform(-.18, .18, len(g))
        col = np.where(g["semaforo"].isin(["rojo"]), gr.CRITICO, np.where(g["semaforo"] == "ámbar", gr.NARANJA,
                                                                          gr.AMARILLO))
        ax.scatter(g["fuga_pct"], y, s=22, c=col, edgecolor="white", lw=.4, zorder=3)
    ax.set_yticks(range(len(fams)), [f"{x} ({int((f['familia_nombre'] == x).sum())} medidas, "
                                     f"{int(((f['familia_nombre'] == x) & (f['fuga_pct'] > 0)).sum())} con fuga)"
                                     for x in fams], fontsize=8)
    ax.set_xlim(-2, 102)
    ax.set_xlabel("% de periodos (2007 →) servidos con un valor distinto del que se veía en su fecha")
    ax.set_title("Fuga de valor MEDIDA, una serie por punto (rojo/naranja: nueva; amarillo: ya declarada, L9)",
                 loc="left")
    return fig


CASOS_ABANICO = {"fred:PAYEMS": ["2008-09-01", "2008-11-01"], "fred:GDPC1": ["2008-07-01", "2008-10-01"],
                 "deriv:PIB_EA_VINTAGES": ["2008-10-01", "2020-04-01"]}


def fig_abanicos(R):
    f = resultados.carpeta_valores(origen_valores(R)) / "abanicos.parquet"
    if not f.exists():
        display(Markdown("*Sin abanicos en la caché (se generan con `examen.ejecutar`).*"))
        return None
    a = pd.read_parquet(f)
    series = [x for x in ("fred:PAYEMS", "fred:GDPC1", "deriv:PIB_EA_VINTAGES") if x in set(a["serie"])]
    fig, axs = plt.subplots(1, len(series), figsize=(5 * len(series), 3.6), constrained_layout=True, squeeze=False)
    for ax, sid in zip(axs[0], series):
        g = a[a["serie"] == sid]
        casos = CASOS_ABANICO.get(sid)
        if casos:
            g = g[g["fecha_referencia"].isin(pd.to_datetime(casos))]
        xcol = "fecha_vintage" if "fecha_vintage" in g else "vintage"
        ycol = "variacion" if "variacion" in g and g["variacion"].notna().any() else "valor"
        for k, (per, gg) in enumerate(g.groupby("fecha_referencia")):
            gg = gg.sort_values(xcol)
            x = pd.to_datetime(gg[xcol])
            ax.step(x, gg[ycol], where="post", color=gr.CATEGORICOS[k % 8], label=str(pd.Timestamp(per).date()))
            ax.scatter(x.iloc[:1], gg[ycol].iloc[:1], color=gr.CATEGORICOS[k % 8], s=24, zorder=5)
        ax.axhline(0, color=gr.EJE, lw=.8)
        que = {"fred:PAYEMS": "variación mensual (miles de empleos)", "fred:GDPC1": "variación trimestral (%)",
               "deriv:PIB_EA_VINTAGES": "tasa interanual (%)"}.get(sid, ycol)
        ax.set_title(f"{universo.corto(sid)}: {que} en cada vintage", loc="left", fontsize=9)
        ax.legend(fontsize=7, title="periodo (punto: 1.ª publicación)", title_fontsize=7)
        gr._fechas(ax)
    return fig


# --------------------------------------------------------------------------- #
# §6 Nulos, huecos y outliers
# --------------------------------------------------------------------------- #

def fig_calidad(R):
    """Tres paneles agregados: nulos por tipo, huecos (% por familia) y saltos extremos y picos por familia."""
    s = ancho(R)
    s = s[s["estado"] == "examinada"]
    n = R.get("examen_nulos", pd.DataFrame())
    fig, axs = plt.subplots(1, 3, figsize=(14, 4), constrained_layout=True)
    ax = axs[0]
    if len(n):
        n = n.assign(tipo=n["tipo"].astype(str).str.replace(r"otro: la edición \d+ del wdi.*", "edición del WDI que ya no "
                                                            "trae el año (Banco Mundial)", regex=True, case=False))
        t = n.groupby("tipo")[["en_filas", "en_vista_al_corte"]].sum().sort_values("en_filas").tail(12)
        y = np.arange(len(t))
        ax.barh(y - .2, t["en_filas"], height=.4, color=gr.EJE, label="en todas las filas")
        ax.barh(y + .2, t["en_vista_al_corte"], height=.4, color=gr.AZUL, label="en la vista al corte")
        ax.set_yticks(y, [x[:38] for x in t.index], fontsize=7)
        ax.set_xscale("symlog")
        ax.legend(fontsize=7)
    ax.set_title("Nulos por tipo (todas las series)", loc="left")
    ax = axs[1]
    for k, (f, g) in enumerate(s.groupby("familia_nombre")):
        ax.scatter(np.full(len(g), k) + np.random.default_rng(k).uniform(-.25, .25, len(g)), g["pct_huecos"].fillna(0),
                   s=10, color=gr.CATEGORICOS[k % 8], alpha=.7)
    ax.set_xticks(range(s["familia_nombre"].nunique()), sorted(s["familia_nombre"].unique()), rotation=30,
                  ha="right", fontsize=7)
    ax.axhline(1, color=gr.NARANJA, lw=.8, ls="--")
    ax.axhline(5, color=gr.CRITICO, lw=.8, ls="--")
    ax.set_yscale("symlog", linthresh=1)
    ax.set_ylim(bottom=0)
    ax.set_ylabel("% de huecos de calendario (2007 → corte)")
    ax.set_title("Huecos por serie (líneas: 1 % y 5 %)", loc="left")
    ax = axs[2]
    g = s.groupby("familia_nombre")[["saltos_extremos", "picos_aislados"]].sum()
    y = np.arange(len(g))
    ax.barh(y - .2, g["saltos_extremos"], height=.4, color=gr.EJE, label="saltos |z| ≥ 6 (movimientos)")
    ax.barh(y + .2, g["picos_aislados"], height=.4, color=gr.CRITICO, label="picos aislados (se deshacen)")
    ax.set_yticks(y, g.index, fontsize=7.5)
    ax.legend(fontsize=7)
    ax.set_title("Saltos extremos y picos aislados (sin COVID)", loc="left")
    return fig


def fig_picos(R, n: int = 20):
    """Cuadrícula de picos aislados para revisar a mano (como mucho ``n``); sin valores si no es publicable."""
    p = R.get("examen_picos", pd.DataFrame())
    if not len(p):
        display(Markdown("*Ningún pico aislado fuera de la COVID.*"))
        return None
    p = p[~p["covid"].astype(str).str.lower().eq("true")].copy()
    s = ancho(R).set_index("serie")
    from .examen_serie import Z_PICO_DIARIA
    umbral = np.where(p["serie"].map(s["frecuencia"]).eq("diaria"), Z_PICO_DIARIA, 6)
    p = p[(p["z"].abs() >= umbral) & (p["z"].abs() < 1e4)]
    p["importancia"] = p["serie"].map(s["importancia"])
    p["publicable"] = p["serie"].map(s["publicable"]).fillna(False)
    p = p.assign(az=p["z"].abs()).sort_values(["az"], ascending=False).drop_duplicates("serie").head(n)
    f = resultados.carpeta_valores(origen_valores(R)) / "picos.parquet"
    vals = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["serie", "fecha_pico"])
    if len(vals):
        vals["fecha_pico"] = pd.to_datetime(vals["fecha_pico"])
    ncol = 5
    filas = int(np.ceil(len(p) / ncol))
    fig, axs = plt.subplots(filas, ncol, figsize=(14, 2.1 * filas), constrained_layout=True, squeeze=False)
    for ax in axs.flat:
        ax.set_visible(False)
    publico = resultados.modo() == "publico"
    for ax, r in zip(axs.flat, p.itertuples()):
        ax.set_visible(True)
        fp = pd.Timestamp(r.fecha_referencia)
        ax.set_title(f"{universo.corto(r.serie)} · {fp.date()} · z={r.z:+.0f}", fontsize=7.5, loc="left")
        g = vals[(vals["serie"] == r.serie) & (vals["fecha_pico"] == fp)] if len(vals) else vals
        if (publico and not r.publicable) or not len(g):
            ax.text(.5, .5, "solo métricas" if len(g) else "sin valores en la caché", ha="center", va="center",
                    transform=ax.transAxes, color=gr.TEXTO2, fontsize=8)
            ax.set_facecolor(gr.SOMBRA)
            ax.set_xticks([]); ax.set_yticks([])
            continue
        ax.plot(pd.to_datetime(g["fecha_referencia"]), g["valor"], color=gr.AZUL, lw=1, marker=".", ms=3)
        y = g.loc[pd.to_datetime(g["fecha_referencia"]) == fp, "valor"]
        ax.scatter([fp] * len(y), y, marker="X", color=gr.CRITICO, s=30, zorder=5)
        ax.tick_params(labelsize=6)
        gr._fechas(ax)
    fig.suptitle("Picos aislados que cuentan como motivo, el mayor de cada serie (el salto se deshace al periodo "
                 "siguiente; X = el pico; diarias desde |z| ≥ 15)",
                 x=.01, ha="left", fontsize=10, fontweight="bold")
    return fig


# --------------------------------------------------------------------------- #
# §7 Precios
# --------------------------------------------------------------------------- #

def precios_tablas(R) -> dict[str, pd.DataFrame]:
    return {k.replace("examen_precios_", ""): v for k, v in R.items() if k.startswith("examen_precios_")}


def precios_semaforo(R) -> pd.DataFrame:
    p = R.get("examen_precios", pd.DataFrame())
    if not len(p) or "semaforo" not in p:
        return pd.DataFrame()
    col = "clase" if "clase" in p else p.columns[1]
    t = pd.crosstab(p[col].fillna("—"), p["semaforo"])
    t = t.reindex(columns=[c for c in ORDEN if c in t.columns]).fillna(0).astype(int)
    t.columns = [motivos.ICONO.get(c, c) for c in t.columns]
    t.loc["total"] = t.sum()
    return t


# --------------------------------------------------------------------------- #
# §8 Fichas
# --------------------------------------------------------------------------- #

def para_fichas(R, n: int = 10) -> list[str]:
    from . import hallazgos
    if hallazgos.FICHAS:
        return [i for i in hallazgos.FICHAS if i in set(R["examen_series"]["serie"])][:n]
    e = excepciones(R, n=200)
    ids = ancho(R).set_index("corto")["serie"]
    return [ids[c] for c in e["corto"].head(n) if c in ids]


def ficha(R, id_: str, lectura: str = "") -> None:
    s = ancho(R).set_index("serie").loc[id_]
    publico = resultados.modo() == "publico"
    display(Markdown(f"#### {s['corto']} · {s['nombre']}\n\n{motivos.ICONO[s['semaforo']]} (2007 →) · "
                     f"{motivos.ICONO.get(s['semaforo_completa'], s['semaforo_completa'])} (completa) · familia "
                     f"{int(s['familia'])} · {s['frecuencia']} · `{s['metodo']}` · {s['licencia']}\n\n"
                     f"**Motivos nuevos:** {s['motivos_nuevos'] or '—'}\n\n" + (f"**Lectura.** {lectura}" if lectura
                                                                               else "")))
    f = resultados.carpeta_valores(origen_valores(R)) / "tablas" / f"{resultados.slug(id_)}.parquet"
    if not f.exists():
        display(Markdown("*Sin la tabla en la caché: la ficha se dibuja en el PC.*"))
        return
    df = pd.read_parquet(f)
    corte = pd.Timestamp(R["examen_ejecucion"]["corte"].iloc[0]) if "examen_ejecucion" in R else contrato.CORTE_MUESTRA
    fig = gr.ficha(df, s["frecuencia"], corte, f"{s['corto']} · {s['nombre']}")
    if publico and not s["publicable"]:
        for ax in (fig.axes[0], fig.axes[3]):
            ax.clear()
            ax.set_facecolor(gr.SOMBRA)
            ax.text(.5, .5, "solo métricas (licencia no publicable)", ha="center", va="center",
                    transform=ax.transAxes, color=gr.TEXTO2)
            ax.set_xticks([]); ax.set_yticks([])
    plt.show(fig)


# --------------------------------------------------------------------------- #
# Anexos
# --------------------------------------------------------------------------- #

def tabla_completa(R) -> pd.DataFrame:
    s = ancho(R)
    primero = ["serie", "corto", "nombre", "familia", "tema", "zona", "fuente", "frecuencia", "metodo", "estado",
               "semaforo", "semaforo_completa", "motivos_nuevos", "motivos_conocidos", "motivo_pendiente"]
    resto = [c for c in s.columns if c not in primero and not c.startswith(("segundos", "_"))
             and c not in ("descripcion", "palabras_clave", "avisos", "licencia", "nombre")]
    return s[[c for c in primero if c in s] + resto]


def miniaturas(R):
    """Una figura por tema: cada serie en pequeño, con el borde del color de su semáforo (2007 →)."""
    s = ancho(R).sort_values(["tema", "importancia"], ascending=[True, False])
    f = resultados.carpeta_valores(origen_valores(R)) / "miniaturas.parquet"
    m = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["serie", "fecha_referencia", "valor"])
    grupos = dict(tuple(m.groupby("serie"))) if len(m) else {}
    publico = resultados.modo() == "publico"
    for tema, g in s.groupby("tema", sort=True):
        ncol = 8
        filas = int(np.ceil(len(g) / ncol))
        alto = 1.25 * filas + .8
        fig, axs = plt.subplots(filas, ncol, figsize=(14, alto), squeeze=False)
        fig.subplots_adjust(hspace=.6, wspace=.25, left=.02, right=.99, top=1 - .75 / alto, bottom=.03)
        for ax in axs.flat:
            ax.set_visible(False)
        for ax, r in zip(axs.flat, g.itertuples()):
            ax.set_visible(True)
            ax.set_xticks([]); ax.set_yticks([])
            ax.grid(False)
            for sp in ax.spines.values():
                sp.set_visible(True)
                sp.set_color(COLOR.get(r.semaforo, gr.EJE))
                sp.set_linewidth(3.0 if r.semaforo in ("rojo", "ámbar") else 1.3)
            ax.set_title(str(r.corto)[:22], fontsize=6.5, loc="left", pad=2)
            v = grupos.get(r.serie)
            if v is None or (publico and not r.publicable):
                ax.set_facecolor(gr.SOMBRA)
                ax.text(.5, .5, "pendiente" if v is None and r.estado != "examinada" else "solo métricas",
                        ha="center", va="center", transform=ax.transAxes, fontsize=6.5, color=gr.TEXTO2)
                continue
            ax.plot(pd.to_datetime(v["fecha_referencia"]), v["valor"], color=gr.AZUL, lw=.7, rasterized=True)
        fig.suptitle(f"{tema} ({len(g)} series) · borde: semáforo 2007 → (grueso: rojo o naranja = ámbar nuevo; fino: "
                     "amarillo = ámbar conocido, verde, gris = pendiente)", x=.01, y=1 - .15 / alto, ha="left",
                     fontsize=9, fontweight="bold")
        plt.show(fig)


def seccion_precios(R) -> None:
    """§7: cobertura por mercado y clase, saltos por tipo, UCITS, supervivencia y excepciones (solo metadatos)."""
    P = precios_tablas(R)
    cob = P.get("cobertura", pd.DataFrame())
    if len(cob):
        g = cob.groupby("clase")[["tickers", "sesiones"]].sum().sort_values("tickers")
        m = cob.groupby("mercado")["tickers"].sum().sort_values().tail(15)
        fig, axs = plt.subplots(1, 3, figsize=(14, 3.8), constrained_layout=True)
        axs[0].barh(g.index, g["tickers"], color=gr.AZUL)
        axs[0].set_title("Tickers por clase", loc="left")
        axs[1].barh(m.index, m.values, color=gr.AZUL)
        axs[1].set_title("Tickers por mercado (15 primeros)", loc="left")
        d = cob.groupby("mercado").apply(lambda x: np.average(x["pct_desde_2007"], weights=x["tickers"]))
        d = d.reindex(m.index)
        axs[2].barh(d.index, d.values, color=gr.AQUA)
        axs[2].set_xlim(0, 100)
        axs[2].set_title("% de tickers con historia desde 2007", loc="left")
        for ax in axs:
            ax.tick_params(axis="y", labelsize=7)
            ax.grid(axis="y", visible=False)
        plt.show(fig)
    sal = P.get("saltos", pd.DataFrame())
    if len(sal):
        t = sal.pivot_table(index="decada", columns="tipo", values="saltos", aggfunc="sum", fill_value=0)
        fig, ax = plt.subplots(figsize=(9, 3.2), constrained_layout=True)
        abajo = np.zeros(len(t))
        for k, c in enumerate(t.columns):
            ax.bar(t.index, t[c], bottom=abajo, color=gr.CATEGORICOS[k % 8], label=c)
            abajo += t[c].to_numpy()
        ax.set_title("Saltos de más del 50 % en un día, por década y tipo (pico corregido, split, movimiento real)",
                     loc="left")
        ax.legend(fontsize=7.5)
        plt.show(fig)
    sup = P.get("supervivencia", pd.DataFrame())
    if len(sup):
        fig, axs = plt.subplots(1, 2, figsize=(12, 3.4), constrained_layout=True)
        axs[0].axvspan(2007, sup["anio"].max() + .5, color=gr.SOMBRA, lw=0, zorder=0)
        axs[0].plot(sup["anio"], sup["pct_cobertura_media"], color=gr.AZUL, marker="o", ms=3)
        axs[0].set_ylim(0, 100)
        axs[0].set_title("Supervivencia: % de los miembros del S&P 500 con precio", loc="left")
        axs[1].axvspan(2007, sup["anio"].max() + .5, color=gr.SOMBRA, lw=0, zorder=0)
        axs[1].bar(sup["anio"], sup["dif_supervivientes_menos_ew_pp"], color=gr.NARANJA)
        axs[1].axhline(0, color=gr.EJE, lw=.8)
        axs[1].set_title("Sesgo: supervivientes − miembros con precio (p. p./año)", loc="left")
        plt.show(fig)
        display(Markdown(f"Cobertura media {sup['pct_cobertura_media'].mean():.1f} % (2007 →: "
                         f"{sup.loc[sup['anio'] >= 2007, 'pct_cobertura_media'].mean():.1f} %); sesgo medio "
                         f"{sup['dif_supervivientes_menos_ew_pp'].mean():+.1f} p. p./año (2007 →: "
                         f"{sup.loc[sup['anio'] >= 2007, 'dif_supervivientes_menos_ew_pp'].mean():+.1f}). Declarado (L2)."))
    u = P.get("ucits", pd.DataFrame())
    if len(u):
        display(Markdown(f"**UCITS** ({len(u)} réplicas europeas; declaradas en L5). Las 8 más recortadas:"))
        display(u.sort_values("ucits_dias_recorte", ascending=False).head(8)[
            ["id", "nombre", "desde", "ucits_lanzamiento", "ucits_dias_recorte", "semaforo"]])
    lim = P.get("limitaciones_universales", pd.DataFrame())
    if len(lim):
        display(Markdown("**Limitaciones que valen para todos los tickers** (declaradas; no se apuntan ticker a ticker):"))
        display(lim)
    ex = P.get("excepciones", pd.DataFrame())
    display(Markdown(f"**Excepciones de los precios: rojos y ámbar nuevos** ({len(ex)}; como mucho 40, por importancia). "
                     "Necesitan las velas del corpus para confirmarse:"))
    if len(ex):
        e = ex.head(40).copy()
        e["motivos_nuevos"] = e["motivos_nuevos"].astype(str).str.slice(0, 200)
        display(e[["id", "nombre", "clase", "mercado", "semaforo", "motivos_nuevos"]])
    v = P.get("verificaciones", pd.DataFrame())
    if len(v):
        display(Markdown(f"Verificaciones del curado (precios y series): {int((v['n_fallos'] > 0).sum())} de {len(v)} "
                         "con fallos."))
