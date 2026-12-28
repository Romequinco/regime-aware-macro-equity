"""Muestra pública de las 3 variables de fuera de EE. UU. (PRUEBA de revisión, no es el pipeline).

Variables: ``eurostat:HICP_EMP.EA`` (HICP de la zona euro, tasa anual, empalme v1/v2),
``eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EA`` (PIB real de la zona euro, interanual) y ``oecd:LI_AA.DEU``
(CLI de la OCDE, Alemania). Desde el 2026-12-22, los canónicos del pipeline para HICP_EA y PIB_EA son las series POR
VINTAGE de la Real-Time Database del BCE (``ID_HICP_RTD = ecbrtd:M.S0.N.P_C_OV.A`` y ``ID_PIB_RTD =
deriv:PIB_EA_VINTAGES``): ``cargar`` también las carga, con el cargador nuevo del pipeline
(``ingesta.mercados_series.fuentes.bce_rtd``: crudo del corpus si hay ``INGESTA_CORPUS_DIR``; si no, su descarga
reanudable en la caché de la revisión). Las de Eurostat se quedan como «antes» para medir la fuga que se evita.
La REFERENCIA de vintages (``rtd_versiones``) sigue siendo el parseo propio de esta revisión (independiente del
cargador), pero lee los CSV crudos ya descargados si están (mismas peticiones, no se repite la descarga).

**Cómo se fecha** (``cargar``): con el código del repositorio, no con una copia.

- Eurostat: ``fuentes.eurostat.tabla_eurostat`` (parser SDMX-CSV, banderas, ``CREACION_GEO``, empalme
  ``empalmar_hicp``) con la regla de ``config/lags.yaml`` (``catalogo.fecha_publicacion_clave``: HICP con la
  clave ``CPIAUCSL`` = día 1 de M+2; PIB con ``EUROSTAT_PIB`` y sus tramos t+71 / 1M18D / 1M5D + hábil TARGET).
  Encima, la capa de la CURADA (lo que ven los agentes): ``preprocesado.fecha_conservadora`` con la regla
  conservadora de ``config/preprocesado.yaml`` (``reglas_conservadoras.macro_eurostat_bce_bis``: HICP ``1M8D``,
  PIB t+78 / t+52 / t+40). ``capa='base'`` devuelve la fecha de la base de trabajo, sin esa capa.
  Vintage (saneado P13, ``base.VINTAGE_PRIMERA_DESCARGA``): ``2026-10-13`` para lo ya publicado en la primera
  descarga y, para lo posterior, el día de su fecha de publicación (aproximación: no sabemos qué día refrescó
  el pipeline). Sin corpus solo hay UNA versión por periodo (la de hoy): no están las versiones anteriores que
  el solo-añadir habría guardado desde el 2026-10-13 (pocas y recientes).
- OCDE: ``fuentes.oecd.leer_csv_revisiones`` + ``tabla_oecd`` sobre ``DF_STES_REVISIONS`` (todas las
  ediciones; vintage ``AAAA-MM``; fecha = fin del mes de la edición a las 23:59 de París, publicador
  ``oecd_edicion``). La curada no toca las ``vintage_exacto``.

La red NO usa ``ingesta.comun.http`` (su User-Agent lleva el nombre del proyecto): ``_get`` con un User-Agent
genérico, ≥ 1,5 s entre peticiones por host y caché en ``contrato.carpeta_cache()/no_eeuu/``. ``robots.txt``
(2026-12-21): Eurostat solo veta ``/eurostat/SDMX/diss-web/rest/`` y ``/eurostat/tgm/`` (la API
``/eurostat/api/dissemination`` está permitida); ``data-api.ecb.europa.eu`` no veta la API; ``sdmx.oecd.org``
no tiene ``robots.txt`` (404).

**Referencia de vintages reales** (``vintages_referencia``), para medir la fuga de revisiones:

1. **BCE, Real-Time Database (RTD)** en ``data-api.ecb.europa.eu`` — FUNCIONA. Flujo ``RTD`` (dimensiones
   ``FREQ.REF_AREA.ADJUSTMENT.RT_ECON_CONCEPT.RT_DENOM``; ``S0`` = zona euro de composición cambiante). Las
   vintages NO son una dimensión: son las versiones SDMX de cada observación (``includeHistory=true``:
   ``ACTION, VALID_FROM, VALID_TO``). Sin ``startPeriod`` la petición tarda > 2 min y da HTTP 500 (probado);
   por tramos de pocos años responde en 10-15 s. HICP: ``M.S0.N.P_C_OV.A`` (tasa anual directamente). PIB:
   ``Q.S0.S.G_GDPM_TO_C.E`` (NIVEL encadenado en euros): la tasa interanual se calcula DENTRO de cada vintage
   (nivel(t) / nivel(t-4) de la misma instantánea), así que el cambio de año base no afecta. Probado y
   descartado: ``RTD/..*.G_GDPM_TO_C.`` (clave inválida, 400) y la historia completa de una vez (500).
2. **ALFRED** (copias en FRED de Eurostat y de la OCDE: ``CP0000EZ19M086NEST`` índice HICP EA19 desde 2015,
   ``CLVMNACSCAB1GQEA19`` PIB EA19 desde 2016, ``DEULOLITOAASTSAM`` CLI de Alemania desde 2018-07), leídas con
   ``muestra_eeuu.tiempo_real`` (formulario público, sin clave). Segunda referencia, más corta, y sobre todo
   FECHAS: FRED carga el dato el día de la nota de prensa o poco después. EA19 es composición fija: igual a la
   zona euro de 2015 a 2022; desde 2023 (EA20) difiere un poco.
3. **OCDE** (``DF_STES_REVISIONS``): no tiene PIB; no se usa como referencia de Eurostat (las dos de arriba
   bastan). Para el CLI la referencia son sus propias ediciones (la muestra YA es de vintages).

**Fechas reales de primera publicación** (``fechas_publicacion_real``), larga, varios métodos por periodo:
``rtd`` (primer ``VALID_FROM``: cota SUPERIOR de la publicación real, porque el RTD toma instantáneas en
fechas del BCE), ``alfred`` (primer ``realtime_start``: cota superior muy ajustada, FRED carga el mismo día o
el siguiente) y ``muestra_lags`` (las notas de prensa anotadas en ``lags.yaml``, exactas). El calendario de
Eurostat de la web (``/eurostat/news/release-calendar``) es una aplicación JavaScript sin descarga histórica:
no se usa.
"""
from __future__ import annotations

