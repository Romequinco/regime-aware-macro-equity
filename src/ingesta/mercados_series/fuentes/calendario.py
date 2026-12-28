"""Calendario de publicaciones macro y de reuniones de bancos centrales, con lo que se sabía en cada fecha.

Cada fila es una VERSIÓN de un evento: qué fecha tenía (``fecha_evento``), en qué estado y desde qué día se
podía saber (``conocido_desde``). La clave es (``evento``, ``ocurrencia``); ``vista_a_fecha`` filtra
``conocido_desde <= fecha`` y se queda con la última versión de cada clave.

- ``ocurrencia``: en publicaciones, el periodo de referencia (``2013-09``, ``2013T3-1`` = primera estimación
  del trimestre); en reuniones, la PRIMERA fecha programada (no cambia aunque la reunión se mueva) o, si fue de
  urgencia, el día en que se anunció la decisión.
- ``estado``: ``programado``; ``realizado`` y ``extraordinario`` (solo desde ``fecha_evento``); ``anulado`` (la
  fecha programada pasó sin publicación, o la reunión dejó de ser de decisión).

Reglas de prudencia (un dato puede verse tarde, nunca antes):

1. ``conocido_desde`` sale de una prueba: día de emisión del calendario de la OMB, día del comunicado de la Fed
   o día de la captura de web.archive.org. Sin prueba, es el propio día del evento (``mismo_dia_sin_prueba``).
2. Si una fecha programada falla y no hay prueba de cuándo se avisó, se anula el mismo día que falló y la fecha
   real solo se conoce al llegar. Las notas de una fila nunca cuentan lo que pasó después.
3. Una reunión de urgencia solo se conoce el día en que se anuncia. Las llamadas del FOMC sin comunicado (p. ej.
   2001-04-11) no están: el público no las conoció hasta las actas.
4. La resolución es de días: lo «conocido el día D» se conoce al cierre de D, no antes de la hora del evento.

Uso: ``python -m ingesta.mercados_series.fuentes.calendario descargar|construir|resumen``.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import time
import urllib.robotparser
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

import pandas as pd
import requests

from ingesta.comun import http
from ingesta.comun.rutas import corpus_dir, env

AGENTE = "TFM-MIAX-regimenes (investigacion academica)"
CABECERAS = {"User-Agent": AGENTE}
CSV_OMB = Path(__file__).resolve().parents[1] / "config" / "calendario_omb.csv"
COLUMNAS = ["evento", "ocurrencia", "nombre", "zona", "tipo", "organismo", "periodo_referencia", "fecha_evento",
            "hora_local", "huso", "estado", "conocido_desde", "metodo_conocido", "fuente_url", "version", "notas"]
MISMO_DIA = "mismo_dia_sin_prueba"
NY, LUX = "America/New_York", "Europe/Luxembourg"
FED = "https://www.federalreserve.gov"
WAYBACK = "https://web.archive.org/web/{ts}id_/{url}"

# evento: (nombre, zona, tipo, organismo, hora local, huso)
EVENTOS: dict[str, tuple[str, str, str, str, str | None, str]] = {
    "us_empleo": ("Informe de empleo de EE. UU.", "US", "publicacion", "BLS", "08:30", NY),
    "us_ipc": ("IPC de EE. UU.", "US", "publicacion", "BLS", "08:30", NY),
    "us_ppi": ("Precios de producción (PPI) de EE. UU.", "US", "publicacion", "BLS", "08:30", NY),
    "us_jolts": ("Vacantes de empleo (JOLTS) de EE. UU.", "US", "publicacion", "BLS", "10:00", NY),
    "us_pce": ("Renta y gasto personal (PCE) de EE. UU.", "US", "publicacion", "BEA", "08:30", NY),
    "us_pib": ("PIB de EE. UU.", "US", "publicacion", "BEA", "08:30", NY),
    "us_ventas_minoristas": ("Ventas minoristas (avance) de EE. UU.", "US", "publicacion", "Census", "08:30", NY),
    "us_viviendas_iniciadas": ("Viviendas iniciadas de EE. UU.", "US", "publicacion", "Census", "08:30", NY),
    "us_produccion_industrial": ("Producción industrial de EE. UU. (G.17)", "US", "publicacion", "Fed", "09:15", NY),
    "ea_hicp_avance": ("IPCA de la zona euro, avance", "EA", "publicacion", "Eurostat", "11:00", LUX),
    "ea_hicp": ("IPCA de la zona euro, definitivo", "EA", "publicacion", "Eurostat", "11:00", LUX),
    "ea_pib_avance": ("PIB de la zona euro, avance preliminar", "EA", "publicacion", "Eurostat", "11:00", LUX),
    "ea_pib_flash": ("PIB de la zona euro, segunda estimación rápida", "EA", "publicacion", "Eurostat", "11:00", LUX),
    "ea_pib": ("PIB de la zona euro, cuentas nacionales", "EA", "publicacion", "Eurostat", "11:00", LUX),
    "ea_paro": ("Tasa de paro de la zona euro", "EA", "publicacion", "Eurostat", "11:00", LUX),
    "fed_reunion": ("Decisión de política monetaria de la Fed (FOMC)", "US", "reunion", "Fed", None, NY),
    "bce_reunion": ("Decisión de política monetaria del BCE", "EA", "reunion", "BCE", None, "Europe/Berlin"),
    "boe_reunion": ("Decisión de política monetaria del Banco de Inglaterra", "UK", "reunion", "BoE", "12:00",
                    "Europe/London"),
    "boj_reunion": ("Decisión de política monetaria del Banco de Japón", "JP", "reunion", "BoJ", None, "Asia/Tokyo"),
}
# evento de EE. UU.: (release de FRED, serie de la base curada que fecha cada periodo)
FRED = {"us_empleo": (50, "PAYEMS"), "us_ipc": (10, "CPIAUCSL"), "us_pce": (54, "PCE"), "us_pib": (53, "GDPC1"),
        "us_ventas_minoristas": (9, "RSAFS"), "us_produccion_industrial": (13, "INDPRO"),
        "us_ppi": (46, "PPIACO"), "us_viviendas_iniciadas": (27, "HOUST"), "us_jolts": (192, "JTSJOL")}
# Datos que nunca salieron. La BLS no publicó el IPC de octubre de 2025 (cierre del Gobierno): la base curada
# trae para ese mes un valor idéntico al de septiembre, que no es una publicación.
NO_PUBLICADOS = {("us_ipc", "2025-10")}

MESES = {m: k for k, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
MES3 = {m[:3]: k for m, k in MESES.items()}


# ---------------------------------------------------------------- recursos y descarga

_EPP = "http://epp.eurostat.ec.europa.eu/cache/RELEASE_CALENDAR/calendar_EN.html"
_EC = "https://ec.europa.eu/eurostat/cache/RELEASE_CALENDAR/calendar_EN.html"
_TS_EPP = ("20110520075541 20110605051806 20110812081557 20120612061011 20130323153551 20130404122144 20131031093609 "
           "20131124144614 20131217165450 20140422163819 20140601001745 20140724073117 20140916123313").split()
# Una captura por trimestre, más o menos: cada una lista unos nueve meses hacia atrás y el año en curso
_TS_EC = ("20150418195129 20150705084040 20151011211305 20160118173451 20160406211706 20161223122554 20170318231423 "
          "20170607004031 20170904161126 20171216094158 20180316012050 20180614091704 20180907051441 20181201104947 "
          "20190125223626 20190419200239 20190615223329 20190912143355 20191102230124 20200114112333 20200409170913 "
          "20200703100825 20200905102455 20201101105902 20210119064623 20210418192034 20210708005754 20210921062045 "
          "20211028111559").split()
_TS_EC_JSON = [("20220219072210", "news/release-calendar"), ("20230106045659", "news/release-calendar"),
               ("20230119190335", "news/euro-indicators/release-calendar"),
               ("20240103084102", "news/euro-indicators/release-calendar"),
               ("20240108042619", "news/release-calendar"),
               ("20250124113311", "news/euro-indicators/release-calendar")]
_FED_PRENSA = ("20060208a 20060720b 20070601b 20080603b 20090213a 20090604a 20100528b 20110325a 20120516b 20130405a "
               "20140605b 20150511a 20160628a 20170511b 20180525a 20190517a 20200702a 20210604a 20220624a 20230623a "
               "20240809a 20250905a 20261112a").split()
_TS_BOJ = ("20110208210356 20120116131338 20130102094539 20140102062225 20150124035334 20160124131419 20170226141542 "
           "20180104231055 20190106120732 20200105200649 20210115143943 20220103122100 20230117234517 20240104231744 "
           "20250113070021 20260128054839").split()
_TS_BOE = "20210301232653 20220321052340 20230201160906 20240104231744 20250113070033 20260128054537".split()
_TS_JOLTS = ("20081020161152 20090105215324 20100407185355 20110505154659 20120129034718 20130116180402 "
             "20140122063533 20150110080828 20160311012936 20170110122837 20190109030011 20200404074043 "
             "20210121145226 20220221111356 20230306194505 20240303024835 20250104044053 20260125130722").split()


def recursos() -> dict[str, str]:
    """Identificador → URL de todo lo que se descarga (el identificador es el nombre del fichero crudo)."""
    r: dict[str, str] = {}
    for y in range(1996, 2021):
        r[f"fed_historico_{y}"] = f"{FED}/monetarypolicy/fomchistorical{y}.htm"
    r["fed_calendario_actual"] = f"{FED}/monetarypolicy/fomccalendars.htm"
    r["fed_prensa_20040625"] = f"{FED}/boarddocs/press/monetary/2004/20040625/default.htm"
    r["fed_prensa_20050629"] = f"{FED}/boarddocs/press/monetary/2005/20050629/default.htm"
    r["fed_prensa_20050909"] = f"{FED}/boarddocs/press/monetary/2005/20050909/default.htm"
    for d in _FED_PRENSA:
        r[f"fed_prensa_{d}"] = f"{FED}/newsevents/pressreleases/monetary{d}.htm"
    for y in range(1999, 2027):
        r[f"bce_decisiones_{y}"] = f"https://www.ecb.europa.eu/press/govcdec/mopo/{y}/html/index_include.en.html"
    r["bce_calendario_actual"] = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
    r["boe_calendario_actual"] = "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"
    r["boj_calendario_actual"] = "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"
    for y in (2025, 2026, 2027):
        r[f"eurostat_eventos_{y}"] = (
            "https://ec.europa.eu/eurostat/o/calendars/eventsJson?"
            f"start={y}-01-01T00%3A00%3A00Z&end={y}-12-31T00%3A00%3A00Z&timeZone=UTC&theme=0&category=0&keywords="
            "&isEuroindicator=true")
    # --- capturas de web.archive.org (al final: es la web más lenta)
    for ts in ("19990218045849 19991012 20000815061343 20010113162400 20011001 20020124143120 20020904081047 "
               "20030119193902 20031104202046").split():
        r[f"wb_fomc_{ts}"] = WAYBACK.format(ts=ts, url="http://www.federalreserve.gov/fomc/")
    for ts, ruta in _TS_EC_JSON:
        r[f"wb_eurostatjs_{ts}"] = WAYBACK.format(ts=ts, url=f"https://ec.europa.eu/eurostat/{ruta}")
    for y in range(2004, 2027):
        u = ("http://www.ecb.int/events/calendar/mgcgc/html/index.en.html" if y < 2013 else
             "http://www.ecb.europa.eu/events/calendar/mgcgc/html/index.en.html" if y < 2015 else
             "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html")
        for md in ("0615", "1201"):
            r[f"wb_bce_{y}{md}"] = WAYBACK.format(ts=f"{y}{md}", url=u)
    for ts in _TS_EPP:
        r[f"wb_eurostat_{ts}"] = WAYBACK.format(ts=ts, url=_EPP)
    for ts in _TS_EC:
        r[f"wb_eurostat_{ts}"] = WAYBACK.format(ts=ts, url=_EC)
    for ts in _TS_JOLTS:
        r[f"wb_bls_jolts_{ts}"] = WAYBACK.format(ts=ts, url="https://www.bls.gov/schedule/news_release/jolts.htm")
    for ev, pag in (("ipc", "cpi"), ("empleo", "empsit"), ("ppi", "ppi")):
        for ts in ("20131025", "20251125", "20260123"):
            r[f"wb_bls_{ev}_{ts}"] = WAYBACK.format(ts=ts, url=f"https://www.bls.gov/schedule/news_release/{pag}.htm")
    for ts in _TS_BOJ:
        r[f"wb_boj_{ts}"] = WAYBACK.format(ts=ts, url="https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm")
    for ts in _TS_BOE:
        r[f"wb_boe_{ts}"] = WAYBACK.format(ts=ts, url="https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates")
    return r


@lru_cache(maxsize=None)
def _robots(base: str) -> urllib.robotparser.RobotFileParser:
    rp = urllib.robotparser.RobotFileParser()
    r = requests.get(base + "/robots.txt", headers=CABECERAS, timeout=30)
    if r.status_code in (401, 403):
        rp.disallow_all = True
    elif r.status_code >= 400:
        rp.allow_all = True
    else:
        rp.parse(r.text.splitlines())
    return rp


def robots_permite(url: str) -> bool:
    """robots.txt con el agente genérico (``http.robots_permite`` usa el del ``.env``, con contacto personal)."""
    p = urlparse(url)
    return _robots(f"{p.scheme}://{p.netloc}").can_fetch(AGENTE, url)


def carpeta_crudos() -> Path:
    p = corpus_dir() / "datos_agentes" / "crudo" / "calendario"
    p.mkdir(parents=True, exist_ok=True)
    return p


def ruta_parquet() -> Path:
    return corpus_dir() / "datos_agentes" / "calendario" / "calendario.parquet"


def descargar(minutos: float = 1.7, carpeta: Path | None = None) -> dict[str, int]:
    """Baja lo que falte (se puede cortar y repetir). Para con una web tras dos rechazos: no se insiste."""
    carpeta = carpeta or carpeta_crudos()
    fin = time.monotonic() + minutos * 60
    fallos: dict[str, int] = {}
    n = {"nuevos": 0, "ya": 0, "fallo": 0, "pendientes": 0}
    for rid, url in [*recursos().items(), *((f"fred_{e}", str(r)) for e, (r, _) in FRED.items())]:
        dest = carpeta / f"{rid}.bin"
        if dest.exists():
            n["ya"] += 1
            continue
        host = "api.stlouisfed.org" if rid.startswith("fred_") else urlparse(url).netloc
        if time.monotonic() > fin or fallos.get(host, 0) >= 2:
            n["pendientes"] += 1
            continue
        params = None
        if rid.startswith("fred_"):
            params = {"release_id": url, "api_key": env("FRED_API_KEY") or "", "file_type": "json", "limit": 10000,
                      "sort_order": "asc", "include_release_dates_with_no_data": "false"}
            url = "https://api.stlouisfed.org/fred/release/dates"
        meta = {"id": rid, "url": url, "descargado_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
        try:
            if not robots_permite(url):
                raise PermissionError("robots.txt no lo permite")
            r = http.get(url, params=params, headers=CABECERAS, reintentos=1, timeout=45,
                         por_segundo=0.1 if "archive.org" in host else 0.9)
        except (requests.RequestException, PermissionError) as e:
            codigo = getattr(getattr(e, "response", None), "status_code", None)
            print("fallo", rid, codigo, http.sin_clave(str(e))[:120])
            n["fallo"] += 1
            if codigo != 404:
                fallos[host] = fallos.get(host, 0) + 1
            continue
        meta |= {"url_final": http.sin_clave(r.url), "sha256": hashlib.sha256(r.content).hexdigest()}
        dest.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        dest.write_bytes(r.content)
        n["nuevos"] += 1
    return n


def _crudo(rid: str, carpeta: Path) -> tuple[str, str, dt.date] | None:
    """(texto, URL, día probado): en una captura, el de la captura; en una página viva, el de la descarga."""
    f = carpeta / f"{rid}.bin"
    if not f.exists():
        return None
    meta = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
    url = meta["url_final"]
    m = re.search(r"web\.archive\.org/web/(\d{8})", url)
    dia = dt.datetime.strptime(m[1], "%Y%m%d").date() if m else dt.date.fromisoformat(meta["descargado_utc"][:10])
    return f.read_bytes().decode("utf-8", "replace"), url, dia


# ---------------------------------------------------------------- parsers (puros)

def lineas(html: str) -> list[str]:
    from bs4 import BeautifulSoup
    s = BeautifulSoup(html, "lxml")
    for x in s(["script", "style"]):
        x.decompose()
    return [t for t in (re.sub(r"\s+", " ", x).strip() for x in s.get_text("\n").split("\n")) if t]


def leer_omb(texto_csv: str) -> dict[tuple[str, str], list[tuple[dt.date, dt.date, str]]]:
    """CSV compacto de la OMB → {(evento, ocurrencia): [(conocido_desde, fecha programada, url)]}.

    Cada año trae 12 publicaciones por evento: la k-ésima es el dato del mes k-1 (en el PIB, tres estimaciones
    del trimestre anterior). Una celda ``3;28`` son dos publicaciones en el mismo mes.
    """
    out: dict[tuple[str, str], list[tuple[dt.date, dt.date, str]]] = {}
    for f in csv.DictReader(texto_csv.splitlines()):
        y, ev = int(f["anio"]), f["evento"]
        celdas = [f[m] for m in "ene feb mar abr may jun jul ago sep oct nov dic".split()]
        fechas = [dt.date(y, m, int(d)) for m, c in enumerate(celdas, 1) for d in c.split(";") if d != "--"]
        if len(fechas) != 12 or fechas != sorted(fechas):
            raise ValueError(f"OMB {y} {ev}: se esperaban 12 fechas en orden y hay {len(fechas)}")
        for k, d in enumerate(fechas):
            if ev == "us_pib":
                t = k // 3                                    # 0 → cuarto trimestre del año anterior
                oc = f"{y - 1}T4-{k % 3 + 1}" if t == 0 else f"{y}T{t}-{k % 3 + 1}"
            else:
                oc = f"{y - 1}-12" if k == 0 else f"{y}-{k:02d}"
            out.setdefault((ev, oc), []).append((dt.date.fromisoformat(f["conocido_desde"]), d, f["url"]))
    return out


def periodo(ocurrencia: str) -> dt.date | None:
    """Primer día del periodo de referencia de una ocurrencia (``2013-09`` o ``2013T3-1``)."""
    if m := re.fullmatch(r"(\d{4})-(\d\d)", ocurrencia):
        return dt.date(int(m[1]), int(m[2]), 1)
    if m := re.fullmatch(r"(\d{4})T([1-4])(-\d)?", ocurrencia):
        return dt.date(int(m[1]), 3 * int(m[2]) - 2, 1)
    return None


def fechas_fed_comunicado(lin: Iterable[str]) -> list[dt.date]:
    """Días de decisión (último día de cada reunión) de un comunicado con el calendario provisional del FOMC."""
    texto = "\n".join(lin)
    mes = "(" + "|".join(m.title() for m in MESES) + ")"
    anio = None
    out: list[dt.date] = []
    if m := re.search(r"(?:announced on \w+|Date:|^)\D*?" + mes + r" \d{1,2}, (\d{4})", texto):
        anio = int(m[2])
    for ln in texto.split("\n"):
        if m := re.search(r"(?:schedule|meetings?)\b.*?\b(?:for|in) (20\d\d)\b|^For (20\d\d):", ln):
            if not re.match(mes + r" \d", ln):
                anio = int(m[1] or m[2])
        ln2 = re.sub(r"(?:Mon|Tues|Wednes|Thurs|Fri)day, ", "", ln)
        m = (re.match(mes + r" (\d{1,2}),? and " + mes + r" (\d{1,2})(?:, (20\d\d))?$", ln2)
             or re.match(mes + r" (\d{1,2}) ?- ?" + mes + r" (\d{1,2})(?:, (20\d\d))?(?: \(.*)?\*?$", ln2))
        if m:
            m2, d, y = m[3], m[4], m[5]
        elif m := re.match(mes + r" (?:\d{1,2} ?- ?)?(\d{1,2})(?:, (20\d\d))?(?: \([^)]*\))?\*?$", ln2):
            m2, d, y = m[1], m[2], m[3]
        else:
            continue
        if anio or y:
            out.append(dt.date(int(y or anio), MESES[m2.lower()], int(d)))
    return out


def fechas_fomc_pagina(lin: list[str]) -> list[dt.date]:
    """Reuniones programadas de la antigua página ``/fomc/`` (año, mes, ``30/31``); sin las «Unscheduled»."""
    out, anio, mes = [], None, None
    for i, t in enumerate(lin):
        if m := re.fullmatch(r"(\d{4})(?: Schedule of Meetings)?", t):
            anio, mes = int(m[1]), None
        elif re.fullmatch(r"[A-Z][a-z]+(/[A-Z][a-z]+)?", t) and t.split("/")[-1].lower() in MESES:
            mes = [MESES[x.lower()] for x in t.split("/") if x.lower() in MESES]
        elif anio and mes and (m := re.fullmatch(r"(?:(\d{1,2})/)?(\d{1,2})", t)):
            if i + 1 < len(lin) and lin[i + 1].startswith("Unscheduled"):
                continue
            out.append(dt.date(anio, mes[-1], int(m[2])))
    return out


def reuniones_fed_historico(html: str) -> list[tuple[dt.date, str, str]]:
    """Página «Historical Materials»: [(fecha de la decisión, clase, url)].

    clase: ``programada`` | ``extraordinaria`` (con comunicado público, fechada por el comunicado) | ``anulada``.
    Las llamadas sin comunicado se omiten: no se conocieron entonces.
    """
    out = []
    for h in re.split(r"<h5[^>]*>", html)[1:]:
        tit = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", h.split("</h5>")[0])).strip()
        m = re.match(r"([A-Z][a-z]+)(?:/([A-Z][a-z]+))? (\d{1,2})(?:-(?:([A-Z][a-z]+) )?(\d{1,2}))?,?\s*(.*?)-? ?(\d{4})$", tit)
        if not m:
            continue
        mes = MES3[(m[4] or m[2] or m[1])[:3].lower()]
        dia, y, resto = int(m[5] or m[3]), int(m[7]), m[6].lower()
        fecha = dt.date(y, mes, dia)
        if "cancel" in resto:
            out.append((fecha, "anulada", ""))
        elif re.search(r"conference call|unscheduled|notation", resto):
            links = re.findall(r'href="([^"]+)"[^>]*>\s*(?:Statement|Press Release)\s*<', h)
            f = [(x, d) for x in links if (d := re.search(r"(\d{8})", x))]
            if f:
                out.append((dt.datetime.strptime(f[0][1][1], "%Y%m%d").date(), "extraordinaria", f[0][0]))
        elif fecha != dt.date(2003, 9, 15):       # sesión previa a la reunión del 16, sin decisión ni comunicado
            out.append((fecha, "programada", ""))
    return out


def reuniones_fed_actual(html: str) -> list[tuple[dt.date, str]]:
    """Página de calendarios vigente (últimos años y siguiente): [(fecha de la decisión, clase)]."""
    out, anio, mes, i = [], None, None, 0
    lin = lineas(html)
    for i, t in enumerate(lin):
        if m := re.fullmatch(r"(20\d\d) FOMC Meetings", t):
            anio, mes = int(m[1]), None
        elif t.startswith("Back to Top") or t.startswith("Last Update"):
            anio = None
        elif anio and re.fullmatch(r"[A-Z][a-z]+(/[A-Z][a-z]+)?", t) and t.split("/")[0][:3].lower() in MES3:
            mes = MES3[t.split("/")[-1][:3].lower()]
        elif anio and mes and (m := re.fullmatch(r"(?:\d{1,2}-)?(\d{1,2})\*?(?: \((.*)\))?", t)):
            sig = lin[i + 1] if i + 1 < len(lin) else ""
            clase = "programada"
            if m[2]:
                clase = "extraordinaria" if "unsched" in m[2] else "nota" if "notation" in m[2] else "anulada"
            elif sig.startswith("Monetary Policy Strategy"):
                clase = "sin_decision"
            out.append((dt.date(anio, mes, int(m[1])), clase))
    return out


def fechas_bce_decisiones(lin: list[str]) -> list[tuple[dt.date, str]]:
    """Índice anual de decisiones de política monetaria del BCE: [(fecha, título)]."""
    out = []
    for i, t in enumerate(lin[:-1]):
        if (m := re.fullmatch(r"(\d{1,2}) ([A-Z][a-z]+) (\d{4})", t)) and m[2].lower() in MESES:
            out.append((dt.date(int(m[3]), MESES[m[2].lower()], int(m[1])), lin[i + 1]))
    return out


def calendario_bce(lin: list[str]) -> list[tuple[dt.date, str]]:
    """Calendario de reuniones del BCE: [(fecha, texto)] de las líneas ``dd/mm/aaaa`` y su descripción."""
    out = []
    for i, t in enumerate(lin[:-1]):
        if m := re.fullmatch(r"(\d\d)/(\d\d)/(\d{4})", t):
            out.append((dt.date(int(m[3]), int(m[2]), int(m[1])), lin[i + 1]))
    return out


def bce_con_decision(cal: list[tuple[dt.date, str]]) -> set[dt.date]:
    """Días en que el calendario anuncia decisión de política monetaria (los de rueda de prensa posterior)."""
    return {d for d, t in cal if re.search(r"press conference", t, re.I)
            and not re.search(r"non-monetary|Day 1", t, re.I)}


_EA = [(r"flash estimate.*inflation|inflation.*flash", "ea_hicp_avance"), (r"inflation \(hicp\)", "ea_hicp"),
       (r"preliminary flash estimate.*gdp", "ea_pib_avance"), (r"flash estimate.*gdp", "ea_pib_flash"),
       (r"(national accounts \(gdp\)|gdp main aggregates|^gdp\b)", "ea_pib"), (r"^unemployment", "ea_paro")]


def _evento_ea(titulo: str, per: str, dia: dt.date) -> tuple[str, str] | None:
    """(evento, ocurrencia) de una línea del calendario de euroindicadores, o None si no interesa."""
    ev = next((e for p, e in _EA if re.search(p, titulo, re.I)), None)
    if ev is None or "update" in titulo.lower():
        return None
    if ev.startswith("ea_pib"):
        m = re.search(r"Q([1-4])[/ ](\d{4})", per)
        if not m:
            return None
        # Cuentas nacionales: solo su primera salida tras la estimación rápida («1st release» o «2nd estimate»)
        if ev == "ea_pib" and re.search(r"(2nd|3rd) release|3rd estimate", per):
            return None
        return ev, f"{m[2]}T{m[1]}"
    m = re.match(r"([A-Z][a-z]+)(?: (\d{4}))?$", per.strip())
    if not m or m[1].lower() not in MESES:
        return None
    mes = MESES[m[1].lower()]
    y = int(m[2]) if m[2] else (dia.year if mes <= dia.month else dia.year - 1)
    return ev, f"{y}-{mes:02d}"


def calendario_eurostat(html: str) -> list[tuple[str, str, dt.date, str]]:
    """Calendario HTML de euroindicadores (2011-2021): [(evento, ocurrencia, fecha, estado de Eurostat)]."""
    from bs4 import BeautifulSoup
    out, anio, mes = [], None, None
    for tr in BeautifulSoup(html, "lxml").find_all("tr"):
        if tr.find("tr"):
            continue
        c = [re.sub(r"\s+", " ", x.get_text(" ")).strip() for x in tr.find_all(["td", "th"])]
        if len([x for x in c if x]) == 1:
            if (m := re.fullmatch(r"([A-Z][a-z]+) (\d{4})", next(x for x in c if x))) and m[1].lower() in MESES:
                mes, anio = MESES[m[1].lower()], int(m[2])
        elif anio and mes and len(c) >= 4 and re.fullmatch(r"\d{1,2}", c[2]):
            d = dt.date(anio, mes, int(c[2]))
            if e := _evento_ea(c[0], c[1], d):
                out.append((*e, d, c[3]))
    return out


def eventos_eurostat(texto: str) -> list[tuple[str, str, dt.date]]:
    """Eventos de Eurostat en JSON (servicio actual) o incrustados en la página (capturas de 2022-2025)."""
    if texto.lstrip().startswith("["):
        filas = [(e["title"], e.get("period", ""), e["start"]) for e in json.loads(texto)]
    else:
        filas = [(m[1], m[2], m[3]) for m in re.finditer(
            r"title:\s*'((?:[^'\\]|\\.)*)',.*?period:\s*'([^']*)',.*?\n\s*start:\s*'([^']+)'", texto, re.S)]
    out = []
    for t, p, s in filas:
        d = dt.date.fromisoformat(s[:10])
        if e := _evento_ea(t, p, d):
            out.append((*e, d))
    return out


def calendario_bls(lin: list[str]) -> list[tuple[str, dt.date]]:
    """Página de calendario de una nota de la BLS: [(ocurrencia, fecha)]."""
    out = []
    for i, t in enumerate(lin[:-1]):
        a = re.fullmatch(r"([A-Z][a-z]+) (\d{4})", t)
        b = re.fullmatch(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})", lin[i + 1])
        if a and b and a[1].lower() in MESES and b[1].lower() in MES3:
            out.append((f"{a[2]}-{MESES[a[1].lower()]:02d}", dt.date(int(b[3]), MES3[b[1].lower()], int(b[2]))))
    return out


def calendario_boe(lin: list[str]) -> list[dt.date]:
    out, anio = [], None
    for t in lin:
        if m := re.fullmatch(r"(20\d\d) (?:confirmed|provisional) dates", t):
            anio = int(m[1])
        elif anio and (m := re.fullmatch(r"[A-Z][a-z]+day (\d{1,2}) ([A-Z][a-z]+)(?: (\d{4}))?", t)):
            out.append(dt.date(int(m[3] or anio), MESES[m[2].lower()], int(m[1])))
    return out


def calendario_boj(html: str) -> list[dt.date]:
    """Último día de cada reunión del Banco de Japón (primera columna de cada tabla anual)."""
    from bs4 import BeautifulSoup
    out = []
    s = BeautifulSoup(html, "lxml")
    for tabla in s.find_all("table"):
        tit = tabla.find("caption")
        previo = tit.get_text(" ") if tit else ""
        if not re.search(r"20\d\d", previo):
            h = tabla.find_previous(["h2", "h3", "h4"])
            previo = h.get_text(" ") if h else ""
        y = re.search(r"(20\d\d)", previo)
        if not y or "MPM" not in tabla.get_text():
            continue
        for tr in tabla.find_all("tr"):
            c = tr.find(["td", "th"])
            t = re.sub(r"\s+", " ", c.get_text(" ")) if c else ""
            t = re.sub(r"\[.*?\]|\([^)]*\)", "", t)
            mes, dia = None, None
            for tok in re.findall(r"[A-Z][a-z]+\.?|\d{1,2}(?!\d)", t):
                if tok[0].isalpha():
                    mes = MES3.get(tok[:3].lower(), mes)
                elif mes:
                    dia = int(tok)
            if mes and dia:
                out.append(dt.date(int(y[1]), mes, dia))
    return sorted(set(out))


# ---------------------------------------------------------------- versiones

def versiones(evento: str, ocurrencia: str, programas: list[tuple[dt.date, dt.date, str, str]],
              real: dt.date | None, *, url_real: str = "", hoy: dt.date, estado_real: str = "realizado",
              fallo_seguro: bool = True, nota_real: str = "") -> list[dict]:
    """Versiones de un evento a partir de lo programado y de lo que pasó.

    programas: [(conocido_desde, fecha programada, url, método)] en cualquier orden. ``real``: día en que ocurrió.
    ``fallo_seguro``: si una fecha programada pasó sin ``real``, se sabe que falló (se anula); si no, se deja
    programada porque falta la confirmación, no porque fallara.
    """
    nombre, zona, tipo, org, hora, huso = EVENTOS[evento]
    out: list[dict] = []

    def fila(fecha: dt.date, estado: str, conocido: dt.date, metodo: str, url: str, nota: str = "") -> None:
        h = hora or hora_reunion(evento, fecha, conocido)
        if estado == "extraordinario":
            h = None
        out.append({"evento": evento, "ocurrencia": ocurrencia, "nombre": nombre, "zona": zona, "tipo": tipo,
                    "organismo": org, "periodo_referencia": periodo(ocurrencia) if tipo == "publicacion" else None,
                    "fecha_evento": fecha, "hora_local": h, "huso": huso, "estado": estado,
                    "conocido_desde": conocido, "metodo_conocido": metodo, "fuente_url": url,
                    "version": len(out) + 1, "notas": nota})

    actual: dt.date | None = None
    url_act = ""
    for con, fecha, url, metodo in sorted(programas, key=lambda p: (p[0], p[1])):
        if fecha == actual or con >= fecha or (real is not None and con >= real):
            continue
        if actual is not None and actual < con:                 # la anterior ya había fallado
            fila(actual, "anulado", actual, "fecha_programada_sin_publicacion", url_act,
                 "no hubo publicación o decisión en la fecha programada")
        fila(fecha, "programado", con, metodo, url)
        actual, url_act = fecha, url
    if real is not None and real <= hoy:
        if actual is not None and actual < real:
            fila(actual, "anulado", actual, "fecha_programada_sin_publicacion", url_act,
                 "no hubo publicación o decisión en la fecha programada")
        fila(real, estado_real, real, "dia_del_evento" if actual else MISMO_DIA, url_real or url_act, nota_real)
    elif actual is not None and actual <= hoy and fallo_seguro:
        fila(actual, "anulado", actual, "fecha_programada_sin_publicacion", url_act,
             "no hubo publicación o decisión en la fecha programada")
    return out


def hora_reunion(evento: str, fecha: dt.date, conocido: dt.date) -> str | None:
    """Hora habitual de la decisión según lo que se sabía en ``conocido``; None donde variaba o no se ha comprobado."""
    if evento == "fed_reunion":
        return "14:00" if min(fecha, conocido) >= dt.date(2013, 3, 20) else None
    if evento == "bce_reunion":
        return "14:15" if min(fecha, conocido) >= dt.date(2022, 7, 21) else "13:45"
    return None


def vista_a_fecha(tabla: pd.DataFrame, fecha) -> pd.DataFrame:
    """Lo que se sabía al cierre de ``fecha``: última versión conocida de cada (evento, ocurrencia)."""
    t = pd.Timestamp(fecha).normalize()
    v = tabla[pd.to_datetime(tabla["conocido_desde"]) <= t]
    v = v.sort_values(["evento", "ocurrencia", "version"]).groupby(["evento", "ocurrencia"], as_index=False).tail(1)
    return v.sort_values(["fecha_evento", "evento", "ocurrencia"]).reset_index(drop=True)


# ---------------------------------------------------------------- construcción

def _fechas_curada() -> dict[str, dict[dt.date, list[dt.date]]]:
    """{serie: {periodo: [fechas de publicación distintas]}} de la base curada (solo lectura)."""
    ruta = corpus_dir() / "mercados_series" / "series" / "base_curada.parquet"
    ids = [f"fred:{s}" for _, s in FRED.values()]
    b = pd.read_parquet(ruta, columns=["serie", "fecha_referencia", "fecha_publicacion", "valor"],
                        filters=[("serie", "in", ids)])
    b = b[b["valor"].notna()]
    out: dict[str, dict[dt.date, list[dt.date]]] = {}
    for (s, p), g in b.groupby(["serie", "fecha_referencia"])["fecha_publicacion"]:
        out.setdefault(s[5:], {})[p.date()] = sorted({x.date() for x in g})
    return out


def reales_eeuu(omb: dict, curada: dict, fred: dict[str, set[dt.date]], hoy: dt.date) -> dict:
    """{(evento, ocurrencia): fecha real o None}. None = pasó la fecha y no hay publicación.

    Manda la primera fecha de la base curada para ese periodo. Si falta el periodo o la serie se cargó en
    bloque más tarde (muchos meses con la misma primera fecha), vale la programada si FRED la confirma.
    """
    out: dict = {}
    bloque = {}                         # días en que FRED cargó de golpe más de tres meses: no son publicaciones
    for ev, (_, serie) in FRED.items():
        n = Counter(fs[0] for fs in curada.get(serie, {}).values())
        bloque[ev] = {d for d, k in n.items() if k > 3}
    pib: dict[str, list[tuple[str, dt.date]]] = {}
    for (ev, oc), progs in omb.items():
        s = max(progs)[1]
        if ev == "us_pib":
            pib.setdefault(oc[:-2], []).append((oc, s))
            continue
        f = (curada.get(FRED[ev][1], {}).get(periodo(oc)) or [None])[0]
        if f in bloque[ev]:
            f = None
        out[(ev, oc)] = f or (s if s in fred[ev] else None)
    for tri, ocs in pib.items():
        vint = [v for v in curada.get("GDPC1", {}).get(periodo(tri), []) if v in fred["us_pib"]]
        usados = {s for _, s in ocs if s in fred["us_pib"]}
        fin = max(s for _, s in ocs)
        sobran = [v for v in vint if v not in usados and v <= fin + dt.timedelta(days=60)]
        for oc, s in sorted(ocs):
            out[("us_pib", oc)] = s if s in usados else (sobran.pop(0) if sobran else None)
    for k in NO_PUBLICADOS:
        out[k] = None
    return {k: (v if v is None or v <= hoy else None) for k, v in out.items()}


def _reuniones(evento: str, programas: list[tuple[dt.date, dt.date, str, str]], reales: dict[dt.date, tuple[str, str]],
               cambios: dict[dt.date, dt.date], hoy: dt.date, anuladas: dict[dt.date, dt.date] | None = None,
               fallo_seguro: bool = True, metodo_anulada: str = "comunicado_oficial") -> list[dict]:
    """Versiones de las reuniones de un banco. ``cambios``: fecha programada antigua → nueva (misma reunión).

    ``reales``: {fecha: (estado, url)}. ``anuladas``: {fecha: día en que se supo que no habría decisión}.
    """
    anuladas = anuladas or {}

    def raiz(d: dt.date) -> dt.date:
        inv = {n: a for a, n in cambios.items()}
        while d in inv:
            d = inv[d]
        return d

    grupos: dict[dt.date, list] = {}
    for p in programas:
        grupos.setdefault(raiz(p[1]), []).append(p)
    filas: list[dict] = []
    hechos: set[dt.date] = set()
    for r, ps in sorted(grupos.items()):
        ps = [p for p in ps if p[0] < p[1]]
        if not ps:
            continue
        fechas = {p[1] for p in ps}
        real = next((d for d in sorted(fechas, reverse=True) if d in reales), None)
        est, url = reales.get(real, ("realizado", ""))
        v = versiones(evento, r.isoformat(), ps, real, url_real=url, hoy=hoy,
                      fallo_seguro=fallo_seguro and not (fechas & set(anuladas)))
        for d in fechas & set(anuladas):
            if real is None and v:
                v.append(v[-1] | {"estado": "anulado", "conocido_desde": anuladas[d], "version": len(v) + 1,
                                  "metodo_conocido": metodo_anulada if anuladas[d] < d
                                  else "fecha_programada_sin_publicacion",
                                  "notas": "deja de ser una reunión con decisión"})
        filas += v
        if real:
            hechos.add(real)
    for d, (est, url) in sorted(reales.items()):
        if d not in hechos and d <= hoy:
            filas += versiones(evento, d.isoformat(), [], d, url_real=url, hoy=hoy, estado_real=est)
    return filas


def _bloque_eeuu(carpeta: Path, hoy: dt.date) -> list[dict]:
    fred = {e: {dt.date.fromisoformat(x["date"]) for x in
                json.loads((carpeta / f"fred_{e}.bin").read_text(encoding="utf-8"))["release_dates"]} for e in FRED}
    curada = _fechas_curada()
    omb = leer_omb(CSV_OMB.read_text(encoding="utf-8"))
    reales = reales_eeuu(omb, curada, fred, hoy)
    progs = {k: [(c, f, u, "calendario_omb") for c, f, u in v] for k, v in omb.items()}
    for rid in recursos():
        if (m := re.match(r"wb_bls_([a-z]+)_", rid)) and (c := _crudo(rid, carpeta)):
            for oc, f in calendario_bls(lineas(c[0])):
                progs.setdefault((f"us_{m[1]}", oc), []).append((c[2], f, c[1], "captura_web_archive"))
    # JOLTS no está en el calendario de la OMB. Antes de 2010-08 FRED no fecha sus publicaciones.
    # FRED cargó todo el histórico de golpe: solo valen los días que son publicación y traen uno o dos meses.
    jolts = {p: fs[0] for p, fs in curada["JTSJOL"].items()}
    dias = list(jolts.values())
    for p, f in jolts.items():
        if dias.count(f) <= 2 and f in fred["us_jolts"]:
            reales[("us_jolts", f"{p:%Y-%m}")] = f
            progs.setdefault(("us_jolts", f"{p:%Y-%m}"), [])
    filas: list[dict] = []
    por_dia: dict[tuple, list[str]] = {}
    for (ev, oc), r in reales.items():
        if r and ev != "us_pib":
            por_dia.setdefault((ev, r), []).append(oc)
    for (ev, oc), ps in progs.items():
        r = reales.get((ev, oc))
        seguro = (ev, oc) in reales
        if ev == "us_jolts" and r is None:
            seguro = False
            cand = max(ps)[1] if ps else None
            r = cand if cand in fred[ev] else None
        juntos = [x for x in por_dia.get((ev, r), []) if x != oc]
        filas += versiones(ev, oc, ps, r, hoy=hoy, fallo_seguro=seguro,
                           url_real=f"https://fred.stlouisfed.org/releases/calendar?rid={FRED[ev][0]}",
                           nota_real=f"publicado junto con {', '.join(sorted(juntos))}" if juntos else "")
    return filas


def _bloque_ea(carpeta: Path, hoy: dt.date) -> list[dict]:
    progs: dict[tuple[str, str], list] = {}
    reales: dict[tuple[str, str], tuple[dt.date, dt.date, str]] = {}
    for rid in recursos():
        if "eurostat" not in rid or not (c := _crudo(rid, carpeta)):
            continue
        texto, url, dia = c
        if rid.startswith("wb_eurostat_"):
            ev = [(e, o, f, s.startswith("Released")) for e, o, f, s in calendario_eurostat(texto)]
        else:                                                  # sin estado: lo listado con fecha pasada ya salió
            ev = [(e, o, f, f < dia) for e, o, f in eventos_eurostat(texto)]
        primera: dict = {}                                     # lo repetido en una captura son actualizaciones
        for x in sorted(ev, key=lambda x: x[2]):
            primera.setdefault(x[:2], x)
        for e, o, f, salio in primera.values():
            progs.setdefault((e, o), []).append(
                (dia, f, url, "captura_web_archive" if rid.startswith("wb_") else "calendario_eurostat_descarga"))
            if salio and f <= dia:                            # manda la captura más reciente
                reales[(e, o)] = max(reales.get((e, o), (dt.date.min, f, url)), (dia, f, url), key=lambda x: x[0])
    filas = []
    for (e, o), ps in progs.items():
        _, r, url = reales.get((e, o), (None, None, ""))
        filas += versiones(e, o, ps, r, url_real=url, hoy=hoy, fallo_seguro=False)
    return filas


def _bloque_fed(carpeta: Path, hoy: dt.date) -> list[dict]:
    progs: list[tuple[dt.date, dt.date, str, str]] = []
    reales: dict[dt.date, tuple[str, str]] = {}
    anuladas: dict[dt.date, dt.date] = {}
    for rid in recursos():
        if not (c := _crudo(rid, carpeta)):
            continue
        texto, url, dia = c
        if rid.startswith("wb_fomc_"):
            progs += [(dia, f, url, "captura_web_archive") for f in fechas_fomc_pagina(lineas(texto))]
        elif rid.startswith("fed_prensa_"):
            emitido = dt.datetime.strptime(rid[11:19], "%Y%m%d").date()
            fechas = fechas_fed_comunicado(lineas(texto))
            if rid.endswith("20050909"):
                fechas = [dt.date(2006, 1, 31)]
            elif rid.endswith("20060208a"):
                fechas = [dt.date(2006, 3, 28)]
            elif rid.endswith("20060720b"):
                fechas.append(dt.date(2006, 10, 25))
            elif rid.endswith("20261112a"):                    # la de octubre pasa a ser solo de estrategia
                fechas.remove(dt.date(2027, 10, 27))
                anuladas[dt.date(2027, 10, 27)] = emitido
            progs += [(emitido, f, url, "comunicado_fed") for f in fechas]
        elif rid.startswith("fed_historico_"):
            for f, clase, link in reuniones_fed_historico(texto):
                if clase == "anulada":
                    anuladas[f] = f                            # sin prueba del aviso: se conoce el día que falló
                else:
                    reales[f] = ("realizado" if clase == "programada" else "extraordinario",
                                 (FED + link if link.startswith("/") else link) or url)
        elif rid == "fed_calendario_actual":
            for f, clase in reuniones_fed_actual(texto):
                if clase in ("programada", "extraordinaria") and f <= hoy:
                    reales[f] = ("realizado" if clase == "programada" else "extraordinario", url)
    d = dt.date
    cambios = {d(2006, 2, 1): d(2006, 1, 31), d(2006, 10, 24): d(2006, 10, 25), d(2009, 3, 17): d(2009, 3, 18),
               d(2009, 8, 11): d(2009, 8, 12), d(2009, 9, 22): d(2009, 9, 23), d(2009, 12, 15): d(2009, 12, 16),
               d(2012, 7, 31): d(2012, 8, 1), d(2012, 9, 12): d(2012, 9, 13), d(2012, 12, 11): d(2012, 12, 12),
               d(2027, 12, 8): d(2027, 11, 17)}
    return _reuniones("fed_reunion", progs, reales, cambios, hoy, anuladas)


def retiradas(cals: list[tuple[dt.date, set[dt.date], set[dt.date]]], reales: Iterable[dt.date]) -> dict[dt.date, dt.date]:
    """{fecha que no llegó a celebrarse: día del primer calendario posterior que cubre esas fechas y ya no la trae}.

    ``cals``: (día de la captura, todas sus fechas, sus fechas con decisión)."""
    out: dict[dt.date, dt.date] = {}
    cals = sorted(cals, key=lambda c: c[0])
    for f in {f for dia, _, con in cals for f in con if f > dia} - set(reales):
        anunciada = max(dia for dia, _, con in cals if f in con)
        dias = [dia for dia, todas, _ in cals if anunciada < dia < f and any(x > f for x in todas)]
        if dias:
            out[f] = dias[0]
    return out


def _bloque_bce(carpeta: Path, hoy: dt.date) -> list[dict]:
    reales: dict[dt.date, tuple[str, str]] = {}
    cals: list[tuple[dt.date, str, list]] = []
    for rid in recursos():
        if not (c := _crudo(rid, carpeta)):
            continue
        texto, url, dia = c
        if rid.startswith("bce_decisiones_"):
            for f, titulo in fechas_bce_decisiones(lineas(texto)):
                u = url.replace("index_include", "index")
                if re.match(r"(combined )?monetary policy decisions", titulo, re.I):
                    reales[f] = ("realizado", u)
                elif "Emergency Purchase Programme (PEPP)" in titulo:     # 2020-03-18, de noche y fuera de calendario
                    reales[f] = ("extraordinario", u)
        elif rid.startswith(("wb_bce_", "bce_calendario")):
            cals.append((dia, url, calendario_bce(lineas(texto))))
    progs = []
    for dia, url, cal in cals:
        met = "captura_web_archive" if "archive.org" in url else "calendario_bce_descarga"
        # con rueda de prensa, o reunión del Consejo un día en que luego hubo decisión (agostos sin rueda)
        dias = bce_con_decision(cal) | {f for f, t in cal if f in reales and "Governing Council" in t
                                        and not re.search(r"non-monetary|Day 1", t)}
        progs += [(dia, f, url, met) for f in dias]
    probadas = {p[1] for p in progs}
    for f in list(reales):
        # urgencia: decisión en un día que ningún calendario anunciaba aunque cubriera esas fechas, o las de 2001 y 2008
        cubierto = any(dia < f and any(x > f for x, _ in cal) for dia, _, cal in cals)
        if f in (dt.date(2001, 9, 17), dt.date(2008, 10, 8)) or (cubierto and f not in probadas):
            reales[f] = ("extraordinario", reales[f][1])
    # El BCE cambia a veces el calendario ya publicado (en 2014 pasó de reunirse cada mes a cada seis semanas).
    fuera = retiradas([(dia, {f for f, _ in cal}, bce_con_decision(cal)) for dia, _, cal in cals], reales)
    return _reuniones("bce_reunion", progs, reales, {}, hoy, fuera, metodo_anulada="captura_web_archive")


def _bloque_boe_boj(carpeta: Path, hoy: dt.date) -> list[dict]:
    filas = []
    for ev, leer in (("boe_reunion", lambda t: calendario_boe(lineas(t))), ("boj_reunion", calendario_boj)):
        corto = ev[:3]
        progs, reales = [], {}
        for rid in recursos():
            if rid.startswith((f"wb_{corto}_", f"{corto}_calendario")) and (c := _crudo(rid, carpeta)):
                met = "captura_web_archive" if rid.startswith("wb_") else f"calendario_{corto}_descarga"
                for f in leer(c[0]):
                    progs.append((c[2], f, c[1], met))
                    if f <= c[2]:
                        reales[f] = ("realizado", c[1])
        filas += _reuniones(ev, progs, reales, {}, hoy, fallo_seguro=False)
    return filas


def validar(t: pd.DataFrame) -> None:
    """Invariantes sin los que habría fuga o vistas incoherentes. Lanza ValueError."""
    err = []
    pasado = t["estado"].isin(["realizado", "extraordinario"])
    if (t.loc[pasado, "conocido_desde"] < t.loc[pasado, "fecha_evento"]).any():
        err.append("un evento realizado se conoce antes de ocurrir")
    if t.duplicated(["evento", "ocurrencia", "version"]).any():
        err.append("versiones repetidas")
    g = t.sort_values("version").groupby(["evento", "ocurrencia"])["conocido_desde"]
    if not g.apply(lambda s: s.is_monotonic_increasing).all():
        err.append("una versión posterior se conoce antes que la anterior")
    prog = t["estado"] == "programado"
    if (t.loc[prog, "conocido_desde"] >= t.loc[prog, "fecha_evento"]).any():
        err.append("una fecha programada se conoce el día del evento o después")
    if err:
        raise ValueError("; ".join(err))


def tabla(filas: list[dict]) -> pd.DataFrame:
    t = pd.DataFrame(filas, columns=COLUMNAS)
    for c in ("periodo_referencia", "fecha_evento", "conocido_desde"):
        t[c] = pd.to_datetime(t[c])
    t["version"] = t["version"].astype(int)
    return t.sort_values(["evento", "fecha_evento", "ocurrencia", "version"]).reset_index(drop=True)


def construir(carpeta: Path | None = None, destino: Path | None = None, hoy: dt.date | None = None) -> pd.DataFrame:
    carpeta, hoy = carpeta or carpeta_crudos(), hoy or dt.date.today()
    t = tabla(_bloque_eeuu(carpeta, hoy) + _bloque_ea(carpeta, hoy) + _bloque_fed(carpeta, hoy)
              + _bloque_bce(carpeta, hoy) + _bloque_boe_boj(carpeta, hoy))
    validar(t)
    destino = destino or ruta_parquet()
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    t.to_parquet(tmp, index=False)
    tmp.replace(destino)
    return t


def resumen(t: pd.DataFrame) -> pd.DataFrame:
    """Por evento: años, ocurrencias, % con aviso previo probado y antelación mediana (primer aviso, en días)."""
    filas = []
    for ev, g in t.groupby("evento"):
        p = g[g["estado"] == "programado"].sort_values("version").groupby("ocurrencia").first()
        n = g["ocurrencia"].nunique()
        filas.append({"evento": ev, "desde": g["fecha_evento"].min().date(), "hasta": g["fecha_evento"].max().date(),
                      "ocurrencias": n, "pct_probado": round(100 * len(p) / n, 1),
                      "antelacion_mediana_dias": (p["fecha_evento"] - p["conocido_desde"]).dt.days.median(),
                      "anulados": int((g["estado"] == "anulado").sum()),
                      "extraordinarios": int((g["estado"] == "extraordinario").sum())})
    return pd.DataFrame(filas)


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Calendario de publicaciones y reuniones, con lo que se sabía cada día")
    a.add_argument("orden", choices=["descargar", "construir", "resumen"])
    a.add_argument("--minutos", type=float, default=1.7, help="tiempo máximo de descarga (se puede repetir)")
    x = a.parse_args(argv)
    if x.orden == "descargar":
        print(descargar(x.minutos))
    else:
        t = construir() if x.orden == "construir" else pd.read_parquet(ruta_parquet())
        print(resumen(t).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
