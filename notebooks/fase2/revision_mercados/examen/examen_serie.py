"""El examen genérico de UNA serie a escala (PRUEBA): las medidas de ``generico`` con las dos ventanas y sus motivos.

Es ``ficha.examinar`` del boceto generalizado a las 413 series: misma medida, mismos umbrales, pero

- sin ``variables.POR_ID`` (los metadatos salen de ``universo.meta``);
- la revisión de la variación, vectorizada (``revision_variacion``: un ``merge_asof`` en vez de una vista por
  publicación; mismo resultado que ``generico.revision_variacion``);
- menos fechas al azar en el contraste con ``get_serie`` (12 más Lehman, la COVID y el corte) y ninguna repetida;
- los picos de la COVID (2020-03 → 2020-12) y los ``picos_revisados`` no cuentan;
- en las diarias, «visible antes de que acabe su periodo» es solo ANTES del día (el mismo día a la hora de decisión
  es lo que dice el contrato: un cierre de las 16:00 se decide a las 16:30);
- en las diarias, los picos del último o primer hábil del mes (efecto fin de mes de los tipos a un día) no cuentan;
- en las diarias, un pico aislado cuenta como motivo desde |z| ≥ 15 (``Z_PICO_DIARIA``);
- «parada» se mide contra la cadencia real de publicación de los últimos 6 años (ediciones anuales);
- los nulos al corte que la fuente marca con su nota ('.', retiradas, ediciones, borrados) no cuentan (R8);
- una diaria «escalonada» (menos del 10 % de los hábiles: solo guarda los cambios, como los tipos oficiales del BCE)
  no tiene huecos ni se da por parada;
- en las diarias de fuera de EE. UU., el calendario esperado (hábiles de EE. UU.) no es el suyo: el umbral de huecos
  sube (ámbar > 6 %, rojo > 20 %).

``examinar`` devuelve las métricas por ventana (sin valores), los motivos, y tablas pequeñas para el notebook.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from . import contrato, generico
from .motivos import Motivo

COVID = (pd.Timestamp("2020-03-01"), pd.Timestamp("2020-12-31"))
#: en las diarias de mercado los picos de |z| 6-15 que se deshacen son casi siempre reales (tensiones de tesorería,
#: volatilidad): cuentan como motivo desde |z| ≥ 15; todos salen en examen_picos.csv para revisarlos a mano
Z_PICO_DIARIA = 15

#: picos ya revisados a mano en el boceto (movimientos reales)
PICOS_REVISADOS = {
    "fred:GDPC1": {"2020-04-01": "COVID"},
    "deriv:PIB_EA_VINTAGES": {"2020-04-01": "COVID"},
}


def _picos_revisados_csv() -> None:
    """Revisión uno a uno de los picos (2026-12-23, ``picos_revisados.csv``, sin valores): los reales y los
    indeterminados anteriores a 2007 que se mantienen dejan de contar; los errores se corrigen en la curada
    (``curada.ERRORES_DATO``); los que hay que investigar siguen contando."""
    from pathlib import Path
    f = Path(__file__).with_name("picos_revisados.csv")
    if not f.exists():
        return
    t = pd.read_csv(f)
    for r in t[t["accion"] == "mantener"].itertuples():
        PICOS_REVISADOS.setdefault(r.serie, {})[r.fecha] = f"{r.veredicto}: {str(r.evidencia)[:80]}"


_picos_revisados_csv()

PERIODO_DIAS = {"diaria": 1, "semanal": 7, "mensual": 30.4, "trimestral": 91.3, "anual": 365.25}
ESPERADOS_ANIO = {"diaria": 252, "semanal": 52, "mensual": 12, "trimestral": 4, "anual": 1}
RACHA_MINIMA = {"diaria": 10, "semanal": 6, "mensual": 6, "trimestral": 4, "anual": 3}


@dataclass
class ExamenSerie:
    metricas: dict[str, dict[str, Any]] = field(default_factory=dict)       # por ventana
    motivos: dict[str, list[Motivo]] = field(default_factory=dict)           # por ventana
    cobertura_anual: pd.DataFrame | None = None                              # anio, pct
    huecos: pd.DataFrame | None = None                                       # desde, hasta, periodos
    nulos: pd.DataFrame | None = None                                        # tipo, en_filas, en_vista_al_corte
    picos: pd.DataFrame | None = None                                        # fecha_referencia, z, tipo
    revision: pd.DataFrame | None = None                                     # fecha_referencia, revision_sd (sin valores)


# --------------------------------------------------------------------------- #
# Medidas vectorizadas
# --------------------------------------------------------------------------- #

def revision_variacion(df: pd.DataFrame, corte: pd.Timestamp) -> tuple[pd.DataFrame, str]:
    """Como ``generico.revision_variacion`` (variación de hoy − variación en su primera publicación), vectorizada.

    La variación de la primera publicación se calcula con el periodo anterior tal como se veía ese día (``merge_asof``
    por periodo anterior y ``fecha_publicacion <= `` la de la primera publicación).
    """
    vis = df[df["fecha_publicacion"] <= corte].dropna(subset=["valor"])
    vista = generico.vista_asof(vis, corte)
    if len(vista) < 3:
        return pd.DataFrame(columns=["fecha_referencia", "var_primera", "var_corte", "revision"]), ""
    _, como = generico.transformar(vista)
    log = como == "log-diferencia"
    x = vista.set_index("fecha_referencia")["valor"].astype(float)
    var_corte = (100 * np.log(x / x.shift()) if log else x.diff()).dropna()
    previo = pd.Series(x.index[:-1], index=x.index[1:])
    p = generico.primeras(vis)[["fecha_referencia", "fecha_publicacion", "valor"]].copy()
    p["fr_prev"] = p["fecha_referencia"].map(previo)
    p = p.dropna(subset=["fr_prev"]).sort_values("fecha_publicacion")
    filas = vis[["fecha_referencia", "fecha_publicacion", "vintage", "valor"]].sort_values(
        ["fecha_publicacion", "vintage"]).rename(columns={"fecha_referencia": "fr_prev", "fecha_publicacion": "pub_prev",
                                                          "valor": "val_prev"})
    p["fr_prev"] = pd.to_datetime(p["fr_prev"]).astype(filas["fr_prev"].dtype)
    m = pd.merge_asof(p, filas[["fr_prev", "pub_prev", "val_prev"]], left_on="fecha_publicacion", right_on="pub_prev",
                      by="fr_prev", direction="backward").dropna(subset=["val_prev"])
    a, b = m["valor"].to_numpy(float), m["val_prev"].to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        var_primera = 100 * np.log(a / b) if log else a - b
    prim = pd.Series(var_primera, index=pd.DatetimeIndex(m["fecha_referencia"]))
    out = pd.DataFrame({"var_primera": prim, "var_corte": var_corte}).dropna()
    out["revision"] = out["var_corte"] - out["var_primera"]
    return out.rename_axis("fecha_referencia").reset_index(), ("puntos de % de variación" if log
                                                               else "unidades de la serie")


def _sd_robusta(x: pd.Series) -> float:
    x = x.dropna()
    if x.empty:
        return np.nan
    s = 1.4826 * float((x - x.median()).abs().median())
    return s if s > 0 else float(x.std() or np.nan)


def cobertura_anual(vista: pd.DataFrame, frecuencia: str) -> pd.DataFrame:
    """% de periodos esperados con valor en la vista al corte, por año (para el mapa de cobertura; sin valores)."""
    v = vista.dropna(subset=["valor"])
    if v.empty:
        return pd.DataFrame(columns=["anio", "pct"])
    n = v.groupby(v["fecha_referencia"].dt.year).size()
    esp = ESPERADOS_ANIO.get(frecuencia, 12)
    return pd.DataFrame({"anio": n.index.astype(int), "pct": np.minimum(100.0, 100.0 * n.to_numpy() / esp).round(1)})


def _lookahead(tabla: pd.DataFrame, id_: str, frecuencia: str, corte: pd.Timestamp, n_fechas: int) -> pd.DataFrame:
    try:
        return generico.lookahead(tabla, id_, frecuencia, corte, n_fechas=n_fechas)
    except Exception as e:  # noqa: BLE001 — un fallo de la comprobación es un resultado, no un error del examen
        return pd.DataFrame([("get_serie responde sin error", 1, 1, f"{type(e).__name__}: {e}"[:200])],
                            columns=["comprobacion", "comprobadas", "fallan", "detalle"])


# --------------------------------------------------------------------------- #
# El examen
# --------------------------------------------------------------------------- #

#: previsiones del FOMC: van en su tabla aparte, con la fecha de cada reunión
PREVISIONES = {"fred:FEDTARMD", "fred:PCECTPIMD", "fred:UNRATEMD"}


@lru_cache(maxsize=1)
def sesiones_bolsa() -> pd.DatetimeIndex | None:
    from . import datos
    if not datos.hay_corpus():
        return None
    return pd.DatetimeIndex(sorted(datos.leer_curada("yf:^GSPC")["fecha_referencia"].unique()))


def examinar(id_: str, tabla: pd.DataFrame, meta: dict, corte: pd.Timestamp, *, n_fechas: int = 12) -> ExamenSerie:
    fr = str(meta.get("frecuencia") or "mensual")
    zona = str(meta.get("zona") or "")
    tabla = tabla[tabla["fecha_publicacion"] <= corte]
    ven = contrato.ventanas(corte)
    generico.SESIONES = sesiones_bolsa() if id_.startswith("yf:") or id_ == "deriv:VOLREAL21_GSPC" else None
    rev_manual = PICOS_REVISADOS.get(id_, {})
    ex = ExamenSerie()
    vista = generico.vista_asof(tabla, corte)
    r = generico.retraso(tabla, fr)
    la = _lookahead(tabla, id_, fr, corte, n_fechas)
    if id_ in PREVISIONES:   # una previsión se publica antes del año previsto: la fecha la mide la referencia (ALFRED)
        la = la[la["comprobacion"] != "publicación ≥ fecha de referencia"]
    la_fallos = la[~la["comprobacion"].str.startswith("publicación > fin del periodo") & (la["fallan"] > 0)]
    try:
        rv, rv_unidad = revision_variacion(tabla, corte)
    except Exception:  # noqa: BLE001
        rv, rv_unidad = pd.DataFrame(columns=["fecha_referencia", "revision"]), ""
    sd = _sd_robusta(rv["var_corte"]) if len(rv) else np.nan
    if len(rv):
        rv["revision_sd"] = rv["revision"] / sd if sd and sd > 0 else np.nan
        ex.revision = rv[["fecha_referencia", "revision_sd"]]
    rachas = generico.rachas_planas(tabla, corte, ven["completa"], RACHA_MINIMA.get(fr, 6))
    ultima_pub = tabla["fecha_publicacion"].max() if len(tabla) else pd.NaT
    pubs = pd.Series(sorted(tabla.loc[tabla["fecha_publicacion"] >= corte - pd.DateOffset(years=6),
                                      "fecha_publicacion"].unique()))
    cadencia = float(pubs.diff().dt.days.median()) if len(pubs) > 2 else 0.0

    for nombre, v in ven.items():
        c = generico.cobertura(tabla, fr, corte, v)
        lista, o = generico.outliers(tabla, corte, v, revisados=rev_manual)
        if len(lista):
            es_pico = lista["tipo"].str.startswith("pico aislado")
            covid = lista["fecha_referencia"].between(*COVID)
            if fr == "diaria" and ":YC." not in id_:   # fin de mes de los tipos a un día: real (no en las curvas)
                d = pd.to_datetime(lista["fecha_referencia"])
                covid = covid | ((d + pd.offsets.BMonthEnd(0) - d).dt.days <= 1) | (d.dt.day <= 1)
            # |z| enorme = escala robusta ~0 (serie casi constante o redondeo): no es un pico de verdad
            fuerte = (lista["z"].abs() >= (Z_PICO_DIARIA if fr == "diaria" else 6)) & (lista["z"].abs() < 1e4)
            n_picos = int((es_pico & ~covid & fuerte).sum())
            if nombre == "completa":
                ex.picos = lista.loc[es_pico, ["fecha_referencia", "z"]].assign(covid=covid[es_pico].to_numpy())
        else:
            n_picos = 0
        rr = generico.retraso_resumen(r, v)
        mar = generico.marcas_resumen(tabla, v)
        tv = contrato.recortar(tabla, v)
        fin = generico.fin_periodo(tv["fecha_referencia"], fr)
        antes_fin = (tv["fecha_publicacion"] < fin) if fr == "diaria" else (tv["fecha_publicacion"] <= fin)
        n_antes_fin = int((antes_fin & tv["valor"].notna()).sum())
        rvv = contrato.recortar(rv, v) if len(rv) else rv
        tol = 1e-6 * max(1.0, float(np.nanmedian(np.abs(rvv["var_corte"]))) if len(rvv) else 1.0)
        m = {
            "desde": c.get("desde"), "hasta": c.get("hasta"), "periodos_visibles": c.get("periodos_visibles", 0),
            "periodos_esperados": c.get("periodos_esperados"), "huecos_calendario": c.get("huecos_calendario"),
            "pct_huecos": c.get("pct_huecos"), "nulos_vista": c.get("nulos_vista"),
            "pct_nulos_vista": c.get("pct_nulos_vista"), "filas": c.get("filas"), "filas_nulas": c.get("filas_nulas"),
            "vintages": c.get("vintages"),
            "transformacion": o.get("transformacion"), "saltos_extremos": o.get("outliers", 0),
            "picos_aislados": n_picos, "z_max": o.get("z_max"),
            "retraso_mediana_dias": rr.get("mediana_dias"), "retraso_p90_dias": rr.get("p90_dias"),
            "retraso_max_dias": rr.get("max_dias"), "periodos_en_bloque": rr.get("periodos_en_bloque"),
            "la_comprobaciones": int(la.loc[~la["comprobacion"].str.startswith("publicación > fin"), "comprobadas"].sum()),
            "la_fallos": int(la_fallos["fallan"].sum()),
            "la_detalle": "; ".join(f"{x.comprobacion} ({x.fallan})" for x in la_fallos.itertuples()),
            "la_antes_fin_periodo": n_antes_fin,
            "racha_plana_max": int(rachas["periodos"].max()) if len(rachas) else 0,
            "rev_tabla_n": int(len(rvv)),
            "rev_tabla_pct_revisados": round(100 * float((rvv["revision"].abs() > tol).mean()), 2) if len(rvv) else None,
            "rev_tabla_tam_mediana": round(float(rvv["revision_sd"].abs().median()), 4)
            if len(rvv) and "revision_sd" in rvv else None,
            "rev_tabla_unidad": rv_unidad,
            "retraso_mediana_dias_todos": rr.get("mediana_dias_todos"), "retraso_max_dias_todos": rr.get("max_dias_todos"),
            "ediciones_raras": "; ".join(generico.ediciones_raras(tabla, v)),
            "ultima_publicacion": ultima_pub.date() if pd.notna(ultima_pub) else None,
            # serie escalonada: solo guarda los cambios (tipos oficiales); huecos y «parada» no aplican
            "cadencia_publicacion_dias": cadencia,
            "escalonada": bool(fr == "diaria" and (c.get("periodos_esperados") or 0) > 0
                               and c.get("periodos_visibles", 0) < 0.1 * c["periodos_esperados"]),
        }
        for k, val in mar.items():
            m["pct_" + k.replace(" ", "_").replace("metodo_", "metodo_")] = val
        ex.metricas[nombre] = m
        # nulos al corte que la FUENTE marca con su nota ('.' de FRED, años retirados por ALFRED, edición del WDI que ya
        # no da el año, borrado del RTD): son lo que publicó la fuente, no un defecto del dato (revisión externa R8)
        nv = contrato.recortar(vista, v)
        nv = nv[nv["valor"].isna()]
        m["pct_nulos_con_nota_fuente"] = round(100 * float(nv["nota"].map(generico.tipo_nulo).str.startswith(
            ("hueco de la fuente", "retirado", "otro:")).mean()), 1) if len(nv) else None
        ex.motivos[nombre] = motivos_genericos(m, la_fallos, fr, zona, corte, v)

    ex.cobertura_anual = cobertura_anual(vista, fr)
    h = generico.huecos(tabla, fr, corte, ven["completa"])
    ex.huecos = h.head(3)
    ex.nulos = generico.nulos_por_tipo(tabla, corte, ven["completa"])
    return ex


def motivos_genericos(m: dict, la_fallos: pd.DataFrame, fr: str, zona: str, corte: pd.Timestamp,
                      ventana: tuple) -> list[Motivo]:
    """Los motivos del semáforo genérico del boceto (``generico.semaforo``), con código."""
    out: list[Motivo] = []
    if len(la_fallos):
        out.append(Motivo("LA_INVARIANTE", "rojo", "; ".join(f"{x.comprobacion} ({x.fallan})"
                                                             for x in la_fallos.itertuples())))
    n_fin, filas = m["la_antes_fin_periodo"], m.get("filas") or 0
    if n_fin:
        out.append(Motivo("LA_FIN_PERIODO", "rojo" if n_fin > 0.01 * max(filas, 1) else "ámbar",
                          f"{n_fin} filas visibles antes de que acabe su periodo"))
    ambar_h, rojo_h = (6, 20) if fr == "diaria" and zona != "US" else (1, 5)
    for k, cod, nombre in (("pct_huecos", "HUECOS", "huecos de calendario"),
                           ("pct_nulos_vista", "NULOS", "nulos al corte")):
        if cod == "HUECOS" and m.get("escalonada"):
            continue
        if cod == "NULOS" and (m.get("pct_nulos_con_nota_fuente") or 0) >= 95:
            continue
        x = m.get(k) or 0
        if x > rojo_h:
            out.append(Motivo(cod, "rojo", f"{nombre} {x} %"))
        elif x > ambar_h:
            out.append(Motivo(cod, "ámbar", f"{nombre} {x} %"))
    if m.get("picos_aislados"):
        out.append(Motivo("PICO_AISLADO", "ámbar", f"{m['picos_aislados']} picos aislados (salto que se deshace)"))
    if m.get("ediciones_raras"):
        out.append(Motivo("EDICION_RARA", "ámbar", f"ediciones que no se parecen a la anterior: {m['ediciones_raras']}"))
    if (m.get("pct_nota_posible_fuga_de_revisiones") or 0) > 5:
        out.append(Motivo("NOTA_FUGA", "ámbar", f"posible fuga de revisiones en el "
                                                f"{m['pct_nota_posible_fuga_de_revisiones']} % de las filas"))
    if (m.get("pct_nota_fecha_no_medible") or 0) > 5:
        out.append(Motivo("NOTA_NO_MEDIBLE", "ámbar", f"fecha no medible en el {m['pct_nota_fecha_no_medible']} % "
                                                      "de las filas"))
    ult = m.get("ultima_publicacion")
    if ult is not None and not m.get("escalonada"):
        dias = (corte - pd.Timestamp(ult)).days
        umbral = max(45, 2 * PERIODO_DIAS.get(fr, 30) + (m.get("retraso_mediana_dias") or 0) + 30,
                     1.5 * (m.get("cadencia_publicacion_dias") or 0) + 30)   # ediciones anuales (CBO, Goyal-Welch)
        if dias > umbral:
            out.append(Motivo("ESTANCADA", "ámbar", f"sin publicaciones nuevas desde {ult} ({dias} días antes del "
                                                    f"corte; umbral {umbral:.0f})"))
    return out
