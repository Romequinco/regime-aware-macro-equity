"""Real-Time Database (RTD) del BCE: PIB, HICP y paro de la zona euro POR VINTAGE (Tema 1).

Por qué (revisión externa, ``notebooks/fase2/revision_mercados/``): Eurostat y el Data Portal del BCE solo dan el
valor de HOY; la base hacía solo-añadir desde la primera descarga (2026-10-13) y todo lo anterior llevaba el valor
revisado («posible fuga de revisiones»). Medido en el PIB de la zona euro: el 88,5 % de los trimestres de 2007→
tiene hoy un valor distinto del primero publicado (0,43 puntos de media, máximo 1,6, sesgo +0,27). El RTD guarda
las instantáneas que el BCE tomó de cada serie desde 2001: con él, cada valor se ve como se publicó.

**Fuente.** ``data-api.ecb.europa.eu/service/data/RTD/<clave>`` (la misma API que ``fuentes.bce``), gratuita y sin
clave. Flujo ``RTD``, dimensiones ``FREQ.REF_AREA.ADJUSTMENT.RT_ECON_CONCEPT.RT_DENOM``; ``S0`` = zona euro de
composición cambiante («moving concept»). Las vintages NO son una dimensión: son las versiones SDMX de cada
observación (``includeHistory=true`` → ``ACTION, VALID_FROM, VALID_TO``). Series (``SERIES_RTD``):

- ``ecbrtd:Q.S0.S.G_GDPM_TO_C.E``: PIB a precios de mercado, volumen encadenado (NIVEL; el RTD no tiene tasa). La
  tasa interanual se calcula DENTRO de cada vintage (``interanual_por_vintage``: nivel(t)/nivel(t−4) de la misma
  instantánea; el cambio de año base no afecta) y va como ``PIB_EA_VINTAGES`` (``deriv:PIB_EA_VINTAGES``, alias
  ``PIB_EA``), que construye ``base.derivar_pib_ea_vintages`` como el empalme del PIB de EE. UU.
- ``ecbrtd:M.S0.N.P_C_OV.A``: HICP general, tasa anual (alias ``HICP_EA``).
- ``ecbrtd:M.S0.S.L_UNETO.F``: paro estandarizado, % de la población activa (alias ``PARO_EA``).
- El HICP subyacente de la curada (sin energía, alimentos, alcohol ni tabaco, ``XEF000``) NO está en el RTD: el
  RTD tiene ``P_C_XEFUN`` (sin energía ni alimentos NO elaborados), otro concepto. No se sustituye.

**Cómo se fecha** (``tabla_rtd``), una fila por valor nuevo o revisado (como ALFRED ``output_type=1``):

- ``metodo_publicacion = 'vintage_exacto'``; ``vintage`` = día de ``VALID_FROM`` en Fráncfort (``AAAA-MM-DD``).
- ``VALID_FROM`` es la hora de CARGA del BCE, casi siempre posterior a la nota de prensa de Eurostat, pero no
  siempre: PIB 2020T1 y HICP 2020-04 y 2026-04 se cargaron el día 29 con la nota el 30 (datos que el BCE recibe
  antes de su reunión). Por eso se fecha con un MARGEN de un hábil: publicador ``ecb_rtd`` de
  ``config/publicaciones.yaml`` (00:00 de Fráncfort del hábil TARGET siguiente al día de ``VALID_FROM``) →
  ``disponible_utc``; ``fecha_publicacion`` = primera decisión (16:30 America/New_York) tras él, es decir, la del
  hábil TARGET siguiente. ``disponible_utc`` es ese instante (``VALID_FROM`` + margen) y no ``VALID_FROM`` porque el
  contrato exige ``fecha_publicacion == primera_decision(disponible_utc)``.
- Varias versiones del mismo periodo el mismo día: la última. Versiones con el mismo valor que la anterior del
  periodo: fuera (el RTD recarga la serie entera en cada vintage).
- Anomalía (``DIAS_ANOMALIA``): una versión cargada más de 3 días ANTES del fin de su periodo no puede ser una
  publicación (el flash del HICP sale, como pronto, el último hábil del mes). Medido: una, HICP 2007-01 con
  ``VALID_FROM`` 2007-01-10 (parece el flash de 2006-12 mal etiquetado). Se descarta y se cuenta. En el paro, además,
  la cota inferior ``cota_inferior_dias`` (t+27): esa misma carga del 2007-01-10 traía el paro de 2006-12 a t+10
  (revisión externa E05); se descarta y 2006-12 se ve desde la vintage siguiente (2007-03-07).
- ``Delete`` seguido de ``Replace`` en menos de un día es una recarga (el RTD borra y repone con un segundo de
  diferencia): se ignora. Un ``Delete`` sin reposición, o un ``Replace`` con el valor vacío, deja una fila nula con
  ``NOTA_BORRADA`` (medido: PIB de 1991-1994 retirado de 2005-11-30 a 2006-02-01 y HICP de 1991-1996 en 2016-2017 y
  desde 2024-04-10; nada del backtest).
- Paro: los huecos del RTD (más de ``HUECO_DIAS`` días entre vintages: 2022, 2024-25 y 2026) se rellenan con las
  vintages de la base de vintages de Eurostat (``ei_lm_m_vtg``, ``EA``), cada una fechada el día de su publicación
  (``revdate``, publicador ``eurostat``) y con ``NOTA_RELLENO`` (``rellenar_huecos``). Se descarga con el RTD.
- Periodos de la PRIMERA vintage (2001-01-03, trae toda la historia de golpe): valor de esa vintage, visibles
  desde ella, con ``NOTA_ANTERIOR_RTD``. Sin fuga: en 2001 esos periodos ya estaban publicados.

**Descarga** (``descargar``): por tramos de ``TRAMO_ANIOS`` años de periodos (sin ``startPeriod``/``endPeriod`` la
petición da HTTP 500 tras más de 2 minutos); un 500/504 parte el tramo en dos hasta un periodo. Despacio: al menos
``PAUSA_S`` segundos entre peticiones, User-Agent genérico (``USER_AGENT``: no el de ``ingesta.comun.http``, que
nombra el proyecto) y ``robots.txt`` respetado (``data-api.ecb.europa.eu`` redirige a ``data.ecb.europa.eu``, cuyo
``robots.txt`` no veta ``/service/``; comprobado el 2026-12-22). Caché en el crudo del corpus
(``<corpus>/mercados_series/crudo/bce_rtd/<AAAAMMDD>/``, ``almacen.corpus_dir``: respeta ``INGESTA_CORPUS_DIR``):
un CSV por tramo y ``manifiesto.json`` con los ficheros de cada serie y si la descarga terminó. Reanudable: una
descarga a medias de hace ``DIAS_REANUDAR`` días o menos se continúa (los tramos ya bajados no se repiten).
``sin_red``: la última descarga completa.

CLI: ``python -m ingesta.mercados_series descargar-bce-rtd`` (o ``python -m ingesta.mercados_series.fuentes.bce_rtd``).
Datos solo en local; al repositorio, código y recuentos sin valores (``tablas/bce_rtd_verificacion.csv``).
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ingesta.mercados_series import almacen, visibilidad
from ingesta.mercados_series.contrato import COLUMNAS_SERIES, UTC, primera_decision_vec, vacio_series, validar_series
from ingesta.mercados_series.fuentes.bce import API_BCE, fecha_periodo, parsear_csv

TEMA = "mercados_series"
FUENTE = "bce_rtd"
PUBLICADOR = "ecb_rtd"
FLUJO = "RTD"
USER_AGENT = "python-requests/2 (descarga de datos publicos)"
PAUSA_S = 1.5
TRAMO_ANIOS = 4
DESDE_ANIO = 1990
DIAS_ANOMALIA = 3
DIAS_REANUDAR = 2
HUSO_BCE = "Europe/Berlin"
LICENCIA = "BCE: reutilización libre con cita de la fuente (ecb.europa.eu, «Reuse of ECB statistics»)"

SERIES_RTD: dict[str, dict[str, Any]] = {
    "ecbrtd:Q.S0.S.G_GDPM_TO_C.E": {
        "clave": "Q.S0.S.G_GDPM_TO_C.E", "frecuencia": "trimestral", "valor": "nivel",
        "nombre": "PIB real de la zona euro (composición cambiante), volumen encadenado, nivel por vintage (RTD del BCE)",
        "unidad": "millones de euros, volumen encadenado (año base del vintage)"},
    "ecbrtd:M.S0.N.P_C_OV.A": {
        "clave": "M.S0.N.P_C_OV.A", "frecuencia": "mensual", "valor": "tasa",
        "nombre": "HICP general de la zona euro (composición cambiante), tasa anual, por vintage (RTD del BCE)",
        "unidad": "% interanual"},
    "ecbrtd:M.S0.S.L_UNETO.F": {
        "clave": "M.S0.S.L_UNETO.F", "frecuencia": "mensual", "valor": "tasa",
        "nombre": "Tasa de paro estandarizada de la zona euro (composición cambiante), por vintage (RTD del BCE)",
        "unidad": "% población activa",
        # revisión externa E05 (2026-12-22): 2006-12 cargado el 2007-01-10 (t+10), cuando Eurostat publicaba a t+30-40;
        # es la misma carga mal fechada que la anomalía del HICP 2007-01. Lo más pronto que Eurostat ha publicado el
        # paro es t+27 (cota inferior de bce_rtd_verificacion): una versión anterior se descarta como anomalía.
        "cota_inferior_dias": 27},
}
ID_PIB_NIVEL = "ecbrtd:Q.S0.S.G_GDPM_TO_C.E"
ID_PIB_INTERANUAL = "deriv:PIB_EA_VINTAGES"
UNIDAD_PIB_INTERANUAL = "% interanual"

NOTA_ANTERIOR_RTD = ("anterior al RTD: valor de la primera vintage del RTD ({v}), visible desde ella (en {v} ya estaba "
                     "publicado: sin fuga de revisiones posteriores)")
NOTA_BORRADA = "observación borrada o vacía en el RTD (sin reposición): sin valor desde esta vintage"
NOTA_INTERANUAL = ("tasa interanual calculada dentro de cada vintage del RTD del BCE (nivel(t)/nivel(t-4) de la misma "
                   "instantánea de ecbrtd:Q.S0.S.G_GDPM_TO_C.E)")
# Relleno de los huecos del RTD en el paro con las vintages de Eurostat (base de vintages de los «euro indicators»,
# ``ei_lm_m_vtg``: cada vintage guardada con su fecha de publicación, ``revdate``). Medido el 2026-12-22: el RTD no tiene
# vintages del paro del 2024-03-06 al 2025-07-23 (504 días), del 2022-04-13 al 2022-07-20 y del 2026-06-10 al
# 2026-09-09; su cadencia normal es de 3 a 9 semanas. Eurostat sí publicó esos meses. Evidencia de que ``revdate`` es la
# fecha de publicación: coincide con las notas de prensa de lags.yaml en 2023-09 (2023-11-03) y 2026-01 (2026-03-04) y
# es posterior en 2023-11 (2024-01-18 frente a la nota del 2024-01-09: lado seguro); y fuera de los huecos nunca es
# posterior a la carga del RTD (mediana: 27 días antes).
ID_PARO = "ecbrtd:M.S0.S.L_UNETO.F"
API_EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data"
RELLENO_PARO = {"flujo": "EI_LM_M_VTG", "clave": "M.PC_ACT.SA.T.TOTAL.EA.", "desde": "2000-01",
                "fichero": "eurostat_EI_LM_M_VTG_EA.csv"}
CLAVE_RELLENO = "eurostat:EI_LM_M_VTG.EA"      # clave del crudo del relleno en el diccionario de crudos
HUECO_DIAS = 75                                # más días entre dos vintages del RTD = hueco que se rellena
MESES_REVISION_RELLENO = 12                    # el relleno toca también los 12 meses anteriores al último del RTD
PUBLICADOR_RELLENO = "eurostat"                # 11:00 de Luxemburgo del día de publicación (revdate)
NOTA_RELLENO = ("hueco del RTD del BCE: vintage de Eurostat (ei_lm_m_vtg, EA, publicada el {v}), fechada con su "
                "publicación; el RTD vuelve en su vintage siguiente")
NOTA_INTERANUAL_RETIRADA = "sin nivel de t o t-4 en esta vintage del RTD: la tasa interanual deja de estar disponible"

Transporte = Callable[[str, dict[str, Any]], str]

__all__ = ["SERIES_RTD", "ID_PIB_NIVEL", "ID_PIB_INTERANUAL", "PUBLICADOR", "FUENTE", "NOTA_ANTERIOR_RTD",
           "ClienteRtd", "ErrorRtd", "tramos", "versiones", "tabla_serie", "tabla_rtd", "interanual_por_vintage",
           "descargar", "leer_descarga", "main"]


class ErrorRtd(RuntimeError):
    """El servidor del BCE no responde (500/502/503/504/429 o red) tras los reintentos."""


# --- Red y caché ------------------------------------------------------------------------------------
def _transporte_requests(url: str, params: dict[str, Any]) -> str:
    import requests

    r = requests.get(url, params=params, timeout=170,
                     headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
    if r.status_code in (429, 500, 502, 503, 504):
        raise ErrorRtd(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r.text


class ClienteRtd:
    """Peticiones al RTD con pausa, reintentos y caché por tramo en una carpeta de descarga.

    ``transporte``: ``(url, params) -> texto`` (por defecto ``requests`` con ``USER_AGENT``; los tests pasan uno
    sintético). ``peticiones`` cuenta las que salen a la red y ``cache`` las servidas de disco.
    """

    def __init__(self, carpeta: Path, *, transporte: Transporte | None = None, pausa: float = PAUSA_S,
                 intentos: int = 2, dormir: Callable[[float], None] = time.sleep):
        self.carpeta = Path(carpeta)
        self._transporte = transporte or _transporte_requests
        self.pausa = pausa
        self.intentos = intentos
        self._dormir = dormir
        self._ultima = 0.0
        self.peticiones = 0
        self.cache = 0

    @staticmethod
    def nombre(clave: str, ini: str, fin: str) -> str:
        return f"{clave}_{ini}_{fin}.csv"

    def tramo(self, clave: str, ini: str, fin: str) -> str:
        """CSV de las versiones de ``clave`` con periodos de ``ini`` a ``fin`` (``AAAA-MM`` o ``AAAA-Qn``)."""
        params = {"format": "csvdata", "includeHistory": "true", "startPeriod": ini, "endPeriod": fin}
        return self.fichero(f"{API_BCE}/{FLUJO}/{clave}", params, self.nombre(clave, ini, fin))

    def fichero(self, url: str, params: dict[str, Any], nombre: str) -> str:
        """GET de ``url`` con caché en ``<carpeta>/<nombre>`` (pausa, reintentos y User-Agent genérico)."""
        destino = self.carpeta / nombre
        if destino.exists():
            self.cache += 1
            return destino.read_text(encoding="utf-8")
        error: Exception | None = None
        for k in range(self.intentos):
            falta = self._ultima + self.pausa - time.monotonic()
            if falta > 0:
                self._dormir(falta)
            try:
                texto = self._transporte(url, params)
                self._ultima = time.monotonic()
                break
            except Exception as e:  # noqa: BLE001 — red o HTTP: se reintenta y, si no, se parte el tramo
                self._ultima = time.monotonic()
                error = e
                if k + 1 < self.intentos:
                    self._dormir(3.0 * (k + 1))
        else:
            raise ErrorRtd(f"sin respuesta para {nombre}: {error!r}")
        self.peticiones += 1
        self.carpeta.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(".csv.tmp")
        tmp.write_text(texto, encoding="utf-8")
        os.replace(tmp, destino)
        return texto


def _periodo_txt(p: pd.Period) -> str:
    return str(p).replace("Q", "-Q") if p.freqstr.startswith("Q") else str(p)


def tramos(frecuencia: str, desde: int = DESDE_ANIO, hasta: int | None = None,
           anios: int = TRAMO_ANIOS) -> list[tuple[pd.Period, pd.Period]]:
    """Tramos de periodos ``(ini, fin)`` de ``anios`` años, de ``desde`` al año ``hasta`` (por defecto, el actual)."""
    f = "Q" if frecuencia == "trimestral" else "M"
    hasta = hasta or pd.Timestamp.now(tz=HUSO_BCE).year
    return [(pd.Period(f"{a}-01", f), pd.Period(f"{min(a + anios - 1, hasta)}-12", f))
            for a in range(desde, hasta + 1, anios)]


def _pedir(cli: ClienteRtd, clave: str, ini: pd.Period, fin: pd.Period, ficheros: list[str],
           log: Callable[[str], None]) -> None:
    """Un tramo; si el servidor no puede (500/504: muchas versiones), se parte en dos hasta un solo periodo."""
    a, b = _periodo_txt(ini), _periodo_txt(fin)
    try:
        cli.tramo(clave, a, b)
    except ErrorRtd:
        if ini == fin:
            raise
        medio = ini + (fin - ini).n // 2
        log(f"  {clave} {a}..{b}: el servidor no responde, se parte en dos")
        _pedir(cli, clave, ini, medio, ficheros, log)
        _pedir(cli, clave, medio + 1, fin, ficheros, log)
        return
    ficheros.append(ClienteRtd.nombre(clave, a, b))


# --- Carpeta de descarga y manifiesto ----------------------------------------------------------------
def carpeta_crudo() -> Path:
    return almacen.corpus_dir(TEMA) / "crudo" / FUENTE


def _manifiesto(carpeta: Path) -> dict[str, Any]:
    ruta = carpeta / "manifiesto.json"
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}


def _guardar_manifiesto(carpeta: Path, m: dict[str, Any]) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    tmp = carpeta / "manifiesto.json.tmp"
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, carpeta / "manifiesto.json")


def _descargas(raiz: Path) -> list[Path]:
    return sorted(p for p in raiz.glob("[0-9]" * 8) if p.is_dir()) if raiz.exists() else []


def _carpeta_descarga(raiz: Path, hoy: pd.Timestamp) -> Path:
    """La descarga a medias más reciente si empezó hace ``DIAS_REANUDAR`` días o menos; si no, una nueva de hoy."""
    for p in reversed(_descargas(raiz)):
        if not _manifiesto(p).get("completa") and (hoy - pd.Timestamp(p.name)).days <= DIAS_REANUDAR:
            return p
        break
    return raiz / f"{hoy:%Y%m%d}"


def descargar(*, raiz: Path | None = None, series: list[str] | None = None, transporte: Transporte | None = None,
              hoy: Any = None, desde: int = DESDE_ANIO, hasta: int | None = None, anios: int = TRAMO_ANIOS,
              pausa: float = PAUSA_S, registro: Callable[[str], None] | None = None) -> Path:
    """Descarga (reanudable) las versiones de ``series`` (por defecto, todas las de ``SERIES_RTD``).

    Devuelve la carpeta de la descarga, con ``manifiesto.json`` (``completa: true`` al terminar)."""
    log = registro or print
    raiz = Path(raiz) if raiz is not None else carpeta_crudo()
    hoy = pd.Timestamp(hoy).normalize() if hoy is not None else pd.Timestamp.now(tz=HUSO_BCE).tz_localize(None).normalize()
    carpeta = _carpeta_descarga(raiz, hoy)
    m = _manifiesto(carpeta) or {"inicio": pd.Timestamp.now(tz="UTC").isoformat(), "series": {}}
    cli = ClienteRtd(carpeta, transporte=transporte, pausa=pausa)
    for sid in series or list(SERIES_RTD):
        e = SERIES_RTD[sid]
        if (m["series"].get(sid) or {}).get("completa"):
            log(f"{sid}: ya descargada en {carpeta.name}")
            continue
        ficheros: list[str] = []
        for ini, fin in tramos(e["frecuencia"], desde=desde, hasta=hasta or hoy.year, anios=anios):
            _pedir(cli, e["clave"], ini, fin, ficheros, log)
        m["series"][sid] = {"clave": e["clave"], "ficheros": ficheros, "completa": True}
        _guardar_manifiesto(carpeta, m)
        log(f"{sid}: {len(ficheros)} tramos ({cli.peticiones} peticiones a la red, {cli.cache} de la caché)")
    if (series is None or ID_PARO in series) and not (m.get("relleno_paro") or {}).get("completa"):
        r = RELLENO_PARO
        cli.fichero(f"{API_EUROSTAT}/{r['flujo']}/{r['clave']}/", {"format": "SDMX-CSV", "startPeriod": r["desde"]},
                    r["fichero"])
        m["relleno_paro"] = {"flujo": r["flujo"], "clave": r["clave"], "fichero": r["fichero"], "completa": True}
        _guardar_manifiesto(carpeta, m)
        log(f"relleno del paro (Eurostat {r['flujo']}): descargado")
    m["completa"] = (all((m["series"].get(s) or {}).get("completa") for s in SERIES_RTD)
                     and bool((m.get("relleno_paro") or {}).get("completa")))
    m["fin"] = pd.Timestamp.now(tz="UTC").isoformat()
    _guardar_manifiesto(carpeta, m)
    return carpeta


def leer_descarga(raiz: Path | None = None, carpeta: Path | None = None) -> dict[str, pd.DataFrame]:
    """``{id: crudo parseado}`` de la última descarga completa (o de ``carpeta``). ``FileNotFoundError`` si no hay."""
    raiz = Path(raiz) if raiz is not None else carpeta_crudo()
    if carpeta is None:
        completas = [p for p in _descargas(raiz) if _manifiesto(p).get("completa")]
        if not completas:
            raise FileNotFoundError(f"bce_rtd: sin descarga completa en {raiz} "
                                    "(python -m ingesta.mercados_series descargar-bce-rtd)")
        carpeta = completas[-1]
    m = _manifiesto(carpeta)
    out = {}
    for sid, s in m.get("series", {}).items():
        if sid not in SERIES_RTD or not s.get("completa"):
            continue
        partes = [parsear_csv((carpeta / f).read_text(encoding="utf-8")) for f in s["ficheros"]]
        partes = [p for p in partes if len(p)]
        out[sid] = pd.concat(partes, ignore_index=True) if partes else parsear_csv("")
    r = m.get("relleno_paro") or {}
    if r.get("completa") and (carpeta / r["fichero"]).exists():
        out[CLAVE_RELLENO] = parsear_relleno((carpeta / r["fichero"]).read_text(encoding="utf-8"))
    return out


def parsear_relleno(texto: str) -> pd.DataFrame:
    """SDMX-CSV de ``ei_lm_m_vtg`` → ``fecha_referencia, vintage (revdate, AAAA-MM-DD), valor``."""
    import io
    cols = ["fecha_referencia", "vintage", "valor"]
    if not texto.strip():
        return pd.DataFrame(columns=cols)
    d = pd.read_csv(io.StringIO(texto), dtype=str, keep_default_na=False, na_values=[""])
    d = d[d["OBS_VALUE"].notna()]
    return pd.DataFrame({"fecha_referencia": pd.to_datetime(d["TIME_PERIOD"], format="%Y-%m").to_numpy(),
                         "vintage": pd.to_datetime(d["revdate"]).dt.strftime("%Y-%m-%d").to_numpy(),
                         "valor": pd.to_numeric(d["OBS_VALUE"]).astype(float).to_numpy()})[cols]


def huecos_rtd(vintages: Any, dias: int = HUECO_DIAS) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Tramos ``(vintage anterior, vintage siguiente)`` del RTD separados por más de ``dias`` días."""
    v = pd.Series(sorted(pd.to_datetime(pd.unique(pd.Series(vintages)))))
    salto = v.diff().dt.days
    return [(v[i - 1], v[i]) for i in salto.index[salto > dias]]


