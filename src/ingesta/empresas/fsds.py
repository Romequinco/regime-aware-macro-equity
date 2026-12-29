"""Índice de los «Financial Statement Data Sets» de la SEC: una fila por informe con XBRL (10-K, 10-Q...).

Cada trimestre la SEC publica un ZIP con todos los estados financieros. Aquí solo se lee su ``sub.txt`` (con peticiones
parciales: unos cientos de KB en lugar de ~80 MB), que da lo que ``companyfacts`` no tiene:

- ``accepted``: hora oficial de aceptación (Nueva York), para fechar el informe con ``sec_edgar.fecha_publicacion``;
- ``name`` y el prefijo de ``instance`` (casi siempre el ticker): cómo se llamaba la empresa EN ESE informe;
- ``sic``, ``fye``, ``period`` y ``prevrpt`` (1 si otro informe lo corrigió después: no se usa, habla del futuro).

    python -m ingesta.empresas.fsds [--hasta 2026q3]
"""
from __future__ import annotations

import argparse
import io
import re
import struct
import zipfile
import zlib
from collections.abc import Sequence

import pandas as pd
import requests

from ingesta.comun.http import get
from ingesta.comun.rutas import corpus_dir
from ingesta.empresas.sec_edgar import _escribir_atomico

URL = "https://www.sec.gov/files/dera/data/financial-statement-data-sets/{t}.zip"
PRIMERO = "2009q2"
COLUMNAS = ["adsh", "cik", "name", "sic", "former", "changed", "form", "period", "fy", "fp", "filed", "accepted",
            "instance", "aciks", "fye"]
_COLA = 1 << 15
POR_SEGUNDO = 2.0          # con 4 por segundo la SEC contestó «Request Rate Threshold Exceeded»


class LimiteSEC(RuntimeError):
    """La SEC ha contestado 403: hay que parar del todo y esperar (bloquea unos 10 minutos y se alarga si se insiste)."""


def _rango(url: str, rango: str) -> tuple[bytes, int]:
    """Trozo de un fichero remoto y su tamaño total."""
    try:
        r = get(url, headers={"Range": f"bytes={rango}"}, por_segundo=POR_SEGUNDO, timeout=60, reintentos=1)
    except requests.HTTPError as e:
        if "403" in str(e):
            raise LimiteSEC("403 de la SEC: para y espera al menos 10 minutos") from None
        raise
    if r.status_code != 206:
        raise OSError(f"el servidor no admite peticiones parciales: {url}")
    return r.content, int(r.headers["Content-Range"].rsplit("/", 1)[1])


def extraer_remoto(url: str, nombre: str = "sub.txt") -> bytes:
    """Un fichero de un ZIP remoto con dos peticiones: el índice del final y el trozo que ocupa."""
    cola, total = _rango(url, f"-{_COLA}")
    falta = total - len(cola)
    with zipfile.ZipFile(io.BytesIO(cola)) as z:         # sin el principio, zipfile da los sitios restados de ``falta``
        info = z.getinfo(nombre)
    ini = info.header_offset + falta
    trozo, _ = _rango(url, f"{ini}-{min(total, ini + info.compress_size + 1024) - 1}")
    n, m = struct.unpack("<HH", trozo[26:30])
    datos = trozo[30 + n + m:30 + n + m + info.compress_size]
    datos = datos if info.compress_type == zipfile.ZIP_STORED else zlib.decompress(datos, -15)
    if zlib.crc32(datos) != info.CRC:
        raise OSError(f"{url}: {nombre} ha llegado mal")
    return datos


def trimestres(hasta: str, desde: str = PRIMERO) -> list[str]:
    return [f"{p.year}q{p.quarter}" for p in pd.period_range(desde.upper(), hasta.upper(), freq="Q")]


def leer_sub(contenido: bytes) -> pd.DataFrame:
    """``sub.txt`` -> tabla con ``COLUMNAS`` (fechas como tales; ``ticker_instancia``: prefijo de ``instance``)."""
    d = pd.read_csv(io.BytesIO(contenido), sep="\t", dtype=str, encoding="utf-8", encoding_errors="replace",
                    quoting=3, usecols=lambda c: c in COLUMNAS).reindex(columns=COLUMNAS)
    d["cik"] = d["cik"].astype("int64")
    for c in ("period", "filed", "changed"):
        d[c] = pd.to_datetime(d[c], format="%Y%m%d", errors="coerce")
    d["accepted"] = pd.to_datetime(d["accepted"], errors="coerce")
    d["ticker_instancia"] = [prefijo_instancia(x) for x in d["instance"]]
    return d


def prefijo_instancia(nombre: str | None) -> str | None:
    """``aapl-20120929.xml`` -> ``AAPL``. ``None`` si no hay un prefijo de letras."""
    m = re.match(r"^([A-Za-z]{1,8})[-_]?\d{6,8}", nombre or "")
    return m.group(1).upper() if m else None


def descargar_sub(t: str) -> bytes:
    """``sub.txt`` del trimestre ``t`` (caché en ``<corpus>/empresas/sec/fsds``)."""
    ruta = corpus_dir("empresas") / "sec" / "fsds" / f"{t}_sub.txt"
    if ruta.is_file():
        return ruta.read_bytes()
    datos = extraer_remoto(URL.format(t=t))
    _escribir_atomico(ruta, datos)
    return datos


def cargar(hasta: str) -> pd.DataFrame:
    """Índice de todos los trimestres hasta ``hasta``, una fila por informe."""
    d = pd.concat([leer_sub(descargar_sub(t)).assign(trimestre=t) for t in trimestres(hasta)], ignore_index=True)
    return d.drop_duplicates("adsh", keep="first").sort_values(["filed", "adsh"]).reset_index(drop=True)


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--hasta", default="2026q3")
    a = p.parse_args(argv)
    for t in trimestres(a.hasta):
        print(t, f"{len(descargar_sub(t)) / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
