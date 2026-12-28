"""Familia 6 · académicas: Ken French, Shiller, Goyal-Welch y OFR (PRUEBA de revisión, solo lectura).

**Muestra** (``cargar_muestra``): los ficheros públicos de HOY, bajados con la red propia de esta revisión (``_get``:
User-Agent genérico, ``robots.txt``, pausa aleatoria de 1,5–2,5 s por host) y guardados en la caché con la MISMA
estructura que el crudo del pipeline (``<caché>/academicas/crudo/<fuente>/<AAAAMMDD>_<fichero>`` + ``.meta.json`` con
``Last-Modified``). Se fechan con el código del repositorio: ``fuentes.academicos.tabla_academicos`` (una sola edición,
la de hoy: todos sus periodos con la regla de ``config/lags.yaml``) y encima la capa de la CURADA,
``preprocesado.fechas_curadas`` con la asignación del repositorio (``asignar_series``: reglas conservadoras de
``preprocesado.yaml`` —``FF_MENSUAL``, ``GW_ANUAL``, ``SHILLER_*``, ``OFR_FSI``— y ``publicado_desde`` de
``reconstruidas.externas``). Sin la copia de ``data/raw`` ni las ediciones archivadas del corpus.

**Referencia** (``referencia``): las ediciones ANTIGUAS de los mismos ficheros, para MEDIR la fuga de valor que L9
solo declara (el repositorio sirve el valor de hoy con fecha antigua):

- **Ken French**: el archivo oficial de la propia Data Library
  (``Data_Library/f-f_factors_archive.html``): la actualización de agosto (septiembre en 2009, 2010 y 2026) de
  ``F-F_Research_Data_Factors`` (tres factores y RF, MENSUAL) de cada año desde 2005, en CSV o TXT. Solo hay
  archivo de ese fichero: sirve para ``ff:F3M.Mkt-RF`` y, como PROXY declarado (``x_proxy``), para las diarias
  ``ff:F3D.*`` (misma base CRSP, mismo calendario de edición). Los cinco factores, el momentum y las industrias no
  tienen edición antigua alcanzable → ``REF_NO_MEDIBLE``. Fecha de la edición: el ``Last-Modified`` del fichero
  archivado solo si cae a 0–75 días del fin del mes de su cabecera CRSP (las de 2005-2022 se subieron juntas el
  2022-12-08: fecha no medida); si no, para la fuga se toma fin del mes CRSP + 60 días (aproximación, documentada).
- **Shiller**: el ``ie_data.xls`` que sigue en ``www.econ.yale.edu/~shiller/data/`` (edición anterior a la mudanza a
  shillerdata.com; ``Last-Modified`` 2023-10-17).
- **Goyal-Welch**: sin edición antigua alcanzable. La web de Goyal enlaza las de 2008 (datos hasta 2005) y la de
  GWZ (hasta 2021) en Google Drive, pero su ``robots.txt`` veta ``/uc`` y ``drive.usercontent.google.com`` entero
  (las descargas): no se bajan → ``REF_NO_MEDIBLE``.
- **OFR**: con el User-Agent genérico de esta revisión, ``fsi.csv`` responde 200 y ``robots.txt`` lo permite (el
  pipeline, con su User-Agent identificable, recibió 403: L12). Se usa como muestra; si el coordinador decide tratarla
  como bloqueada, basta ``OFR_BLOQUEADA = True`` (sus 5 series quedan ``Pendiente``). Sin ediciones antiguas
  alcanzables → ``REF_NO_MEDIBLE``.
- **Wayback Machine** (``web.archive.org``): desde esta sesión la conexión se corta («connection reset»): se declara
  ``bloqueada`` y no se reintenta. Con ella habría hasta una captura por año de los cinco zip de French, de Shiller
  desde 2000 y de la OFR desde 2019 (registro del saneado, P15).

Medidas (por ventana, por ``fecha_referencia`` del periodo): para cada periodo, la edición antigua MÁS TEMPRANA
cuya fecha es posterior a la fecha de la regla del repositorio (lo que un agente veía cerca de esa fecha) frente al
fichero de hoy, redondeados a la precisión del más grueso: ``fuga_pct`` (% distintos), ``fuga_tam_mediana``
(mediana de |hoy − antes| de los distintos) y ``fuga_sesgo`` (media con signo de todos los comparados), en
desviaciones robustas (1,4826 · MAD) de la variación de hoy (``generico.transformar``). Fechas: por edición con fecha
medida, su último periodo cerrado; ``retraso_real`` = edición − fin del periodo, ``prudencia`` = fecha del
repositorio − edición, y ``ref_n_antes`` = periodos que la edición AÚN no tenía y el repositorio ya daba visibles.

La red NO usa ``ingesta.comun.http`` (su User-Agent lleva el nombre del proyecto). Un 403, un reto o un corte se
DECLARA (``bloqueada``) y no se esquiva. CLI: ``python -m examen.familias.academicas [descargar|probar] [ids...]``.
"""
from __future__ import annotations

import hashlib
import io
import json
import random
import re
import sys
import time
import urllib.robotparser
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import numpy as np
import pandas as pd
import requests

from .. import caducidad, contrato, generico
from .. import universo as uni
from ..motivos import Motivo
from . import Pendiente, Referencia

FAMILIAS = (6,)

DESCRIPCION = {6: (
    "**Académicas (36: Ken French 13, Goyal-Welch 12, Shiller 6, OFR 5).** El pipeline guarda cada fichero "
    "como edición y fecha la primera con una regla (French fin de mes + 45 días, Shiller M+2, Goyal-Welch agosto de "
    "t+1, OFR 5 días), endurecida en la curada (`preprocesado.yaml`: French anual antes de 2005-09, Goyal-Welch 13 "
    "meses...); sin vintages propias anteriores al archivo, el valor es el de hoy (L9). La muestra baja los ficheros "
    "de hoy y los fecha con ese mismo código. **Referencia:** ediciones antiguas oficiales (archivo anual de factores "
    "de French desde 2005; el `ie_data.xls` de 2023 que sigue en Yale) frente a la de hoy: `fuga_pct`, tamaño y sesgo "
    "en desviaciones robustas, y la fecha de la regla frente a la de la edición. La Wayback Machine no es alcanzable "
    "desde aquí y Google Drive veta las descargas: Goyal-Welch, OFR y los ficheros de French sin archivo quedan sin "
    "medir (`REF_NO_MEDIBLE`)."
)}