def rellenar_huecos(vers: pd.DataFrame, relleno: pd.DataFrame, dias: int = HUECO_DIAS,
                    meses_revision: int = MESES_REVISION_RELLENO) -> tuple[pd.DataFrame, dict[str, int]]:
    """Versiones del RTD (``versiones``) + vintages de Eurostat publicadas DENTRO de los huecos del RTD.

    Se reconstruye la instantánea de cada fecha (las del RTD y las de Eurostat del hueco): en una vintage de Eurostat,
    sus valores (solo los periodos posteriores al último del RTD menos ``meses_revision`` meses) sobre la instantánea
    del RTD vigente; en una del RTD, la del RTD. Después se compacta otra vez (una fila cuando el valor cambia), así
    que en la vintage del RTD que cierra el hueco vuelven los valores del RTD aunque el RTD no los hubiera cambiado.
    Columna ``origen``: ``rtd`` o ``eurostat``."""
    info = {"huecos": 0, "vintages_relleno": 0, "filas_relleno": 0}
    v = vers.assign(origen="rtd")
    if vers.empty or relleno is None or relleno.empty:
        return v, info
    tramos_h = huecos_rtd(vers["vintage"], dias)
    info["huecos"] = len(tramos_h)
    rv = pd.to_datetime(relleno["vintage"])
    dentro = pd.Series(False, index=relleno.index)
    for a, b in tramos_h:
        dentro |= (rv > a) & (rv < b)
    r = relleno[dentro]
    if r.empty:
        return v, info
    marca = -np.inf
    rtd = vers.assign(valor=vers["valor"].where(~vers["borrada"].astype(bool), marca))
    ancho = rtd.pivot_table(index="vintage", columns="fecha_referencia", values="valor", aggfunc="last", dropna=False)
    eu = r.pivot_table(index="vintage", columns="fecha_referencia", values="valor", aggfunc="last")
    fechas = sorted(set(ancho.index) | set(eu.index))
    columnas = sorted(set(ancho.columns) | set(eu.columns))
    estado = ancho.reindex(index=fechas, columns=columnas).ffill()
    de_eurostat = [f for f in eu.index if f not in ancho.index]
    for f in de_eurostat:
        ultimo = estado.loc[f].replace(marca, np.nan).dropna().index.max()
        desde = ultimo - pd.DateOffset(months=meses_revision) if pd.notna(ultimo) else None
        fila = eu.loc[f]
        fila = fila[fila.notna() & ((fila.index > desde) if desde is not None else True)]
        estado.loc[f, fila.index] = fila.to_numpy()
    # (las filas de las vintages del RTD son su propia instantánea: el ffill se hizo antes de poner las de Eurostat)
    largo = estado.stack(future_stack=True).rename("valor").reset_index()
    largo.columns = ["vintage", "fecha_referencia", "valor"]
    largo = largo[largo["valor"].notna()].sort_values(["fecha_referencia", "vintage"], kind="mergesort")
    previo = largo.groupby("fecha_referencia")["valor"].shift()
    primera = ~largo.duplicated("fecha_referencia", keep="first")
    cambia = primera | ~(np.isclose(largo["valor"], previo, rtol=0, atol=1e-9) | ((largo["valor"] == marca) & (previo == marca)))
    largo = largo[cambia.to_numpy()].copy()
    largo["borrada"] = largo["valor"] == marca
    largo["valor"] = largo["valor"].where(~largo["borrada"], np.nan)
    largo["origen"] = np.where(largo["vintage"].isin(de_eurostat), "eurostat", "rtd")
    vf = vers.drop_duplicates(["fecha_referencia", "vintage"]).set_index(["fecha_referencia", "vintage"])["valid_from"]
    largo["valid_from"] = [vf.get((p, x), pd.NaT) for p, x in zip(largo["fecha_referencia"], largo["vintage"])]
    info["vintages_relleno"] = int(largo.loc[largo["origen"] == "eurostat", "vintage"].nunique())
    info["filas_relleno"] = int((largo["origen"] == "eurostat").sum())
    cols = ["fecha_referencia", "valid_from", "vintage", "valor", "borrada", "origen"]
    return largo[cols].reset_index(drop=True), info