import hashlib
import time
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import numpy as np
import pandas as pd
import requests

try:
    from . import caducidad, contrato
except ImportError:  # ejecutado como script desde la carpeta examen/
    import caducidad  # type: ignore[no-redef]
    import contrato  # type: ignore[no-redef]

ID_HICP = "eurostat:HICP_EMP.EA"
ID_PIB = "eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EA"
ID_CLI = "oecd:LI_AA.DEU"
IDS = (ID_HICP, ID_PIB, ID_CLI)
#: canónicos por vintage del pipeline (RTD del BCE) y la serie de Eurostat del mismo concepto (la «de antes»)
ID_HICP_RTD = "ecbrtd:M.S0.N.P_C_OV.A"
ID_PIB_RTD = "deriv:PIB_EA_VINTAGES"
EQUIVALENTE = {ID_HICP_RTD: ID_HICP, ID_PIB_RTD: ID_PIB}
IDS_RTD = tuple(EQUIVALENTE)

#: día de la descarga pública (nombre de la caché de Eurostat: se reutiliza mientras exista).
FECHA_DESCARGA = pd.Timestamp("2026-12-21")
USER_AGENT = "revision-datos-publicos/0.1 (python-requests)"
PAUSA_S = 1.5
ORIGEN = "muestra_publica"

API_BCE = "https://data-api.ecb.europa.eu/service/data"
URL_OECD = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES_REVISIONS@DF_STES_REVISIONS,4.0/"
            "DEU.M.LI_AA...")
#: clave del RTD del BCE, frecuencia, tramo de años por petición y qué es el valor.
RTD = {ID_HICP: {"clave": "M.S0.N.P_C_OV.A", "tramo_anios": 4, "valor": "tasa"},
       ID_PIB: {"clave": "Q.S0.S.G_GDPM_TO_C.E", "tramo_anios": 4, "valor": "nivel"},
       # examen completo (familia 3): el paro y el nivel del PIB, con su propio id (``rtd_versiones``; el nivel
       # se compara en nivel, sin pasarlo a tasa)
       "ecbrtd:M.S0.S.L_UNETO.F": {"clave": "M.S0.S.L_UNETO.F", "tramo_anios": 4, "valor": "tasa"},
       "ecbrtd:Q.S0.S.G_GDPM_TO_C.E": {"clave": "Q.S0.S.G_GDPM_TO_C.E", "tramo_anios": 4, "valor": "nivel_sin_tasa"}}
