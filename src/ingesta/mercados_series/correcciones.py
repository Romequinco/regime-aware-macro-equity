"""Correcciones de la auditoría variable a variable (2026-12-24) sobre la base curada.

Se aplican al final de ``curada.construir``, sobre las filas ya fechadas, y están todas declaradas en
``config/correcciones_auditoria.yaml`` (serie, qué y por qué). Ninguna inventa un valor ni adelanta una fecha a antes
de su publicación real:

- ``ediciones_descartadas``: una edición errónea de la fuente (historia desplazada, incompleta o en otra escala) no se
  ve en el tramo indicado: sigue visible el valor de la edición anterior. Lo que la edición siguiente ya no corrige se
  ve desde la siguiente (su cambio era bueno y no se pierde).
- ``retiradas_que_vuelven``: un año que una edición deja vacío y otra posterior devuelve no se da por retirado.
- ``filas_quitadas``: un dato en un día en que el mercado estaba cerrado.
- ``no_antes_del_siguiente_dato``: la fecha de publicación no puede ser anterior al siguiente día con dato (festivos
  largos de Japón y Australia que la regla de días hábiles no descuenta).
- ``no_despues_que_los_posteriores``: un mes no puede verse más tarde que otro posterior del mismo fichero.
- ``sesiones_de_cboe``: sesiones que Yahoo no trae y el autor del índice sí publica (fichero oficial, en el corpus).
  Con ``manda_cboe``, además, el valor de Cboe sustituye al de Yahoo donde difieren; la fecha no cambia.
- ``anotar``: el valor no se cambia (no hay otro mejor) y la fila lleva la nota.
"""
from __future__ import annotations

import fnmatch
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from ingesta.comun.rutas import corpus_dir
from ingesta.mercados_series.contrato import COLUMNAS_SERIES, UTC, primera_decision_vec

TEMA = "mercados_series"
RUTA_CORRECCIONES = Path(__file__).parent / "config" / "correcciones_auditoria.yaml"
NOTA_SIGUIENTE_EDICION = "la edición {v} se descarta ({motivo}): valor visible desde la edición siguiente"
NOTA_CBOE = "sesión que Yahoo no trae: cierre oficial de Cboe ({fichero})"
NOTA_MANDA_CBOE = "valor oficial de Cboe ({fichero}); Yahoo daba {v:.2f}"
TOLERANCIA_CBOE = 0.0101   # los dos redondean a dos decimales
NOTA_FESTIVO = "festivo largo local: visible desde el siguiente día con dato, no antes"
NOTA_MISMO_FICHERO = "visible desde la edición que ya trae meses posteriores"
CLAVE_ORDEN = ["serie", "fecha_referencia", "fecha_publicacion", "vintage"]

__all__ = ["RUTA_CORRECCIONES", "cargar", "aplicar", "descartar_ediciones"]


@lru_cache(maxsize=1)
def _cargar() -> dict[str, Any]:
    return yaml.safe_load(RUTA_CORRECCIONES.read_text(encoding="utf-8")) or {}


def cargar() -> dict[str, Any]:
    return _cargar()


def _con_nota(nota: Any, extra: str) -> str:
    return extra if not isinstance(nota, str) or not nota else f"{nota}; {extra}"


def _anotar(t: pd.DataFrame, m: np.ndarray, extra: str) -> None:
    if m.any():
        t.loc[m, "nota"] = [_con_nota(n, extra) for n in t.loc[m, "nota"]]


def _entre(ref: pd.Series, e: dict[str, Any]) -> np.ndarray:
    m = np.ones(len(ref), dtype=bool)
    if e.get("desde"):
        m &= (ref >= pd.Timestamp(str(e["desde"]))).to_numpy()
    if e.get("hasta"):
        m &= (ref <= pd.Timestamp(str(e["hasta"]))).to_numpy()
    return m