# --- Parseo y tabla del contrato -----------------------------------------------------------------------
def _fin_periodo(ref: pd.Series, frecuencia: str) -> pd.Series:
    return ref + (pd.offsets.QuarterEnd(0) if frecuencia == "trimestral" else pd.offsets.MonthEnd(0))


def versiones(crudo: pd.DataFrame, frecuencia: str,
              cota_inferior_dias: int | None = None) -> tuple[pd.DataFrame, dict[str, int]]:
    """Crudo del RTD (``TIME_PERIOD, OBS_VALUE, ACTION, VALID_FROM, VALID_TO``) → versiones compactadas
    ``fecha_referencia, valid_from (UTC), vintage (AAAA-MM-DD, Fráncfort), valor, borrada``, una por valor nuevo o
    revisado. Devuelve también los recuentos (anomalías descartadas, recargas, borrados sin reposición...).

    ``cota_inferior_dias``: además, es anomalía una versión cargada antes de fin del periodo + esos días (lo más pronto
    que ha publicado nunca la fuente; paro: 27)."""
    cols = ["fecha_referencia", "valid_from", "vintage", "valor", "borrada"]
    info = {"filas_crudo": int(len(crudo)), "anomalias_descartadas": 0, "recargas_ignoradas": 0,
            "borradas_sin_reposicion": 0, "vacias": 0, "mismo_dia": 0, "sin_cambio": 0}
    if crudo.empty or "VALID_FROM" not in crudo:
        return pd.DataFrame(columns=cols), info
    d = crudo.drop_duplicates(subset=[c for c in ("TIME_PERIOD", "OBS_VALUE", "ACTION", "VALID_FROM", "VALID_TO")
                                      if c in crudo]).copy()
    d["ref"] = fecha_periodo(d["TIME_PERIOD"])
    accion = d["ACTION"].fillna("Replace") if "ACTION" in d else pd.Series("Replace", index=d.index)
    rep = d[(accion == "Replace") & d["VALID_FROM"].notna()]
    # Replace con el valor vacío (medido: HICP de 1991-1996 desde 2024-04-10): la observación deja de tener valor
    info["vacias"] = int(rep["OBS_VALUE"].isna().sum())
    rep = pd.DataFrame({"fecha_referencia": rep["ref"].to_numpy(), "valid_from": rep["VALID_FROM"].to_numpy(),
                        "valor": rep["OBS_VALUE"].astype(float).to_numpy(), "borrada": rep["OBS_VALUE"].isna().to_numpy()})
    # Anomalía: cargada más de DIAS_ANOMALIA días antes del fin de su periodo (no puede ser una publicación).
    fin = _fin_periodo(rep["fecha_referencia"], frecuencia)
    vf_local = pd.to_datetime(rep["valid_from"], utc=True).dt.tz_convert(HUSO_BCE).dt.tz_localize(None)
    anomala = vf_local < fin - pd.Timedelta(days=DIAS_ANOMALIA)
    if cota_inferior_dias is not None:
        anomala |= vf_local < fin + pd.Timedelta(days=int(cota_inferior_dias))
    info["anomalias_descartadas"] = int(anomala.sum())
    rep = rep[~anomala.to_numpy()]
    # Delete: recarga si hay un Replace del mismo periodo en menos de un día; si no, borrado (fila nula).
    borr = d[(accion == "Delete") & d["VALID_TO"].notna()]
    nulas = []
    for r in borr.itertuples(index=False):
        t = r.VALID_TO
        mismo = rep[(rep["fecha_referencia"] == r.ref)]
        vf = pd.to_datetime(mismo["valid_from"], utc=True)
        if ((vf >= t) & (vf <= t + pd.Timedelta(days=1))).any():
            info["recargas_ignoradas"] += 1
        else:
            info["borradas_sin_reposicion"] += 1
            nulas.append({"fecha_referencia": r.ref, "valid_from": t, "valor": np.nan, "borrada": True})
    if nulas:
        rep = pd.concat([rep, pd.DataFrame(nulas)], ignore_index=True)
    if rep.empty:
        return pd.DataFrame(columns=cols), info
    rep["valid_from"] = pd.to_datetime(rep["valid_from"], utc=True)
    rep["vintage"] = rep["valid_from"].dt.tz_convert(HUSO_BCE).dt.strftime("%Y-%m-%d")
    rep = rep.sort_values(["fecha_referencia", "valid_from"], kind="mergesort")
    antes = len(rep)
    rep = rep.drop_duplicates(["fecha_referencia", "vintage"], keep="last")
    info["mismo_dia"] = antes - len(rep)
    # Compactar: solo cuando el valor cambia respecto a la versión anterior del periodo.
    previo = rep.groupby("fecha_referencia")["valor"].shift()
    primera = ~rep.duplicated("fecha_referencia", keep="first")
    iguales = (np.isclose(rep["valor"], previo, rtol=0, atol=1e-9) | (rep["valor"].isna() & previo.isna())) & ~primera
    info["sin_cambio"] = int(iguales.sum())
    rep = rep[~iguales.to_numpy()]
    return rep[cols].reset_index(drop=True), info


