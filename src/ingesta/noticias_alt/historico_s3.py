"""Prepara el histórico de noticias para S3, con un Parquet por fuente y mes."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from itertools import groupby
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import pyarrow as pa
import pyarrow.parquet as pq
import requests
from lxml import etree, html
from requests.adapters import HTTPAdapter
from urllib3.exceptions import HTTPError
from urllib3.util.retry import Retry

from ingesta.comun.http import get, user_agent
from ingesta.noticias_alt.ccnews import BASE as CCNEWS_ROOT
from ingesta.noticias_alt.ccnews import (
    INICIO_CCNEWS, _META_FECHA, elegir_warc, miembros_gzip, parse_paths, registros_warc, url_paths,
)
from ingesta.noticias_alt.limpieza import a_utc, clave_url, dominio, idioma, limpiar_html

FNSPID_REPO = "sabareesh88/FNSPID_nasdaq_sorted"
FNSPID_REV = "4e556f7ca88aaea5c5245293970bcf2449f4c30a"
FNSPID_ROOT = f"https://huggingface.co/datasets/{FNSPID_REPO}/resolve/{FNSPID_REV}/data"
TEMAS = {
    "politica_monetaria": r"federal reserve|fomc|central banks?|interest rates?|bancos? centrales?|tipos de inter[eé]s",
    "macro": r"recession|inflation|unemployment|jobless claims|consumer prices|gdp|recesi[oó]n|inflaci[oó]n|desempleo|pib",
    "riesgo_financiero": r"lehman brothers|subprime|credit crunch|bank(?:ing)? (?:crisis|failure)|financial crisis|bank runs?|(?:crisis|quiebra) bancaria|crisis financiera",
    "mercados": r"stocks?|bonds?|equity markets?|dow jones|nasdaq|s&p 500|stock market|wall street|bolsa|mercados? financieros?",
    "comercio": r"tariffs?|trade wars?|arancel(?:es)?|guerra comercial",
    "resultados_empresariales": r"earnings|quarterly results|profit warning|resultados trimestrales|beneficio neto",
}
PATRONES = {tema: re.compile(rf"\b(?:{expresion})\b", re.IGNORECASE) for tema, expresion in TEMAS.items()}
ESQUEMA = pa.schema([
    ("doc_id", pa.string()), ("fuente", pa.string()), ("medio", pa.string()),
    ("url", pa.string()), ("titulo", pa.string()), ("entradilla", pa.string()),
    ("cuerpo", pa.string()), ("idioma", pa.string()), ("ticker", pa.string()),
    ("temas", pa.list_(pa.string())), ("fecha_publicacion", pa.date32()),
    ("publicacion_utc", pa.timestamp("us", tz="UTC")), ("precision_fecha", pa.string()),
    ("primera_observacion_utc", pa.timestamp("us", tz="UTC")),
    ("fecha_disponibilidad_utc", pa.timestamp("us", tz="UTC")),
    ("regla_disponibilidad", pa.string()), ("referencia_origen", pa.string()),
])


def temas_de(titulo: str) -> list[str]:
    return [tema for tema, patron in PATRONES.items() if patron.search(titulo)]


def identificador(fuente: str, url: str) -> str:
    return hashlib.sha256(f"{fuente}:{clave_url(url)}".encode()).hexdigest()


def descargar_fnspid(desde: str, hasta: str, primer_archivo: int, resumen: dict,
                     existente: Path | None) -> Iterator[dict]:
    """Lee los titulares de la ventana en orden y conserva una fila por URL."""
    vistos = set()
    urls_ccnews = set()
    if existente is not None:
        for ruta in (existente / "fnspid").glob("*/*/noticias.parquet"):
            for lote in pq.ParquetFile(ruta).iter_batches(columns=["doc_id"]):
                vistos.update(bytes.fromhex(doc_id) for doc_id in lote.column(0).to_pylist())
        for ruta in (existente / "ccnews").glob("*/*/noticias.parquet"):
            for lote in pq.ParquetFile(ruta).iter_batches(columns=["url"]):
                urls_ccnews.update(clave_url(url) for url in lote.column(0).to_pylist())
    medios_ccnews = {dominio("https:" + url) for url in urls_ccnews}
    resumen.update(entradas=0, origenes=[], desde=desde, hasta_exclusivo=hasta,
                   duplicados_url_fnspid=0, duplicados_url_ccnews=0)
    fin_anterior = None
    for i in range(primer_archivo, 44):
        origen = f"{FNSPID_ROOT}/train-{i:05d}-of-00044.parquet"
        resumen["origenes"].append(origen)
        parquet = pq.ParquetFile(io.BytesIO(get(origen, timeout=120).content))
        columna = parquet.schema.names.index("Date")
        estadisticas = [parquet.metadata.row_group(j).column(columna).statistics
                        for j in range(parquet.num_row_groups)]
        inicio = min(s.min for s in estadisticas)
        fin = max(s.max for s in estadisticas)
        if (fin_anterior is None and inicio > desde) or (fin_anterior is not None and inicio < fin_anterior):
            raise ValueError(f"El archivo {i} no sigue el orden ni cubre el inicio previsto: {inicio}")
        fin_anterior = fin
        for j, rango in enumerate(estadisticas):
            if rango.max < desde or rango.min >= hasta:
                continue
            filas = parquet.read_row_group(j, columns=["Date", "Article_title", "Url", "Stock_symbol"]).to_pylist()
            for fila in filas:
                fecha = fila["Date"] or ""
                if not desde <= fecha[:10] < hasta:
                    continue
                resumen["entradas"] += 1
                titulo = limpiar_html(fila["Article_title"])
                url = (fila["Url"] or "").strip()
                try:
                    host = dominio(url) if urlsplit(url).scheme in {"http", "https"} else ""
                    canonica = clave_url(url) if host else ""
                except ValueError:
                    continue
                if not titulo or not canonica:
                    continue
                if host in medios_ccnews and canonica in urls_ccnews:
                    resumen["duplicados_url_ccnews"] += 1
                    continue
                huella = hashlib.sha256(f"fnspid:{canonica}".encode()).digest()
                if huella in vistos:
                    resumen["duplicados_url_fnspid"] += 1
                    continue
                publicacion = a_utc(fecha)
                if publicacion is None:
                    continue
                vistos.add(huella)
                dia = publicacion.date()
                tiene_hora = publicacion.time() != datetime.min.time()
                yield dict(
                    doc_id=huella.hex(), fuente="fnspid", medio=host, url=url, titulo=titulo,
                    ticker=fila["Stock_symbol"] or None, temas=temas_de(titulo), fecha_publicacion=dia,
                    publicacion_utc=publicacion if tiene_hora else None,
                    precision_fecha="hora_declarada" if tiene_hora else "dia",
                    regla_disponibilidad="primera_observacion_no_acreditada", referencia_origen=origen,
                )
        print(f"FNSPID archivo {i}: hasta {fin[:10]}, {resumen['entradas']:,} filas leídas", flush=True)
        if fin >= hasta:
            return
    raise ValueError(f"Los archivos de FNSPID no llegan al cierre previsto {hasta}")


def cabeceras_ccnews(datos: bytes):
    """Lee los metadatos de cada respuesta. Usa el texto solo para detectar el idioma si falta."""
    for registro in registros_warc(miembros_gzip(datos)):
        if registro["http_estado"] not in (200, None) or not registro["html"]:
            continue
        try:
            pagina = html.document_fromstring(registro["html"])
        except (etree.ParserError, ValueError):
            continue
        meta = {}
        for atributo in pagina.iter("meta"):
            clave = atributo.get("property") or atributo.get("name") or atributo.get("itemprop")
            contenido = atributo.get("content")
            if clave and contenido:
                meta.setdefault(clave.strip(), contenido.strip())
        titulo = meta.get("og:title") or pagina.findtext("head/title") or ""
        titulo = " ".join(titulo.split())[:300]
        temas = temas_de(titulo)
        if not temas:
            yield None
            continue
        lengua = pagina.get("lang") or meta.get("og:locale")
        if not lengua:
            lengua = idioma(" ".join(p.text_content()[:300] for p in list(pagina.iter("p"))[:5]))
        publica = next((f for campo in _META_FECHA if (f := a_utc(meta.get(campo))) is not None), None)
        if publica is None:
            hora = pagina.xpath(".//time[@datetime][1]/@datetime")
            publica = a_utc(hora[0]) if hora else None
        yield dict(titulo=titulo, temas=temas, medio=meta.get("og:site_name"), idioma=lengua[:2].lower(),
                   captura=registro["warc_date"], publica=publica, url=registro["url"])


def descargar_ccnews(hasta: date, bytes_warc: int) -> tuple[list[dict], dict]:
    """Extrae titulares financieros en inglés y español de dos tramos WARC por mes."""
    noticias: dict[str, dict] = {}
    meses = []
    inicio = INICIO_CCNEWS
    ultimo = hasta.year * 12 + hasta.month - 1
    reintentos = Retry(total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
    turno = Lock()
    ultima_peticion = 0.0

    def esperar_turno() -> None:
        nonlocal ultima_peticion
        with turno:
            time.sleep(max(0.0, 0.5 - (time.monotonic() - ultima_peticion)))
            ultima_peticion = time.monotonic()

    def descargar_mes(periodo: int) -> tuple[dict, list[dict]]:
        anio, indice = divmod(periodo, 12)
        mes = indice + 1
        detalle = dict(mes=f"{anio}-{mes:02d}", warc=[], errores=[])
        documentos = []
        with requests.Session() as sesion:
            sesion.headers.update({"User-Agent": user_agent(CCNEWS_ROOT)})
            sesion.mount("https://", HTTPAdapter(max_retries=reintentos))
            try:
                esperar_turno()
                respuesta = sesion.get(url_paths(anio, mes), timeout=(15, 30))
                respuesta.raise_for_status()
                listado = parse_paths(respuesta.content)
                dias = [7, 21] if periodo < ultimo else [d for d in (7, 21) if d <= hasta.day]
                if not dias:
                    dias = [hasta.day]
                rutas = sorted({elegir_warc(listado, date(anio, mes, d))[0] for d in dias})
            except (requests.RequestException, OSError, ValueError) as error:
                detalle["errores"].append(str(error))
                return detalle, documentos
            for ruta in rutas:
                origen = CCNEWS_ROOT + ruta
                try:
                    esperar_turno()
                    with sesion.get(origen, headers={"Range": f"bytes=0-{bytes_warc - 1}"},
                                   stream=True, timeout=(15, 50)) as respuesta:
                        respuesta.raise_for_status()
                        if respuesta.status_code != 206:
                            raise ValueError(f"El servidor no devolvió un rango: HTTP {respuesta.status_code}")
                        datos = respuesta.raw.read(bytes_warc)
                    extraidos = list(cabeceras_ccnews(datos))
                except (requests.RequestException, HTTPError, ValueError, OSError) as error:
                    detalle["errores"].append(f"{ruta}: {error}")
                    continue
                encontrados = 0
                for articulo in extraidos:
                    if articulo is None or articulo["idioma"] not in ("en", "es"):
                        continue
                    url = articulo["url"]
                    captura = articulo["captura"]
                    if captura is None or captura.date() > hasta or not dominio(url):
                        continue
                    try:
                        doc_id = identificador("ccnews", url)
                    except ValueError:
                        continue
                    encontrados += 1
                    # CC-NEWS no acredita cuándo existía esta versión exacta antes del rastreo.
                    publica = articulo["publica"]
                    if publica and publica > captura:
                        publica = None
                    tiene_hora = publica is not None and publica.time() != datetime.min.time()
                    documentos.append(dict(
                        doc_id=doc_id, fuente="ccnews", medio=articulo["medio"] or dominio(url),
                        url=url, titulo=articulo["titulo"], idioma=articulo["idioma"], temas=articulo["temas"],
                        fecha_publicacion=publica.date() if publica else None,
                        publicacion_utc=publica if tiene_hora else None,
                        precision_fecha="hora_declarada" if tiene_hora else "dia" if publica else "desconocida",
                        primera_observacion_utc=captura, fecha_disponibilidad_utc=captura,
                        regla_disponibilidad="rastreo_warc", referencia_origen=origen,
                    ))
                detalle["warc"].append(dict(url=origen, bytes=len(datos), extraidos=len(extraidos), tematicos=encontrados))
        return detalle, documentos

    with ThreadPoolExecutor(max_workers=6) as pool:
        periodos = range(inicio.year * 12 + inicio.month - 1, ultimo + 1)
        for detalle, documentos in pool.map(descargar_mes, periodos):
            meses.append(detalle)
            for documento in documentos:
                doc_id = documento["doc_id"]
                anterior = noticias.get(doc_id)
                if anterior is None or documento["primera_observacion_utc"] < anterior["primera_observacion_utc"]:
                    noticias[doc_id] = documento
            print(f"CC-NEWS {detalle['mes']}: {len(detalle['warc'])} rangos, {len(noticias):,} noticias acumuladas",
                  flush=True)
    manifiesto = dict(muestreo="Primeros bytes de hasta dos WARC por mes, próximos a los días 7 y 21",
                      desde=inicio.isoformat(), hasta=hasta.isoformat(), bytes_por_rango=bytes_warc,
                      idiomas=["en", "es"], filtro_temas=TEMAS, meses=meses)
    return list(noticias.values()), manifiesto


def mes_noticia(noticia: dict) -> str:
    fecha = noticia["fecha_publicacion"] or noticia["primera_observacion_utc"].date()
    return fecha.strftime("%Y/%m")


def guardar(destino: Path, fuente: str, noticias: Iterable[dict], manifest: dict) -> None:
    carpeta = destino / fuente
    carpeta.mkdir(parents=True, exist_ok=True)
    archivos = []
    mes_anterior = ""
    for mes, filas in groupby(noticias, key=mes_noticia):
        if mes <= mes_anterior:
            raise ValueError(f"Particiones fuera de orden: {mes} después de {mes_anterior}")
        mes_anterior = mes
        ruta = carpeta / mes / "noticias.parquet"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tabla = pa.Table.from_pylist(sorted(filas, key=lambda x: x["doc_id"]), schema=ESQUEMA)
        temporal = ruta.with_suffix(".tmp")
        pq.write_table(tabla, temporal, compression="zstd")
        temporal.replace(ruta)
        archivos.append(dict(clave=ruta.relative_to(destino).as_posix(), filas=len(tabla), bytes=ruta.stat().st_size))
    total = sum(a["filas"] for a in archivos)
    if not total:
        raise SystemExit("La descarga no produjo noticias")
    manifiesto = dict(manifest, fuente=fuente, filas=total, archivos=archivos,
                      columnas=ESQUEMA.names, particion="mes de publicación o de captura si se desconoce")
    (carpeta / "manifiesto.json").write_text(json.dumps(manifiesto, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{fuente}: {total:,} noticias, {len(archivos)} archivos", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fuente", choices=["fnspid", "ccnews"])
    parser.add_argument("--destino", type=Path, required=True)
    parser.add_argument("--desde", type=date.fromisoformat, help="Primer día de la ventana FNSPID")
    parser.add_argument("--hasta", type=date.fromisoformat, help="Último día incluido")
    parser.add_argument("--primer-archivo", type=int, choices=range(44), default=0)
    parser.add_argument("--existente", type=Path, help="Carpeta con los Parquet previos para deduplicar FNSPID")
    parser.add_argument("--bytes-warc", type=int, default=6_000_000)
    args = parser.parse_args()
    if args.fuente == "fnspid":
        desde = args.desde or date(2007, 1, 1)
        hasta = args.hasta or date(2009, 12, 31)
        if desde > hasta:
            parser.error("--desde debe ser anterior o igual a --hasta")
        manifiesto = {}
        noticias = descargar_fnspid(desde.isoformat(), (hasta + timedelta(days=1)).isoformat(),
                                    args.primer_archivo, manifiesto, args.existente)
    else:
        muestra, manifiesto = descargar_ccnews(args.hasta or date.today(), args.bytes_warc)
        noticias = sorted(muestra, key=mes_noticia)
    guardar(args.destino, args.fuente, noticias, manifiesto)


if __name__ == "__main__":
    main()