USER_AGENT = "revision-datos-publicos/0.1 (python-requests)"
PAUSA_S = (1.5, 2.5)
ORIGEN = "muestra_publica"

FRENCH_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/"
FRENCH_ARCHIVO = FRENCH_BASE + "Data_Library/f-f_factors_archive.html"
URL_SHILLER_YALE = "http://www.econ.yale.edu/~shiller/data/ie_data.xls"
URL_WAYBACK_ROBOTS = "https://web.archive.org/robots.txt"
#: descargas de Google Drive que enlaza la web de Goyal (vetadas por robots.txt: se comprueba, no se baja)
GW_DRIVE = {"gw2008_hasta_2005": "https://drive.google.com/uc?export=download&id=1T0pCslc2vxMDt7EFGI0MJ6mndeQvObBT",
            "gwz2024_hasta_2021": "https://drive.google.com/uc?export=download&id=166AbyiYLq60JpZX7yYo8RRGggFktLeKP"}

#: la OFR respondió 403 al pipeline (L12) y 200 a esta revisión; True la trata como bloqueada (no se pide)
OFR_BLOQUEADA = True
MOTIVO_OFR = "OFR: 403 al User-Agent del pipeline (L12); tratada como bloqueada por decisión del examen"

#: serie diaria de French → columna del fichero mensual archivado que sirve de proxy
PROXY_F3M = {"ff:F3D.Mkt-RF": "Mkt-RF", "ff:F3D.SMB": "SMB", "ff:F3D.HML": "HML", "ff:F3D.RF": "RF"}

#: umbrales del semáforo de esta familia
FUGA_ROJA_PCT, FUGA_ROJA_TAM = 50.0, 0.25
PRUDENCIA_AMBAR_DIAS = 30

_ultima: dict[str, float] = {}
_robots: dict[str, urllib.robotparser.RobotFileParser | str] = {}
REGISTRO: dict[str, int] = {"red": 0, "cache": 0}


# --------------------------------------------------------------------------- #
# Red y caché
# --------------------------------------------------------------------------- #

class Bloqueada(Exception):
    """El host o el fichero no se puede pedir (robots.txt, 403, reto, conexión cortada): se declara."""


def carpeta(*partes: str) -> Path:
    p = contrato.carpeta_cache() / "academicas"
    for x in partes:
        p = p / x
    p.mkdir(parents=True, exist_ok=True)
    return p


def _esperar(host: str) -> None:
    falta = _ultima.get(host, 0.0) + random.uniform(*PAUSA_S) - time.monotonic()
    if falta > 0:
        time.sleep(falta)


def _peticion(url: str, *, metodo: str = "GET", timeout: int = 120) -> requests.Response:
    host = urlparse(url).netloc
    _esperar(host)
    try:
        r = requests.request(metodo, url, timeout=timeout, allow_redirects=True,
                             headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
    except requests.ConnectionError as e:
        raise Bloqueada(f"{host}: conexión cortada ({type(e).__name__}); no se reintenta") from e
    finally:
        _ultima[host] = time.monotonic()
    REGISTRO["red"] += 1
    return r


def _estado_hosts() -> dict[str, str]:
    f = carpeta() / "hosts_bloqueados.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _bloquear_host(host: str, motivo: str) -> None:
    d = _estado_hosts()
    d[host] = motivo
    (carpeta() / "hosts_bloqueados.json").write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def robots_permite(url: str) -> bool:
    """``robots.txt`` del host (caché en disco); un host que no responde queda bloqueado (``Bloqueada``)."""
    u = urlparse(url)
    host = u.netloc
    if host in _estado_hosts():
        raise Bloqueada(_estado_hosts()[host])
    if host not in _robots:
        f = carpeta("robots") / f"{host}.txt"
        if not f.exists():
            try:
                r = _peticion(f"{u.scheme}://{host}/robots.txt", timeout=40)
            except Bloqueada as e:
                _bloquear_host(host, str(e))
                raise
            f.write_text(r.text if r.status_code == 200 else "", encoding="utf-8")
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(f.read_text(encoding="utf-8").splitlines())
        _robots[host] = rp
    rp = _robots[host]
    return rp.can_fetch(USER_AGENT, url) and rp.can_fetch("*", url)


def _descargar_fichero(url: str, destino: Path, *, extra_meta: dict | None = None) -> dict[str, Any]:
    """Baja ``url`` a ``destino`` con su ``.meta.json`` (estilo del crudo del pipeline). Idempotente."""
    ruta_meta = destino.with_name(destino.name + ".meta.json")
    if destino.exists() and ruta_meta.exists():
        REGISTRO["cache"] += 1
        return json.loads(ruta_meta.read_text(encoding="utf-8"))
    if not robots_permite(url):
        raise Bloqueada(f"robots.txt de {urlparse(url).netloc} no permite {urlparse(url).path}")
    r = _peticion(url)
    if r.status_code in (401, 403, 429) or (r.status_code == 200 and "html" in r.headers.get("Content-Type", "")
                                              and not url.endswith(".html")):
        raise Bloqueada(f"{urlparse(url).netloc}: HTTP {r.status_code} "
                        f"({r.headers.get('Content-Type', '')}); posible bloqueo o reto, no se esquiva")
    r.raise_for_status()
    meta = {"url": url, "url_final": r.url, "descargado_utc": pd.Timestamp.now(tz="UTC").isoformat(),
            "estado": r.status_code, "bytes": len(r.content), "sha256": hashlib.sha256(r.content).hexdigest(),
            "cabeceras": {k: r.headers[k] for k in ("Last-Modified", "ETag", "Content-Type", "Content-Length", "Date")
                          if k in r.headers}, "user_agent": USER_AGENT} | (extra_meta or {})
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    tmp.write_bytes(r.content)
    tmp.replace(destino)
    ruta_meta.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return meta


# --------------------------------------------------------------------------- #
# Catálogo y ficheros de hoy (estructura del crudo del pipeline)
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=1)
def _catalogo() -> dict[str, dict]:
    from ingesta.mercados_series import catalogo as cat_mod
    return cat_mod.cargar_catalogo()