def descartar_ediciones(t: pd.DataFrame, reglas: list[dict[str, Any]]) -> tuple[pd.DataFrame, dict[str, int]]:
    """Quita de ``t`` las filas de cada edición descartada (``serie``, ``ediciones`` o ``antes_de_edicion``, y el tramo
    ``desde``/``hasta`` de ``fecha_referencia``). Si la edición siguiente de la serie no trae fila de ese periodo (no
    cambió el valor), la fila se conserva con la fecha y la edición de la siguiente."""
    fuera = np.zeros(len(t), dtype=bool)
    t = t.reset_index(drop=True)
    serie, vint = t["serie"].astype(str), t["vintage"].astype(str)
    n: dict[str, int] = {}
    for r in reglas:
        g = np.flatnonzero((serie == r["serie"]).to_numpy())
        if not len(g):
            continue
        v, ref = vint.iloc[g], t["fecha_referencia"].iloc[g]
        if r.get("antes_de_edicion"):   # toda la historia de ediciones anteriores significa otra cosa: fuera entera
            m = (v < str(r["antes_de_edicion"])).to_numpy() & _entre(ref, r)
            fuera[g[m]] = True
            n[r["serie"]] = n.get(r["serie"], 0) + int(m.sum())
            continue
        malas = {str(x) for x in r["ediciones"]}
        for ed in sorted(malas):
            m = (v == ed).to_numpy() & _entre(ref, r)
            n[r["serie"]] = n.get(r["serie"], 0) + int(m.sum())
            sig = sorted(x for x in set(v) if x > ed and x not in malas)
            if not sig:
                fuera[g[m]] = True
                continue
            con_sig = set(ref[(v == sig[0]).to_numpy()])
            fecha = t["fecha_publicacion"].iloc[g[(v == sig[0]).to_numpy()]].min()
            for ix in g[m]:
                if t.at[ix, "fecha_referencia"] in con_sig:
                    fuera[ix] = True
                    continue
                t.at[ix, "fecha_publicacion"] = max(fecha, t.at[ix, "fecha_publicacion"])
                t.at[ix, "disponible_utc"] = pd.NaT
                t.at[ix, "vintage"] = sig[0]
                t.at[ix, "nota"] = _con_nota(t.at[ix, "nota"], NOTA_SIGUIENTE_EDICION.format(v=ed, motivo=r["motivo"]))
    return t[~fuera].reset_index(drop=True), n


def _retiradas_que_vuelven(t: pd.DataFrame, patrones: list[str]) -> tuple[pd.DataFrame, int]:
    ids = [s for s in t["serie"].astype(str).unique() if any(fnmatch.fnmatch(s, p) for p in patrones)]
    m = t["serie"].astype(str).isin(ids).to_numpy()
    g = t[m].sort_values(CLAVE_ORDEN, kind="mergesort")
    con = g["valor"].notna()
    ultimo = g["fecha_publicacion"].where(con).groupby([g["serie"].astype(str), g["fecha_referencia"]]).transform("max")
    quitar = g.index[~con & (ultimo > g["fecha_publicacion"])]
    return t.drop(index=quitar).reset_index(drop=True), len(quitar)


def _fechas_festivos(t: pd.DataFrame, ids: list[str]) -> int:
    n = 0
    for sid in ids:
        g = t[(t["serie"].astype(str) == sid).to_numpy()]
        if g.empty:
            continue
        refs = np.sort(g["fecha_referencia"].unique())
        sig = dict(zip(refs[:-1], refs[1:], strict=True))
        minimo = pd.to_datetime(g["fecha_referencia"].map(sig))
        m = (minimo.notna() & (g["fecha_publicacion"] < minimo)).to_numpy()
        ix = g.index[m]
        t.loc[ix, "fecha_publicacion"] = minimo[m].to_numpy()
        t.loc[ix, "disponible_utc"] = pd.NaT
        _anotar(t, t.index.isin(ix), NOTA_FESTIVO)
        n += len(ix)
    return n


def _fechas_mismo_fichero(t: pd.DataFrame, patrones: list[str]) -> int:
    n = 0
    serie = t["serie"].astype(str)
    for sid in [s for s in serie.unique() if any(fnmatch.fnmatch(s, p) for p in patrones)]:
        g = t[(serie == sid).to_numpy()].sort_values(["fecha_referencia", "fecha_publicacion", "vintage"], kind="mergesort")
        primera = g.drop_duplicates("fecha_referencia", keep="first")
        tope = primera["fecha_publicacion"][::-1].cummin()[::-1]
        ix = primera.index[(primera["fecha_publicacion"] > tope).to_numpy()]
        t.loc[ix, "fecha_publicacion"] = tope.loc[ix]
        t.loc[ix, "disponible_utc"] = pd.NaT
        _anotar(t, t.index.isin(ix), NOTA_MISMO_FICHERO)
        n += len(ix)
    return n


def _cierres_cboe(ruta: Path, columna: str) -> pd.Series:
    c = pd.read_csv(ruta)
    c = pd.Series(pd.to_numeric(c[columna], errors="coerce").to_numpy(), index=pd.to_datetime(c["DATE"])).dropna()
    return c[~c.index.duplicated(keep="last")]


def _manda_cboe(t: pd.DataFrame, reglas: dict[str, dict[str, Any]], carpeta: Path | None) -> dict[str, int]:
    """Pone en ``t`` el valor de Cboe donde Yahoo difiere, con nota. Ni fechas ni filas cambian."""
    out = {}
    for sid, r in reglas.items():
        ruta = (carpeta or corpus_dir(TEMA) / "crudo" / "cboe") / r["fichero"]
        if not r.get("manda_cboe") or not ruta.exists():
            continue
        oficial = t["fecha_referencia"].map(_cierres_cboe(ruta, r["columna"]))
        m = ((t["serie"].astype(str) == sid) & ((oficial - t["valor"]).abs() > TOLERANCIA_CBOE)).to_numpy()
        t.loc[m, "nota"] = [_con_nota(n, NOTA_MANDA_CBOE.format(fichero=r["fichero"], v=v))
                            for n, v in zip(t.loc[m, "nota"], t.loc[m, "valor"], strict=True)]
        t.loc[m, "valor"] = oficial[m]
        out[sid] = int(m.sum())
    return out


