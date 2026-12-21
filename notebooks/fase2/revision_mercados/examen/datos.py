"""De dónde lee el examen: la base curada del corpus si está; si no, la muestra pública (PRUEBA, solo lectura)."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from . import contrato
from .variables import POR_ID


def ruta_curada() -> Path | None:
    """``<corpus>/mercados_series/series/base_curada.parquet`` si existe; si no, None."""
    corpus = os.environ.get("INGESTA_CORPUS_DIR")
    if not corpus:
        return None
    p = Path(corpus) / "mercados_series" / "series" / "base_curada.parquet"
    return p if p.is_file() else None


def hay_corpus() -> bool:
    return ruta_curada() is not None


def corte() -> pd.Timestamp:
    """Corte vigente del Tema 1 con el corpus; el de la muestra sin él."""
    if hay_corpus():
        from ingesta.mercados_series import corte as corte_mod
        return pd.Timestamp(corte_mod.corte_vigente())
    return contrato.CORTE_MUESTRA


def leer_curada(id_: str) -> pd.DataFrame:
    """Filas de la base curada de una serie, en el contrato de la revisión (solo lectura)."""
    import pyarrow.parquet as pq
    t = pq.read_table(ruta_curada(), filters=[("serie", "=", id_)]).to_pandas()
    for c in ("fecha_referencia", "fecha_publicacion"):
        t[c] = pd.to_datetime(t[c])
    t["disponible_utc"] = pd.to_datetime(t["disponible_utc"], utc=True)
    t["origen"] = "corpus_curada"
    return contrato.validar(t)


def leer_muestra(id_: str) -> pd.DataFrame:
    """Muestra pública: ALFRED (EE. UU.) o Eurostat/OCDE (fuera de EE. UU.)."""
    origen = POR_ID[id_]["origen_muestra"]
    if origen == "alfred":
        from . import muestra_eeuu
        return muestra_eeuu.cargar(id_)
    from . import muestra_no_eeuu
    return muestra_no_eeuu.cargar(id_)


def cargar(id_: str) -> tuple[pd.DataFrame, str]:
    """La tabla que se examina y su origen (``corpus_curada`` o ``muestra_publica``)."""
    if hay_corpus():
        return leer_curada(id_), "corpus_curada"
    return leer_muestra(id_), "muestra_publica"