def _fechar(vintages: pd.Series, publicaciones: dict[str, Any] | None = None,
            origen: pd.Series | None = None) -> tuple[pd.Series, pd.Series]:
    """Vintage (día de ``VALID_FROM``) → ``(disponible_utc, fecha_publicacion)`` con el publicador ``ecb_rtd``
    (margen de un hábil TARGET); las filas de ``origen == 'eurostat'`` (relleno de huecos), con ``PUBLICADOR_RELLENO``
    el día de su publicación."""
    pubs = publicaciones if publicaciones is not None else visibilidad.cargar_publicaciones()
    origen = origen if origen is not None else pd.Series("rtd", index=vintages.index)
    pares = set(zip(vintages, origen))
    unicos = {(v, o): visibilidad.disponible_publicador(PUBLICADOR_RELLENO if o == "eurostat" else PUBLICADOR,
                                                        pd.Timestamp(v), pubs) for v, o in pares}
    disp = pd.Series([unicos[(v, o)] for v, o in zip(vintages, origen)], index=vintages.index, dtype=UTC)
    return disp, primera_decision_vec(disp)


def tabla_serie(sid: str, vers: pd.DataFrame, *, unidad: str | None = None, nota_extra: str | None = None,
                publicaciones: dict[str, Any] | None = None) -> pd.DataFrame:
    """Versiones compactadas (``versiones``) → filas del contrato (``vintage_exacto``) de ``sid``."""
    if vers.empty:
        return vacio_series()
    v = vers.reset_index(drop=True)
    origen = v["origen"] if "origen" in v else pd.Series("rtd", index=v.index)
    disp, pub = _fechar(v["vintage"], publicaciones, origen)
    primera_v = v["vintage"].min()
    inicial = (v["vintage"] == primera_v) & ~v.duplicated("fecha_referencia", keep="first")
    notas = []
    for ini, borr, o, vin in zip(inicial, v["borrada"].astype(bool), origen, v["vintage"]):
        partes = [nota_extra] if nota_extra else []
        if o == "eurostat":
            partes.append(NOTA_RELLENO.format(v=vin))
        if ini:
            partes.append(NOTA_ANTERIOR_RTD.format(v=primera_v))
        if borr:
            partes.append(NOTA_BORRADA)
        notas.append("; ".join(partes) or None)
    out = pd.DataFrame({
        "serie": sid, "fecha_referencia": v["fecha_referencia"].to_numpy(), "fecha_publicacion": pub.to_numpy(),
        "disponible_utc": disp.to_numpy(), "vintage": v["vintage"].to_numpy(), "valor": v["valor"].to_numpy(),
        "unidad": unidad or SERIES_RTD[sid]["unidad"], "divisa": None, "fuente": FUENTE,
        "metodo_publicacion": "vintage_exacto", "nota": notas})
    out["disponible_utc"] = pd.to_datetime(out["disponible_utc"], utc=True)
    return out[list(COLUMNAS_SERIES)]