RTD_DESDE = 1995
#: series de FRED/ALFRED que copian la misma fuente (segunda referencia y fechas).
ALFRED = {ID_HICP: {"id": "CP0000EZ19M086NEST", "valor": "indice", "zona": "EA19 (composición fija)"},
          ID_PIB: {"id": "CLVMNACSCAB1GQEA19", "valor": "nivel", "zona": "EA19 (composición fija)"},
          ID_CLI: {"id": "DEULOLITOAASTSAM", "valor": "tasa", "zona": "DEU"}}
#: regla conservadora de la curada (preprocesado.yaml, reglas_conservadoras.macro_eurostat_bce_bis).
REGLA_CURADA = {ID_HICP: "EUROSTAT_HICP", ID_PIB: "EUROSTAT_PIB"}
NOTA_CURADA = "fecha de la curada: regla conservadora de preprocesado.yaml ({regla}); la base daba {base}"

_ultima: dict[str, float] = {}
REGISTRO: dict[str, int] = {"red": 0, "cache": 0}

__all__ = ["IDS", "ID_HICP", "ID_PIB", "ID_CLI", "ID_HICP_RTD", "ID_PIB_RTD", "IDS_RTD", "EQUIVALENTE", "ref_id",
           "cargar", "vintages_referencia", "primera_publicacion",
           "fechas_publicacion_real", "rtd_versiones", "base_eurostat", "REGISTRO"]


# --- Red y caché -------------------------------------------------------------------------------
def carpeta() -> Path:
    p = contrato.carpeta_cache() / "no_eeuu"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _get(url: str, params: dict[str, Any] | None = None, *, timeout: int = 180, intentos: int = 3,
         sub: str = "http") -> bytes:
    """GET con caché por petición (``no_eeuu/<sub>/<hash>``), pausa por host y User-Agent genérico."""
    completa = url + ("?" + urlencode(sorted((params or {}).items())) if params else "")
    destino = carpeta() / sub / hashlib.sha256(completa.encode()).hexdigest()[:16]
    return caducidad.con_cache(destino, sub, lambda: _pedir(url, params, completa, destino, timeout, intentos), REGISTRO)


def _pedir(url: str, params: dict[str, Any] | None, completa: str, destino: Path, timeout: int, intentos: int) -> bytes:
    host = urlparse(url).netloc
    error: Exception | None = None
    for k in range(intentos):
        falta = _ultima.get(host, 0.0) + PAUSA_S - time.monotonic()
        if falta > 0:
            time.sleep(falta)
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
            _ultima[host] = time.monotonic()
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"{r.status_code} en {completa[:160]}")
            r.raise_for_status()
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp = destino.with_suffix(".tmp")
            tmp.write_bytes(r.content)
            tmp.replace(destino)
            (destino.parent / "indice.tsv").open("a", encoding="utf-8").write(f"{destino.name}\t{completa}\n")
            REGISTRO["red"] += 1
            return r.content
        except requests.RequestException as e:
            _ultima[host] = time.monotonic()
            error = e
            time.sleep(3.0 * (k + 1))
    raise RuntimeError(f"sin respuesta de {host}: {error!r}")


def _transporte_eurostat(url: str, params: dict[str, Any]) -> str:
    """Transporte para ``ClienteEurostat`` (sustituye a ``ingesta.comun.http.get``)."""
    return _get(url, params, sub="eurostat_red").decode("utf-8")


# --- Eurostat con el código del repositorio -----------------------------------------------------
@lru_cache(maxsize=1)
def base_eurostat() -> pd.DataFrame:
    """Tabla del pipeline (``fuentes.eurostat.tabla_eurostat``) para HICP v1, v2 y PIB, todas las zonas, con el
    empalme ``HICP_EMP``: fecha de la BASE de trabajo (regla de lags.yaml), vintage ``unico``."""
    from ingesta.mercados_series.fuentes import eurostat as es

    cli = es.ClienteEurostat(transporte=_transporte_eurostat, carpeta=carpeta() / "eurostat", hoy=FECHA_DESCARGA)
    df, _ = es.tabla_eurostat(cli, conjuntos=["prc_hicp_minr", "prc_hicp_manr", "namq_10_gdp"])
    return df


