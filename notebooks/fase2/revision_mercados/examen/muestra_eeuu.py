"""Muestra pública de ALFRED para las 7 variables de EE. UU. (PRUEBA de revisión, no es el pipeline).

Sin corpus ni clave de la API de FRED, la historia de vintages se baja de la web pública de ALFRED
(``alfred.stlouisfed.org``; ``robots.txt``: todo permitido salvo ``/graph/graph-landing.php``,
``/graph/image.php``, ``/graph/alfredgraph.png`` y ``/search``; ``Crawl-delay: 2`` → aquí 2,5 s entre
peticiones). Dos caminos independientes, para poder calcular cada cosa dos veces:

1. **Formulario de descarga** (``/series/downloaddata?seid=ID``, el botón «Download data»): una petición
   devuelve un zip con TODAS las vintages en el formato «Observations by Real-Time Period», que es el
   mismo que ``series/observations`` con ``output_type=1`` de la API (una fila = un periodo de validez:
   solo valores nuevos o revisados). Es lo que usa ``tiempo_real``. El mismo formulario da también
   «Initial Release Only» (``primera_publicacion_alfred``), el cálculo propio de ALFRED de la primera
   publicación, que sirve de contraste.
2. **CSV del gráfico** (``/graph/alfredgraph.csv?id=ID,ID,...&vintage_date=...``): una columna por vintage
   y como mucho **12 vintages por petición** (medido el 2026-12-21: con 60 o 150 pedidas devuelve las 12
   primeras). ``vintages_graph`` lo usa para comprobar instantáneas sueltas contra el camino 1.

El servidor corta la conexión (HTTP/2 ``INTERNAL_ERROR``) con algunos User-Agent propios o de navegador;
con el genérico de Python (``Python-urllib/3.x``) responde. No se envía ningún dato personal.

**Fechado** (``tabla_repo``): se reutiliza el código del repositorio con la entrada real del catálogo:

- ``vintage_exacto`` (PAYEMS, GDPC1, CPIAUCSL, INDPRO, ICSA): ``fuentes.alfred.tabla_serie_alfred`` sobre
  el tiempo real convertido al formato de ``fuentes.alfred.parsear_vintages``. Así la hora del publicador
  (``config/publicaciones.yaml``), lo «anterior a ALFRED», los ``'.'``, las retiradas y las notas son las del
  pipeline.
- ``calendario`` (DGS10, T10Y2Y): ``fuentes.fred.tabla_serie`` con los valores vigentes (última vintage) y
  ``catalogo.aplicar_excepciones`` con ``config/excepciones_publicacion.csv`` del repo, igual que la fuente
  viva (``tabla_fred_vivo``). Las excepciones son las ya medidas en el repo, no se recalculan aquí.

Corte: todo lo publicado después de ``contrato.CORTE_MUESTRA`` se ignora (vintages posteriores fuera y los
periodos de validez que terminan después, abiertos), y ``cargar`` filtra ``fecha_publicacion <= corte``.
Caché: ``contrato.carpeta_cache()/alfred/<ID>/`` (fuera del repositorio).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from . import caducidad, contrato
except ImportError:  # ejecutado como script desde la carpeta examen/
    import caducidad  # type: ignore[no-redef]
    import contrato  # type: ignore[no-redef]

HOST = "https://alfred.stlouisfed.org"
PAUSA_S = 2.5               # robots.txt: Crawl-delay 2
MAX_VINTAGES_GRAPH = 12     # medido: alfredgraph.csv devuelve como mucho 12 columnas por petición
ORIGEN = "muestra_publica"
NS = "datetime64[ns]"
IDS_EEUU = ["PAYEMS", "GDPC1", "CPIAUCSL", "INDPRO", "ICSA", "DGS10", "T10Y2Y"]
# file_type del formulario de descarga
TIPO_TIEMPO_REAL = "1"      # Observations by Real-Time Period (= API output_type=1)
OPCIONES_VINTAGE = "form_selected_vintage_dates"
TIPO_PRIMERA = "4"          # Observations, Initial Release Only

_ultima_peticion = [0.0]
_peticiones = [0]


class Bloqueada(RuntimeError):
    """El servidor rechaza al cliente (403, 429 o reto anti-robots): se declara, no se esquiva ni se reintenta."""


class SinSerie(RuntimeError):
    """ALFRED no tiene la serie (404 o página sin vintages)."""


# --- Red y caché -------------------------------------------------------------------------------
def carpeta(alfred_id: str) -> Path:
    p = contrato.carpeta_cache() / "alfred" / alfred_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def _peticion(url: str, datos: list[tuple[str, str]] | None = None, *, intentos: int = 4) -> bytes:
    """GET (o POST de formulario) con pausa de ``PAUSA_S`` entre peticiones y reintentos con espera."""
    cuerpo = urllib.parse.urlencode(datos).encode() if datos is not None else None
    cab = {"Content-Type": "application/x-www-form-urlencoded"} if cuerpo else {}
    ultimo_error: Exception | None = None
    for k in range(intentos):
        espera = _ultima_peticion[0] + PAUSA_S - time.monotonic()
        if espera > 0:
            time.sleep(espera)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=cuerpo, headers=cab), timeout=300) as r:
                b = r.read()
            _peticiones[0] += 1
            return b
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                raise Bloqueada(f"HTTP {e.code} en {url[:120]}") from e
            if e.code == 404:
                raise SinSerie(f"HTTP 404 en {url[:120]}") from e
            ultimo_error = e
            time.sleep(5 * (k + 1))
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            ultimo_error = e
            time.sleep(5 * (k + 1))
        finally:
            _ultima_peticion[0] = time.monotonic()
    raise RuntimeError(f"ALFRED no responde ({url[:120]}): {ultimo_error!r}")


def _meta(alfred_id: str) -> dict[str, Any]:
    f = carpeta(alfred_id) / "meta.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _guardar_meta(alfred_id: str, **kw: Any) -> None:
    m = _meta(alfred_id) | kw
    (carpeta(alfred_id) / "meta.json").write_text(json.dumps(m, indent=1, default=str), encoding="utf-8")


def _pagina_descarga(alfred_id: str) -> str:
    f = carpeta(alfred_id) / "downloaddata.html"
    if not f.exists():
        f.write_bytes(_peticion(f"{HOST}/series/downloaddata?seid={alfred_id}"))
        _guardar_meta(alfred_id, descargado=pd.Timestamp.now(tz="UTC").isoformat())
    return f.read_text(encoding="utf-8", errors="replace")


def _opciones(html: str, id_select: str) -> list[str]:
    i = html.find(f'id="{id_select}"')
    if i < 0:
        return []
    trozo = html[i:]
    trozo = trozo[:trozo.find("</select>")]
    return re.findall(r'<option[^>]*value="([^"]*)"', trozo)


def vintage_dates(alfred_id: str) -> list[pd.Timestamp]:
    """Fechas de vintage de la serie según ALFRED (todas, también las posteriores al corte)."""
    return [pd.Timestamp(v) for v in _opciones(_pagina_descarga(alfred_id), OPCIONES_VINTAGE)]


def _zip_formulario(alfred_id: str, tipo: str) -> list[bytes]:
    """Zips del formulario de descarga con TODAS las vintages. ALFRED limita las vintages por descarga
    (medido: 450 en las diarias; PAYEMS con 862 o INDPRO con 1223 pasan enteras): si lo rechaza, se pide en
    tandas consecutivas de ese tamaño. Cada tanda trae los periodos de validez REALES de las observaciones
    presentes en sus vintages (no recortados a la tanda), así que se unen sin pérdida (``_csv_formulario``)."""
    base = {TIPO_TIEMPO_REAL: "tiempo_real", TIPO_PRIMERA: "primera_publicacion"}[tipo]
    c = carpeta(alfred_id)
    hechos = sorted(c.glob(f"{base}_*.zip"))
    if hechos and (c / f"{base}.ok").exists():
        return [f.read_bytes() for f in hechos]
    html = _pagina_descarga(alfred_id)
    zips = _tandas(alfred_id, tipo, html, _opciones(html, OPCIONES_VINTAGE))
    for k, b in enumerate(zips):
        _guardar_zip(c / f"{base}_{k:03d}.zip", b)
    (c / f"{base}.ok").write_text(f"{len(zips)} tandas", encoding="utf-8")
    return zips


def _guardar_zip(f: Path, b: bytes) -> None:
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_bytes(b)
    tmp.replace(f)


def _tandas(alfred_id: str, tipo: str, html: str, vint: list[str]) -> list[bytes]:
    """Pide al formulario (red) las vintages ``vint``, en tandas si ALFRED no las da todas a la vez."""
    ini = re.search(r'id="form_obs_start_date"[^>]*value="([^"]+)"', html)
    fin = re.search(r'id="form_obs_end_date"[^>]*value="([^"]+)"', html)

    def pedir(vs: list[str]) -> bytes:
        datos = [("form[units]", "lin"), ("form[obs_start_date]", ini.group(1) if ini else "1776-07-04"),
                 ("form[obs_end_date]", fin.group(1) if fin else "9999-12-31")]
        datos += [("form[selected_vintage_dates][]", v) for v in vs]
        datos += [("form[entered_vintage_dates]", ""), ("form[file_type]", tipo), ("form[file_format]", "csv"),
                  ("form[download_data]", "")]
        return _peticion(f"{HOST}/series/downloaddata?seid={alfred_id}", datos)

    tam = int(_meta(alfred_id).get("max_vintages_formulario") or len(vint))
    while True:
        tandas = [vint[i:i + tam] for i in range(0, len(vint), tam)]
        b = pedir(tandas[0])
        if b.startswith(b"PK"):
            break
        m = re.search(rb"You may only download (\d+) vintages", b)
        if not m:
            raise RuntimeError(f"{alfred_id}: el formulario de ALFRED no devolvió un zip ({b[:80]!r})")
        tam = int(m.group(1))
        _guardar_meta(alfred_id, max_vintages_formulario=tam)
    zips = [b]
    for k, vs in enumerate(tandas[1:], start=1):
        b = pedir(vs)
        if not b.startswith(b"PK"):
            raise RuntimeError(f"{alfred_id}: tanda {k} sin zip ({b[:80]!r})")
        zips.append(b)
    return zips


def descargada(alfred_id: str) -> pd.Timestamp | None:
    """Día (UTC) en que se bajó la referencia de ALFRED; ``None`` si no consta."""
    return caducidad.dia(_meta(alfred_id).get("descargado"))


def renovar(alfred_id: str) -> str:
    """Pone al día el tiempo real ya bajado, si está viejo (``caducidad.fijar``). Devuelve por qué no se ha podido, o «».

    Solo pide las vintages nuevas y la última que ya estaba. Esta hace falta: trae las observaciones que seguían vigentes
    con su fecha de fin real, y al unir las tandas (``_csv_formulario``) esa cierra la que se guardó abierta. Si ALFRED ha
    cambiado las vintages viejas se baja todo otra vez. Lo guardado no se toca hasta tener lo nuevo entero, y la fecha de la
    referencia (``descargado``) se cambia lo último. No renueva «Initial Release Only»: ``referencia`` no la usa."""
    c, base = carpeta(alfred_id), "tiempo_real"
    pagina = c / "downloaddata.html"
    if not ((c / f"{base}.ok").exists() and pagina.exists()) or not caducidad.vieja(descargada(alfred_id)):
        return ""
    if alfred_id in caducidad.FALLOS:
        return caducidad.FALLOS[alfred_id]
    try:
        ahora = pd.Timestamp.now(tz="UTC").isoformat()
        cuerpo = _peticion(f"{HOST}/series/downloaddata?seid={alfred_id}")
        html = cuerpo.decode("utf-8", errors="replace")
        antes, hoy = (_opciones(h, OPCIONES_VINTAGE) for h in (pagina.read_text(encoding="utf-8", errors="replace"), html))
        if not antes or not hoy:
            raise RuntimeError("el formulario de ALFRED no trae vintages (¿mantenimiento o control antirrobots?)")
        hechos = sorted(c.glob(f"{base}_*.zip"))
        if hoy[:len(antes)] != antes or antes != sorted(antes):
            zips = _tandas(alfred_id, TIPO_TIEMPO_REAL, html, hoy)
            (c / f"{base}.ok").unlink()      # si se corta aquí, la próxima vez se baja entera
            for f in hechos:
                f.unlink()
            desde = 0
        else:
            nuevas = hoy[len(antes):]
            zips = _tandas(alfred_id, TIPO_TIEMPO_REAL, html, [antes[-1], *nuevas]) if nuevas else []
            desde = len(hechos)
        for k, b in enumerate(zips, start=desde):
            _guardar_zip(c / f"{base}_{k:03d}.zip", b)
        (c / f"{base}.ok").write_text(f"{desde + len(zips)} tandas", encoding="utf-8")
        pagina.write_bytes(cuerpo)
        _guardar_meta(alfred_id, descargado=ahora)
        return ""
    except Exception as e:  # noqa: BLE001 - se sigue con la que hay, y se dice
        caducidad.FALLOS[alfred_id] = f"sin renovar: {type(e).__name__}: {e}"[:200]
        if isinstance(e, Bloqueada):
            raise
        return caducidad.FALLOS[alfred_id]


def _csv_del_zip(b: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        nombre = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return pd.read_csv(z.open(nombre), dtype=str, keep_default_na=False)


def _csv_formulario(alfred_id: str, tipo: str) -> pd.DataFrame:
    """Une las tandas (filas idénticas una vez; si dos tandas dan distinto ``realtime_end`` al mismo periodo,
    gana el cerrado: lo registra ``meta.json`` como ``conflictos_tandas``)."""
    partes = [_csv_del_zip(b) for b in _zip_formulario(alfred_id, tipo)]
    d = pd.concat(partes, ignore_index=True).drop_duplicates()
    if len(partes) > 1 and "realtime_end_date" in d.columns:
        clave = [d.columns[0], "realtime_start_date"]
        n_conf = int(d.duplicated(clave, keep=False).sum())
        d = d.sort_values("realtime_end_date", key=lambda s: s.replace("", "9999-12-31")).drop_duplicates(
            clave, keep="first")
        _guardar_meta(alfred_id, **{f"conflictos_tandas_{tipo}": n_conf, f"tandas_{tipo}": len(partes)})
    return d.reset_index(drop=True)


def _a_float(s: pd.Series) -> tuple[pd.Series, pd.Series]:
    s = s.astype(str).str.strip()
    ausente = s.isin([".", "", "nan", "NaN"])
    return pd.to_numeric(s.where(~ausente), errors="coerce").astype("float64"), ausente


# --- Tiempo real -------------------------------------------------------------------------------
def tiempo_real(alfred_id: str, corte: pd.Timestamp | None = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Periodos de validez estilo API (``output_type=1``): ``date, value, ausente, realtime_start,
    realtime_end`` (``realtime_end`` NaT = vigente). Con ``corte``: fuera lo publicado después y abiertos
    los periodos que se cerraron después (lo que se sabía en el corte)."""
    crudo = _csv_formulario(alfred_id, TIPO_TIEMPO_REAL)
    col_valor = next(c for c in crudo.columns if c not in ("period_start_date", "realtime_start_date",
                                                           "realtime_end_date", "observation_date"))
    valor, ausente = _a_float(crudo[col_valor])
    fin = crudo["realtime_end_date"].replace("", None)
    df = pd.DataFrame({"date": pd.to_datetime(crudo.iloc[:, 0]), "value": valor, "ausente": ausente.to_numpy(),
                       "realtime_start": pd.to_datetime(crudo["realtime_start_date"]),
                       "realtime_end": pd.to_datetime(fin.where(~fin.astype(str).str.startswith("9999")))})
    for c in ("date", "realtime_start", "realtime_end"):
        df[c] = df[c].astype(NS)
    if corte is not None:
        df = df[df["realtime_start"] <= corte].copy()
        df.loc[df["realtime_end"] >= corte, "realtime_end"] = pd.NaT
    return df.sort_values(["date", "realtime_start"], kind="mergesort").reset_index(drop=True)


