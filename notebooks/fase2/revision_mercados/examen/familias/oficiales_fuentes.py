"""Descarga y tablas de las fuentes oficiales de fuera de EE. UU. (familias 3, 4 y 5; PRUEBA, solo lectura).

Cada fuente se baja con peticiones propias de la revisión (``_get``: User-Agent genérico, pausa de al menos
``PAUSA_S`` s por host, caché por petición en ``contrato.carpeta_cache()/no_eeuu/<sub>/``, la MISMA que usa
``muestra_no_eeuu``: lo que ya bajó el boceto no se repite) y se fecha con el código del repositorio, sobre los bytes
crudos:

==============  =====================================================================================================
``bce``         ``fuentes.bce.tabla_bce`` con un ``ClienteBce`` cuyo transporte es ``_get`` (EXR, €STR, EONIA, DFR,
                MRO y el HICP subyacente con ``includeHistory``)
``bce_curvas``  ``fuentes.curvas.leer_bce`` + ``tabla_bce`` (una petición, ``URL_BCE``)
``eurostat``    ``fuentes.eurostat.tabla_eurostat`` (los 5 conjuntos; mismo cliente y día que ``muestra_no_eeuu``)
``oecd``        ``fuentes.oecd.leer_csv_revisiones`` + ``tabla_oecd`` (una petición por área y medida)
``bis``         ``fuentes.bis.leer_csv`` + ``tabla_flujo`` (una petición por flujo)
``worldbank``   ``fuentes.worldbank.leer_indicador`` + ``tabla_indicador`` (los países de ``wdi_archivo.PAISES``)
                y, encima, ``fuentes.wdi_archivo.tabla_archivo`` con las ediciones archivadas (lo que hace
                ``base.tabla_oficial``; ``_leer`` del repo sobre los JSON de la caché)
``mof_jgb``     ``curvas.leer_mof`` (histórico + mes en curso) + ``tabla_mof``
``boc_curva``   ``curvas.leer_boc`` + ``tabla_boc``
``ust_curva``   ``curvas.leer_ust`` (años 2018 → hoy: los tres plazos del universo empiezan en 2018-2025) + ``tabla_ust``
``boe_curvas``  sonda única de ``latest-yield-curve-data.zip``: el servidor responde 403 (Akamai, también a
                ``robots.txt``): ``bloqueada``, no se insiste
``boc``, ``boj``, ``rba``, ``bundesbank``: ``fuentes.bancos_centrales.leer`` + ``tabla_banco`` (+ históricos del RBA)
==============  =====================================================================================================

Encima de la tabla de la fuente, las dos capas de la BASE y la CURADA que cambian lo que ve el agente:

1. **Vintage de la primera descarga** (saneado P13, ``base.VINTAGE_PRIMERA_DESCARGA``: Eurostat, BIS y RBA): lo ya
   publicado el 2026-10-13 lleva esa vintage y lo posterior la de su fecha (aproximación: sin corpus no se sabe qué
   día refrescó el pipeline). Sin corpus hay UNA versión por periodo (la de hoy).
2. **Fechas curadas** (``preprocesado.asignar_series`` + ``preprocesado.fechas_curadas``, puras): las reglas
   conservadoras, el tramo no fiable y las reconstruidas de ``config/preprocesado.yaml``, con la asignación real de
   la lista curada.

No se replica: el solo-añadir de verdad (versiones guardadas desde el 2026-10-13), la historia previa de otra serie
(``regla: *_historia_previa``: la curada pega la historia de un predecesor; aquí se examina la serie sola) ni la
homogeneización de unidades de la curada. ``cargar_muestra`` lo dice en la nota del origen.

**Red** (comprobado el 2026-12-22 con un User-Agent genérico): ``robots.txt`` de ``data.ecb.europa.eu`` (la API
redirige allí) solo veta agentes con nombre; ``ec.europa.eu`` no veta ``/eurostat/api/``; ``sdmx.oecd.org``,
``api.worldbank.org``, ``www.mof.go.jp``, ``www.stat-search.boj.or.jp`` y ``api.statistiken.bundesbank.de`` no tienen
(404); ``stats.bis.org`` redirige a ``data.bis.org`` (sin vetos); ``www.bankofcanada.ca``, ``home.treasury.gov`` y
``www.rba.gov.au`` no vetan las rutas de datos; ``www.bankofengland.co.uk`` responde 403 incluso a ``robots.txt``.
Un 403 o un reto anti-robots se anota en ``bloqueos.json`` y la fuente queda ``bloqueada``: no se reintenta.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import numpy as np
import pandas as pd
import requests

from .. import caducidad, contrato
from .. import muestra_no_eeuu as mu
from . import Pendiente

USER_AGENT = "python-requests/2 (descarga de datos publicos)"
PAUSA_S = 2.0
ANIO_HOY = 2026
#: fuentes del universo → cargador de este módulo
CARGADOR = {"bce": "bce", "bce_curvas": "bce_curvas", "eurostat": "eurostat", "oecd": "oecd", "bis": "bis",
            "worldbank": "worldbank", "mof_jgb": "mof_jgb", "boc_curva": "boc_curva", "ust_curva": "ust_curva",
            "boe_curvas": "boe_curvas", "boc": "bancos", "boj": "bancos", "rba": "bancos", "bundesbank": "bancos",
            "bce_rtd": "bce_rtd"}
_ultima: dict[str, float] = {}
REGISTRO: dict[str, int] = {"red": 0, "cache": 0}

_RETO = re.compile(rb"captcha|challenge|enable javascript|are you a robot|cf-chl|access denied", re.I)


class Bloqueada(RuntimeError):
    """403, 401 o reto anti-robots: se declara, no se esquiva."""


class SinDatos(RuntimeError):
    """404 u otra respuesta sin datos (no es un bloqueo)."""


# --- Red --------------------------------------------------------------------------------------------
def _bloqueos_ruta() -> Path:
    return mu.carpeta() / "bloqueos.json"


def bloqueos() -> dict[str, dict]:
    p = _bloqueos_ruta()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _anotar_bloqueo(host: str, motivo: str) -> None:
    b = bloqueos()
    b[host] = {"motivo": motivo[:300], "fecha_utc": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")}
    _bloqueos_ruta().write_text(json.dumps(b, indent=1, ensure_ascii=False), encoding="utf-8")


def ruta_cache(url: str, params: dict[str, Any] | None, sub: str) -> Path:
    """Misma clave que ``muestra_no_eeuu._get`` (lo que bajó el boceto se reutiliza)."""
    completa = url + ("?" + urlencode(sorted((params or {}).items())) if params else "")
    return mu.carpeta() / sub / hashlib.sha256(completa.encode()).hexdigest()[:16]


def en_cache(url: str, params: dict[str, Any] | None = None, sub: str = "http") -> bool:
    d = ruta_cache(url, params, sub)
    return d.exists() and d.stat().st_size > 0


def _get(url: str, params: dict[str, Any] | None = None, *, sub: str = "http", timeout: int = 180,
         intentos: int = 3, solo_cache: bool = False, esperar_datos: bool = True) -> bytes:
    """GET con caché por petición, pausa por host y User-Agent genérico. 403/401 o reto → ``Bloqueada`` (se anota
    y no se repite); 404 → ``SinDatos``; 429/5xx y fallos de red → reintento con espera. Una copia vieja se renueva
    (``caducidad``); si no se puede, vale la que hay."""
    destino = ruta_cache(url, params, sub)
    return caducidad.con_cache(destino, sub, lambda: _pedir(url, params, destino, sub, timeout, intentos, solo_cache,
                                                            esperar_datos), REGISTRO, solo_cache=solo_cache)


def _pedir(url: str, params: dict[str, Any] | None, destino: Path, sub: str, timeout: int, intentos: int,
           solo_cache: bool, esperar_datos: bool) -> bytes:
    host = urlparse(url).netloc
    if host in bloqueos():
        raise Bloqueada(f"{host}: {bloqueos()[host]['motivo']}")
    if solo_cache:
        raise Pendiente(f"sin descargar ({host}): python -m examen.familias.oficiales descargar")
    completa = url + ("?" + urlencode(sorted((params or {}).items())) if params else "")
    error: Exception | None = None
    for k in range(intentos):
        falta = _ultima.get(host, 0.0) + PAUSA_S - time.monotonic()
        if falta > 0:
            time.sleep(falta)
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
            _ultima[host] = time.monotonic()
        except requests.RequestException as e:
            _ultima[host] = time.monotonic()
            error = e
            time.sleep(3.0 * (k + 1))
            continue
        if r.status_code in (401, 403):
            _anotar_bloqueo(host, f"HTTP {r.status_code} en {completa[:150]}")
            raise Bloqueada(f"{host}: HTTP {r.status_code}")
        if r.status_code == 404:
            raise SinDatos(f"{host}: HTTP 404 en {completa[:150]}")
        if r.status_code in (429, 500, 502, 503, 504):
            error = requests.HTTPError(f"{r.status_code} en {completa[:160]}")
            time.sleep(5.0 * (k + 1))
            continue
        if r.status_code >= 400:
            raise SinDatos(f"{host}: HTTP {r.status_code} en {completa[:150]}")
        tipo = r.headers.get("Content-Type", "")
        if esperar_datos and "html" in tipo.lower() and _RETO.search(r.content[:20000]):
            _anotar_bloqueo(host, f"reto anti-robots (HTML) en {completa[:150]}")
            raise Bloqueada(f"{host}: reto anti-robots")
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(".tmp")
        tmp.write_bytes(r.content)
        tmp.replace(destino)
        with (destino.parent / "indice.tsv").open("a", encoding="utf-8") as f:
            f.write(f"{destino.name}\t{completa}\n")
        REGISTRO["red"] += 1
        return r.content
    raise RuntimeError(f"sin respuesta de {host}: {error!r}")


# --- Peticiones de cada fuente (para descargar y para leer de la caché) --------------------------------
def _oecd_par(id_: str) -> tuple[str, str]:
    medida, area = id_.split(":", 1)[1].split(".", 1)
    return area, medida


def peticiones(cargador: str, ids: list[str]) -> list[tuple[str, dict | None, str]]:
    """``[(url, params, sub)]`` que necesita ``cargador`` para ``ids`` (orden de descarga)."""
    from ingesta.mercados_series.fuentes import bancos_centrales as bc
    from ingesta.mercados_series.fuentes import bis, curvas, oecd, worldbank
    if cargador == "oecd":
        return [(oecd.url_sdmx(*_oecd_par(i)), {"format": "csvfile"}, "oecd") for i in ids]
    if cargador == "bis":
        flujos = sorted({i.split(":", 1)[1].split(".", 1)[0] for i in ids})
        return [(bis.url_flujo(f), {"format": "csv", "detail": "dataonly"}, "bis") for f in flujos]
    if cargador == "worldbank":
        paises = ";".join(_wdi().PAISES)
        return [(f"https://api.worldbank.org/v2/country/{paises}/indicator/{ind}", worldbank.params_indicador(
            f"{ANIO_HOY}-12-01"), "worldbank") for ind in worldbank.INDICADORES]
    if cargador == "bce_curvas":
        url = curvas.URL_BCE.format(curvas="+".join(curvas.CURVAS_BCE), plazos="+".join(
            f"SR_{p}" for p in curvas.PLAZOS_BCE), desde=curvas.BCE_DESDE)
        return [(url, None, "bce_curvas")]
    if cargador == "mof_jgb":
        return [(curvas.URL_MOF_TODO, None, "mof_jgb"), (curvas.URL_MOF_MES, None, "mof_jgb")]
    if cargador == "boc_curva":
        return [(curvas.URL_BOC, None, "boc_curva")]
    if cargador == "ust_curva":
        return [(curvas.URL_UST.format(anio=a), None, "ust_curva") for a in range(2018, ANIO_HOY + 1)]
    if cargador == "boe_curvas":
        return [(curvas.URL_BOE_ULTIMO, None, "boe_curvas")]
    if cargador == "bancos":
        out = []
        for i in ids:
            e = bc.SERIES[i]
            out.append((e["url"], e.get("params"), "bancos"))
            out += [(h["url"], None, "bancos") for h in bc.HISTORICOS.get(i, [])]
        return out
    return []


# --- Tablas por fuente (código del repositorio) -----------------------------------------------------------
def _transporte(sub: str, solo_cache: bool):
    def t(url: str, params: dict[str, Any]) -> str:
        return _get(url, params, sub=sub, solo_cache=solo_cache).decode("utf-8")
    return t


@lru_cache(maxsize=2)
def tabla_bce(solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import bce
    cli = bce.ClienteBce(transporte=_transporte("bce_red", solo_cache), carpeta=mu.carpeta() / "bce",
                         hoy=mu.FECHA_DESCARGA)
    return bce.tabla_bce(cli)[0]


@lru_cache(maxsize=2)
def tabla_eurostat(solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import eurostat as es
    cli = es.ClienteEurostat(transporte=_transporte("eurostat_red", solo_cache), carpeta=mu.carpeta() / "eurostat",
                             hoy=mu.FECHA_DESCARGA)
    return es.tabla_eurostat(cli, conjuntos=list(es.CONJUNTOS))[0]


@lru_cache(maxsize=32)
def crudo_oecd(id_: str, solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import oecd
    (url, params, sub), = peticiones("oecd", [id_])
    return oecd.leer_csv_revisiones(_get(url, params, sub=sub, solo_cache=solo_cache))


def tabla_oecd(id_: str, solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import oecd
    area, medida = _oecd_par(id_)
    return oecd.tabla_oecd(area, medida, crudo_oecd(id_, solo_cache))


@lru_cache(maxsize=8)
def tabla_bis(flujo: str, solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import bis
    (url, params, sub), = peticiones("bis", [f"bis:{flujo}.x"])
    return bis.tabla_flujo(bis.leer_csv(_get(url, params, sub=sub, solo_cache=solo_cache), flujo), flujo)


def _wdi():
    from ingesta.mercados_series.fuentes import wdi_archivo
    return wdi_archivo


@lru_cache(maxsize=2)
def tabla_worldbank_hoy(solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import _organismos as org
    from ingesta.mercados_series.fuentes import worldbank as wb
    trozos = []
    for (url, params, sub), ind in zip(peticiones("worldbank", []), wb.INDICADORES):
        datos, _ = wb.leer_indicador(_get(url, params, sub=sub, solo_cache=solo_cache))
        trozos.append(wb.tabla_indicador(datos, ind, _wdi().PAISES))
    return org.unir(trozos)


# --- Archivo del WDI (ediciones) --------------------------------------------------------------------------
def carpeta_wdi() -> Path:
    p = mu.carpeta() / "worldbank_archivo"
    p.mkdir(parents=True, exist_ok=True)
    return p


def versiones_wdi(solo_cache: bool = True) -> list[str]:
    b = _get(_wdi().URL_VERSIONES, {"format": "json", "per_page": 1000}, sub="worldbank", solo_cache=solo_cache)
    var = json.loads(b)["source"][0]["concept"][0]["variable"]
    return sorted(str(v["id"]) for v in var if str(v["id"]).isdigit() and len(str(v["id"])) == 6)


def dia_versiones_wdi() -> pd.Timestamp | None:
    """Día en que se bajó la lista de ediciones del WDI: con ella se sabe si hay alguna más nueva."""
    f = ruta_cache(_wdi().URL_VERSIONES, {"format": "json", "per_page": 1000}, "worldbank")
    return caducidad.dia_fichero(f) if f.exists() else None


def descargar_wdi(maximo: int | None = None, registro=print) -> dict[str, int]:
    """Las ediciones del archivo del WDI que falten (una petición por edición, como ``wdi_archivo.descargar``),
    guardadas como ``<AAAAMM>.json`` (lo que lee ``wdi_archivo._leer``). Reanudable."""
    w = _wdi()
    cuenta = {"ya_estaba": 0, "guardada": 0, "error": 0, "pendiente": 0}
    for v in versiones_wdi(solo_cache=False):
        ruta = carpeta_wdi() / f"{v}.json"
        if ruta.exists() and ruta.stat().st_size > 0:
            cuenta["ya_estaba"] += 1
            continue
        if maximo is not None and cuenta["guardada"] >= maximo:
            cuenta["pendiente"] += 1
            continue
        url = w.URL_EDICION.format(paises=";".join(w.PAISES), series=";".join(w.INDICADORES), version=v)
        try:
            b = _get(url, {"format": "json", "per_page": 20000}, sub="worldbank_archivo_red", timeout=180)
            if int(json.loads(b).get("pages", 1)) > 1:
                raise ValueError("respuesta paginada")
            ruta.write_bytes(b)
            cuenta["guardada"] += 1
        except Bloqueada:
            raise
        except Exception as e:  # noqa: BLE001 — reanudable: se cuenta y se sigue
            cuenta["error"] += 1
            registro(f"  WDI {v}: {e!r}"[:200])
    return cuenta


def ediciones_wdi() -> list[tuple[str, Path]]:
    return sorted((p.stem, p) for p in carpeta_wdi().glob("[0-9]" * 6 + ".json") if p.stat().st_size > 0)


@lru_cache(maxsize=1)
def _wdi_leidas() -> tuple[tuple[str, pd.DataFrame], ...]:
    return tuple((v, _wdi()._leer(r)) for v, r in ediciones_wdi())


@lru_cache(maxsize=1)
def tabla_worldbank(solo_cache: bool = True) -> pd.DataFrame:
    """Lo que hace ``base.tabla_oficial('worldbank')``: la tabla de hoy con las series de ``wdi_archivo.PAISES``
    sustituidas por las ediciones archivadas (``wdi_archivo.tabla_archivo``). La descarga de hoy cuenta como
    última edición, con el día de la descarga de la revisión."""
    hoy = tabla_worldbank_hoy(solo_cache)
    if not ediciones_wdi():
        return hoy
    w = _wdi()
    from unittest import mock
    with mock.patch.object(w, "ediciones_archivadas", lambda raiz=None: ediciones_wdi()):
        t, _ = w.aplicar_archivo(hoy, dia_hoy=mu.FECHA_DESCARGA)
    return t


def wdi_versiones_largas(id_: str) -> pd.DataFrame:
    """Referencia del archivo del WDI de ``id_`` (``wb:<ISO3>.<ind>``): ``fecha_referencia, fecha_vintage, valor``
    (una fila por edición que trae el año con un valor nuevo; fecha = día 1 del mes siguiente a la edición)."""
    iso, ind = id_.split(":", 1)[1].split(".", 1)
    filas = []
    for v, d in _wdi_leidas():
        s = d[(d["iso3"] == iso) & (d["indicador"] == ind)]
        if len(s):
            filas.append(pd.DataFrame({"fecha_referencia": pd.to_datetime(s["anio"].astype(str) + "-01-01"),
                                       "fecha_vintage": _wdi().fecha_version(v), "valor": s["valor"].to_numpy()}))
    if not filas:
        return pd.DataFrame(columns=["fecha_referencia", "fecha_vintage", "valor"])
    out = pd.concat(filas, ignore_index=True).sort_values(["fecha_referencia", "fecha_vintage"])
    # un año que la edición da antes de acabar es una proyección (ILO; también la edición de diciembre, que se ve el 1
    # de enero): el pipeline no la carga, la referencia tampoco
    out = out[out["fecha_referencia"] + pd.DateOffset(years=1) < out["fecha_vintage"]]
    # ediciones defectuosas que la curada salta y declara (config/correcciones_auditoria.yaml)
    from ingesta.mercados_series import correcciones
    for r in correcciones.cargar().get("ediciones_descartadas") or []:
        if r["serie"] == id_ and r.get("ediciones"):
            ref = out["fecha_referencia"]
            out = out[~(out["fecha_vintage"].isin(pd.to_datetime([str(x) for x in r["ediciones"]]))
                        & (ref >= pd.Timestamp(str(r.get("desde") or "1677-09-22")))
                        & (ref <= pd.Timestamp(str(r.get("hasta") or "2262-01-01"))))]
    previo = out.groupby("fecha_referencia")["valor"].shift()
    return out[previo.isna() | ~np.isclose(out["valor"], previo, rtol=0, atol=1e-9)].reset_index(drop=True)


# --- Curvas y bancos centrales ----------------------------------------------------------------------------
@lru_cache(maxsize=8)
def tabla_curva(cargador: str, solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import curvas
    reqs = peticiones(cargador, [])
    lector = {"bce_curvas": curvas.leer_bce, "mof_jgb": curvas.leer_mof, "boc_curva": curvas.leer_boc,
              "ust_curva": curvas.leer_ust, "boe_curvas": curvas.leer_boe_zip}[cargador]
    partes = []
    for url, params, sub in reqs:
        try:
            partes.append(lector(_get(url, params, sub=sub, solo_cache=solo_cache)))
        except SinDatos:
            continue
    if not partes:
        raise Pendiente(f"{cargador}: sin crudos")
    ancho = pd.concat(partes)
    ancho = ancho[~ancho.index.duplicated(keep="last")].sort_index()
    return curvas._TABLAS[cargador](ancho)


@lru_cache(maxsize=16)
def tabla_banco(id_: str, solo_cache: bool = True) -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import bancos_centrales as bc
    e = bc.SERIES[id_]
    s = bc.leer(id_, _get(e["url"], e.get("params"), sub="bancos", solo_cache=solo_cache))
    hist = [(h["fichero"], bc.leer_rba_xls(_get(h["url"], None, sub="bancos", solo_cache=solo_cache), e["codigo"]))
            for h in bc.HISTORICOS.get(id_, [])]
    s, nota = bc.unir_historico(s, hist)
    return bc.tabla_banco(id_, s, nota=nota)


# --- Tabla de una serie, con las capas de la base y de la curada --------------------------------------------
def tabla_fuente(id_: str, fuente: str, solo_cache: bool = True) -> pd.DataFrame:
    """Tabla del contrato del repo para ``id_`` (base de trabajo, antes de las capas)."""
    c = CARGADOR.get(fuente)
    if c == "bce":
        t = tabla_bce(solo_cache)
    elif c == "eurostat":
        t = tabla_eurostat(solo_cache)
    elif c == "oecd":
        return tabla_oecd(id_, solo_cache)
    elif c == "bis":
        t = tabla_bis(id_.split(":", 1)[1].split(".", 1)[0], solo_cache)
    elif c == "worldbank":
        t = tabla_worldbank(solo_cache)
    elif c in ("bce_curvas", "mof_jgb", "boc_curva", "ust_curva", "boe_curvas"):
        t = tabla_curva(c, solo_cache)
    elif c == "bancos":
        return tabla_banco(id_, solo_cache)
    else:
        raise Pendiente(f"fuente {fuente} sin cargador en la revisión")
    return t[t["serie"] == id_].reset_index(drop=True)


def vintage_primera_descarga(df: pd.DataFrame) -> pd.DataFrame:
    """Saneado P13 aproximado (como ``muestra_no_eeuu._eurostat``): vintage de la primera descarga para lo ya
    publicado entonces y la de su fecha para lo posterior, en las fuentes de ``base.VINTAGE_PRIMERA_DESCARGA``."""
    from ingesta.mercados_series import base
    df = df.copy()
    for fuente, dia in base.VINTAGE_PRIMERA_DESCARGA.items():
        m = (df["fuente"] == fuente) & (df["vintage"] == "unico")
        if m.any():
            primera = pd.Timestamp(dia)
            df.loc[m, "vintage"] = np.where(df.loc[m, "fecha_publicacion"] <= primera, primera.date().isoformat(),
                                            df.loc[m, "fecha_publicacion"].dt.strftime("%Y-%m-%d"))
    return df


@lru_cache(maxsize=1)
def _plan_y_asignacion() -> tuple[dict, pd.DataFrame, dict]:
    from ingesta.mercados_series import catalogo, preprocesado as pp
    from ..universo import TABLAS
    plan = pp.cargar_plan()
    asig = pp.asignar_series(plan, pp.cargar_lista(), pd.read_csv(TABLAS / "inventario_series.csv"),
                             pd.read_csv(TABLAS / "fiabilidad_c.csv"))
    return plan, asig, catalogo.cargar_catalogo()


def asignacion(id_: str) -> dict | None:
    _, a, _ = _plan_y_asignacion()
    f = a[a["id"] == id_]
    return None if f.empty else f.iloc[0].to_dict()


NOTA_CURADA = "fecha de la curada: {seccion}/{grupo}/{regla} (preprocesado.fechas_curadas); la base daba {base}"


def capa_curada(df: pd.DataFrame) -> pd.DataFrame:
    """Fecha que ve el agente: ``preprocesado.fechas_curadas`` con la asignación real (la curada no toca las filas no
    asignadas). Las filas cuya fecha cambia llevan la nota con la fecha de la base."""
    from ingesta.mercados_series import preprocesado as pp
    if df.empty:
        return df
    plan, asig, cat = _plan_y_asignacion()
    a = asig[asig["id"].isin(df["serie"].unique())]
    df = df.reset_index(drop=True).copy()
    cur = pp.fechas_curadas(df, plan, a, catalogo_series=cat)
    nueva = pd.Series(cur["fecha_publicacion_curada"].to_numpy(dtype="datetime64[ns]"), index=df.index)
    cambia = (nueva != df["fecha_publicacion"]).to_numpy()
    if cambia.any():
        e = a.iloc[0].to_dict() if len(a) else {"seccion": "?", "grupo": "?", "regla": "?"}
        txt = [NOTA_CURADA.format(base=b.date().isoformat(), **{k: e.get(k) for k in ("seccion", "grupo", "regla")})
               for b in df.loc[cambia, "fecha_publicacion"]]
        prev = df.loc[cambia, "nota"].fillna("").astype(str)
        df.loc[cambia, "nota"] = [(p + "; " if p else "") + t for p, t in zip(prev, txt)]
    if "previa_alfred" in cur:   # como curada.construir (revisión externa C2)
        from ingesta.mercados_series import curada as _cu
        df["nota"] = _cu.sin_nota_primera_edicion(df["nota"].to_numpy(dtype=object), cur["previa_alfred"].to_numpy())
    df["fecha_publicacion"] = nueva.to_numpy()
    df["disponible_utc"] = pd.Series(cur["disponible_utc_curada"].to_numpy(), dtype="datetime64[ns, UTC]").to_numpy()
    return df