def tabla_rtd(crudos: dict[str, pd.DataFrame] | None = None, *, raiz: Path | None = None,
              publicaciones: dict[str, Any] | None = None,
              informe: dict[str, Any] | None = None) -> pd.DataFrame:
    """Tabla validada (contrato de series) de las series del RTD. ``crudos``: ``{id: crudo}`` (por defecto, la
    última descarga completa del corpus). ``informe`` se rellena con los recuentos por serie (sin valores)."""
    crudos = dict(crudos if crudos is not None else leer_descarga(raiz))
    relleno = crudos.pop(CLAVE_RELLENO, None)
    partes = []
    for sid, crudo in crudos.items():
        e = SERIES_RTD[sid]
        v, info = versiones(crudo, e["frecuencia"], e.get("cota_inferior_dias"))
        if sid == ID_PARO and relleno is not None:
            v, info_r = rellenar_huecos(v, relleno)
            info = {**info, **info_r}
        t = tabla_serie(sid, v, publicaciones=publicaciones)
        if informe is not None:
            informe[sid] = {**info, "n_filas": int(len(t)), "n_vintages": int(v["vintage"].nunique()) if len(v) else 0,
                            "n_periodos": int(v["fecha_referencia"].nunique()) if len(v) else 0}
        partes.append(t)
    partes = [p for p in partes if len(p)]
    if not partes:
        return vacio_series()
    return validar_series(pd.concat(partes, ignore_index=True))