def _regla_curada(sid: str) -> dict[str, Any]:
    from ingesta.mercados_series import preprocesado
    plan = preprocesado.cargar_plan()
    return plan["reglas_conservadoras"]["macro_eurostat_bce_bis"]["reglas"][REGLA_CURADA[sid]]["conservadora"]


def _comprobar_asignacion(sid: str) -> str | None:
    """Qué regla de la curada le toca a ``sid`` según ``preprocesado.asignar_series`` (inventario del repo)."""
    try:
        from ingesta.comun.rutas import resultados_dir
        from ingesta.mercados_series import preprocesado
        t = resultados_dir("mercados_series") / "tablas"
        a = preprocesado.asignar_series(preprocesado.cargar_plan(), preprocesado.cargar_lista(),
                                        pd.read_csv(t / "inventario_series.csv"), pd.read_csv(t / "fiabilidad_c.csv"))
        fila = a[a["id"] == sid]
        return None if fila.empty else f"{fila['seccion'].iloc[0]}/{fila['grupo'].iloc[0]}/{fila['regla'].iloc[0]}"
    except Exception as e:  # noqa: BLE001 — solo es una comprobación
        return f"no comprobada: {e!r}"[:200]


def _eurostat(sid: str, capa: str) -> pd.DataFrame:
    from ingesta.mercados_series import base, preprocesado

    df = base_eurostat()
    df = df[df["serie"] == sid].reset_index(drop=True).copy()
    if capa == "curada":
        nueva = preprocesado.fecha_conservadora(df["fecha_referencia"], df["fecha_publicacion"], _regla_curada(sid))
        cambia = (nueva != df["fecha_publicacion"]).to_numpy()
        texto = [NOTA_CURADA.format(regla=REGLA_CURADA[sid], base=b.date().isoformat())
                 for b in df.loc[cambia, "fecha_publicacion"]]
        df.loc[cambia, "nota"] = (df.loc[cambia, "nota"].fillna("") + "; " + pd.Series(texto, index=df.index[cambia]))
        df["fecha_publicacion"] = nueva.to_numpy()
    primera = pd.Timestamp(base.VINTAGE_PRIMERA_DESCARGA["eurostat"])
    df["vintage"] = np.where(df["fecha_publicacion"] <= primera, primera.date().isoformat(),
                             df["fecha_publicacion"].dt.strftime("%Y-%m-%d"))
    return df


# --- OCDE con el código del repositorio ---------------------------------------------------------
@lru_cache(maxsize=1)
def crudo_oecd() -> pd.DataFrame:
    """``DF_STES_REVISIONS`` de Alemania (todas las ediciones), leído con ``fuentes.oecd.leer_csv_revisiones``."""
    from ingesta.mercados_series.fuentes import oecd
    return oecd.leer_csv_revisiones(_get(URL_OECD, {"format": "csvfile"}, sub="oecd"))


def _oecd() -> pd.DataFrame:
    from ingesta.mercados_series.fuentes import oecd
    return oecd.tabla_oecd("DEU", "LI_AA", crudo_oecd())


# --- RTD del BCE con el cargador del pipeline -------------------------------------------------------
def ref_id(id_: str) -> str:
    """Id de Eurostat del mismo concepto (las referencias RTD/ALFRED y lags.yaml se indexan por él)."""
    return EQUIVALENTE.get(id_, id_)


def _carpetas_crudo_rtd() -> list[Path]:
    """Carpetas raíz con descargas del RTD: la del corpus (si hay ``INGESTA_CORPUS_DIR``) y la de esta revisión."""
    import os
    out = []
    if os.environ.get("INGESTA_CORPUS_DIR"):
        out.append(Path(os.environ["INGESTA_CORPUS_DIR"]) / "mercados_series" / "crudo" / "bce_rtd")
    out.append(carpeta() / "bce_rtd")
    return out