def _sesiones_cboe(t: pd.DataFrame, reglas: dict[str, dict[str, str]], carpeta: Path | None) -> pd.DataFrame:
    """Filas nuevas: sesiones con ``^GSPC`` en la curada y sin la serie, con el cierre del fichero oficial."""
    serie = t["serie"].astype(str)
    nuevas = []
    for sid, r in reglas.items():
        ruta = (carpeta or corpus_dir(TEMA) / "crudo" / "cboe") / r["fichero"]
        g = t[(serie == sid).to_numpy()]
        cal = t.loc[(serie == "yf:^GSPC").to_numpy(), "fecha_referencia"]
        if g.empty or cal.empty or not ruta.exists():
            continue
        c = _cierres_cboe(ruta, r["columna"])
        falta = [d for d in sorted(set(cal) - set(g["fecha_referencia"]))
                 if d in c.index and g["fecha_referencia"].min() < d]
        if not falta:
            continue
        ref = pd.DatetimeIndex(falta)
        disp = pd.Series((ref + pd.Timedelta(hours=16, minutes=45)).tz_localize("America/New_York").tz_convert("UTC"))
        f = pd.DataFrame({k: g.iloc[-1][k] for k in COLUMNAS_SERIES}, index=range(len(falta)))
        f["fecha_referencia"], f["valor"] = ref, c.reindex(ref).to_numpy(float)
        f["disponible_utc"] = disp.astype(UTC)
        f["fecha_publicacion"] = primera_decision_vec(disp).to_numpy()
        f["nota"] = NOTA_CBOE.format(fichero=r["fichero"])
        if r.get("no_antes_de"):   # índice reconstruido: tampoco estas sesiones se veían antes de su lanzamiento
            tope = pd.Timestamp(str(r["no_antes_de"]))
            m = f["fecha_publicacion"] < tope
            f.loc[m, "fecha_publicacion"], f.loc[m, "disponible_utc"] = tope, pd.NaT
        nuevas.append(f)
    return pd.concat(nuevas, ignore_index=True) if nuevas else t.iloc[:0].copy()


def aplicar(final: pd.DataFrame, reglas: dict[str, Any] | None = None, *,
            carpeta_cboe: Path | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """``(filas corregidas, recuento por corrección)``. Función pura salvo la lectura de los ficheros de Cboe."""
    reglas = cargar() if reglas is None else reglas
    info: dict[str, Any] = {}
    t = final.reset_index(drop=True).copy()
    for c in ("serie", "vintage", "nota"):
        t[c] = t[c].astype(object)
    t, info["ediciones_descartadas"] = descartar_ediciones(t, reglas.get("ediciones_descartadas") or [])
    t, info["retiradas_que_vuelven"] = _retiradas_que_vuelven(t, reglas.get("retiradas_que_vuelven") or [])
    serie = t["serie"].astype(str)
    m = np.zeros(len(t), dtype=bool)
    for sid, dias in (reglas.get("filas_quitadas") or {}).items():
        m |= (serie == sid).to_numpy() & t["fecha_referencia"].isin(pd.to_datetime([str(d) for d in dias])).to_numpy()
    info["filas_quitadas"] = int(m.sum())
    t = t[~m].reset_index(drop=True)
    info["no_antes_del_siguiente_dato"] = _fechas_festivos(t, reglas.get("no_antes_del_siguiente_dato") or [])
    info["no_despues_que_los_posteriores"] = _fechas_mismo_fichero(
        t, reglas.get("no_despues_que_los_posteriores") or [])
    info["manda_cboe"] = _manda_cboe(t, reglas.get("sesiones_de_cboe") or {}, carpeta_cboe)
    nuevas = _sesiones_cboe(t, reglas.get("sesiones_de_cboe") or {}, carpeta_cboe)
    info["sesiones_de_cboe"] = {str(k): int(v) for k, v in nuevas["serie"].astype(str).value_counts().items()}
    if len(nuevas):
        t = pd.concat([t, nuevas], ignore_index=True)
    serie, n = t["serie"].astype(str), 0
    for r in reglas.get("anotar") or []:
        m = (serie.isin(r["series"]) if r.get("series") else serie.str.startswith(r["prefijo"])).to_numpy()
        m &= t["fecha_referencia"].isin(pd.to_datetime([str(d) for d in r["dias"]])).to_numpy()
        _anotar(t, m, str(r["nota"]))
        n += int(m.sum())
    info["anotar"] = n
    return t, info
