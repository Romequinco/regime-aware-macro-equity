"""Pone el corpus de una pasada hecha en una copia en el sitio del corpus de siempre.

``python -m ingesta.mercados_series cambiar-corpus --nuevo D:/tfm_corpus_pasada_20261224`` solo simula: comprueba y enseña
qué haría. Con ``--ejecutar`` cambia, de una en una, las carpetas del Tema 1 (``PIEZAS``): la que había pasa a
``<actual>_anterior_<corte>`` y la nueva ocupa su sitio. Son cambios de nombre en el mismo disco: no copia ni borra nada.

- Todo lo demás de ``<actual>`` (``datos_agentes``, otros temas) se queda como está, y lo que haya en ``<nuevo>`` de esas
  carpetas no se usa: puede ser más viejo.
- Antes de tocar nada para si la pasada no está en verde, si el corte no es el de ``config/corte.yaml``, si falta una
  carpeta o si en ``<actual>`` hay ficheros que la copia no tiene o que han cambiado después de hacerla. Si esos ficheros no
  hacen falta, ``--dejar-en-la-anterior`` sigue: quedan en la carpeta anterior.
- Si se corta a medias, el diario (``cambio_corpus.json``) dice lo que se estaba haciendo: la misma orden lo termina y
  ``--deshacer --ejecutar`` lo devuelve a como estaba. También deshace un cambio ya terminado.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from ingesta.comun.rutas import env
from ingesta.mercados_series import corte as corte_mod

PIEZAS = ("mercados_series", "sp500_master", "revision_mercados")
DIARIO = "cambio_corpus.json"
MARGEN_S = 2.0            # las copias entre discos redondean la hora de los ficheros
_REINTENTOS = 5


class ErrorCambio(RuntimeError):
    """No se puede cambiar el corpus; el mensaje dice por qué y qué hacer."""


def _mover(origen: Path, destino: Path) -> None:
    destino.parent.mkdir(exist_ok=True)
    for intento in range(_REINTENTOS):
        try:
            os.rename(origen, destino)
            return
        except PermissionError as e:
            if intento == _REINTENTOS - 1:
                raise ErrorCambio(f"otro programa tiene abierto {origen} (¿un notebook, una tool?): ciérralo y repite") from e
            time.sleep(0.2 * (intento + 1))


def _ficheros(raiz: Path) -> dict[str, tuple[int, float]]:
    out = {}
    for carpeta, _, nombres in os.walk(raiz):
        for n in nombres:
            p = Path(carpeta) / n
            s = p.stat()
            out[p.relative_to(raiz).as_posix()] = (s.st_size, s.st_mtime)
    return out


def _corte_de(raiz: Path) -> str | None:
    m = raiz / "mercados_series" / "series" / "curada_manifiesto.json"
    return json.loads(m.read_text(encoding="utf-8")).get("corte_g2") if m.is_file() else None


def en_verde(nuevo: Path, corte: str) -> bool:
    """``comprobar-verde`` de la pasada que hay en ``nuevo``."""
    from ingesta.mercados_series import pasada_definitiva
    antes = os.environ.get("INGESTA_CORPUS_DIR")
    os.environ["INGESTA_CORPUS_DIR"] = str(nuevo)
    try:
        return pasada_definitiva.comprobar_verde(pd.Timestamp(corte)) == 0
    finally:
        os.environ.pop("INGESTA_CORPUS_DIR")
        if antes is not None:
            os.environ["INGESTA_CORPUS_DIR"] = antes


def revisar(actual: Path, nuevo: Path, *, verde: Callable[[Path, str], bool] = en_verde) -> tuple[list[str], list[str]]:
    """``(motivos para no cambiar, ficheros que solo quedarían en la versión anterior)``."""
    if faltan := [p for p in PIEZAS if not (nuevo / p).is_dir()]:
        return [f"en {nuevo} faltan {faltan}: no es una pasada entera"], []
    malos = []
    if actual.stat().st_dev != nuevo.stat().st_dev:
        malos.append("las dos carpetas no están en el mismo disco: copia antes la nueva al disco de la actual")
    corte, previo, config = _corte_de(nuevo), _corte_de(actual), corte_mod.corte_config().date().isoformat()
    if corte is None:
        return [*malos, f"en {nuevo} no hay curada_manifiesto.json"], []
    if corte != config:
        malos.append(f"la pasada es del corte {corte} y config/corte.yaml dice {config}: pon el código de main de esa pasada")
    if previo is not None and corte < previo:
        malos.append(f"la pasada es del corte {corte}, anterior al de {actual} ({previo})")
    if not verde(nuevo, corte):
        malos.append("la pasada no está en verde")
    solo = []
    for p in PIEZAS:
        a, b = _ficheros(actual / p), _ficheros(nuevo / p)
        solo += [f"{p}/{k}: {'no está en la nueva' if k not in b else 'ha cambiado después de hacer la copia'}"
                 for k in sorted(a) if k not in b or a[k][1] > b[k][1] + MARGEN_S]
    return malos, solo


def _leer_diario(actual: Path) -> dict[str, Any] | None:
    f = actual / DIARIO
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None


def _apuntar(actual: Path, d: dict[str, Any]) -> None:
    tmp = actual / f"{DIARIO}.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, actual / DIARIO)


def _avanzar(actual: Path, d: dict[str, Any], registro=print) -> None:
    """Lo que falte del cambio, según dónde está cada carpeta: se puede repetir tras un corte en cualquier punto."""
    nuevo, anterior = Path(d["nuevo"]), Path(d["anterior"])
    for p in PIEZAS:
        if p in d["habia"] and not (anterior / p).exists():
            _mover(actual / p, anterior / p)
        if (nuevo / p).exists():
            if (actual / p).exists():
                raise ErrorCambio(f"{actual / p} ha aparecido a mitad del cambio: míralo antes de seguir")
            _mover(nuevo / p, actual / p)
        registro(f"  {p}: cambiada")
    _apuntar(actual, d | {"estado": "terminado", "fin_utc": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")})


def _retroceder(actual: Path, d: dict[str, Any], registro=print) -> None:
    """Lo contrario de ``_avanzar``, desde cualquier punto. El diario se borra al final."""
    nuevo, anterior = Path(d["nuevo"]), Path(d["anterior"])
    _apuntar(actual, d | {"estado": "deshaciendo"})
    for p in reversed(PIEZAS):
        cambiada = not (nuevo / p).exists()
        if cambiada and (actual / p).exists():
            _mover(actual / p, nuevo / p)
        if (anterior / p).exists():
            _mover(anterior / p, actual / p)
        registro(f"  {p}: como estaba")
    if anterior.is_dir() and not any(anterior.iterdir()):
        anterior.rmdir()
    (actual / DIARIO).unlink()


def cambiar(actual: Path, nuevo: Path | None, *, ejecutar: bool = False, deshacer: bool = False,
            dejar_en_la_anterior: bool = False, verde: Callable[[Path, str], bool] = en_verde, registro=print) -> int:
    d = _leer_diario(actual)
    if deshacer:
        if d is None:
            raise ErrorCambio(f"en {actual} no hay ningún cambio que deshacer")
        registro(f"deshacer: {actual} vuelve a lo de {d['anterior']} y lo cambiado vuelve a {d['nuevo']}")
        if not ejecutar:
            registro("Simulacro: no se ha tocado nada. Añade --ejecutar.")
            return 0
        _retroceder(actual, d, registro)
        return 0
    if d and d["estado"] == "deshaciendo":
        raise ErrorCambio("hay un cambio a medio deshacer: termínalo con --deshacer --ejecutar")
    if d and d["estado"] == "en curso":
        if nuevo is not None and nuevo != Path(d["nuevo"]):
            raise ErrorCambio(f"hay un cambio a medias con {d['nuevo']}: termínalo (repite con esa carpeta) o usa --deshacer")
        registro(f"hay un cambio a medias con {d['nuevo']}: se termina")
        if not ejecutar:
            registro("Simulacro: no se ha tocado nada. Añade --ejecutar.")
            return 0
        _avanzar(actual, d, registro)
        return 0
    if nuevo is None:
        raise ErrorCambio("falta --nuevo <carpeta de la pasada>")
    if not nuevo.is_dir() or not actual.is_dir() or nuevo.resolve() == actual.resolve():
        raise ErrorCambio(f"tienen que ser dos carpetas que existan y distintas: {actual} y {nuevo}")
    malos, solo = revisar(actual, nuevo, verde=verde)
    anterior = actual.with_name(f"{actual.name}_anterior_{_corte_de(actual) or 'sin_corte'}")
    if anterior.exists():
        malos.append(f"{anterior} ya existe: cámbiale el nombre")
    if solo:
        registro(f"{len(solo)} ficheros de {actual} quedarían solo en la versión anterior:")
        for x in solo[:20]:
            registro(f"  {x}")
        if not dejar_en_la_anterior:
            malos.append(f"hay {len(solo)} ficheros que la pasada no tiene; si no hacen falta, añade --dejar-en-la-anterior")
    registro(f"corte: {_corte_de(actual)} -> {_corte_de(nuevo)}")
    for p in PIEZAS:
        registro(f"  {actual / p} -> {anterior / p}" if (actual / p).exists() else f"  {actual / p}: no estaba")
        registro(f"  {nuevo / p} -> {actual / p}")
    registro(f"se quedan como están en {actual}: {sorted(x.name for x in actual.iterdir() if x.name not in (*PIEZAS, DIARIO))}")
    if sobra := sorted(x.name for x in nuevo.iterdir() if x.name not in PIEZAS):
        registro(f"no se usan y se quedan en {nuevo}: {sobra}")
    for m in malos:
        registro(f"NO SE PUEDE: {m}")
    if not ejecutar:
        registro("Simulacro: no se ha tocado nada." + ("" if malos else " Todo listo: añade --ejecutar."))
        return int(bool(malos))
    if malos:
        return 1
    d = {"estado": "en curso", "nuevo": str(nuevo), "anterior": str(anterior), "habia": [p for p in PIEZAS if (actual / p).exists()],
         "corte": _corte_de(nuevo), "corte_anterior": _corte_de(actual),
         "inicio_utc": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")}
    _apuntar(actual, d)
    try:
        _avanzar(actual, d, registro)
    except Exception:
        registro("ha fallado: se deja como estaba")
        _retroceder(actual, d, registro)
        raise
    registro(f"Hecho. La versión anterior está en {anterior}; bórrala cuando no haga falta.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series cambiar-corpus", description=__doc__.split("\n")[0])
    p.add_argument("--nuevo", type=Path, help="corpus con la pasada terminada")
    p.add_argument("--actual", type=Path, default=env("INGESTA_CORPUS_DIR"), help="por defecto, INGESTA_CORPUS_DIR")
    p.add_argument("--ejecutar", action="store_true", help="cambia de verdad (por defecto solo simula)")
    p.add_argument("--deshacer", action="store_true", help="vuelve a la versión anterior")
    p.add_argument("--dejar-en-la-anterior", action="store_true",
                   help="sigue aunque haya ficheros que la pasada no tiene: quedan en la versión anterior")
    a = p.parse_args(argv)
    if not a.actual:
        p.error("falta --actual (o INGESTA_CORPUS_DIR)")
    try:
        return cambiar(Path(a.actual), a.nuevo, ejecutar=a.ejecutar, deshacer=a.deshacer,
                       dejar_en_la_anterior=a.dejar_en_la_anterior)
    except (ErrorCambio, OSError) as e:
        print(f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
