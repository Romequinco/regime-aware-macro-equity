"""Contrato común de la revisión (PRUEBA): columnas, ventanas, corte y caché.

La tabla larga de una variable tiene las mismas columnas que la base del Tema 1 (``ingesta.mercados_series.contrato``)
más ``origen``:

=====================  ======================================================================================
``serie``              id canónico (``fred:PAYEMS``)
``fecha_referencia``   Timestamp: periodo (día 1 del mes o trimestre) o la sesión
``fecha_publicacion``  Timestamp: primera fecha de decisión (16:30 America/New_York) en que el valor es visible
``disponible_utc``     Timestamp UTC o NaT: instante en que se hizo público
``vintage``            str: ``AAAA-MM-DD`` (vintage), ``AAAA-MM`` (edición) o ``unico``
``valor``              float (NaN solo con ``nota``)
``metodo_publicacion`` ``vintage_exacto``, ``calendario``, ``lag_fijo``, ``cierre_mercado``, ``derivada``, ``fichero``
``nota``               str o None
``fuente``             str
``origen``             ``muestra_publica`` o ``corpus_curada``
=====================  ======================================================================================

Cada métrica del examen se calcula dos veces, con las dos ``VENTANAS``, y se comparan.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

COLUMNAS = ["serie", "fecha_referencia", "fecha_publicacion", "disponible_utc", "vintage", "valor",
            "metodo_publicacion", "nota", "fuente", "origen"]

#: corte de la muestra pública: último viernes con cierre completo antes de la descarga (2026-12-21).
#: Con el corpus manda ``ingesta.mercados_series.corte.corte_vigente()``.
CORTE_MUESTRA = pd.Timestamp("2026-12-18")

INICIO_BACKTEST = pd.Timestamp("2007-01-01")


def ventanas(corte: pd.Timestamp = CORTE_MUESTRA) -> dict[str, tuple[pd.Timestamp | None, pd.Timestamp]]:
    """Las dos ventanas: toda la historia y la del backtest (2007 → corte). Se filtra por ``fecha_referencia``."""
    return {"completa": (None, corte), "backtest": (INICIO_BACKTEST, corte)}


def recortar(df: pd.DataFrame, ventana: tuple[pd.Timestamp | None, pd.Timestamp]) -> pd.DataFrame:
    desde, hasta = ventana
    m = df["fecha_referencia"] <= hasta
    if desde is not None:
        m &= df["fecha_referencia"] >= desde
    return df[m]


def carpeta_cache() -> Path:
    """Caché de las descargas públicas, siempre fuera del repositorio."""
    if os.environ.get("REVISION_CACHE"):
        p = Path(os.environ["REVISION_CACHE"])
    elif os.environ.get("INGESTA_CORPUS_DIR"):
        p = Path(os.environ["INGESTA_CORPUS_DIR"]) / "revision_mercados"
    else:
        p = Path.home() / ".cache" / "revision_mercados"
    p.mkdir(parents=True, exist_ok=True)
    return p


def validar(df: pd.DataFrame) -> pd.DataFrame:
    """Comprueba columnas y tipos mínimos; devuelve la tabla ordenada."""
    faltan = [c for c in COLUMNAS if c not in df.columns]
    if faltan:
        raise ValueError(f"faltan columnas: {faltan}")
    for c in ("fecha_referencia", "fecha_publicacion"):
        if not pd.api.types.is_datetime64_any_dtype(df[c]):
            raise TypeError(f"{c} debe ser datetime64")
    columnas = COLUMNAS + [c for c in OPCIONALES if c in df.columns]
    return df[columnas].sort_values(["fecha_referencia", "fecha_publicacion", "vintage"]).reset_index(drop=True)


#: columnas que se conservan si vienen (la base curada las trae; la muestra puede no traerlas)
OPCIONALES = ["unidad", "divisa"]
