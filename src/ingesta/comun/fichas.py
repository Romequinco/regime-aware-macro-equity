"""Fichas de fuente: ``results/ingesta/<tema>/fichas/<fuente>.json``.

Una ficha resume lo que se sabe (y lo que se ha medido) de una fuente. Es la fila de la tabla de
fuentes del plan de datos.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from ingesta.comun.esquema import FichaFuente
from ingesta.comun.rutas import TEMAS, corpus_dir, resultados_dir


def sin_ruta_local(x, raiz: Path):
    """``x`` con las rutas de dentro de ``raiz`` como ``<corpus>/...``: la ficha se sube y no depende del PC."""
    if isinstance(x, dict):
        return {k: sin_ruta_local(v, raiz) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [sin_ruta_local(v, raiz) for v in x]
    if isinstance(x, (str, Path)):
        for r in {str(raiz), raiz.as_posix()}:
            if str(x).startswith(r) and str(x)[len(r):len(r) + 1] in ("", "/", "\\"):
                return "<corpus>" + str(x)[len(r):].replace("\\", "/")
    return x


def guardar_ficha(ficha: FichaFuente, destino: Path | None = None) -> Path:
    """Escribe la ficha en la carpeta de su tema (atómico: tmp + replace) y devuelve su ruta."""
    carpeta = destino or resultados_dir(ficha.tema) / "fichas"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{ficha.fuente}.json"
    tmp = ruta.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(sin_ruta_local(asdict(ficha), corpus_dir(ficha.tema).parent), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, ruta)
    return ruta


def cargar_fichas(tema: str | None = None, carpeta: Path | None = None) -> list[dict]:
    """Fichas de un tema (o de todos si ``tema`` es None)."""
    if carpeta is not None:
        carpetas = [carpeta]
    else:
        temas = [tema] if tema else list(TEMAS)
        carpetas = [resultados_dir(t) / "fichas" for t in temas]
    return [json.loads(p.read_text(encoding="utf-8")) for c in carpetas if c.exists()
            for p in sorted(c.glob("*.json"))]
