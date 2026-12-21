"""El examen de una variable: todas las medidas genéricas con las dos ventanas, el semáforo y la ficha (PRUEBA)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from . import contrato, datos, generico, graficos
from .variables import POR_ID

RACHA_MINIMA = {"diaria": 10, "semanal": 6, "mensual": 6, "trimestral": 4, "anual": 3}
ICONO = {"verde": "🟢 verde", "ámbar": "🟠 ámbar", "rojo": "🔴 rojo"}


@dataclass
class Examen:
    id: str
    meta: dict
    origen: str
    corte: pd.Timestamp
    tabla: pd.DataFrame
    cobertura: pd.DataFrame
    outliers: pd.DataFrame
    lista_outliers: pd.DataFrame
    retraso: pd.DataFrame
    marcas: pd.DataFrame
    lookahead: pd.DataFrame
    huecos: pd.DataFrame
    nulos: pd.DataFrame
    rachas: pd.DataFrame
    semaforo: dict[str, tuple[str, list[str]]] = field(default_factory=dict)


def examinar(id_: str, tabla: pd.DataFrame | None = None, *, n_fechas: int = 60) -> Examen:
    meta = POR_ID[id_]
    if tabla is None:
        tabla, origen = datos.cargar(id_)
    else:
        origen = tabla["origen"].iloc[0] if len(tabla) else "?"
    corte = datos.corte()
    tabla = tabla[tabla["fecha_publicacion"] <= corte]
    fr = meta["frecuencia"]
    ven = contrato.ventanas(corte)
    r = generico.retraso(tabla, fr)

    cob = generico.doble(generico.cobertura, tabla, fr, corte, corte=corte)
    rev = meta.get("picos_revisados")
    out = generico.doble(lambda d, c, ventana: generico.outliers(d, c, ventana, revisados=rev)[1], tabla, corte,
                         corte=corte)
    ret = generico.doble(lambda rr, ventana: generico.retraso_resumen(rr, ventana), r, corte=corte)
    mar = generico.doble(generico.marcas_resumen, tabla, corte=corte)
    la = generico.lookahead(tabla, id_, fr, corte, n_fechas=n_fechas)
    ex = Examen(
        id=id_, meta=meta, origen=origen, corte=corte, tabla=tabla, cobertura=cob, outliers=out,
        lista_outliers=generico.outliers(tabla, corte, ven["completa"], revisados=rev)[0], retraso=ret, marcas=mar, lookahead=la,
        huecos=generico.huecos(tabla, fr, corte, ven["completa"]),
        nulos=generico.nulos_por_tipo(tabla, corte, ven["completa"]),
        rachas=generico.rachas_planas(tabla, corte, ven["completa"], RACHA_MINIMA.get(fr, 6)),
    )
    for nombre, v in ven.items():
        c = generico.cobertura(tabla, fr, corte, v)
        o = generico.outliers(tabla, corte, v, revisados=rev)[1]
        m = generico.marcas_resumen(tabla, v)
        # «visible antes de que acabe su periodo» se cuenta dentro de la ventana
        tv = contrato.recortar(tabla, v)
        fin = generico.fin_periodo(tv["fecha_referencia"], fr)
        la_v = la.copy()
        k = la_v["comprobacion"].str.startswith("publicación > fin del periodo")
        la_v.loc[k, "fallan"] = int(((tv["fecha_publicacion"] <= fin) & tv["valor"].notna()).sum())
        la_v.loc[k, "comprobadas"] = len(tv)
        ex.semaforo[nombre] = generico.semaforo(c, o, la_v, m)
    return ex


def ajustar_semaforo(ex: Examen, especificos: dict[str, tuple[list[str], list[str]]]) -> Examen:
    """Suma al semáforo genérico lo que encuentra la medida específica (ALFRED o fuera de EE. UU.).

    ``especificos``: por ventana ('completa', 'backtest'), (motivos rojos, motivos ámbar).
    """
    for ventana, (rojos, ambares) in especificos.items():
        _, motivos = ex.semaforo[ventana]
        motivos = list(rojos) + list(ambares) + motivos
        tiene_rojo = bool(rojos) or ex.semaforo[ventana][0] == "rojo"
        color = "rojo" if tiene_rojo else ("ámbar" if motivos else "verde")
        ex.semaforo[ventana] = (color, motivos)
    return ex


def _o(ex: Examen, clave: str, col: str):
    return ex.outliers.loc[clave, col] if clave in ex.outliers.index else 0


def resumen_md(ex: Examen) -> str:
    """Párrafo con las cifras clave de la variable, para mostrar con ``IPython.display.Markdown``."""
    c = ex.cobertura
    la_mal = ex.lookahead[(ex.lookahead["fallan"] > 0)
                          & ~ex.lookahead["comprobacion"].str.startswith("publicación > fin")]
    lineas = [
        f"**Origen:** `{ex.origen}` · **corte:** {ex.corte.date()} · **frecuencia:** {ex.meta['frecuencia']} · "
        f"**publicador:** {ex.meta['publicador']}",
        "",
        "| | historia completa | 2007 → corte |",
        "|---|---|---|",
        f"| Semáforo | {ICONO[ex.semaforo['completa'][0]]} | {ICONO[ex.semaforo['backtest'][0]]} |",
        f"| Motivos | {'; '.join(ex.semaforo['completa'][1]) or '—'} | {'; '.join(ex.semaforo['backtest'][1]) or '—'} |",
        f"| Desde | {c.loc['desde','completa']} | {c.loc['desde','2007–corte']} |",
        f"| Periodos visibles al corte | {c.loc['periodos_visibles','completa']} | {c.loc['periodos_visibles','2007–corte']} |",
        f"| Huecos de calendario | {c.loc['huecos_calendario','completa']} ({c.loc['pct_huecos','completa']} %) | "
        f"{c.loc['huecos_calendario','2007–corte']} ({c.loc['pct_huecos','2007–corte']} %) |",
        f"| Nulos al corte | {c.loc['nulos_vista','completa']} | {c.loc['nulos_vista','2007–corte']} |",
        f"| Vintages | {c.loc['vintages','completa']} | {c.loc['vintages','2007–corte']} |",
        f"| Saltos extremos (z robusto ≥ 6) | {_o(ex, 'outliers', 'completa')} | {_o(ex, 'outliers', '2007–corte')} |",
        f"| … de ellos, picos aislados | {_o(ex, 'picos_aislados', 'completa')} | {_o(ex, 'picos_aislados', '2007–corte')} |",
        f"| Retraso mediano (días) | {ex.retraso.loc['mediana_dias','completa']} | {ex.retraso.loc['mediana_dias','2007–corte']} |",
        "",
        "**Look-ahead:** " + ("todas las comprobaciones dan 0 fallos." if la_mal.empty else
                              "**FALLA** " + "; ".join(f"{r.comprobacion} ({r.fallan})" for r in la_mal.itertuples())),
    ]
    return "\n".join(lineas)


def figura(ex: Examen):
    return graficos.ficha(ex.tabla, ex.meta["frecuencia"], ex.corte, f"{ex.meta['corto']} · {ex.meta['nombre']}")


def tabla_semaforo(examenes: list[Examen]) -> pd.DataFrame:
    """Una fila por variable: semáforo y cifras clave en las dos ventanas."""
    filas = []
    for ex in examenes:
        c = ex.cobertura
        filas.append({
            "variable": ex.meta["corto"], "zona": ex.meta["zona"], "frecuencia": ex.meta["frecuencia"],
            "origen": ex.origen,
            "semáforo (completa)": ICONO[ex.semaforo["completa"][0]],
            "semáforo (2007→)": ICONO[ex.semaforo["backtest"][0]],
            "desde": c.loc["desde", "completa"],
            "% huecos (completa → 2007)": f"{c.loc['pct_huecos','completa']} → {c.loc['pct_huecos','2007–corte']}",
            "retraso mediano días (completa → 2007)":
                f"{ex.retraso.loc['mediana_dias','completa']} → {ex.retraso.loc['mediana_dias','2007–corte']}",
            "look-ahead": "0 fallos" if ex.lookahead[~ex.lookahead["comprobacion"].str.startswith("publicación > fin")]
            ["fallan"].sum() == 0 else "FALLA",
            "motivos (2007→)": "; ".join(ex.semaforo["backtest"][1]) or "—",
        })
    return pd.DataFrame(filas)


def datos_mapa(examenes: list[Examen]) -> dict[str, Any]:
    return {ex.meta["corto"]: (ex.tabla, ex.meta["frecuencia"]) for ex in examenes}