@lru_cache(maxsize=1)
def crudo_rtd_pipeline() -> dict[str, pd.DataFrame]:
    """Crudo del RTD leído con ``fuentes.bce_rtd.leer_descarga`` (la última descarga completa); si no hay ninguna,
    ``fuentes.bce_rtd.descargar`` (reanudable, ~1 h) en la caché de la revisión."""
    from ingesta.mercados_series.fuentes import bce_rtd
    for raiz in _carpetas_crudo_rtd():
        try:
            return bce_rtd.leer_descarga(raiz)
        except FileNotFoundError:
            continue
    raiz = carpeta() / "bce_rtd"
    bce_rtd.descargar(raiz=raiz)
    return bce_rtd.leer_descarga(raiz)


@lru_cache(maxsize=2)
def _rtd_pipeline(id_: str) -> pd.DataFrame:
    """Tabla del pipeline (``fuentes.bce_rtd``) de ``ID_HICP_RTD`` o ``ID_PIB_RTD`` (tasa interanual dentro de cada
    vintage, como ``base.derivar_pib_ea_vintages``). ``vintage_exacto``: la curada no la toca (capa = base)."""
    from ingesta.mercados_series.fuentes import bce_rtd
    crudos = crudo_rtd_pipeline()
    if id_ == ID_PIB_RTD:
        nivel = bce_rtd.tabla_rtd({bce_rtd.ID_PIB_NIVEL: crudos[bce_rtd.ID_PIB_NIVEL]})
        return bce_rtd.interanual_por_vintage(nivel)
    return bce_rtd.tabla_rtd({id_: crudos[id_]})


def _crudo_local_rtd(clave: str) -> list[pd.DataFrame] | None:
    """CSV crudos ya descargados de ``clave`` (última descarga completa), parseados con ``fuentes.bce.parsear_csv``."""
    import json
    from ingesta.mercados_series.fuentes.bce import parsear_csv
    for raiz in _carpetas_crudo_rtd():
        if not raiz.exists():
            continue
        for d in sorted(raiz.glob("[0-9]" * 8), reverse=True):
            m = d / "manifiesto.json"
            if not m.exists():
                continue
            man = json.loads(m.read_text(encoding="utf-8"))
            for s in man.get("series", {}).values():
                if s.get("clave") == clave and s.get("completa"):
                    return [parsear_csv((d / f).read_text(encoding="utf-8")) for f in s["ficheros"]]
    return None


# --- API pública: muestra ------------------------------------------------------------------------
def cargar(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA, capa: str = "curada") -> pd.DataFrame:
    """Muestra pública de ``id_`` en el contrato de la revisión, ``origen='muestra_publica'``, solo lo visible en
    ``corte``. ``capa``: ``'curada'`` (fecha que ven los agentes) o ``'base'`` (base de trabajo, sin la regla
    conservadora del preprocesado). En la OCDE las dos capas coinciden."""
    if capa not in ("curada", "base"):
        raise ValueError("capa: 'curada' o 'base'")
    if id_ == ID_CLI:
        df = _oecd()
    elif id_ in (ID_HICP, ID_PIB):
        df = _eurostat(id_, capa)
    elif id_ in IDS_RTD:
        df = _rtd_pipeline(id_).copy()
    else:
        raise KeyError(f"{id_} no es de este módulo (fuera de EE. UU.: {IDS + IDS_RTD})")
    df = df[df["fecha_publicacion"] <= pd.Timestamp(corte)].copy()
    df["origen"] = ORIGEN
    return contrato.validar(df)


