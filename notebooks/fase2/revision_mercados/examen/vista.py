"""Cómo se enseña cada variable en el notebook (PRUEBA): tablas y figuras, siempre con las dos ventanas."""
from __future__ import annotations

import matplotlib.pyplot as plt
import pandas as pd
from IPython.display import Markdown, display

from . import ficha, graficos


def _t(titulo: str, df: pd.DataFrame | None, n: int | None = None):
    if df is None or (hasattr(df, "empty") and df.empty):
        display(Markdown(f"**{titulo}:** nada que enseñar."))
        return
    display(Markdown(f"**{titulo}**"))
    display(df.head(n) if n else df)


def general(ex: ficha.Examen):
    """Resumen, ficha de 4 paneles y el detalle de las medidas genéricas."""
    display(Markdown(ficha.resumen_md(ex)))
    fig = ficha.figura(ex)
    plt.show(fig)
    doble = pd.concat({"cobertura y nulos": ex.cobertura, "saltos extremos": ex.outliers,
                       "retraso (días)": ex.retraso, "métodos y marcas (% de filas)": ex.marcas})
    _t("Las dos ventanas, medida a medida", doble)
    _t("Look-ahead: invariantes del TimeGate (0 = bien)", ex.lookahead)
    _t("Saltos extremos más grandes (historia completa)", ex.lista_outliers, 8)
    _t("Huecos de calendario más largos", ex.huecos, 5)
    _t("Nulos por tipo", ex.nulos)
    _t("Rachas planas (mismo valor repetido)", ex.rachas, 5)


def _cols(df, cols):
    return df[[c for c in cols if c in df.columns]] if df is not None and len(df) else df


def alfred(ex: ficha.Examen, r: dict):
    """Las medidas de ALFRED de una variable de EE. UU."""
    _t("¿Cuándo publica ALFRED? Patrón del publicador (las excepciones son cierres del Gobierno o festivos)",
       r["patron"])
    _t("Calendario de las vintages por década (fines de semana, festivos y días 1 o 15 delatan fechas aproximadas)",
       _cols(r["calendario"], ["ventana", "decada", "n_vintages", "dia_modal", "pct_dia_modal", "pct_fin_semana",
                               "pct_festivo", "pct_dia_1_o_15"]))
    _t("Cierres del Gobierno: cuánto se retrasó la publicación", r["cierres"])
    _t("¿Enseña el repo algún periodo antes que ALFRED? (sesión de decisión frente a la vintage)", r["decision"])
    _t("Doble cálculo de la primera publicación: tiempo real frente al fichero «Initial Release Only» de ALFRED",
       r["primera"])
    _t("Doble camino de descarga: formulario frente al CSV del gráfico (0 distintos = bien)",
       r["caminos"].agg({"n_comunes": "sum", "n_distintos": "sum", "dif_max": "max"}).to_frame("total").T)
    if "g17" in r:
        _t("Contraste con el calendario OFICIAL de la Fed (G.17)", r["g17"])
    if "excepciones" in r:
        _t("Fecha de la regla frente a la primera vintage de ALFRED, día a día (diarias)", r["excepciones"])
    if "h15_oficial" in r:
        _t("¿Quién tiene razón? Viernes cuya publicación OFICIAL del H.15 (semanal, el lunes) cae el hábil siguiente: "
           "día en que ALFRED registra el dato frente a ese lunes", r["h15_oficial"])
    _t("Revisiones: primera publicación frente a +1 mes, +1 año y hoy",
       _cols(r["revisiones"], ["ventana", "horizonte", "n", "pct_revisados", "mediana_abs", "p90_abs",
                               "ratio_mediana_sd_robusta", "pct_cambio_signo", "unidad"]))
    _t("Lo anterior a ALFRED: periodos cuyo primer valor visible ya es el revisado", r["anterior"])
    if "unidad" in r:
        _t("Cambios de base entre vintages (unidad por vintage)", r["unidad"])
    _t("Relleno de historia: periodos que ALFRED añadió tarde", r["relleno"])
    if "abanico" in r and len(r["abanico"]):
        ab = r["abanico"].copy()
        fig = graficos.abanico(ab, r["casos"], f"{ex.meta['corto']} · abanico de vintages: la variación de cada "
                               "periodo en cada publicación", eje_y="variación del periodo", columna="variacion")
        plt.show(fig)
    if r.get("corpus") is not None:
        _t("Contraste con la base curada del corpus", r["corpus"])


def fuera(ex: ficha.Examen, r: dict):
    """Las medidas de una variable de fuera de EE. UU."""
    for clave, titulo in [
        ("fuga_rtd", "Fuga de revisiones MEDIDA con la Real-Time Database del BCE (base de hoy frente a la primera "
                     "publicación)"),
        ("fuga_rtd_antes", "ANTES (la serie de Eurostat que era la canónica): su valor de hoy frente a la primera "
                           "publicación, con la misma referencia"),
        ("fuga_alfred", "La misma medida con ALFRED como segunda referencia (doble cálculo)"),
        ("referencias_rtd_vs_alfred", "¿Coinciden las dos referencias?"),
        ("episodios", "Episodios: 2008-2009 y 2020"),
        ("prudencia", "Exceso de prudencia: días de la fecha de la base después de la publicación real "
                      "(negativo = antes; solo «exacto» es una fecha segura)"),
        ("cli", "OCDE: ediciones del CLI, revisiones y fecha"),
        ("metadatos", "Metadatos del catálogo para los agentes"),
    ]:
        if clave in r:
            _t(titulo, r[clave].T if clave == "cli" else r[clave], 12 if clave == "episodios" else None)
    if "fuga_rtd_por_anio" in r:
        f = r["fuga_rtd_por_anio"]
        f = f[f["ventana"] == "completa"]
        fig, ax = plt.subplots(figsize=(10, 3), constrained_layout=True)
        ax.axvspan(2006.5, f["anio"].max() + .5, color=graficos.SOMBRA, lw=0, zorder=0)
        ax.bar(f["anio"], f["pct_distintos_primera"], color=graficos.AZUL, width=.7)
        ax.set_ylim(0, 100)
        ax.set_ylabel("% de periodos")
        ax.set_title(f"{ex.meta['corto']} · periodos cuyo valor de hoy difiere de su primera publicación, por año",
                     loc="left")
        plt.show(fig)
    if r.get("corpus") is not None:
        _t("Contraste con la base curada del corpus", r["corpus"])
