"""Medidas del tratamiento de las series de FUERA de EE. UU. (PRUEBA de revisión, no es el pipeline).

Qué mide y cómo leerlo (las funciones devuelven tablas; ``resumen`` las junta para una variable):

a) ``tabla_fuentes``: por fuente (BCE, Eurostat, OCDE, Banco Mundial, BIS, RBA, bancos centrales, FMI), qué
   historia de revisiones tiene, qué hace el pipeline y qué supone para el look-ahead, con el recuento de avisos
   del catálogo de los agentes.
b) ``fuga_revisiones`` / ``resumen_fuga``: el valor que tiene HOY la base (la muestra, que es lo que la base
   guardó en su primera descarga del 2026-10-13 más lo posterior) frente al valor que se conocía de verdad: la
   primera publicación de la referencia (RTD del BCE o ALFRED) y, más exacto para el backtest, el valor vigente en
   la referencia EL DÍA en que la base deja ver el dato (``valor_ref_en_fecha``). Distinto = diferencia de al
   menos 0,05 puntos tras redondear a un decimal (Eurostat publica con un decimal).
c) ``exceso_prudencia`` / ``resumen_prudencia``: días entre la ``fecha_publicacion`` de la base o de la curada y
   la primera publicación real (o su cota superior). Positivo = la base espera de más (prudencia); negativo =
   la base enseña el dato ANTES de que existiera (fuga de fecha).
d) ``cli_ediciones`` / ``cli_revisiones``: el CLI de la OCDE: fecha de cada edición (fin de mes) frente al día
   real (ALFRED), % de periodos que revisa cada edición y tamaño de las revisiones.
e) ``metadatos``: comprueba el aviso «vintages exactos de ALFRED» del catálogo y los retrasos típicos (68, 131,
   61 días) con la fórmula de ``catalogo_agentes._fechas_series``.
f) ``contraste_corpus``: con ``INGESTA_CORPUS_DIR``, la curada frente a la muestra; sin corpus, ``None``.

Cada medida con sentido temporal lleva la columna ``ventana`` (``completa`` / ``backtest``, ``contrato.ventanas``,
filtradas por ``fecha_referencia``).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

try:
    from . import contrato
    from . import muestra_no_eeuu as mu
except ImportError:  # ejecutado como script desde la carpeta examen/
    import contrato  # type: ignore[no-redef]
    import muestra_no_eeuu as mu  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parents[4]
RUTA_CATALOGO_AGENTES = REPO / "results" / "ingesta" / "mercados_series" / "tablas" / "catalogo_agentes.csv"
UMBRAL = 0.05           # puntos: dos valores con un decimal son distintos si difieren en >= 0,1 (0,05 con holgura)
EPISODIOS = {"2008-2009": ("2008-01-01", "2009-12-31"), "2020": ("2020-01-01", "2020-12-31")}

__all__ = ["tabla_fuentes", "fuga_revisiones", "resumen_fuga", "comparar_referencias", "episodios", "exceso_prudencia",
           "resumen_prudencia", "cli_ediciones", "cli_revisiones", "cli_resumen", "metadatos", "contraste_corpus",
           "resumen"]


def _ventanas(df: pd.DataFrame, columna: str = "fecha_referencia") -> pd.DataFrame:
    """Repite ``df`` por ventana (columna ``ventana``)."""
    partes = []
    for nombre, (desde, hasta) in contrato.ventanas().items():
        m = df[columna] <= hasta
        if desde is not None:
            m &= df[columna] >= desde
        partes.append(df[m].assign(ventana=nombre))
    return pd.concat(partes, ignore_index=True)


# --- a) Tabla explicativa por fuente ------------------------------------------------------------
_FUENTES = [
    dict(fuente="bce", historia="El Data Portal guarda versiones (includeHistory), pero en HICP, LFSI y MNA devuelve UNA "
         "por observación (la vigente con su VALID_FROM), no la historia. La historia real está en otro flujo: el RTD "
         "(Real-Time Database), con vintages desde 2001 (medido aquí)",
         pipeline="vintage_exacto con VALID_FROM; lo anterior al historial, regla previa de lags.yaml con NOTA_PREVIA; "
         "solo-añadir desde la primera descarga (CARGADORES_SOLO_ANADIR)",
         vintages_desde="primera descarga (2026-10-13) + VALID_FROM de la versión vigente",
         look_ahead="Valores revisados de hoy con fecha antigua (fuga de revisiones) antes del historial; el aviso del "
         "catálogo dice «vintages exactos de ALFRED» aunque no hay ALFRED (e)"),
    dict(fuente="eurostat", historia="Sin vintages en la API de difusión (solo el valor vigente y LAST UPDATE del "
         "conjunto). El RTD del BCE tiene el HICP y el PIB de la zona euro por vintage; ALFRED copia el HICP EA19 "
         "desde 2015 y el PIB EA19 desde 2016",
         pipeline="lag_fijo con tramos (lags.yaml) + regla conservadora de la curada (+7 días); vintage de primera "
         "descarga 2026-10-13 (P13) y solo-añadir desde entonces",
         vintages_desde="2026-10-13 (primera descarga)",
         look_ahead="Fuga de revisiones en todo lo anterior a 2026-10-13 (b); fechas por regla, prudentes (c); "
         "agregado EA visible desde 1996-1997 aunque la zona euro no existía (c)"),
    dict(fuente="bce_rtd", historia="Real-Time Database del BCE: las instantáneas que el BCE tomó de cada serie desde "
         "2001-01-03 (versiones SDMX con VALID_FROM): PIB (nivel), HICP general y paro de la zona euro",
         pipeline="vintage_exacto con el día de VALID_FROM y un hábil TARGET de margen (publicador ecb_rtd); PIB "
         "interanual dentro de cada vintage (deriv:PIB_EA_VINTAGES); fuera del solo-añadir. Canónicos de PIB_EA, "
         "HICP_EA y PARO_EA desde el 2026-12-22",
         vintages_desde="2001-01-03",
         look_ahead="Sin fuga de revisiones desde 2001; fecha: 0 periodos antes de la publicación real en 2007→ "
         "(tablas/bce_rtd_verificacion.csv); el PIB llega más tarde (nivel t+65, no el flash de la tasa)"),
    dict(fuente="oecd", historia="DF_STES_REVISIONS: una edición mensual real (EDITION AAAAMM) desde 2001-01 en el CLI y "
         "1999 en IPC y paro. No da el día de publicación",
         pipeline="vintage_exacto por edición; fecha = fin del mes de la edición, 23:59 París (conservadora); fuera "
         "del solo-añadir",
         vintages_desde="2001-01 (CLI), 1999 (IPC, paro)",
         look_ahead="Sin fuga de revisiones desde 2001; los periodos 1960-2000 solo se ven desde la primera edición "
         "(2001-02-01). Fecha ~2 semanas más tarde que la real (d)"),
    dict(fuente="worldbank", historia="La API v2 da el WDI vigente; el archivo del WDI (fuente 57) guarda 142 ediciones "
         "de 1989-04 a 2026-07",
         pipeline="Series de la lista curada con las ediciones del archivo (vintage = día 1 del mes siguiente a la "
         "edición, P23); el resto, lag_fijo fin de t+1 (conservadora t+19M) y solo-añadir",
         vintages_desde="1989-04 (archivo WDI) en las curadas",
         look_ahead="Sin fuga en las del archivo. Indicio (sin corpus no se ve la fila): las 31 series wb: del "
         "catálogo son de países de wdi_archivo.PAISES y aun así llevan «revisable sin vintages: posible fuga»"),
    dict(fuente="bis", historia="Sin vintages ni hora de publicación",
         pipeline="lag_fijo conservador; vintage de primera descarga (P13) y solo-añadir",
         vintages_desde="2026-10-13",
         look_ahead="Brecha de crédito (filtro HP unilateral re-estimado), DSR y EER: valores de hoy (fuga)"),
    dict(fuente="rba", historia="Tablas F1/F2 diarias de mercado; no se revisan",
         pipeline="calendario: hábil siguiente a las 12:00; vintage de primera descarga (P13)",
         vintages_desde="no aplica (no se revisan)", look_ahead="Ninguno relevante (dato de mercado)"),
    dict(fuente="bancos_centrales (BoC, BoJ, Bundesbank)", historia="Tipos y bonos diarios; no se revisan",
         pipeline="calendario: hábil siguiente a las 12:00 locales; solo-añadir", vintages_desde="no aplica",
         look_ahead="Ninguno relevante; Bundesbank bloqueado desde 2026-10-13 (L12)"),
    dict(fuente="imf (WEO)", historia="Ediciones semestrales; la API solo sirve 2025-04, 2025-10, 2026-04 y 2026-10",
         pipeline="vintage por edición con su PUBLICATION_DATE; 2008-2024: limitación (robots.txt 403)",
         vintages_desde="2025-04", look_ahead="Sin datos en tiempo real antes de 2025 (no hay fuga: no hay dato)"),
]


def tabla_fuentes(ruta_catalogo: Path | None = None) -> pd.DataFrame:
    """Tabla (a): una fila por fuente no estadounidense con ``fuente, historia, pipeline, vintages_desde,
    look_ahead`` y los recuentos del catálogo de los agentes (``n_series``, ``n_aviso_sin_vintages``,
    ``n_aviso_alfred``, ``retraso_tipico_mediana``). Los recuentos son de ``catalogo_agentes.csv`` del repo."""
    t = pd.DataFrame(_FUENTES)
    ruta = Path(ruta_catalogo) if ruta_catalogo else RUTA_CATALOGO_AGENTES
    if ruta.exists():
        c = pd.read_csv(ruta)
        c = c[c["tipo"] == "serie"]
        av = c["avisos"].fillna("")
        c = c.assign(sinv=av.str.contains("revisable sin vintages"), alf=av.str.contains("vintages exactos de ALFRED"))
        g = c.groupby("fuente").agg(n_series=("id", "size"), n_aviso_sin_vintages=("sinv", "sum"),
                                    n_aviso_alfred=("alf", "sum"), retraso_tipico_mediana=("retraso_tipico_dias", "median"))
        clave = t["fuente"].str.split(" ").str[0].replace({"bancos_centrales": None})
        t = t.join(g, on=clave)
        bc = g.reindex(["boc", "boj", "bundesbank"]).sum(min_count=1)
        m = t["fuente"].str.startswith("bancos_centrales")
        for col in g.columns:
            t.loc[m, col] = bc[col]
        t.loc[t["fuente"] == "imf (WEO)", ["n_series"]] = np.nan   # el WEO va como proyecciones/series aparte
    return t


# --- b) Fuga de revisiones ------------------------------------------------------------------------
def _ultimo_por_periodo(df: pd.DataFrame) -> pd.DataFrame:
    """Lo que ve HOY la base: última fila (mayor fecha de publicación) de cada periodo."""
    d = df.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"])
    return d.drop_duplicates("fecha_referencia", keep="last")


def _primera_por_periodo(df: pd.DataFrame) -> pd.DataFrame:
    d = df.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"])
    return d.drop_duplicates("fecha_referencia", keep="first")


def _asof(ref: pd.DataFrame, fechas: pd.DataFrame) -> pd.Series:
    """Valor de la referencia vigente en ``fechas['fecha']`` para cada ``fecha_referencia`` (NaN si aún no
    existía)."""
    r = ref.sort_values("fecha_vintage")
    q = fechas[["fecha_referencia", "fecha"]].sort_values("fecha").reset_index()
    out = pd.merge_asof(q, r[["fecha_referencia", "fecha_vintage", "valor"]], left_on="fecha",
                        right_on="fecha_vintage", by="fecha_referencia", direction="backward")
    return out.set_index("index")["valor"].reindex(fechas.index)


def fuga_revisiones(id_: str, fuente: str = "rtd", capa: str = "curada") -> pd.DataFrame:
    """Detalle por periodo (b): ``fecha_referencia, fecha_publicacion, valor_base, valor_primera, fecha_primera,
    carga_inicial, valor_ref_en_fecha, valor_ref_hoy, dif_primera, dif_en_fecha, distinto_primera,
    distinto_en_fecha, cambio_signo, fuente_ref``.

    ``valor_base`` = lo que la base enseña hoy (fuga si difiere de lo que se sabía). ``valor_primera`` = primera
    publicación en la referencia. ``valor_ref_en_fecha`` = valor de la referencia vigente el día
    ``fecha_publicacion`` de la base (lo que un agente habría podido saber ese día de verdad).
    ``carga_inicial``: el periodo ya venía en la primera vintage de la referencia (no es primera publicación).

    Series POR VINTAGE (las del RTD del pipeline, ``mu.IDS_RTD``): el agente ve en cada fecha la versión de esa
    fecha, así que ``valor_base`` es la PRIMERA versión de cada periodo (la que ve cuando aparece), no la de hoy.
    """
    tabla = mu.cargar(id_, capa=capa)
    por_vintage = id_ in mu.IDS_RTD
    base = (_primera_por_periodo(tabla) if por_vintage else _ultimo_por_periodo(tabla))[
        ["fecha_referencia", "fecha_publicacion", "valor"]]
    base = base.rename(columns={"valor": "valor_base"})
    ref = mu.vintages_referencia(id_, fuente)
    pri = mu.primera_publicacion(id_, fuente).rename(columns={"valor": "valor_primera", "fecha_vintage": "fecha_primera"})
    hoy = ref.drop_duplicates("fecha_referencia", keep="last")[["fecha_referencia", "valor"]].rename(
        columns={"valor": "valor_ref_hoy"})
    d = base.merge(pri[["fecha_referencia", "valor_primera", "fecha_primera", "carga_inicial"]], on="fecha_referencia",
                   how="inner").merge(hoy, on="fecha_referencia", how="left")
    d["valor_ref_en_fecha"] = _asof(ref, d.assign(fecha=d["fecha_publicacion"]))
    r1 = lambda s: np.round(s.astype(float) + 1e-9, 1)  # noqa: E731 — redondeo a un decimal (mitad hacia arriba)
    d["dif_primera"] = r1(d["valor_base"]) - r1(d["valor_primera"])
    d["dif_en_fecha"] = r1(d["valor_base"]) - r1(d["valor_ref_en_fecha"])
    d["distinto_primera"] = d["dif_primera"].abs() >= UMBRAL
    # sin valor de referencia en esa fecha (la referencia aún no lo tenía): NaN, no «igual»
    d["distinto_en_fecha"] = (d["dif_en_fecha"].abs() >= UMBRAL).where(d["dif_en_fecha"].notna())
    d["cambio_signo"] = np.sign(r1(d["valor_base"])) * np.sign(r1(d["valor_primera"])) < 0
    d["fuente_ref"] = ref["fuente_ref"].iloc[0]
    return d.reset_index(drop=True)


def resumen_fuga(id_: str, fuente: str = "rtd", por_anio: bool = False, capa: str = "curada") -> pd.DataFrame:
    """Resumen (b) por ventana (y año): ``n_periodos, pct_distintos_primera, dif_media_abs, dif_max_abs,
    sesgo_medio (base − primera), n_cambios_signo, pct_distintos_en_fecha, dif_max_abs_en_fecha``. Sin los periodos
    de carga inicial de la referencia."""
    d = fuga_revisiones(id_, fuente, capa)
    d = d[~d["carga_inicial"]]
    d = _ventanas(d).assign(anio=lambda x: x["fecha_referencia"].dt.year)
    claves = ["ventana", "anio"] if por_anio else ["ventana"]
    g = d.groupby(claves, sort=False)
    out = g.agg(n_periodos=("valor_base", "size"), desde=("fecha_referencia", "min"), hasta=("fecha_referencia", "max"),
                pct_distintos_primera=("distinto_primera", "mean"),
                dif_media_abs=("dif_primera", lambda s: s.abs().mean()), dif_max_abs=("dif_primera", lambda s: s.abs().max()),
                sesgo_medio=("dif_primera", "mean"), n_cambios_signo=("cambio_signo", "sum"),
                n_con_ref_en_fecha=("distinto_en_fecha", "count"),
                pct_distintos_en_fecha=("distinto_en_fecha", lambda s: s.dropna().astype(float).mean()),
                dif_max_abs_en_fecha=("dif_en_fecha", lambda s: s.abs().max())).reset_index()
    for c in ("pct_distintos_primera", "pct_distintos_en_fecha"):
        out[c] = (100 * out[c]).round(1)
    out["fuente_ref"] = d["fuente_ref"].iloc[0] if len(d) else None
    return out.round(3)


def comparar_referencias(id_: str) -> pd.DataFrame:
    """Doble cálculo de la referencia (b, c): primera publicación según el RTD y según ALFRED, por ventana:
    ``n_comunes, pct_mismo_valor (redondeo a un decimal), dif_max_abs, mediana_dias (ALFRED − RTD),
    pct_rtd_antes`` (el RTD la tenía antes que FRED: típico del flash del HICP, que FRED no carga). Solo los
    periodos publicados en vivo en las dos."""
    a = mu.primera_publicacion(id_, "rtd")
    b = mu.primera_publicacion(id_, "alfred")
    d = a[~a["carga_inicial"]].merge(b[~b["carga_inicial"]], on="fecha_referencia", suffixes=("_rtd", "_alfred"))
    r1 = lambda s: np.round(s.astype(float) + 1e-9, 1)  # noqa: E731
    d["dif"] = r1(d["valor_rtd"]) - r1(d["valor_alfred"])
    d["dias"] = (d["fecha_vintage_alfred"] - d["fecha_vintage_rtd"]).dt.days
    d = _ventanas(d)
    out = d.groupby("ventana", sort=False).agg(
        n_comunes=("dif", "size"), desde=("fecha_referencia", "min"), hasta=("fecha_referencia", "max"),
        pct_mismo_valor=("dif", lambda s: 100 * float((s.abs() < UMBRAL).mean())),
        dif_max_abs=("dif", lambda s: s.abs().max()), mediana_dias=("dias", "median"),
        pct_rtd_antes=("dias", lambda s: 100 * float((s > 0).mean()))).reset_index()
    return out.round(2)


def episodios(id_: str, fuente: str = "rtd") -> pd.DataFrame:
    """Detalle de 2008-2009 y 2020: periodo a periodo, base frente a primera publicación y a la de su fecha."""
    d = fuga_revisiones(id_, fuente)
    partes = [d[(d["fecha_referencia"] >= a) & (d["fecha_referencia"] <= b)].assign(episodio=n)
              for n, (a, b) in EPISODIOS.items()]
    cols = ["episodio", "fecha_referencia", "fecha_primera", "valor_primera", "fecha_publicacion", "valor_ref_en_fecha",
            "valor_base", "dif_primera", "cambio_signo"]
    return pd.concat(partes, ignore_index=True)[cols]


# --- c) Exceso de prudencia -------------------------------------------------------------------------
def exceso_prudencia(id_: str) -> pd.DataFrame:
    """Detalle (c), larga por periodo y método: ``fecha_referencia, metodo, fecha_real, carga_inicial,
    fecha_curada, fecha_base, dias_de_mas_curada, dias_de_mas_base``. Días naturales; positivo = la base espera de
    más; negativo = la regla adelanta la publicación real (fuga de fecha). Con ``metodo='rtd'`` y ``'alfred'`` la
    fecha real es una cota SUPERIOR: un negativo es fuga solo si es mayor que la holgura de la cota."""
    cur = _primera_por_periodo(mu.cargar(id_, capa="curada"))[["fecha_referencia", "fecha_publicacion"]]
    bas = _primera_por_periodo(mu.cargar(id_, capa="base"))[["fecha_referencia", "fecha_publicacion"]]
    f = cur.rename(columns={"fecha_publicacion": "fecha_curada"}).merge(
        bas.rename(columns={"fecha_publicacion": "fecha_base"}), on="fecha_referencia")
    reales = mu.fechas_publicacion_real(id_)
    reales = reales[reales["fecha_real"].notna()]
    # mejor cota: la menor de las cotas superiores (RTD, ALFRED) de cada periodo publicado en vivo
    cotas = reales[reales["metodo"].isin(["rtd", "alfred"]) & ~reales["carga_inicial"].astype(bool)]
    if len(cotas):
        mejor = cotas.loc[cotas.groupby("fecha_referencia")["fecha_real"].idxmin()].assign(
            metodo="mejor_cota", tipo=lambda x: "mínimo de las cotas (" + x["tipo"] + ")")
        reales = pd.concat([reales, mejor], ignore_index=True)
    d = reales.merge(f, on="fecha_referencia", how="inner")
    d["dias_de_mas_curada"] = (d["fecha_curada"] - d["fecha_real"]).dt.days
    d["dias_de_mas_base"] = (d["fecha_base"] - d["fecha_real"]).dt.days
    return d[["fecha_referencia", "metodo", "tipo", "fecha_real", "carga_inicial", "fecha_curada", "fecha_base",
              "dias_de_mas_curada", "dias_de_mas_base"]]


def resumen_prudencia(id_: str, por_anio: bool = False) -> pd.DataFrame:
    """Resumen (c) por ventana × método (× año): ``n, mediana_curada, min_curada, max_curada, n_antes_curada (días
    < 0), mediana_base, min_base, n_antes_base, exacto``. Sin los periodos de carga inicial.

    Cómo leer ``n_antes_*``: con un método EXACTO (``muestra_lags``) es una fuga de fecha. Con una cota superior
    (``rtd``, ``alfred``, ``mejor_cota``) solo dice que la regla cae antes de que ESA fuente cargara el dato: es fuga
    únicamente si se sabe que la publicación real fue posterior a la regla (p. ej., el PIB del RTD y de FRED son
    NIVELES, que salen después de la tasa del flash; el CLI de FRED a veces se carga un mes tarde)."""
    d = exceso_prudencia(id_)
    d = d[~d["carga_inicial"].astype(bool)]
    d = _ventanas(d).assign(anio=lambda x: x["fecha_referencia"].dt.year)
    claves = ["ventana", "metodo", "anio"] if por_anio else ["ventana", "metodo"]
    out = d.groupby(claves, sort=False).agg(
        n=("dias_de_mas_curada", "size"), desde=("fecha_referencia", "min"), hasta=("fecha_referencia", "max"),
        mediana_curada=("dias_de_mas_curada", "median"), min_curada=("dias_de_mas_curada", "min"),
        max_curada=("dias_de_mas_curada", "max"), n_antes_curada=("dias_de_mas_curada", lambda s: int((s < 0).sum())),
        mediana_base=("dias_de_mas_base", "median"), min_base=("dias_de_mas_base", "min"),
        n_antes_base=("dias_de_mas_base", lambda s: int((s < 0).sum()))).reset_index()
    out["exacto"] = out["metodo"].eq("muestra_lags")
    return out


# --- d) CLI de la OCDE ---------------------------------------------------------------------------------
def _ediciones_ancho() -> pd.DataFrame:
    """Crudo de la OCDE en ancho: filas = periodo, columnas = edición (``Timestamp`` del mes)."""
    c = mu.crudo_oecd()
    c = c[(c["medida"] == "LI_AA") & (c["unidad_sdmx"] == "IX")]
    return c.pivot_table(index="periodo", columns="edicion", values="valor", aggfunc="last").sort_index()


def cli_ediciones() -> pd.DataFrame:
    """Por edición (d): ``edicion, ultimo_periodo, fecha_regla (fecha de la base), fecha_real_alfred (primer día
    en que ALFRED trae ese último periodo), dias_de_mas, n_comunes, pct_revisados (periodos comunes con la edición
    anterior que cambian), rev_media_abs, rev_max_abs, pct_revisados_24m (solo los 24 periodos más recientes)``."""
    from ingesta.mercados_series.contrato import primera_decision_vec
    from ingesta.mercados_series import visibilidad

    a = _ediciones_ancho()
    eds = list(a.columns)
    filas = []
    for i, e in enumerate(eds):
        col = a[e].dropna()
        f = {"edicion": e.strftime("%Y-%m"), "ultimo_periodo": col.index.max(), "n_periodos": int(len(col))}
        if i > 0:
            prev = a[eds[i - 1]].dropna()
            comunes = col.index.intersection(prev.index)
            dif = (col[comunes] - prev[comunes]).round(6)
            rec = comunes[comunes >= col.index.max() - pd.DateOffset(months=23)]
            f |= {"edicion_anterior": eds[i - 1].strftime("%Y-%m"), "n_comunes": int(len(comunes)),
                  "pct_revisados": round(100 * float((dif.abs() > 1e-9).mean()), 1),
                  "rev_media_abs": round(float(dif.abs().mean()), 4), "rev_max_abs": round(float(dif.abs().max()), 4),
                  "pct_revisados_24m": round(100 * float((dif[rec].abs() > 1e-9).mean()), 1) if len(rec) else np.nan}
        filas.append(f)
    out = pd.DataFrame(filas)
    pub = visibilidad._publicaciones_defecto()["publicadores"]["oecd_edicion"]
    dia = pd.to_datetime(out["edicion"], format="%Y-%m") + pd.offsets.MonthEnd(0)
    disp = pd.Series([visibilidad.disponible_publicacion(d, pub["hora"], pub["huso"],
                                                         pd.Timedelta(minutes=pub.get("margen_min", 0))) for d in dia])
    out["fecha_regla"] = primera_decision_vec(pd.Series(pd.to_datetime(disp, utc=True))).to_numpy()
    try:
        tr = mu._alfred_tiempo_real(mu.ALFRED[mu.ID_CLI]["id"], contrato.CORTE_MUESTRA)
        primera = tr[~tr["ausente"]].groupby("date")["realtime_start"].min()
        inicio = tr["realtime_start"].min()
        out["fecha_real_alfred"] = out["ultimo_periodo"].map(primera)
        # la primera vintage de ALFRED trae toda la historia: no es el día de esa edición
        out.loc[out["fecha_real_alfred"] == inicio, "fecha_real_alfred"] = pd.NaT
        # coherencia: el día de ALFRED tiene que caer en el mes de la edición
        mes = pd.to_datetime(out["edicion"], format="%Y-%m")
        fuera = out["fecha_real_alfred"].notna() & (out["fecha_real_alfred"].dt.to_period("M") != mes.dt.to_period("M"))
        out["alfred_otro_mes"] = fuera
        out["dias_de_mas"] = (out["fecha_regla"] - out["fecha_real_alfred"]).dt.days
    except Exception as e:  # noqa: BLE001 — ALFRED es opcional
        out["fecha_real_alfred"], out["alfred_otro_mes"], out["dias_de_mas"] = pd.NaT, False, np.nan
        out.attrs["alfred_error"] = repr(e)[:200]
    return out


def cli_revisiones(ventana: str | None = None) -> pd.DataFrame:
    """Revisiones de cada periodo (d): primera edición frente a la última, ``fecha_referencia, primera, ultima,
    dif, n_ediciones_con_cambio``; con ``ventana`` solo esa ventana; sin ella, las dos (columna ``ventana``)."""
    a = _ediciones_ancho()
    primera = a.bfill(axis=1).iloc[:, 0]
    ultima = a.ffill(axis=1).iloc[:, -1]
    cambios = (a.diff(axis=1).abs() > 1e-9).sum(axis=1)
    d = pd.DataFrame({"fecha_referencia": a.index, "primera": primera.to_numpy(), "ultima": ultima.to_numpy(),
                      "n_ediciones_con_cambio": cambios.to_numpy()})
    d["dif"] = (d["ultima"] - d["primera"]).round(4)
    # solo periodos publicados en vivo (después de la primera edición, que carga la historia)
    ed_primera = a.notna().idxmax(axis=1)
    d["en_vivo"] = (ed_primera > a.columns.min()).to_numpy()
    d = _ventanas(d)
    return d if ventana is None else d[d["ventana"] == ventana]


def cli_resumen() -> pd.DataFrame:
    """Resumen (d) por ventana: retraso de más de la fecha de edición frente a ALFRED, % de periodos revisados
    por edición (mediana, p10, p90; todos los comunes y los 24 más recientes) y tamaño de la revisión primera →
    última de los periodos publicados en vivo."""
    ed = cli_ediciones()
    rv = cli_revisiones()
    filas = []
    for nombre, (desde, hasta) in contrato.ventanas().items():
        e = ed[pd.to_datetime(ed["edicion"], format="%Y-%m") >= (desde or pd.Timestamp("1900-01-01"))]
        r = rv[(rv["ventana"] == nombre) & rv["en_vivo"]]
        ok = e[e["fecha_real_alfred"].notna() & ~e["alfred_otro_mes"].astype(bool)]
        filas.append({
            "ventana": nombre, "n_ediciones": int(len(e)), "ediciones_sin_publicar": _huecos_ediciones(e),
            "pct_revisados_mediana": e["pct_revisados"].median(), "pct_revisados_p10": e["pct_revisados"].quantile(0.1),
            "pct_revisados_p90": e["pct_revisados"].quantile(0.9),
            "pct_revisados_24m_mediana": e["pct_revisados_24m"].median(),
            "rev_media_abs_mediana": e["rev_media_abs"].median(), "rev_max_abs_max": e["rev_max_abs"].max(),
            "n_periodos_en_vivo": int(len(r)), "rev_primera_ultima_media_abs": r["dif"].abs().mean(),
            "rev_primera_ultima_p90_abs": r["dif"].abs().quantile(0.9), "rev_primera_ultima_max_abs": r["dif"].abs().max(),
            "n_ediciones_con_alfred": int(len(ok)), "dias_de_mas_mediana": ok["dias_de_mas"].median(),
            "dias_de_mas_min": ok["dias_de_mas"].min(), "dias_de_mas_max": ok["dias_de_mas"].max(),
            "n_fuga_fecha": int((ok["dias_de_mas"] < 0).sum())})
    return pd.DataFrame(filas).round(3)


def _huecos_ediciones(e: pd.DataFrame) -> str:
    m = pd.PeriodIndex(pd.to_datetime(e["edicion"], format="%Y-%m"), freq="M")
    todos = pd.period_range(m.min(), m.max(), freq="M")
    faltan = sorted(set(todos) - set(m))
    return ", ".join(str(x) for x in faltan) or "ninguna"


# --- e) Metadatos del catálogo ---------------------------------------------------------------------
def _retraso_tipico(df: pd.DataFrame, corte: pd.Timestamp, anios: int = 5) -> float:
    """La fórmula de ``catalogo_agentes._fechas_series``: mediana de (primera fecha_publicacion − fecha_referencia)
    de los periodos publicados en vivo con referencia en los ``anios`` años anteriores al corte."""
    p = df.groupby("fecha_referencia")["fecha_publicacion"].min().reset_index()
    p["dias"] = (p["fecha_publicacion"] - p["fecha_referencia"]).dt.days
    vivo = p["fecha_publicacion"] > p["fecha_publicacion"].min()
    rec = p["fecha_referencia"] >= corte - pd.DateOffset(years=anios)
    return float(p[vivo & rec]["dias"].median())


def metadatos(corte_catalogo: pd.Timestamp = pd.Timestamp("2026-11-13")) -> pd.DataFrame:
    """(e) Comprobaciones del catálogo: ``serie, comprobacion, catalogo, medido, veredicto, evidencia``."""
    cat = pd.read_csv(RUTA_CATALOGO_AGENTES).set_index("id") if RUTA_CATALOGO_AGENTES.exists() else pd.DataFrame()
    filas = []
    linea = _linea_aviso_alfred()
    for sid in (mu.ID_HICP_RTD, mu.ID_PIB_RTD, mu.ID_CLI):
        d = mu.cargar(sid)
        med = _retraso_tipico(d, corte_catalogo)
        en_cat = float(cat.loc[sid, "retraso_tipico_dias"]) if sid in cat.index else np.nan
        reales = mu.fechas_publicacion_real(sid)
        reales = reales[(~reales["carga_inicial"].astype(bool)) & (reales["fecha_referencia"] >= corte_catalogo
                                                                    - pd.DateOffset(years=5))]
        real_txt = "; ".join(f"{m}: mediana {((g['fecha_real'] - g['fecha_referencia']).dt.days).median():.0f} días"
                             for m, g in reales.groupby("metodo"))
        explicacion = {
            mu.ID_HICP_RTD: "se cuenta desde el DÍA 1 del mes de referencia: ~31 días del propio mes + la primera vintage "
                            "del RTD que trae el mes (flash o definitivo) + un hábil TARGET de margen",
            mu.ID_PIB_RTD: "se cuenta desde el día 1 del trimestre: ~91 días del trimestre + la primera vintage del RTD con "
                           "el NIVEL del trimestre (estimación t+65, no el flash de la tasa) + un hábil TARGET de margen",
            mu.ID_HICP: "se cuenta desde el DÍA 1 del mes de referencia: ~31 días del propio mes + la regla de la curada "
                        "1M8D (día 8 de M+2) ≈ 68. El HICP sale de verdad con el flash a fin de M (~30 días) y el "
                        "definitivo hacia el día 17 de M+1 (~47 días)",
            mu.ID_PIB: "se cuenta desde el día 1 del trimestre: ~91 días del trimestre + t+40 de la curada (1M9D + hábil "
                       "TARGET, flash preliminar t+30 + margen de 7 días + 3) ≈ 131. Publicación real: flash preliminar "
                       "t+30 (~121 días desde el día 1)",
            mu.ID_CLI: "edición del mes M+1 fechada a fin de M+1: ~61 días desde el día 1 de M; la OCDE publica a "
                       "mitad de M+1 (~45 días)",
        }[sid]
        filas.append({"serie": sid, "comprobacion": "retraso_tipico_dias", "catalogo": en_cat, "medido": med,
                      "veredicto": ("pendiente: catalogo_agentes.csv sin regenerar (serie nueva)" if np.isnan(en_cat)
                                    else "reproducido" if np.isclose(en_cat, med) else "distinto"),
                      "evidencia": f"catalogo_agentes.py _fechas_series (ANIOS_RETRASO = 5) sobre la muestra "
                                   f"(capa curada); {explicacion}; publicación real medida: {real_txt}"})
        if sid in cat.index:
            aviso = str(cat.loc[sid, "avisos"])
            tiene = "vintages exactos de ALFRED" in aviso
            fuente_real = {"oecd": "ediciones de la OCDE (DF_STES_REVISIONS)", "eurostat": "Eurostat (sin vintages)",
                           "bce_rtd": "vintages del RTD del BCE"}.get(str(cat.loc[sid, "fuente"]), str(cat.loc[sid, "fuente"]))
            filas.append({"serie": sid, "comprobacion": "aviso «vintages exactos de ALFRED»",
                          "catalogo": "sí" if tiene else "no", "medido": f"fuente real: {fuente_real}",
                          "veredicto": "ERRÓNEO" if tiene and not sid.startswith("fred:") else "correcto",
                          "evidencia": linea})
    if len(cat):
        c = cat[cat["tipo"] == "serie"]
        mal = c[c["avisos"].fillna("").str.contains("vintages exactos de ALFRED") & ~c.index.str.startswith("fred:")]
        filas.append({"serie": "(todas)", "comprobacion": "series no-FRED con el aviso de ALFRED",
                      "catalogo": int(len(mal)), "medido": ", ".join(f"{k}: {v}" for k, v in
                                                                      mal["fuente"].value_counts().items()),
                      "veredicto": "ERRÓNEO" if len(mal) else "correcto", "evidencia": linea})
    return pd.DataFrame(filas)


def _linea_aviso_alfred() -> str:
    """Fichero y línea del código que escribe el aviso (se busca, no se supone)."""
    f = REPO / "src" / "ingesta" / "mercados_series" / "catalogo_agentes.py"
    try:
        lineas = f.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "catalogo_agentes.py no encontrado"
    n = next((i + 1 for i, t in enumerate(lineas) if 'poner("vintages exactos de ALFRED"' in t), None)
    m = next((i + 1 for i, t in enumerate(lineas) if 'e.get("metodo") == "vintage_exacto"' in t), None)
    if n is None:      # corregido el 2026-12-22: el aviso depende de la fuente (catalogo_agentes.AVISO_VINTAGES)
        k = next((i + 1 for i, t in enumerate(lineas) if t.startswith("AVISO_VINTAGES")), None)
        return (f"src/ingesta/mercados_series/catalogo_agentes.py:{k}: desde el 2026-12-22 el aviso de las vintage_exacto "
                f"depende de la fuente (RTD del BCE, OCDE, Data Portal del BCE o ALFRED); el catalogo_agentes.csv del "
                f"repo es anterior y lo corrige la próxima regeneración (catalogo-agentes)")
    return (f"src/ingesta/mercados_series/catalogo_agentes.py:{m}-{n}: si metodo == 'vintage_exacto' escribe «vintages "
            f"exactos de ALFRED» sin mirar la fuente (OCDE y BCE también son vintage_exacto) y, por el elif, esas series "
            f"no reciben «revisable sin vintages: posible fuga de revisiones»")


# --- f) Contraste con el corpus ---------------------------------------------------------------------
def contraste_corpus(id_: str) -> pd.DataFrame | None:
    """Con ``INGESTA_CORPUS_DIR`` y ``mercados_series/series/base_curada.parquet``: por periodo, primera fila de la
    curada frente a la muestra (``fecha_publicacion`` y valor vigente hoy). Sin corpus, ``None`` (no falla)."""
    raiz = os.environ.get("INGESTA_CORPUS_DIR")
    if not raiz:
        return None
    ruta = Path(raiz) / "mercados_series" / "series" / "base_curada.parquet"
    if not ruta.exists():
        return None
    import pyarrow.parquet as pq
    t = pq.read_table(ruta, columns=["serie", "fecha_referencia", "fecha_publicacion", "vintage", "valor"],
                      filters=[("serie", "=", id_)]).to_pandas()
    t = t[t["fecha_publicacion"] <= contrato.CORTE_MUESTRA]
    m = mu.cargar(id_)
    a = (_primera_por_periodo(t)[["fecha_referencia", "fecha_publicacion"]]
         .merge(_ultimo_por_periodo(t)[["fecha_referencia", "valor", "vintage"]], on="fecha_referencia")
         .rename(columns={"fecha_publicacion": "pub_curada", "valor": "valor_curada", "vintage": "vintage_curada"}))
    b = (_primera_por_periodo(m)[["fecha_referencia", "fecha_publicacion"]]
         .merge(_ultimo_por_periodo(m)[["fecha_referencia", "valor"]], on="fecha_referencia")
         .rename(columns={"fecha_publicacion": "pub_muestra", "valor": "valor_muestra"}))
    d = a.merge(b, on="fecha_referencia", how="outer", indicator="presente")
    d["dias_pub"] = (d["pub_curada"] - d["pub_muestra"]).dt.days
    d["dif_valor"] = d["valor_curada"] - d["valor_muestra"]
    return d


# --- Resumen ------------------------------------------------------------------------------------------
def resumen(id_: str) -> dict[str, pd.DataFrame]:
    """Todas las tablas de una variable (las que aplican)."""
    out: dict[str, pd.DataFrame] = {}
    if id_ in mu.IDS_RTD:
        # contraste: la canónica de ANTES (Eurostat, valor revisado de hoy) con la misma referencia
        try:
            out["fuga_rtd_antes"] = resumen_fuga(mu.ref_id(id_), "rtd")
        except Exception as e:  # noqa: BLE001
            out["fuga_rtd_antes"] = pd.DataFrame({"error": [repr(e)[:200]]})
    if mu.ref_id(id_) in mu.RTD:
        for f in ("rtd", "alfred"):
            try:
                out[f"fuga_{f}"] = resumen_fuga(id_, f)
            except Exception as e:  # noqa: BLE001
                out[f"fuga_{f}"] = pd.DataFrame({"error": [repr(e)[:200]]})
        out["fuga_rtd_por_anio"] = resumen_fuga(id_, "rtd", por_anio=True)
        try:
            out["referencias_rtd_vs_alfred"] = comparar_referencias(id_)
        except Exception as e:  # noqa: BLE001
            out["referencias_rtd_vs_alfred"] = pd.DataFrame({"error": [repr(e)[:200]]})
        out["episodios"] = episodios(id_)
    if id_ == mu.ID_CLI:
        out["cli"] = cli_resumen()
    out["prudencia"] = resumen_prudencia(id_)
    out["prudencia_por_anio"] = resumen_prudencia(id_, por_anio=True)
    c = contraste_corpus(id_)
    if c is not None:
        out["contraste_corpus"] = c
    return out


if __name__ == "__main__":
    pd.set_option("display.width", 220, "display.max_columns", 30, "display.max_colwidth", 60)
    print("== a) fuentes")
    print(tabla_fuentes()[["fuente", "n_series", "n_aviso_sin_vintages", "n_aviso_alfred", "retraso_tipico_mediana",
                           "vintages_desde"]].to_string(index=False))
    for sid in (*mu.IDS_RTD, *mu.IDS):
        print(f"\n######## {sid}")
        for k, t in resumen(sid).items():
            if k.endswith("por_anio") or k == "episodios":
                continue
            print(f"-- {k}")
            print(t.to_string(index=False))
    print("\n== e) metadatos")
    print(metadatos()[["serie", "comprobacion", "catalogo", "medido", "veredicto"]].to_string(index=False))
    print("\n== f) contraste_corpus:", "sin corpus (None)" if contraste_corpus(mu.ID_HICP) is None else "con corpus")
    print("peticiones:", mu.REGISTRO)
