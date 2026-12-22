"""Contrato de las tablas de resultados del examen completo y dónde se guardan (PRUEBA).

**Sin valores** (se versionan): ``notebooks/fase2/revision_mercados/resultados/`` (o ``REVISION_RESULTADOS``):

=================================  ===================================================================================
``examen_series.csv``              una fila por serie y ventana (``completa`` | ``backtest``): metadatos, estado,
                                   medidas genéricas, medidas de la referencia de su familia y semáforo
``examen_motivos.csv``             una fila por motivo del semáforo (serie, ventana, código, gravedad, texto, conocido,
                                   limitación)
``examen_cobertura_anual.csv``     serie, año, % de periodos esperados con valor al corte (el mapa de cobertura)
``examen_huecos.csv``              los 3 huecos más largos de cada serie (historia completa)
``examen_nulos.csv``               nulos por tipo de cada serie
``examen_picos.csv``               picos aislados (fecha y z; ningún valor)
``revisiones.parquet`` (caché)   revisión de la variación de cada periodo en desviaciones robustas (50 MB: va a la caché)
``examen_precios.csv``             una fila por ticker (los 1.494) con sus métricas y semáforo
``examen_precios_<agregado>.csv``  agregados de precios (cobertura por mercado y clase, saltos, supervivencia...)
``familia_<n>_<clave>.csv``        tablas de detalle de cada familia (sin valores)
``examen_descargas.csv``           estado de la descarga de cada serie (ok, pendiente_corpus, bloqueada, ...)
``examen_hallazgos.csv``           los hallazgos E01…En (gravedad, qué pasa, opciones, recomendación)
``examen_ejecucion.csv``           origen, corte, fecha, recuentos y tiempos de la ejecución
=================================  ===================================================================================

**Con valores** (nunca en el repo): ``<REVISION_CACHE>/examen/<origen>/``: ``tablas/<slug>.parquet`` (la tabla del
contrato de cada serie examinada, para las fichas), ``miniaturas.parquet`` (vista al corte de cada serie, como mucho
400 puntos), ``abanicos.parquet`` (vintages de PAYEMS, GDPC1 y PIB_EA) y ``picos.parquet`` (los alrededores de cada
pico aislado). El notebook los lee de ahí y, en modo «público», solo pinta los de licencia publicable.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd

from . import contrato

CARPETA = Path(__file__).resolve().parents[1] / "resultados"


def carpeta() -> Path:
    p = Path(os.environ.get("REVISION_RESULTADOS") or CARPETA)
    p.mkdir(parents=True, exist_ok=True)
    return p


def carpeta_valores(origen: str) -> Path:
    p = contrato.carpeta_cache() / "examen" / origen
    (p / "tablas").mkdir(parents=True, exist_ok=True)
    return p


def slug(id_: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", id_)[:120]


def escribir(nombre: str, df: pd.DataFrame) -> Path:
    """Escritura atómica de una tabla de resultados (CSV, UTF-8)."""
    f = carpeta() / nombre
    tmp = f.with_suffix(".tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(f)
    return f


def leer(nombre: str) -> pd.DataFrame:
    f = carpeta() / nombre
    return pd.read_csv(f) if f.exists() else pd.DataFrame()


def modo() -> str:
    """``publico`` (por defecto: solo se pintan valores de licencia publicable) o ``completo`` (en el PC, no se sube)."""
    m = os.environ.get("REVISION_MODO", "publico").strip().lower()
    return "completo" if m == "completo" else "publico"