def a_parseado(tr: pd.DataFrame) -> pd.DataFrame:
    """Tiempo real → formato de ``ingesta.mercados_series.fuentes.alfred.parsear_vintages``."""
    from ingesta.mercados_series.contrato import FECHA
    out = pd.DataFrame({"fecha_referencia": tr["date"], "valor": tr["value"], "ausente": tr["ausente"].astype(bool),
                        "realtime_start": tr["realtime_start"], "realtime_end": tr["realtime_end"]})
    for c in ("fecha_referencia", "realtime_start", "realtime_end"):
        out[c] = out[c].astype(FECHA)
    return out.sort_values(["fecha_referencia", "realtime_start"], kind="mergesort").reset_index(drop=True)


def vintages_crudos(alfred_id: str, *, vintages: list[Any] | None = None,
                    corte: pd.Timestamp | None = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Tabla larga ``fecha_referencia, vintage, valor`` (``valor`` NaN = ``'.'``).

    Sin ``vintages``: una fila por valor nuevo o revisado (``vintage`` = ``realtime_start``; es lo que trae
    cada vintage de distinto respecto a la anterior). Con ``vintages``: la instantánea COMPLETA de cada una
    (lo vigente ese día), reconstruida desde el tiempo real.
    """
    tr = tiempo_real(alfred_id, corte)
    if vintages is None:
        return tr.rename(columns={"date": "fecha_referencia", "realtime_start": "vintage", "value": "valor"})[
            ["fecha_referencia", "vintage", "valor"]].reset_index(drop=True)
    partes = []
    for v in pd.to_datetime(pd.Index(vintages)):
        m = (tr["realtime_start"] <= v) & (tr["realtime_end"].isna() | (tr["realtime_end"] >= v))
        partes.append(pd.DataFrame({"fecha_referencia": tr.loc[m, "date"].to_numpy(), "vintage": v,
                                    "valor": tr.loc[m, "value"].to_numpy()}))
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=["fecha_referencia", "vintage",
                                                                                      "valor"])


def instantanea(tr: pd.DataFrame, vintage: Any) -> pd.Series:
    """Serie tal como estaba en ``vintage`` (desde el tiempo real), indexada por ``date``; ``'.'`` = NaN."""
    v = pd.Timestamp(vintage)
    m = (tr["realtime_start"] <= v) & (tr["realtime_end"].isna() | (tr["realtime_end"] >= v))
    return pd.Series(tr.loc[m, "value"].to_numpy(), index=pd.DatetimeIndex(tr.loc[m, "date"]), name=v)


def vintages_graph(alfred_id: str, vintages: list[Any], *, cosd: str | None = None,
                   coed: str | None = None) -> pd.DataFrame:
    """Camino 2 (independiente): instantáneas desde ``alfredgraph.csv``, en tandas de 12 vintages.
    Larga: ``fecha_referencia, vintage, valor``. Caché por petición."""
    vs = sorted({pd.Timestamp(v).strftime("%Y-%m-%d") for v in vintages})
    partes = []
    for i in range(0, len(vs), MAX_VINTAGES_GRAPH):
        tanda = vs[i:i + MAX_VINTAGES_GRAPH]
        q = {"id": ",".join([alfred_id] * len(tanda)), "vintage_date": ",".join(tanda)}
        if cosd:  # una fecha por serie del gráfico
            q["cosd"] = ",".join([cosd] * len(tanda))
        if coed:
            q["coed"] = ",".join([coed] * len(tanda))
        url = f"{HOST}/graph/alfredgraph.csv?" + urllib.parse.urlencode(q, safe=",")
        f = carpeta(alfred_id) / f"graph_{hashlib.sha1(url.encode()).hexdigest()[:12]}.csv"
        if not f.exists():
            f.write_bytes(_peticion(url))
        d = pd.read_csv(f, dtype=str, keep_default_na=False)
        fecha = pd.to_datetime(d.iloc[:, 0])
        for c in d.columns[1:]:
            m = re.search(r"_(\d{8})$", c)
            if not m:
                continue
            valor, ausente = _a_float(d[c])
            # el CSV deja vacío lo que esa vintage no trae (aún no existía): fuera; '.' → NaN
            trae = d[c].astype(str).str.strip() != ""
            partes.append(pd.DataFrame({"fecha_referencia": fecha[trae].to_numpy().astype(NS),
                                        "vintage": pd.Timestamp(m.group(1)), "valor": valor[trae].to_numpy()}))
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=["fecha_referencia", "vintage",
                                                                                      "valor"])


def primera_publicacion_alfred(alfred_id: str, corte: pd.Timestamp | None = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Cálculo PROPIO de ALFRED de la primera publicación («Initial Release Only»):
    ``fecha_referencia, valor_inicial, vintage_inicial`` (si el fichero trae la fecha de la vintage)."""
    crudo = _csv_formulario(alfred_id, TIPO_PRIMERA)
    col_valor = [c for c in crudo.columns[1:] if "realtime" not in c.lower()][0]
    valor, _ = _a_float(crudo[col_valor])
    out = pd.DataFrame({"fecha_referencia": pd.to_datetime(crudo.iloc[:, 0]), "valor_inicial": valor})
    col_rt = [c for c in crudo.columns if "realtime_start" in c.lower()]
    out["vintage_inicial"] = pd.to_datetime(crudo[col_rt[0]]) if col_rt else pd.NaT
    out = out.astype({"fecha_referencia": NS, "vintage_inicial": NS})
    if corte is not None and col_rt:
        out = out[out["vintage_inicial"] <= corte]
    return out.reset_index(drop=True)


# --- Fechado con el código del repositorio -----------------------------------------------------
def _sid(id_: str) -> tuple[str, str]:
    """('fred:PAYEMS', 'PAYEMS') desde cualquiera de las dos formas."""
    corto = id_.split(":", 1)[1] if ":" in id_ else id_
    return f"fred:{corto}", corto


def entrada_catalogo(id_: str) -> dict[str, Any]:
    from ingesta.mercados_series import catalogo
    return catalogo.cargar_catalogo()[_sid(id_)[0]]


def tabla_repo(id_: str, corte: pd.Timestamp | None = contrato.CORTE_MUESTRA) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Tabla del contrato del Tema 1 (``COLUMNAS_SERIES``) fechada con el código del repo, e informe.

    ``vintage_exacto``: ``fuentes.alfred.tabla_serie_alfred`` (su informe: vintages, primer vintage, filas
    anteriores a ALFRED, ``'.'``, retiradas...). ``calendario``, ``cierre_mercado`` y ``lag_fijo`` (la fuente viva
    del pipeline): ``fuentes.fred.tabla_serie`` con los valores vigentes en el corte + ``catalogo.aplicar_excepciones``
    (informe: ``excepciones_aplicadas``).
    """
    from ingesta.mercados_series import catalogo
    from ingesta.mercados_series.fuentes import alfred as falfred
    from ingesta.mercados_series.fuentes import fred as ffred
    sid, corto = _sid(id_)
    e = catalogo.cargar_catalogo()[sid]
    obs = a_parseado(tiempo_real(corto, corte))
    if e["metodo"] == "vintage_exacto":
        t, info = falfred.tabla_serie_alfred(sid, obs, e)
        info = {k: v for k, v in info.items()} | {"reutiliza": "fuentes.alfred.tabla_serie_alfred"}
        return t, info
    if e["metodo"] in ("calendario", "cierre_mercado", "lag_fijo"):
        # las tres van por la fuente viva en el pipeline (``fuentes.fred.tabla_fred_vivo``): valores vigentes
        vig = obs[obs["realtime_end"].isna()].drop_duplicates("fecha_referencia", keep="last").reset_index(drop=True)
        t = ffred.tabla_serie(sid, vig, e)
        t, n = catalogo.aplicar_excepciones(t)
        rev = {}
        if e.get("revisiones_alfred"):   # revisión externa A3: el pipeline toma de ALFRED la 1.ª versión y las correcciones
            t, rev = falfred.aplicar_revisiones(t, sid, obs, e)
        return t, {"serie": sid, "filas": int(len(t)), "excepciones_aplicadas": int(n), **rev,
                   "reutiliza": "fuentes.fred.tabla_serie + catalogo.aplicar_excepciones"
                                + (" + fuentes.alfred.aplicar_revisiones" if rev else ""),
                   "primer_vintage": obs["realtime_start"].min().date().isoformat(),
                   "n_vintages": int(len(vintage_dates(corto)))}
    raise ValueError(f"{sid}: método {e['metodo']!r} no previsto en la muestra")


def cargar(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Tabla larga de la revisión (``contrato.COLUMNAS``) de una variable de EE. UU., ``origen='muestra_publica'``,
    solo lo visible en el corte (``fecha_publicacion <= corte``)."""
    t, _ = tabla_repo(id_, corte)
    t = t[t["fecha_publicacion"] <= corte].copy()
    t["origen"] = ORIGEN  # ``fuente`` se queda como en el repo (``fred_alfred``): el dato es el mismo, cambia el camino
    for c in ("fecha_referencia", "fecha_publicacion"):
        t[c] = pd.to_datetime(t[c])
    t["disponible_utc"] = pd.to_datetime(t["disponible_utc"], utc=True)
    return contrato.validar(t)


def descargar_todo(ids: list[str] | None = None) -> pd.DataFrame:
    """Baja (o lee de la caché) la lista de vintages, el tiempo real y la primera publicación de cada id."""
    filas = []
    for i in ids or IDS_EEUU:
        p0, t0 = _peticiones[0], time.monotonic()
        n_v = len(vintage_dates(i))
        tr = tiempo_real(i, None)
        pp = primera_publicacion_alfred(i, None)
        filas.append({"id": i, "n_vintages": n_v, "filas_tiempo_real": len(tr), "filas_primera": len(pp),
                      "peticiones": _peticiones[0] - p0, "segundos": round(time.monotonic() - t0, 1)})
    return pd.DataFrame(filas)


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    print(descargar_todo())
    for i in IDS_EEUU:
        t = cargar(i)
        print(i, len(t), t["metodo_publicacion"].value_counts().to_dict())
