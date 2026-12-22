"""Medidas específicas de cada variable y lo que añaden al semáforo (PRUEBA, solo lectura).

- EE. UU. (ALFRED): ``alfred.py`` (agente 1).
- Fuera de EE. UU.: ``no_eeuu.py`` (agente 2).

Criterio del semáforo (lo que añade esta capa):

- **rojo**: el dato se ve antes de lo que respalda la fuente de fechas de referencia (ALFRED o la RTD del BCE)
  dentro de la ventana, en más del 1 % de los periodos, salvo que la publicación oficial demuestre que la
  referencia va tarde (diarias del H.15 en 2005-2012: ``alfred.contraste_publicacion_oficial_h15``);
- **ámbar**: valores revisados servidos con fecha antigua (lo «anterior a ALFRED» o la fuga de revisiones medida),
  vintages con cambio de base no marcado, fechas de vintage imposibles, o un exceso de prudencia que deja al agente
  más de 30 días por detrás de la publicación real.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from .variables import POR_ID


def _corto(id_: str) -> str:
    return POR_ID[id_]["alfred_id"] if "alfred_id" in POR_ID[id_] else POR_ID[id_]["corto"]


# --------------------------------------------------------------------------- #
# EE. UU.
# --------------------------------------------------------------------------- #

def eeuu(id_: str) -> dict[str, Any]:
    """Todas las medidas de ALFRED de una variable de EE. UU. y sus motivos de semáforo por ventana."""
    from . import alfred as a
    c = _corto(id_)
    diaria = POR_ID[id_]["frecuencia"] == "diaria"
    r: dict[str, Any] = {"calendario": a.calendario_vintages(c)}
    r["patron"], r["patron_excepciones"] = a.contraste_calendario(c)
    r["cierres"] = a.cierres_gobierno(c)
    r["retraso"] = a.resumen_retraso(c)
    r["decision"] = a.resumen_decision(c)
    r["primera"] = a.contraste_primera(c)
    r["revisiones"] = a.resumen_revisiones(c)
    r["anterior"] = a.anterior_alfred(c)
    r["relleno"], _ = a.relleno_historia(c)
    r["caminos"] = a.contraste_caminos(c, n=12)
    if not diaria:
        r["unidad"] = a.resumen_unidad(c)
        r["casos"] = a.casos_abanico(c)
        r["abanico"] = pd.concat([a.abanico(c, p) for p in r["casos"]], ignore_index=True)
    else:
        r["excepciones"], r["excepciones_detalle"] = a.contraste_excepciones(c)
        if a.hora_publicacion_es_h15(c):
            r["h15_oficial"] = a.contraste_publicacion_oficial_h15(c)
    if c == "INDPRO":
        r["g17"], _ = a.contraste_oficial_g17(c)
    r["corpus"] = a.contraste_corpus(c)
    r["semaforo"] = semaforo_eeuu(id_, r)
    return r


def _fila(df: pd.DataFrame, ventana: str) -> pd.Series | None:
    if df is None or df.empty or "ventana" not in df:
        return None
    f = df[df["ventana"] == ventana]
    return f.iloc[0] if len(f) else None


def semaforo_eeuu(id_: str, r: dict[str, Any]) -> dict[str, tuple[list[str], list[str]]]:
    out = {}
    for v in ("completa", "backtest"):
        rojo, ambar = [], []
        ant = _fila(r["anterior"], v)
        diaria = "excepciones" in r
        if ant is not None and ant["n_arranque_regla_antes"] > 0:
            if diaria:   # dato de mercado sin revisiones: lo anterior a ALFRED es solo fecha sin medir
                ambar.append(f"{int(ant['n_arranque_regla_antes'])} días antes de la primera vintage: fecha por regla, "
                             f"sin medir ({ant['pct_regla_antes']} %)")
            else:
                ambar.append(f"{int(ant['n_arranque_regla_antes'])} periodos anteriores a ALFRED con el valor ya "
                             f"revisado ({ant['pct_regla_antes']} %)")
        dec = _fila(r["decision"], v)
        if not diaria and dec is not None and dec.get("n_antes_que_alfred_real", 0) > 0:
            rojo.append(f"{int(dec['n_antes_que_alfred_real'])} periodos visibles antes que en ALFRED")
        exc = _fila(r.get("excepciones"), v)
        h15 = r.get("h15_oficial")
        alfred_tarde = h15 is not None and h15["veredicto"].iloc[0].startswith("ALFRED va un día por detrás")
        if exc is not None and exc["n_repo_antes_que_alfred"] > 0 and not alfred_tarde:
            pct = 100 * exc["n_repo_antes_que_alfred"] / max(exc["n"], 1)
            (rojo if pct > 1 else ambar).append(
                f"{int(exc['n_repo_antes_que_alfred'])} días visibles antes que en ALFRED ({pct:.1f} %)")
        # si la publicación oficial del H.15 da la razón a la regla, esos días no son fuga (ALFRED cargaba tarde)
        un = _fila(r.get("unidad"), v)
        if un is not None and un["n_cambio_base"] > 0 and not bool(un["marcada_en_catalogo"]):
            ambar.append(f"{int(un['n_cambio_base'])} cambios de base sin marcar en el catálogo")
        out[v] = (rojo, ambar)
    return out


# --------------------------------------------------------------------------- #
# Fuera de EE. UU.
# --------------------------------------------------------------------------- #

def no_eeuu(id_: str) -> dict[str, Any]:
    """Las medidas de ``no_eeuu.py`` de una variable (``resumen``) y sus motivos de semáforo."""
    from . import no_eeuu as n
    r = dict(n.resumen(id_))
    r["metadatos"] = n.metadatos()
    r["metadatos"] = r["metadatos"][r["metadatos"]["serie"] == id_]
    r["corpus"] = n.contraste_corpus(id_)
    r["semaforo"] = semaforo_no_eeuu(id_, r)
    return r


def semaforo_no_eeuu(id_: str, r: dict[str, Any]) -> dict[str, tuple[list[str], list[str]]]:
    """Fuga de revisiones medida con el RTD del BCE (rojo si afecta a más de la mitad de los periodos con más de
    0,2 puntos de media; ámbar si hay), fechas antes de la publicación real (solo con fechas exactas), exceso de
    prudencia de más de 20 días frente a una cota válida y metadatos erróneos del catálogo."""
    out = {"completa": ([], []), "backtest": ([], [])}
    fuga = r.get("fuga_rtd")
    for v in out:
        f = _fila(fuga, v)
        if f is not None and f["pct_distintos_primera"] > 0:
            txt = (f"fuga de revisiones medida (RTD del BCE): {f['pct_distintos_primera']} % de periodos con el valor "
                   f"de hoy, {f['dif_media_abs']:.2f} puntos de media, sesgo {f['sesgo_medio']:+.2f}")
            grave = f["pct_distintos_primera"] >= 50 and f["dif_media_abs"] >= 0.2
            (out[v][0] if grave else out[v][1]).append(txt)
        cli = _fila(r.get("cli"), v)
        if cli is not None and cli["n_fuga_fecha"] > 0:
            out[v][0].append(f"{int(cli['n_fuga_fecha'])} ediciones de la OCDE visibles antes de publicarse")
        pru = r.get("prudencia")
        if pru is not None and len(pru):
            p = pru[pru["ventana"] == v]
            exactas = p[p["exacto"]]
            if len(exactas) and exactas["n_antes_curada"].sum() > 0:
                out[v][0].append(f"{int(exactas['n_antes_curada'].sum())} periodos visibles antes de la nota de prensa")
            cota = p[(p["metodo"] == "mejor_cota") & (p["min_curada"] >= 0)]
            if len(cota) and cota.iloc[0]["mediana_curada"] > 20:
                out[v][1].append(f"exceso de prudencia: {cota.iloc[0]['mediana_curada']:.0f} días de mediana después "
                                 f"de la publicación real")
    met = r.get("metadatos")
    if met is not None and len(met):
        malos = met[met["veredicto"].astype(str).str.contains("err", case=False)]
        for v in out:
            out[v][1].extend(f"catálogo: {c}" for c in malos["comprobacion"])
    return out
