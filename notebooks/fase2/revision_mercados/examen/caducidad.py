"""Referencias que se quedan viejas: cuándo se bajó cada una, cuándo hay que renovarla y qué queda sin juzgar.

Una copia de ALFRED (o de otra fuente) no puede tener lo publicado desde el día en que se bajó. Por eso:

- ``--descargar`` renueva toda referencia bajada el día del corte o antes (``fijar(corte)``). Si la fuente falla se
  sigue con la que hay y se apunta en ``FALLOS``: nunca se pierde una referencia por no poder renovarla;
- lo publicado desde el día de la referencia no se juzga, pero se CUENTA (``x_fuga_sin_juzgar_n``, por serie) y deja la
  serie en ámbar con el motivo ``REF_VIEJA``.

Las ediciones cerradas (cada edición del archivo del WDI o de French) no cambian y no se renuevan; sí su índice. El examen
en sí (otros procesos, sin red) no fija ningún límite: solo lee.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from .motivos import Motivo
except ImportError:      # ejecutado suelto, como el resto de la carpeta
    from motivos import Motivo  # type: ignore[no-redef]

LIMITE: pd.Timestamp | None = None
FALLOS: dict[str, str] = {}
INMUTABLES = frozenset({"worldbank_archivo_red"})      # subcarpetas de la caché con ediciones cerradas


def fijar(corte: Any) -> None:
    """A partir de aquí, una referencia bajada el día ``corte`` o antes está vieja. ``None``: ninguna."""
    global LIMITE
    LIMITE = None if corte is None else pd.Timestamp(corte).normalize()
    FALLOS.clear()


def dia(cuando: Any) -> pd.Timestamp | None:
    """Día UTC, sin zona."""
    if cuando is None or pd.isna(cuando):
        return None
    t = pd.Timestamp(cuando)
    return (t.tz_convert("UTC").tz_localize(None) if t.tzinfo else t).normalize()


def dia_fichero(f: Path) -> pd.Timestamp:
    return pd.Timestamp(f.stat().st_mtime, unit="s").normalize()


def vieja(cuando: pd.Timestamp | None) -> bool:
    return LIMITE is not None and (cuando is None or cuando <= LIMITE)


def fichero(f: Path, bajar: Callable[[], bytes]) -> None:
    """Baja ``f`` si falta o está viejo. Un fichero nuevo bastante más corto que el guardado no lo sustituye."""
    hay = f.exists()
    if hay and (not vieja(dia_fichero(f)) or str(f) in FALLOS):
        return
    try:
        b = bajar()
        if hay and len(b) < 0.9 * f.stat().st_size:
            raise ValueError(f"lo nuevo ocupa {len(b)} bytes y lo guardado {f.stat().st_size}")
    except Exception as e:  # noqa: BLE001 - se sigue con la referencia que hay
        if not hay:
            raise
        FALLOS[str(f)] = f"{type(e).__name__}: {e}"[:200]
        return
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_bytes(b)
    tmp.replace(f)


def con_cache(destino: Path, sub: str, pedir: Callable[[], bytes], registro: dict[str, int], *,
              solo_cache: bool = False) -> bytes:
    """Contenido de ``destino``; ``pedir`` lo baja y lo guarda si falta, o si está viejo y no es una edición cerrada."""
    hay = destino.exists() and destino.stat().st_size > 0
    if hay and (solo_cache or sub in INMUTABLES or not vieja(dia_fichero(destino)) or str(destino) in FALLOS):
        registro["cache"] += 1
        return destino.read_bytes()
    try:
        return pedir()
    except Exception as e:  # noqa: BLE001 - una referencia vieja vale más que ninguna
        if not hay:
            raise
        FALLOS[str(destino)] = f"{type(e).__name__}: {e}"[:200]
        registro["cache"] += 1
        return destino.read_bytes()


# --- Lo que no se puede juzgar ---------------------------------------------------------------------------
def sin_juzgar(tabla: pd.DataFrame, descargado: pd.Timestamp | None, corte: Any) -> pd.Series:
    """``fecha_referencia`` de los valores publicados hasta ``corte`` desde el día en que se bajó la referencia."""
    pub = pd.to_datetime(tabla["fecha_publicacion"])
    m = tabla["valor"].notna() & (pub <= pd.Timestamp(corte))
    m &= (pub >= descargado) if descargado is not None else False
    return pd.to_datetime(tabla.loc[m, "fecha_referencia"])


def metricas(pendientes: pd.Series, descargado: pd.Timestamp | None, ventana: tuple) -> dict[str, Any]:
    desde, hasta = ventana
    m = pendientes <= hasta
    if desde is not None:
        m &= pendientes >= desde
    return {"x_ref_descargada": descargado.date().isoformat() if descargado is not None else None,
            "x_fuga_sin_juzgar_n": int(m.sum())}


def motivo(m: dict[str, Any]) -> list[Motivo]:
    n = m.get("x_fuga_sin_juzgar_n") or 0
    return [Motivo("REF_VIEJA", "ámbar", f"{n} valores publicados desde que se bajó la referencia "
                                         f"({m['x_ref_descargada']}) quedan sin juzgar: hay que renovarla")] if n else []