def _entrada(id_: str) -> dict[str, Any]:
    e = _catalogo().get(id_)
    if e is None:
        raise KeyError(f"{id_}: no está en catalogo_series.yaml")
    return e


def _fichero_de(id_: str) -> tuple[str, str, str, str | None]:
    """``(fuente, clave del fichero, columna, hoja)`` con ``fuentes.academicos.localizar``."""
    from ingesta.mercados_series.fuentes import academicos as ac
    e = _entrada(id_)
    clave, col, hoja = ac.localizar(e)
    return e["fuente"], clave, col, hoja


def _raiz_crudo() -> Path:
    return carpeta("crudo")


def _hoy_existente(fuente: str, clave: str) -> Path | None:
    from ingesta.mercados_series.fuentes import academicos as ac
    nombre = ac.FICHEROS[fuente][clave][0]
    hechos = sorted((_raiz_crudo() / fuente).glob(f"[0-9]*_{nombre}"))
    hechos = [p for p in hechos if not p.name.endswith(".meta.json") and p.with_name(p.name + ".meta.json").exists()]
    return hechos[-1] if hechos else None


def descargar_hoy(fuente: str, clave: str) -> dict[str, Any]:
    """Fichero de hoy de ``(fuente, clave)`` en ``<caché>/academicas/crudo/<fuente>/<AAAAMMDD>_<nombre>``."""
    from ingesta.mercados_series.fuentes import academicos as ac
    p = _hoy_existente(fuente, clave)
    if p is not None and not caducidad.vieja(pd.Timestamp(p.name[:8])):
        REGISTRO["cache"] += 1
        return json.loads(p.with_name(p.name + ".meta.json").read_text(encoding="utf-8"))
    nombre, url = ac.FICHEROS[fuente][clave]
    hoy = pd.Timestamp.now(tz="America/New_York").strftime("%Y%m%d")
    try:
        return _descargar_fichero(url, _raiz_crudo() / fuente / f"{hoy}_{nombre}", extra_meta={"fuente": fuente,
                                                                                                "clave": clave})
    except Exception as e:  # noqa: BLE001 - se sigue con el que hay
        if p is None:
            raise
        caducidad.FALLOS[str(p)] = f"{type(e).__name__}: {e}"[:200]
        return json.loads(p.with_name(p.name + ".meta.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Ediciones antiguas (referencia)
# --------------------------------------------------------------------------- #

def _french_archivo_enlaces() -> list[dict[str, str]]:
    """Enlaces del archivo oficial de factores de French: una fila por año (CSV si hay; si no, TXT)."""
    destino = carpeta("ref", "ken_french") / "f-f_factors_archive.html"
    if not destino.exists():
        _descargar_fichero(FRENCH_ARCHIVO, destino)
    elif robots_permite(FRENCH_ARCHIVO):      # cada año trae una edición más

        def bajar() -> bytes:
            r = _peticion(FRENCH_ARCHIVO)
            r.raise_for_status()
            return r.content
        caducidad.fichero(destino, bajar)
    html = destino.read_text(encoding="latin-1")
    filas: dict[str, dict[str, str]] = {}
    for href in re.findall(r'href="(Historical_Archives/[^"]+)"', html):
        m = re.match(r"Historical_Archives/(\d{2}) (\d{4}) Update/ftp/F-F_Research_Data_Factors_(CSV|TXT)\.zip", href)
        if not m:
            continue
        mes, anio, fmt = m.groups()
        f = filas.get(anio)
        if f is None or (fmt == "CSV" and f["formato"] == "TXT"):
            filas[anio] = {"anio": anio, "mes": mes, "formato": fmt,
                           "url": urljoin(FRENCH_ARCHIVO, quote(href, safe="/"))}
    return [filas[a] for a in sorted(filas)]


def descargar_referencias(fuente: str) -> list[dict[str, Any]]:
    """Baja las ediciones antiguas de ``fuente`` (idempotente). Devuelve una fila por intento."""
    out: list[dict[str, Any]] = []
    if fuente == "ken_french":
        for e in _french_archivo_enlaces():
            nombre = f"{e['anio']}-{e['mes']}_F-F_Research_Data_Factors_{e['formato']}.zip"
            try:
                m = _descargar_fichero(e["url"], carpeta("ref", "ken_french") / nombre,
                                       extra_meta={"etiqueta": f"{e['anio']}-{e['mes']}", "formato": e["formato"]})
                out.append({"fichero": nombre, "estado": "ok", "motivo": m["url"]})
            except Bloqueada as x:
                out.append({"fichero": nombre, "estado": "bloqueada", "motivo": str(x)})
            except requests.HTTPError as x:
                out.append({"fichero": nombre, "estado": "error", "motivo": str(x)[:200]})
    elif fuente == "shiller":
        try:
            _descargar_fichero(URL_SHILLER_YALE, carpeta("ref", "shiller") / "yale_ie_data.xls",
                               extra_meta={"etiqueta": "yale"})
            out.append({"fichero": "yale_ie_data.xls", "estado": "ok", "motivo": URL_SHILLER_YALE})
        except (Bloqueada, requests.HTTPError) as x:
            out.append({"fichero": "yale_ie_data.xls", "estado": "bloqueada", "motivo": str(x)[:200]})
    elif fuente == "goyal_welch":
        for k, url in GW_DRIVE.items():
            try:
                permite = robots_permite(url)
            except Bloqueada as x:
                permite, motivo = False, str(x)
            else:
                motivo = "robots.txt de drive.google.com veta /uc (descargas): no se baja"
            out.append({"fichero": k, "estado": "ok" if permite else "bloqueada", "motivo": motivo})
            if permite:   # no debería ocurrir; si cambia el robots.txt, se deja escrito para revisarlo
                out[-1]["motivo"] = "robots.txt lo permite ahora: falta el lector (revisar)"
    # Wayback Machine: una sola comprobación (si el host no responde se declara bloqueado y no se reintenta)
    try:
        robots_permite(URL_WAYBACK_ROBOTS.replace("/robots.txt", "/web/"))
        out.append({"fichero": "wayback", "estado": "sin_api",
                    "motivo": "web.archive.org responde, pero esta revisión no lee sus capturas (no hizo falta)"})
    except Bloqueada as x:
        out.append({"fichero": "wayback", "estado": "bloqueada", "motivo": str(x)})
    return out


_FILA_TXT = re.compile(r"^\s*(\d{6})\s+(-?\d+\.\d+(?:\s+-?\d+\.\d+)*)\s*$")


def leer_french_txt(datos: bytes) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Primer bloque (mensual) de un ``F-F_Research_Data_Factors_TXT.zip`` antiguo: columnas separadas por espacios."""
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        texto = z.read(z.infolist()[0]).decode("latin-1")
    lineas = texto.splitlines()
    cab: list[str] | None = None
    fechas, filas = [], []
    for k, ln in enumerate(lineas):
        m = _FILA_TXT.match(ln)
        if m:
            if cab is None:
                previas = [x for x in lineas[:k] if x.strip()]
                cab = previas[-1].split()
            vals = [float(x) for x in m.group(2).split()]
            if len(vals) != len(cab):
                break
            fechas.append(m.group(1))
            filas.append(vals)
        elif filas:
            break
    if not filas:
        raise ValueError("Ken French TXT: sin bloque mensual")
    df = pd.DataFrame(filas, index=pd.to_datetime(fechas, format="%Y%m"), columns=cab)
    df = df.mask(df.isin((-99.99, -999.0)))
    m = re.search(r"(\d{6}) CRSP", texto[:3000])
    return df, {"crsp": m.group(1) if m else None}


def _decimales(s: pd.Series) -> int:
    """Decimales del fichero (máximo en una muestra de valores, tope 8)."""
    v = s.dropna().to_numpy(dtype=float)
    if not len(v):
        return 8
    muestra = v[np.linspace(0, len(v) - 1, min(len(v), 400)).astype(int)]
    dec = 0
    for x in muestra:
        t = f"{x:.10f}".rstrip("0")
        dec = max(dec, len(t.split(".")[1]) if "." in t else 0)
    return min(dec, 8)


@lru_cache(maxsize=None)
def ediciones_antiguas(fuente: str, clave: str, hoja: str | None = None) -> list[dict[str, Any]]:
    """Ediciones antiguas leídas: ``[{etiqueta, datos (DataFrame), fecha_medida (UTC o None), fecha_fuga, fuente_fecha,
    crsp}]``. Solo de la caché (``descargar`` antes)."""
    from ingesta.mercados_series.fuentes import academicos as ac
    out = []
    if fuente == "ken_french" and clave == "F-F_Research_Data_Factors":
        for p in sorted(carpeta("ref", "ken_french").glob("*_F-F_Research_Data_Factors_*.zip")):
            meta = json.loads(p.with_name(p.name + ".meta.json").read_text(encoding="utf-8"))
            datos = p.read_bytes()
            df, info = (ac.leer_french(datos) if meta.get("formato") == "CSV" else leer_french_txt(datos))
            crsp = info.get("crsp") or df.dropna(how="all").index.max().strftime("%Y%m")
            fin_crsp = pd.Timestamp(f"{crsp[:4]}-{crsp[4:]}-01") + pd.offsets.MonthEnd(0)
            lm = pd.Timestamp(meta["cabeceras"]["Last-Modified"]).tz_convert("UTC") \
                if meta.get("cabeceras", {}).get("Last-Modified") else None
            medida = lm if lm is not None and 0 <= (lm.tz_localize(None) - fin_crsp).days <= 75 else None
            fuga = medida if medida is not None else (fin_crsp + pd.Timedelta(days=60)).tz_localize("UTC")
            out.append({"etiqueta": meta.get("etiqueta", p.name[:7]), "datos": df, "fecha_medida": medida,
                        "fecha_fuga": fuga, "fuente_fecha": "last_modified" if medida is not None
                        else "fin del mes CRSP + 60 días (Last-Modified del archivo no medible)", "crsp": crsp})
    elif fuente == "shiller":
        p = carpeta("ref", "shiller") / "yale_ie_data.xls"
        if p.exists():
            meta = json.loads(p.with_name(p.name + ".meta.json").read_text(encoding="utf-8"))
            lm = pd.Timestamp(meta["cabeceras"]["Last-Modified"]).tz_convert("UTC")
            out.append({"etiqueta": "yale " + lm.strftime("%Y-%m"), "datos": ac.leer_shiller(p), "fecha_medida": lm,
                        "fecha_fuga": lm, "fuente_fecha": "last_modified", "crsp": None})
    return out


def contraste_formatos(max_anios: int = 3) -> pd.DataFrame:
    """Segunda comprobación del lector de las ediciones antiguas de French: el TXT y el CSV de la MISMA edición
    (años con los dos formatos) deben dar los mismos valores. Valida ``leer_french_txt``, que lee 2005-2014.
    Una fila por año y columna: ``periodos, iguales`` (sin valores)."""
    from ingesta.mercados_series.fuentes import academicos as ac
    destino = carpeta("ref", "ken_french", "txt_contraste")
    html = (carpeta("ref", "ken_french") / "f-f_factors_archive.html").read_text(encoding="latin-1")
    pares = []
    for href in re.findall(r'href="(Historical_Archives/[^"]+_TXT\.zip)"', html):
        m = re.match(r"Historical_Archives/(\d{2}) (\d{4}) Update/", href)
        csv = carpeta("ref", "ken_french") / f"{m.group(2)}-{m.group(1)}_F-F_Research_Data_Factors_CSV.zip"
        if csv.exists():
            pares.append((m.group(2), href, csv))
    filas = []
    for anio, href, csv in sorted(pares)[-max_anios:]:
        txt = destino / f"{anio}_F-F_Research_Data_Factors_TXT.zip"
        try:
            _descargar_fichero(urljoin(FRENCH_ARCHIVO, quote(href, safe="/")), txt)
        except (Bloqueada, requests.HTTPError) as x:
            filas.append({"anio": anio, "columna": None, "periodos": 0, "iguales": 0, "nota": str(x)[:120]})
            continue
        a, _ = leer_french_txt(txt.read_bytes())
        b, _ = ac.leer_french(csv.read_bytes())
        for c in b.columns:
            if c not in a.columns:
                continue
            x, y = a[c].dropna(), b[c].dropna()
            comunes = x.index.intersection(y.index)
            filas.append({"anio": anio, "columna": c, "periodos": int(len(comunes)),
                          "iguales": int((x.loc[comunes].round(2) == y.loc[comunes].round(2)).sum()), "nota": ""})
    return pd.DataFrame(filas)


def cadena_ediciones(columna: str = "Mkt-RF") -> pd.DataFrame:
    """Revisiones entre ediciones CONSECUTIVAS del archivo de French (y de la última a la de hoy): cuántos periodos
    comunes cambian. Segunda vista de la fuga, independiente de las fechas del repositorio (sin valores)."""
    from ingesta.mercados_series.fuentes import academicos as ac
    eds = ediciones_antiguas("ken_french", "F-F_Research_Data_Factors")
    p = _hoy_existente("ken_french", "F-F_Research_Data_Factors")
    if p is not None:
        hoy, info = ac.leer_french(p.read_bytes())
        eds = [*eds, {"etiqueta": f"hoy (CRSP {info['crsp']})", "datos": hoy}]
    filas = []
    for a, b in zip(eds[:-1], eds[1:]):
        x, y = _a_mes(a["datos"][columna]).dropna(), _a_mes(b["datos"][columna]).dropna()
        c = x.index.intersection(y.index)
        dif = (y.loc[c].round(2) - x.loc[c].round(2)).abs()
        filas.append({"previa": a["etiqueta"], "edicion": b["etiqueta"], "columna": columna, "comunes": int(len(c)),
                      "revisados": int((dif > 0.005).sum()), "pct_revisados": round(100 * float((dif > 0.005).mean()), 2),
                      "revisados_mas_de_001": int((dif > 0.015).sum())})
    return pd.DataFrame(filas)


def _referencia_de(id_: str) -> tuple[str, str, str | None, str | None]:
    """``(fuente, clave del fichero de referencia, columna, proxy)`` o lanza ``KeyError`` si no hay referencia."""
    fuente, clave, col, hoja = _fichero_de(id_)
    if fuente == "ken_french":
        if clave == "F-F_Research_Data_Factors":
            return fuente, clave, col, None
        if id_ in PROXY_F3M:
            return fuente, "F-F_Research_Data_Factors", PROXY_F3M[id_], "factores mensuales (F3M) del archivo oficial"
        raise KeyError(f"{clave}: Ken French no archiva ediciones antiguas de este fichero y la Wayback Machine no "
                       "es alcanzable desde esta sesión")
    if fuente == "shiller":
        return fuente, clave, col, None
    if fuente == "goyal_welch":
        raise KeyError("Goyal-Welch: sus ediciones antiguas están en Google Drive, cuyo robots.txt veta las descargas")
    raise KeyError("OFR: sin ediciones antiguas alcanzables (la Wayback Machine no responde desde esta sesión)")


# --------------------------------------------------------------------------- #
# Interfaz
# --------------------------------------------------------------------------- #

def _fila_estado(sid: str, estado: str, motivo: str, t0: float, peticiones: int) -> dict[str, Any]:
    return {"serie": sid, "estado": estado, "motivo": motivo, "peticiones": peticiones,
            "segundos": round(time.monotonic() - t0, 1)}


def descargar(ids: list[str] | None = None) -> pd.DataFrame:
    """Ficheros de hoy y ediciones antiguas de las series académicas (una fila por id). Reanudable."""
    ids = ids if ids is not None else uni.de_familia(6)
    filas = []
    hechas_ref: dict[str, list[dict]] = {}
    for sid in ids:
        t0, n0 = time.monotonic(), REGISTRO["red"]
        try:
            fuente, clave, _, _ = _fichero_de(sid)
            if fuente == "ofr_fsi" and OFR_BLOQUEADA:
                raise Bloqueada(MOTIVO_OFR)
            descargar_hoy(fuente, clave)
            if fuente == "ken_french" and (clave == "F-F_Research_Data_Factors" or sid in PROXY_F3M):
                descargar_hoy(fuente, "F-F_Research_Data_Factors")
            if fuente not in hechas_ref:
                hechas_ref[fuente] = descargar_referencias(fuente)
            ref = [r for r in hechas_ref[fuente] if r["fichero"] != "wayback"]
            ok_ref = sum(r["estado"] == "ok" for r in ref)
            try:
                _referencia_de(sid)
                motivo = f"hoy + {ok_ref} ediciones antiguas"
            except KeyError as x:
                motivo = f"hoy; referencia: {x.args[0] if x.args else x}"
            filas.append(_fila_estado(sid, "ok", motivo, t0, REGISTRO["red"] - n0))
        except Bloqueada as x:
            filas.append(_fila_estado(sid, "bloqueada", str(x), t0, REGISTRO["red"] - n0))
        except Exception as x:  # noqa: BLE001 — se apunta y se sigue con la siguiente
            filas.append(_fila_estado(sid, "error", f"{type(x).__name__}: {x}"[:300], t0, REGISTRO["red"] - n0))
    return pd.DataFrame(filas, columns=["serie", "estado", "motivo", "peticiones", "segundos"])


@lru_cache(maxsize=None)
def _base_fuente(fuente: str) -> pd.DataFrame:
    """Tabla del pipeline (``fuentes.academicos.tabla_academicos``) con los ficheros de hoy de la caché."""
    from ingesta.mercados_series.fuentes import academicos as ac
    return ac.tabla_academicos([fuente], raiz_crudo=_raiz_crudo(), raiz_fase1=carpeta("sin_fase1"))


@lru_cache(maxsize=1)
def _asignacion() -> tuple[dict, pd.DataFrame]:
    from ingesta.mercados_series import preprocesado as pp
    t = uni.TABLAS
    plan = pp.cargar_plan()
    a = pp.asignar_series(plan, pp.cargar_lista(), pd.read_csv(t / "inventario_series.csv"),
                          pd.read_csv(t / "fiabilidad_c.csv"))
    return plan, a


def tabla_base(id_: str) -> pd.DataFrame:
    """La serie con la fecha de la BASE de trabajo (regla de ``lags.yaml``), sin la capa de la curada."""
    fuente, clave, _, _ = _fichero_de(id_)
    if fuente == "ofr_fsi" and OFR_BLOQUEADA:
        raise Pendiente(MOTIVO_OFR)
    if _hoy_existente(fuente, clave) is None:
        raise Pendiente(f"sin descargar el fichero de hoy ({clave}): ejecuta descargar()")
    b = _base_fuente(fuente)
    return b[b["serie"] == id_].reset_index(drop=True)


def cargar_muestra(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Muestra pública fechada como la CURADA: base del pipeline + ``preprocesado.fechas_curadas``."""
    from ingesta.mercados_series import preprocesado as pp
    df = tabla_base(id_).copy()
    if df.empty:
        raise Pendiente(f"{id_}: el fichero de hoy no trae la serie")
    plan, a = _asignacion()
    cur = pp.fechas_curadas(df, plan, a[a["id"] == id_])
    cambia = (cur["fecha_publicacion_curada"].to_numpy() != df["fecha_publicacion"].to_numpy())
    if cambia.any():
        regla = a.loc[a["id"] == id_, "regla"]
        txt = f"fecha de la curada ({regla.iloc[0] if len(regla) else 'publicado_desde'})"
        df.loc[cambia, "nota"] = [f"{n}; {txt}" if isinstance(n, str) and n else txt for n in df.loc[cambia, "nota"]]
    from ingesta.mercados_series import curada as _cu   # como curada.construir (revisión externa C2)
    df["nota"] = _cu.sin_nota_primera_edicion(df["nota"].to_numpy(dtype=object), cur["previa_alfred"].to_numpy())
    df["fecha_publicacion"] = pd.to_datetime(cur["fecha_publicacion_curada"]).to_numpy()
    df["disponible_utc"] = cur["disponible_utc_curada"].to_numpy()
    df["origen"] = ORIGEN
    df = df[df["fecha_publicacion"] <= pd.Timestamp(corte)]
    return contrato.validar(df)


# --------------------------------------------------------------------------- #
# Referencia: fuga de valor medida con ediciones antiguas
# --------------------------------------------------------------------------- #

def _a_mes(s: pd.Series) -> pd.Series:
    idx = pd.DatetimeIndex(s.index).to_period("M").start_time
    s = pd.Series(s.to_numpy(dtype=float), index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def _hoy_serie(fuente: str, clave: str, col: str, hoja: str | None) -> pd.Series:
    from ingesta.mercados_series.fuentes import academicos as ac
    p = _hoy_existente(fuente, clave)
    if p is None:
        raise Pendiente(f"sin descargar el fichero de hoy ({clave})")
    return _a_mes(ac.leer_fichero(fuente, clave, p, hoja)[col])


def _escala(hoy: pd.Series, unidad: str) -> tuple[float, bool]:
    """1,4826 · MAD de la variación de hoy (``generico.transformar``) y si es en logaritmos."""
    v = pd.DataFrame({"fecha_referencia": hoy.index, "valor": hoy.to_numpy(), "unidad": unidad})
    var, como = generico.transformar(v.dropna())
    var = var.dropna()
    mad = 1.4826 * float((var - var.median()).abs().median()) if len(var) else np.nan
    return (mad if mad > 0 else float(var.std())), como == "log-diferencia"


def _primera_fecha_repo(tabla: pd.DataFrame, mensual: bool) -> pd.Series:
    """Fecha del repositorio en que cada periodo (mes) se ve por primera vez."""
    p = generico.primeras(tabla.dropna(subset=["valor"]))
    s = pd.Series(pd.to_datetime(p["fecha_publicacion"]).to_numpy(), index=pd.DatetimeIndex(p["fecha_referencia"]))
    if mensual:   # diaria con proxy mensual: el mes se ve cuando se ve su último día
        s = s.groupby(s.index.to_period("M").start_time).max()
    return s.sort_index()


def _fin_mes(idx: pd.DatetimeIndex, fin_periodo: str) -> pd.DatetimeIndex:
    if fin_periodo == "anio":
        return idx + pd.offsets.YearEnd(0)
    if fin_periodo == "trimestre":
        return idx + pd.offsets.QuarterEnd(0)
    return idx + pd.offsets.MonthEnd(0)


def _asof_repo(tabla: pd.DataFrame, t: pd.Timestamp, frecuencia: str) -> pd.Series:
    """Valor de cada periodo que enseña el repositorio el día ``t`` (la última fila con ``fecha_publicacion <= t``),
    por mes como las ediciones (``_a_mes``)."""
    v = tabla[(tabla["fecha_publicacion"] <= t) & tabla["valor"].notna()]
    v = v.sort_values(["fecha_referencia", "fecha_publicacion", "vintage"]).drop_duplicates("fecha_referencia",
                                                                                            keep="last")
    return _a_mes(v.set_index("fecha_referencia")["valor"]).dropna()


def comparar(id_: str, tabla: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Por periodo, la edición antigua más temprana posterior a la fecha del repositorio frente a hoy.

    Devuelve ``(periodos, ediciones, info)``: ``periodos`` con ``fecha_referencia, edicion, fecha_repo, distinto,
    dif_sd`` (sin valores), ``ediciones`` (una fila por edición, sin valores) e ``info`` (fuente de la referencia,
    proxy, escala, valores para dibujar).
    """
    fuente, clave_ref, col_ref, proxy = _referencia_de(id_)
    e = _entrada(id_)
    hoja = _fichero_de(id_)[3]
    hoy = _hoy_serie(fuente, clave_ref, col_ref, hoja if not proxy else None)
    eds = ediciones_antiguas(fuente, clave_ref)
    if not eds:
        raise KeyError(f"sin ediciones antiguas en la caché de {fuente} (ejecuta descargar)")
    escala, en_log = _escala(hoy, str(e.get("unidad") or ""))
    repo = _primera_fecha_repo(tabla, mensual=bool(proxy) or e["frecuencia"] == "diaria")
    fin_periodo = "mes" if proxy else e["fin_periodo"]
    filas_ed, por_periodo, valores = [], [], []
    # Con versiones (vintage por edición, p. ej. el archivo oficial de French): lo que el repositorio enseñaba en la
    # fecha de cada edición, no el valor de hoy; y hay fuga solo si ese valor no estaba en NINGUNA edición hasta
    # entonces (ver el de una edición anterior es retraso, no fuga).
    versionada = (not proxy) and (tabla["vintage"].astype(str) != "unico").any()
    vistas: list[pd.Series] = []
    for ed in eds:
        if col_ref not in ed["datos"].columns:
            continue
        antes = _a_mes(ed["datos"][col_ref]).dropna()
        t_fuga = ed["fecha_fuga"].tz_convert("America/New_York").tz_localize(None).normalize()
        # solo periodos cerrados a la fecha de la edición (Shiller pone el mes en curso)
        antes = antes[_fin_mes(antes.index, "mes") < t_fuga]
        vistas.append(antes)
        ref_h = _asof_repo(tabla, t_fuga, e["frecuencia"]) if versionada else hoy
        comunes = antes.index.intersection(ref_h.dropna().index)
        d = min(_decimales(antes), _decimales(hoy))
        a, h = antes.loc[comunes].round(d), ref_h.loc[comunes].round(d)
        tol = 0.5 * 10 ** (-d) + 1e-12
        dif = (np.log(h / a) if en_log else (h - a))
        distinto = (h - a).abs() > tol
        if versionada:   # igual a alguna edición anterior: retraso, no fuga
            for v in vistas[:-1]:
                vv = v.reindex(comunes).round(d)
                distinto &= ~((h - vv).abs() <= tol).fillna(False)
        grande = (h - a).abs() > 3 * tol     # más de una unidad del último decimal: no es solo redondeo
        visible = repo.reindex(comunes)
        en_fecha = visible.notna() & (visible <= t_fuga)
        ult = antes.index.max() if len(antes) else pd.NaT
        fila = {"edicion": ed["etiqueta"], "fecha_edicion": ed["fecha_fuga"].date().isoformat(),
                "fuente_fecha": ed["fuente_fecha"], "crsp": ed.get("crsp"),
                "ultimo_periodo": ult.date().isoformat() if pd.notna(ult) else None,
                "periodos_comunes": int(len(comunes)), "distintos": int(distinto.sum()),
                "pct_distintos": round(100 * float(distinto.mean()), 2) if len(comunes) else None,
                "pct_mas_de_un_decimal": round(100 * float(grande.mean()), 2) if len(comunes) else None,
                "decimales": d,
                "tam_mediana_sd": round(float((dif[distinto].abs() / escala).median()), 3) if distinto.any() else 0.0,
                "sesgo_sd": round(float((dif / escala).mean()), 3) if len(comunes) else None,
                "visibles_en_su_fecha": int(en_fecha.sum())}
        if ed["fecha_medida"] is not None and pd.notna(ult):
            t_med = ed["fecha_medida"].tz_convert("America/New_York").tz_localize(None).normalize()
            fin_ult = _fin_mes(pd.DatetimeIndex([ult]), fin_periodo)[0]
            r_ult = repo.get(ult, pd.NaT)
            posteriores = repo[(repo.index > ult) & (repo < t_med)]
            fila |= {"retraso_real_dias": int((t_med - fin_ult).days),
                     "retraso_regla_dias": int((r_ult - fin_ult).days) if pd.notna(r_ult) else None,
                     "prudencia_dias": int((r_ult - t_med).days) if pd.notna(r_ult) else None,
                     "n_antes": int(len(posteriores)),
                     "primer_antes": posteriores.index.min().date().isoformat() if len(posteriores) else None}
        filas_ed.append(fila)
        por_periodo.append(pd.DataFrame({"fecha_referencia": comunes, "edicion": ed["etiqueta"],
                                         "t_edicion": t_fuga, "fecha_repo": visible.to_numpy(),
                                         "en_fecha": en_fecha.to_numpy(), "distinto": distinto.to_numpy(),
                                         "grande": grande.to_numpy(),
                                         "dif_sd": (dif / escala).to_numpy()}))
        valores.append(pd.DataFrame({"fecha_referencia": comunes, "edicion": ed["etiqueta"],
                                     "valor_edicion": antes.loc[comunes].to_numpy(),
                                     "valor_hoy": hoy.loc[comunes].to_numpy()}))
    todos = pd.concat(por_periodo, ignore_index=True) if por_periodo else pd.DataFrame()
    # por periodo: la edición más temprana con el periodo ya visible en el repositorio
    elegidos = (todos[todos["en_fecha"]].sort_values(["fecha_referencia", "t_edicion"])
                .groupby("fecha_referencia", as_index=False).head(1)) if len(todos) else todos
    info = {"ref_fuente": ("archivo oficial de Ken French (F-F_Research_Data_Factors)" if fuente == "ken_french"
                           else "ie_data.xls antiguo de Yale (Shiller)"),
            "proxy": proxy, "escala": escala, "en_log": en_log, "primera_edicion": min(
                ed["fecha_fuga"] for ed in eds).tz_convert("America/New_York").tz_localize(None).normalize(),
            "repo": repo, "valores": pd.concat(valores, ignore_index=True) if valores else pd.DataFrame()}
    return elegidos.reset_index(drop=True), pd.DataFrame(filas_ed), info


def _metricas_ventana(per: pd.DataFrame, eds: pd.DataFrame, info: dict[str, Any],
                      ventana: tuple[pd.Timestamp | None, pd.Timestamp]) -> dict[str, Any]:
    desde, hasta = ventana
    p = per[(per["fecha_referencia"] <= hasta) & ((per["fecha_referencia"] >= desde) if desde is not None else True)]
    m: dict[str, Any] = {"ref_fuente": info["ref_fuente"] + (f" · proxy: {info['proxy']}" if info["proxy"] else ""),
                         "ref_periodos": int(len(p)), "fuga_n": int(len(p))}
    if len(p):
        dist = p["distinto"].astype(bool)
        m |= {"fuga_pct": round(100 * float(dist.mean()), 2),
              "fuga_tam_mediana": round(float(p.loc[dist, "dif_sd"].abs().median()), 3) if dist.any() else 0.0,
              "fuga_sesgo": round(float(p["dif_sd"].mean()), 3),
              "x_fuga_pct_mas_de_un_decimal": round(100 * float(p["grande"].astype(bool).mean()), 2),
              "x_fuga_tam_p90": round(float(p.loc[dist, "dif_sd"].abs().quantile(.9)), 3) if dist.any() else 0.0,
              "x_ediciones_usadas": int(p["edicion"].nunique())}
    repo = info["repo"]
    r = repo[(repo.index <= hasta) & ((repo.index >= desde) if desde is not None else True)]
    if len(r):
        ant = int((r < info["primera_edicion"]).sum())
        m |= {"anterior_ref_n": ant, "anterior_ref_pct": round(100 * ant / len(r), 2)}
    if len(eds) and "retraso_real_dias" in eds:
        e = eds.dropna(subset=["retraso_real_dias"]).copy()
        e = e[pd.to_datetime(e["ultimo_periodo"]) <= hasta]
        if desde is not None:
            e = e[pd.to_datetime(e["ultimo_periodo"]) >= desde]
        if len(e):
            m |= {"retraso_real_mediana_dias": float(e["retraso_real_dias"].median()),
                  "retraso_regla_mediana_dias": float(e["retraso_regla_dias"].median()),
                  "prudencia_mediana_dias": float(e["prudencia_dias"].median()),
                  "ref_n_antes": int(e["n_antes"].sum()), "x_ediciones_con_fecha": int(len(e))}
            m["ref_pct_antes"] = round(100 * m["ref_n_antes"] / max(len(r), 1), 3)
    m["x_ediciones"] = int(len(eds))
    m["x_escala_sd"] = "1,4826·MAD de la " + ("log-variación" if info["en_log"] else "variación") + " de hoy"
    return m


def _motivos(m: dict[str, Any]) -> list[Motivo]:
    out = []
    if m.get("fuga_pct", 0) > 0:
        grave = m["fuga_pct"] >= FUGA_ROJA_PCT and m.get("fuga_tam_mediana", 0) >= FUGA_ROJA_TAM
        out.append(Motivo("FUGA_VALOR", "rojo" if grave else "ámbar",
                          f"fuga de valor medida ({m['ref_fuente']}): {m['fuga_pct']} % de {m['fuga_n']} periodos "
                          f"con el valor de hoy ≠ el de la edición antigua; |dif.| mediana {m['fuga_tam_mediana']} sd, "
                          f"sesgo {m['fuga_sesgo']:+.3f} sd", limitacion="L9"))
    if m.get("ref_n_antes", 0) > 0:
        out.append(Motivo("LA_REF_ANTES", "rojo",
                          f"{m['ref_n_antes']} periodos visibles en el repositorio antes de la edición que los trae"))
    if m.get("prudencia_mediana_dias", 0) > PRUDENCIA_AMBAR_DIAS:
        out.append(Motivo("PRUDENCIA", "ámbar",
                          f"la fecha del repositorio va {m['prudencia_mediana_dias']:.0f} días (mediana) por detrás de "
                          f"la edición que trae el periodo", limitacion="L10"))
    return out


def referencia(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> Referencia:
    ref = Referencia()
    vents = contrato.ventanas(corte)
    try:
        per, eds, info = comparar(id_, tabla)
    except KeyError as x:
        texto = str(x.args[0]) if x.args else str(x)
        for v in vents:
            ref.metricas[v] = {"ref_fuente": "sin referencia", "ref_periodos": 0}
            ref.motivos[v] = [Motivo("REF_NO_MEDIBLE", "ámbar", f"fuga de valor sin medir: {texto}",
                                     limitacion="L9")]
        return ref
    for v, ventana in vents.items():
        ref.metricas[v] = _metricas_ventana(per, eds, info, ventana)
        ref.motivos[v] = _motivos(ref.metricas[v])
    eds = eds.assign(serie=id_)
    ref.detalle["ediciones"] = eds
    if len(per):
        anual = per.assign(anio=pd.DatetimeIndex(per["fecha_referencia"]).year).groupby("anio").agg(
            periodos=("distinto", "size"), pct_distintos=("distinto", lambda s: round(100 * s.mean(), 2)),
            tam_mediana_sd=("dif_sd", lambda s: round(float(s[s != 0].abs().median()), 3) if (s != 0).any() else 0.0),
            sesgo_sd=("dif_sd", lambda s: round(float(s.mean()), 3))).reset_index()
        ref.detalle["fuga_anual"] = anual.assign(serie=id_)
    if _entrada(id_)["fuente"] == "ken_french":
        ref.detalle["cadena"] = cadena_ediciones(_referencia_de(id_)[2]).assign(serie=id_)
    ref.valores["ediciones"] = info["valores"].assign(serie=id_)
    return ref


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _probar(ids: list[str]) -> None:
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    for sid in ids:
        try:
            t = cargar_muestra(sid)
        except Pendiente as x:
            print(f"{sid}: pendiente: {x}")
            continue
        r = referencia(sid, t)
        print(f"\n=== {sid}: {len(t)} filas, {t['fecha_referencia'].min().date()} → {t['fecha_referencia'].max().date()}"
              f", publicación {t['fecha_publicacion'].min().date()} → {t['fecha_publicacion'].max().date()}")
        for v in r.metricas:
            print(f"  [{v}]", {k: x for k, x in r.metricas[v].items()})
            for mo in r.motivos[v]:
                print(f"     {mo.gravedad}: {mo.codigo}: {mo.texto}")
        if "ediciones" in r.detalle:
            print(r.detalle["ediciones"].drop(columns=["serie"]).to_string(index=False))


if __name__ == "__main__":
    orden = sys.argv[1] if len(sys.argv) > 1 else "probar"
    ids = sys.argv[2:] or uni.de_familia(6)
    if orden == "descargar":
        pd.set_option("display.width", 220)
        pd.set_option("display.max_colwidth", 140)
        print(descargar(ids).to_string(index=False))
        print(REGISTRO)
    else:
        _probar(ids)