# --- Referencia: RTD del BCE ----------------------------------------------------------------------
def rtd_versiones(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Versiones del RTD (``includeHistory``): ``fecha_referencia, valid_from (UTC), valor`` (valor del RTD:
    tasa del HICP o NIVEL del PIB). Solo las cargadas hasta ``corte`` (incluido)."""
    from ingesta.mercados_series.fuentes.bce import fecha_periodo, parsear_csv

    e = RTD[ref_id(id_)]
    trimestral = e["clave"].startswith("Q")
    fin_anio = pd.Timestamp(corte).year

    def pedir(ini: pd.Period, fin: pd.Period) -> list[pd.DataFrame]:
        """Un tramo de periodos; si el servidor no puede (504/500: muchas versiones), se parte en dos."""
        try:
            txt = _get(f"{API_BCE}/RTD/{e['clave']}", {"format": "csvdata", "includeHistory": "true",
                                                        "detail": "dataonly", "startPeriod": str(ini).replace("Q", "-Q"),
                                                        "endPeriod": str(fin).replace("Q", "-Q")},
                       sub="rtd", timeout=170, intentos=2).decode("utf-8")
        except RuntimeError:
            if ini == fin:
                raise
            n = (fin - ini).n
            medio = ini + n // 2
            return pedir(ini, medio) + pedir(medio + 1, fin)
        d = parsear_csv(txt)
        return [d] if len(d) else []

    partes = _crudo_local_rtd(e["clave"])          # mismas peticiones ya descargadas (corpus o caché): no se repiten
    if partes is None:
        partes = []
        f = "Q" if trimestral else "M"
        for a in range(RTD_DESDE, fin_anio + 1, e["tramo_anios"]):
            b = min(a + e["tramo_anios"] - 1, fin_anio)
            partes += pedir(pd.Period(f"{a}-01", f), pd.Period(f"{b}-12", f))
    d = pd.concat([x for x in partes if len(x)], ignore_index=True).drop_duplicates()
    d = d[(d["ACTION"].fillna("Replace") != "Delete") & d["OBS_VALUE"].notna()]
    out = pd.DataFrame({"fecha_referencia": fecha_periodo(d["TIME_PERIOD"]).to_numpy(),
                        "valid_from": d["VALID_FROM"].to_numpy(), "valor": d["OBS_VALUE"].to_numpy()})
    tope = (pd.Timestamp(corte) + pd.Timedelta(days=1)).tz_localize("Europe/Berlin").tz_convert("UTC")
    out = out[out["valid_from"] < tope]
    # Anomalías del RTD: una versión cargada más de 3 días ANTES del fin de su periodo no puede ser una
    # publicación (el flash del HICP sale, como pronto, el último hábil del mes). Medido: una sola, el HICP de
    # 2007-01 con VALID_FROM 2007-01-10 (1,9: parece el flash de diciembre de 2006 mal etiquetado). Fuera.
    fin = out["fecha_referencia"] + (pd.offsets.QuarterEnd(0) if trimestral else pd.offsets.MonthEnd(0))
    anomala = out["valid_from"].dt.tz_localize(None) < fin - pd.Timedelta(days=3)
    out = out[~anomala]
    out.attrs["anomalias_descartadas"] = int(anomala.sum())
    return out.drop_duplicates().sort_values(["fecha_referencia", "valid_from"]).reset_index(drop=True)


def _instantaneas(versiones: pd.DataFrame) -> pd.DataFrame:
    """De versiones (``fecha_referencia, fecha_vintage, valor``: cada fila vale desde su vintage hasta la
    siguiente del mismo periodo) a instantáneas: una columna por vintage, una fila por periodo."""
    v = versiones.sort_values(["fecha_referencia", "fecha_vintage"])
    ancho = v.pivot_table(index="fecha_vintage", columns="fecha_referencia", values="valor", aggfunc="last")
    return ancho.sort_index().ffill().T     # filas = periodo, columnas = vintage


def _tasa_por_vintage(versiones: pd.DataFrame, retardo: int) -> pd.DataFrame:
    """Tasa interanual (%) DENTRO de cada vintage: ``100·(x_t / x_{t-retardo} − 1)``. Devuelve versiones
    compactadas (solo cuando la tasa del periodo cambia de una vintage a otra)."""
    ins = _instantaneas(versiones)
    ins = ins.sort_index()
    tasa = 100.0 * (ins / ins.shift(retardo) - 1.0)
    # el desplazamiento tiene que ser por calendario, no por fila: comprobar que el índice es regular
    freq = "QS" if retardo == 4 else "MS"
    completo = pd.date_range(ins.index.min(), ins.index.max(), freq=freq)
    if len(completo) != len(ins.index):
        ins = ins.reindex(completo)
        tasa = 100.0 * (ins / ins.shift(retardo) - 1.0)
    largo = tasa.stack(future_stack=True).dropna().rename("valor").reset_index()
    largo.columns = ["fecha_referencia", "fecha_vintage", "valor"]
    largo = largo.sort_values(["fecha_referencia", "fecha_vintage"])
    previo = largo.groupby("fecha_referencia")["valor"].shift()
    return largo[previo.isna() | (np.round(largo["valor"] - previo, 8) != 0)].reset_index(drop=True)


def _alfred_tiempo_real(alfred_id: str, corte: pd.Timestamp) -> pd.DataFrame:
    try:
        from . import muestra_eeuu  # type: ignore[attr-defined]
    except ImportError:
        import muestra_eeuu  # type: ignore[no-redef]
    return muestra_eeuu.tiempo_real(alfred_id, corte)


def vintages_referencia(id_: str, fuente: str = "rtd", corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Vintages reales de referencia, tabla larga ``fecha_referencia, vintage, fecha_vintage, valor, fuente_ref``:
    una fila por valor nuevo o revisado (como ALFRED ``output_type=1``).

    ``fuente``: ``'rtd'`` (BCE, HICP y PIB desde 2001), ``'alfred'`` (copias de FRED: HICP desde 2015, PIB desde
    2016, CLI desde 2018) u ``'oecd'`` (solo el CLI: sus ediciones). HICP y PIB en tasa interanual (%) como la
    serie del repo; el PIB del RTD y de ALFRED y el índice HICP de ALFRED se pasan a tasa dentro de cada vintage.
    """
    ref = ref_id(id_)
    if fuente == "rtd":
        if ref not in RTD:
            raise KeyError(f"el RTD no tiene {id_}")
        v = rtd_versiones(ref, corte)
        v = v.assign(fecha_vintage=v["valid_from"].dt.tz_convert("Europe/Berlin").dt.tz_localize(None).dt.normalize())
        v = v.sort_values("valid_from").drop_duplicates(["fecha_referencia", "fecha_vintage"], keep="last")
        v = v[["fecha_referencia", "fecha_vintage", "valor"]]
        if RTD[ref]["valor"] == "nivel":
            v = _tasa_por_vintage(v, 4)
        etiqueta = f"BCE RTD {RTD[ref]['clave']}"
    elif fuente == "alfred":
        e = ALFRED[ref]
        tr = _alfred_tiempo_real(e["id"], corte)
        tr = tr[~tr["ausente"]]
        v = pd.DataFrame({"fecha_referencia": tr["date"], "fecha_vintage": tr["realtime_start"], "valor": tr["value"]})
        if e["valor"] in ("nivel", "indice"):
            v = _tasa_por_vintage(v, 4 if ref == ID_PIB else 12)
        etiqueta = f"ALFRED {e['id']} ({e['zona']})"
    elif fuente == "oecd":
        if ref != ID_CLI:
            raise KeyError("la referencia 'oecd' solo es para el CLI")
        t = _oecd()
        t = t[t["fecha_publicacion"] <= pd.Timestamp(corte)]
        v = pd.DataFrame({"fecha_referencia": t["fecha_referencia"],
                          "fecha_vintage": pd.to_datetime(t["vintage"], format="%Y-%m"), "valor": t["valor"]})
        etiqueta = "OCDE DF_STES_REVISIONS (ediciones; fecha_vintage = día 1 del mes de la edición)"
    else:
        raise ValueError("fuente: 'rtd', 'alfred' u 'oecd'")
    v = v.sort_values(["fecha_referencia", "fecha_vintage"]).reset_index(drop=True)
    fmt = "%Y-%m" if fuente == "oecd" else "%Y-%m-%d"
    v["vintage"] = v["fecha_vintage"].dt.strftime(fmt)
    v["fuente_ref"] = etiqueta
    return v[["fecha_referencia", "vintage", "fecha_vintage", "valor", "fuente_ref"]]


def primera_publicacion(id_: str, fuente: str = "rtd", corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Primer valor de cada periodo en la referencia: ``fecha_referencia, fecha_vintage, valor, fuente_ref``.

    El primer periodo de la referencia entra con TODA la historia de golpe (primera vintage del RTD o de ALFRED):
    esos periodos no son una «primera publicación» y se marcan con ``carga_inicial=True``."""
    v = vintages_referencia(id_, fuente, corte)
    p = v.drop_duplicates("fecha_referencia", keep="first").reset_index(drop=True)
    p["carga_inicial"] = p["fecha_vintage"] == v["fecha_vintage"].min()
    return p[["fecha_referencia", "fecha_vintage", "valor", "fuente_ref", "carga_inicial"]]


# --- Fechas reales de primera publicación --------------------------------------------------------
def _muestras_lags(id_: str) -> pd.DataFrame:
    """Publicaciones reales anotadas en ``lags.yaml`` (``tramos[].muestras``) de la clave de la serie."""
    from ingesta.mercados_series import catalogo
    clave = {ID_PIB: "EUROSTAT_PIB", ID_HICP: "CPIAUCSL"}.get(ref_id(id_))
    if clave is None:
        return pd.DataFrame(columns=["fecha_referencia", "fecha_real", "fuente"])
    filas = [{"fecha_referencia": pd.Timestamp(str(m["periodo"])), "fecha_real": pd.Timestamp(str(m["publicado"])),
              "fuente": str(m["fuente"])}
             for t in catalogo.cargar_lags()[clave].get("tramos") or [] for m in t.get("muestras") or []]
    return pd.DataFrame(filas, columns=["fecha_referencia", "fecha_real", "fuente"])


def fechas_publicacion_real(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Primera publicación real (o su mejor cota) de cada periodo, por método: ``fecha_referencia, metodo,
    fecha_real, tipo, fuente, carga_inicial``.

    - ``rtd``: primer ``VALID_FROM`` del periodo en el RTD (día de Fráncfort). Casi siempre cota SUPERIOR: el RTD
      guarda instantáneas en fechas del BCE, no cada nota de prensa (el HICP flash de 2008-09 sí está el
      2008-09-30; el de 2008-10, no: aparece el 2008-11-05; desde 2015 apenas recoge el flash). Excepción: alguna
      vintage UN DÍA ANTES de la nota de prensa (PIB de 2020-T1 y HICP de 2020-04 y 2026-04 el día 29, con la nota
      el 30: datos que el BCE recibe antes de su reunión). PIB: el RTD guarda NIVELES, y su primera vintage es la
      estimación t+65, no el flash de la TASA (t+45 hasta 2015, t+30 desde 2016): para la tasa interanual del
      repo es una cota muy holgada (un «antes de la cota» no es fuga).
    - ``alfred``: primer ``realtime_start`` en la copia de FRED (HICP definitivo hacia el día 17 de M+1, no el
      flash; PIB desde el flash preliminar t+30 de 2016; CLI: el día de cada edición de la OCDE).
    - ``muestra_lags``: notas de prensa anotadas en ``lags.yaml`` (exactas, pocas).
    """
    partes = []
    ref = ref_id(id_)
    if ref in RTD:
        p = primera_publicacion(id_, "rtd", corte)
        partes.append(pd.DataFrame({"fecha_referencia": p["fecha_referencia"], "metodo": "rtd",
                                    "fecha_real": p["fecha_vintage"], "carga_inicial": p["carga_inicial"],
                                    "tipo": "primera vintage del RTD (cota superior)", "fuente": p["fuente_ref"]}))
    try:
        p = primera_publicacion(id_, "alfred", corte)
        tipo = {ID_HICP: "HICP definitivo (FRED no carga el flash)", ID_PIB: "primera estimación con nivel en FRED",
                ID_CLI: "edición de la OCDE cargada en FRED"}[ref]
        partes.append(pd.DataFrame({"fecha_referencia": p["fecha_referencia"], "metodo": "alfred",
                                    "fecha_real": p["fecha_vintage"], "carga_inicial": p["carga_inicial"],
                                    "tipo": tipo, "fuente": p["fuente_ref"]}))
    except Exception as e:  # noqa: BLE001 — ALFRED es opcional: se informa
        partes.append(pd.DataFrame({"fecha_referencia": [pd.NaT], "metodo": ["alfred"], "fecha_real": [pd.NaT],
                                    "carga_inicial": [False], "tipo": ["no disponible"], "fuente": [repr(e)[:200]]}))
    m = _muestras_lags(id_)
    if len(m):
        partes.append(m.assign(metodo="muestra_lags", tipo="nota de prensa anotada en lags.yaml", carga_inicial=False))
    out = pd.concat(partes, ignore_index=True)
    out = out[out["fecha_referencia"].notna()]
    return out[["fecha_referencia", "metodo", "fecha_real", "tipo", "fuente", "carga_inicial"]].reset_index(drop=True)


if __name__ == "__main__":
    for sid in IDS:
        d = cargar(sid)
        print(f"{sid}: {len(d)} filas, {d['fecha_referencia'].min().date()} → {d['fecha_referencia'].max().date()}, "
              f"vintages {d['vintage'].nunique()}, métodos {sorted(d['metodo_publicacion'].unique())}")
        if sid in REGLA_CURADA:
            print("   asignación de la curada según el repo:", _comprobar_asignacion(sid))
    print("peticiones:", REGISTRO)