# --- PIB: tasa interanual dentro de cada vintage --------------------------------------------------------
def interanual_por_vintage(nivel: pd.DataFrame, sid: str = ID_PIB_INTERANUAL, *, retardo: int = 4,
                           unidad: str = UNIDAD_PIB_INTERANUAL, fuente: str = FUENTE) -> pd.DataFrame:
    """Filas del contrato del NIVEL (una serie, ``vintage_exacto``) → tasa interanual (%) por vintage.

    Para cada vintage se reconstruye la instantánea (último valor de cada periodo con vintage <= ella) y se
    calcula ``100·(x_t / x_{t-retardo} − 1)`` con el desplazamiento por calendario (``retardo`` trimestres o
    meses). Se queda una fila por periodo y vintage cuando la tasa cambia (también cuando solo se revisa
    ``x_{t-retardo}``). Fecha de cada fila = la de las filas del nivel de esa vintage (misma ``fecha_publicacion``
    y ``disponible_utc``). Una tasa que deja de poder calcularse lleva una fila nula con nota."""
    if nivel.empty:
        return vacio_series()
    n = nivel.sort_values(["fecha_referencia", "vintage"])
    fechas = n.groupby("vintage").agg(fecha_publicacion=("fecha_publicacion", "min"),
                                      disponible_utc=("disponible_utc", "min"))
    ancho = n.pivot_table(index="vintage", columns="fecha_referencia", values="valor", aggfunc="last", dropna=False)
    # versiones borradas (valor nulo): la instantánea debe ver el hueco, no el valor anterior
    borrado = n[n["valor"].isna()]
    marca = -np.inf
    if len(borrado):
        for r in borrado.itertuples(index=False):
            ancho.loc[r.vintage, r.fecha_referencia] = marca
    ins = ancho.sort_index().ffill().replace(marca, np.nan).T.sort_index()     # filas = periodo, columnas = vintage
    frec = "QS" if retardo == 4 else "MS"
    ins = ins.reindex(pd.date_range(ins.index.min(), ins.index.max(), freq=frec))
    tasa = 100.0 * (ins / ins.shift(retardo) - 1.0)
    largo = tasa.stack(future_stack=True).rename("valor").reset_index()
    largo.columns = ["fecha_referencia", "vintage", "valor"]
    largo = largo.sort_values(["fecha_referencia", "vintage"], kind="mergesort").reset_index(drop=True)
    previo = largo.groupby("fecha_referencia")["valor"].shift()
    hubo = largo.groupby("fecha_referencia")["valor"].transform(lambda s: s.notna().cummax().shift(fill_value=False))
    cambia = ((largo["valor"].notna() & (previo.isna() | ~np.isclose(largo["valor"], previo, rtol=0, atol=1e-9)))
              | (largo["valor"].isna() & previo.notna() & hubo.astype(bool)))
    largo = largo[cambia].reset_index(drop=True)
    if largo.empty:
        return vacio_series()
    f = fechas.reindex(largo["vintage"])
    primera_v = n["vintage"].min()
    inicial = (largo["vintage"] == primera_v).to_numpy()
    notas = [NOTA_INTERANUAL + (f"; {NOTA_ANTERIOR_RTD.format(v=primera_v)}" if ini else "")
             + (f"; {NOTA_INTERANUAL_RETIRADA}" if np.isnan(x) else "")
             for ini, x in zip(inicial, largo["valor"])]
    out = pd.DataFrame({
        "serie": sid, "fecha_referencia": largo["fecha_referencia"].to_numpy(),
        "fecha_publicacion": f["fecha_publicacion"].to_numpy(), "disponible_utc": f["disponible_utc"].to_numpy(),
        "vintage": largo["vintage"].to_numpy(), "valor": largo["valor"].to_numpy(), "unidad": unidad, "divisa": None,
        "fuente": fuente, "metodo_publicacion": "vintage_exacto", "nota": notas})
    out["disponible_utc"] = pd.to_datetime(out["disponible_utc"], utc=True)
    return out[list(COLUMNAS_SERIES)]


# --- CLI ---------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Descarga reanudable de la Real-Time Database del BCE (Tema 1)")
    ap.add_argument("--series", nargs="*", default=None, help=f"ids (por defecto: {list(SERIES_RTD)})")
    ap.add_argument("--tabla", action="store_true", help="tras descargar, construye la tabla y resume (sin valores)")
    a = ap.parse_args(argv)
    t0 = time.monotonic()
    carpeta = descargar(series=a.series)
    print(f"descarga en {carpeta} ({time.monotonic() - t0:.0f} s)")
    if a.tabla:
        inf: dict[str, Any] = {}
        t = tabla_rtd(informe=inf)
        for sid, i in inf.items():
            print(f"  {sid}: {i}")
        print(f"tabla: {len(t)} filas, {t['serie'].nunique()} series")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
