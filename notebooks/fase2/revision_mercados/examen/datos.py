"""De dónde lee el examen: la base curada del corpus si está; si no, la muestra pública (PRUEBA, solo lectura)."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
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
    proy = ruta_curada().with_name("proyecciones.parquet")
    if t.empty and proy.exists():   # las previsiones de la Fed van en su tabla aparte
        t = pq.read_table(proy, filters=[("serie", "=", id_)]).to_pandas()
    for c in ("fecha_referencia", "fecha_publicacion"):
        t[c] = pd.to_datetime(t[c])
    t["disponible_utc"] = pd.to_datetime(t["disponible_utc"], utc=True)
    t["origen"] = "corpus_curada"
    return contrato.validar(t)


def valores_de_la_fuente(tabla: pd.DataFrame, base: pd.DataFrame, plan: dict | None = None,
                         errores: dict | None = None) -> pd.DataFrame:
    """``tabla`` (curada) con el valor de la fuente SOLO donde la curada lo cambia a propósito y lo declara: la unidad
    única entre vintages (``escalas_por_vintage`` de ``preprocesado.yaml``) y los errores de dato de un día
    (``curada.ERRORES_DATO``). La unidad se deshace dividiendo el valor CURADO por su factor (así una fuga en esas
    series se sigue viendo); los días con error toman el de ``base`` (la base de trabajo, sin curar), por periodo y
    vintage. Las sesiones completadas con el fichero de Cboe (``correcciones.NOTA_CBOE``) no están en Yahoo y no entran
    en la comparación. Las fechas no cambian. Cualquier otra diferencia con la fuente se queda, para que el examen la vea."""
    from ingesta.mercados_series import curada, preprocesado
    plan = preprocesado.cargar_plan() if plan is None else plan
    errores = curada.ERRORES_DATO if errores is None else errores
    if "nota" in tabla:
        tabla = tabla[~tabla["nota"].astype(str).str.contains("cierre oficial de Cboe", regex=False)]
    serie, vintage = tabla["serie"].astype(str), tabla["vintage"].astype(str)
    factor = curada.escalas_vintage(serie.to_numpy(), vintage.to_numpy(), plan)
    out = tabla.copy()
    out["valor"] = np.where(factor != 1.0, out["valor"].to_numpy(float) / factor, out["valor"].to_numpy(float))
    error = np.array([f"{f:%Y-%m-%d}" in errores.get(s, {}) for s, f in zip(serie, tabla["fecha_referencia"])], dtype=bool)
    if not error.any():
        return out
    clave = lambda d: pd.MultiIndex.from_arrays(  # noqa: E731
        [d["serie"].astype(str), pd.to_datetime(d["fecha_referencia"]), d["vintage"].astype(str)])
    fuente = pd.Series(base["valor"].to_numpy(float), index=clave(base))
    out.loc[error, "valor"] = fuente.reindex(clave(tabla[error])).to_numpy()
    return out


def leer_base(id_: str) -> pd.DataFrame:
    """Filas de la base de trabajo (sin curar) de una serie."""
    import pyarrow.parquet as pq
    return pq.read_table(ruta_curada().with_name("base_series.parquet"), filters=[("serie", "=", id_)],
                         columns=["serie", "fecha_referencia", "vintage", "valor"]).to_pandas()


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
