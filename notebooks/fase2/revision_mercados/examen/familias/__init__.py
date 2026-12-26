"""Medidas por familia del examen completo (PRUEBA, solo lectura): una referencia externa por familia.

Cada módulo de esta carpeta cubre una o varias familias de ``universo.FAMILIAS`` y expone la MISMA interfaz, que
``examen.ejecutar`` llama igual para todas:

``FAMILIAS: tuple[int, ...]``
    Familias que cubre el módulo.

``descargar(ids: list[str] | None = None) -> pd.DataFrame``
    Baja (o lee de la caché, ``contrato.carpeta_cache()``, siempre fuera del repo) lo que necesita la muestra pública
    y la referencia. Reanudable e idempotente: lo ya bajado no se vuelve a pedir. Respeta robots.txt, pausa de
    1,5–2,5 s por host, User-Agent genérico (nunca el de ``ingesta.comun.http``). Un 403 o un reto anti-robots se
    DECLARA (estado ``bloqueada``), no se esquiva. Devuelve una fila por id: ``serie, estado, motivo, peticiones,
    segundos`` con ``estado`` en {``ok``, ``pendiente_corpus``, ``bloqueada``, ``sin_api``, ``error``}.

``cargar_muestra(id_: str, corte: pd.Timestamp) -> pd.DataFrame``
    Sin corpus: la tabla de la serie en el contrato de la revisión (``contrato.COLUMNAS`` + ``unidad`` si se sabe),
    fechada con el código del repositorio (``ingesta.mercados_series...``) igual que el pipeline, ``origen =
    'muestra_publica'`` y solo lo publicado hasta ``corte``. Si no se puede (licencia, Yahoo, fuente bloqueada, sin
    descargar), lanza ``Pendiente(motivo)``.

``referencia(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp) -> Referencia``
    Contraste con la referencia externa de la familia (ALFRED, RTD del BCE, calendario oficial, notas de prensa,
    ediciones de la OCDE, Wayback Machine...). ``tabla`` es lo que se examina (la curada con corpus o la muestra).
    Las métricas van por ventana (``'completa'`` y ``'backtest'``, ``contrato.ventanas(corte)``) con los nombres
    estándar de ``METRICAS`` (las que no apliquen, se omiten) y otras propias con prefijo ``x_``. Nunca valores de la
    serie en ``metricas`` ni en ``detalle`` (van a ``resultados/``, que se versiona): solo recuentos, fechas, %,
    días y tamaños relativos. Los valores para dibujar (abanicos) van en ``valores``, que se guarda en la caché.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..motivos import Motivo


class Pendiente(Exception):
    """La serie no se puede examinar sin el corpus (el mensaje es el motivo, para la tabla)."""


#: métricas estándar de la referencia (por ventana). Unidades entre corchetes.
METRICAS = {
    "ref_fuente": "referencia usada (ALFRED, RTD del BCE, H.15 oficial, ediciones de la OCDE, Wayback...) [texto]",
    "ref_periodos": "periodos (o días) comparados con la referencia [n]",
    "ref_n_antes": "periodos visibles ANTES de lo que respalda la referencia (look-ahead de fecha) [n]",
    "ref_pct_antes": "lo mismo en % de ref_periodos [%]",
    "ref_va_tarde_n": "de ref_n_antes, los que la publicación oficial demuestra que es la REFERENCIA la que va tarde [n]",
    "retraso_real_mediana_dias": "días del fin del periodo a la publicación real según la referencia [días]",
    "retraso_regla_mediana_dias": "días del fin del periodo a la fecha que pone el repo [días]",
    "prudencia_mediana_dias": "fecha del repo − publicación real (positivo = el agente lo ve más tarde) [días]",
    "rev_n": "periodos con revisión medible (primera publicación y valor al corte en la referencia) [n]",
    "rev_pct_revisados": "% de periodos cuyo valor al corte difiere de su primera publicación [%]",
    "rev_tam_mediana": "mediana de |revisión| en desviaciones robustas de la variación del periodo [sd]",
    "rev_tam_p90": "percentil 90 de |revisión| en las mismas unidades [sd]",
    "fuga_n": "periodos en que se pudo medir la fuga de valor [n]",
    "fuga_pct": "% de periodos en que el valor que sirve el repo en su fecha ≠ el que la referencia tenía entonces [%]",
    "fuga_tam_mediana": "mediana de |diferencia| en desviaciones robustas de la variación [sd]",
    "fuga_sesgo": "media de la diferencia con signo, mismas unidades [sd]",
    "anterior_ref_n": "periodos anteriores a la primera vintage de la referencia [n]",
    "anterior_ref_pct": "lo mismo en % de los periodos visibles [%]",
}


@dataclass
class Referencia:
    metricas: dict[str, dict] = field(default_factory=lambda: {"completa": {}, "backtest": {}})
    motivos: dict[str, list[Motivo]] = field(default_factory=lambda: {"completa": [], "backtest": []})
    #: tablas pequeñas sin valores (se guardan en resultados/familia_<n>_<clave>.csv, con la columna ``serie``)
    detalle: dict[str, pd.DataFrame] = field(default_factory=dict)
    #: valores para dibujar (abanicos de vintages...), se guardan en la caché, NUNCA en resultados/
    valores: dict[str, pd.DataFrame] = field(default_factory=dict)
