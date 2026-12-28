"""Herramientas para consultar el catálogo documental desde los agentes."""

from datetime import date
from io import BytesIO
from pathlib import Path
import re
import subprocess
from typing import Literal
import unicodedata

import pandas as pd


PREFIJO_BANCOS = "bancos_literatura"
BUCKET_BANCOS = "tfm-rag-multiagent-327438741574"
CATALOGO_S3 = f"s3://{BUCKET_BANCOS}/{PREFIJO_BANCOS}/catalogo/documentos.csv"
PREFIJO_S3_ANTERIOR = f"s3://tfm-rag-multiagent/{PREFIJO_BANCOS}/"
ModoLectura = Literal["ninguna", "si_falta", "confirmar"]


class ConsultaVacia(ValueError):
    """La búsqueda no lleva ninguna palabra útil."""


_PALABRAS_COMUNES = set("a al de del el en la las los por que se un una y and for in of on the to".split())
_EQUIVALENCIAS = {
    "bce": ("ecb", "banco central europeo", "european central bank"),
    "eurozona": ("zona euro", "euro area", "euro zone", "eurozone"),
    "inflacion": ("inflation",),
    "servicios": ("services",),
    "tipos": ("tipo de interes", "tipos de interes", "interest rates", "interest rate", "rates", "rate"),
    "subida": ("subidas", "subio", "hike", "hikes", "raised", "raise", "increased", "increase"),
    "monetaria": ("monetary",),
    "politica": ("policy",),
}
_NORMALIZAR_TERMINO = {alias: termino for termino, aliases in _EQUIVALENCIAS.items() for alias in aliases}
_ALIAS = re.compile(r"\b(?:" + "|".join(sorted(_NORMALIZAR_TERMINO, key=len, reverse=True)) + r")\b")


def _leer_s3(uri: str) -> bytes:
    if not uri.startswith("s3://"):
        raise ValueError("La ruta debe ser una URI de S3.")
    try:
        respuesta = subprocess.run(
            ["aws", "s3", "cp", uri, "-", "--region", "eu-west-3", "--only-show-errors"],
            check=True, capture_output=True,
        )
    except subprocess.CalledProcessError as error:
        detalle = error.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"No se pudo leer {uri}. {detalle}") from error
    return respuesta.stdout


def listar_publicaciones(
    origen: str | Path = CATALOGO_S3,
    *,
    desde: str | None = None,
    hasta: str | None = None,
    corte_utc: str | None = None,
    corte_anterior_utc: str | None = None,
    modo: str = "acreditado",
) -> list[dict[str, str | None]]:
    """Devuelve los documentos del CSV por día de publicación, del más antiguo al más reciente.

    ``desde`` y ``hasta`` son días de publicación (AAAA-MM-DD), ambos incluidos.
    Dentro del mismo día se conserva el orden del catálogo y se devuelve cada
    fila. Sin rango, las fechas incompletas quedan al final con ``dia_publicacion=None``.
    Con ``corte_utc`` se aplica el TimeGate del corpus. Si además se da
    ``corte_anterior_utc``, solo entran las versiones que pasan a estar disponibles
    entre ambos cortes. El sistema debe fijar estos cortes, con zona horaria.
    """
    if corte_anterior_utc is not None and corte_utc is None:
        raise ValueError("corte_anterior_utc requiere corte_utc")

    origen_s3 = str(origen)
    if origen_s3.startswith("s3://"):
        origen = BytesIO(_leer_s3(origen_s3))

    catalogo = pd.read_csv(origen, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    prefijo_s3 = f"s3://{BUCKET_BANCOS}/{PREFIJO_BANCOS}/"
    if origen_s3.startswith(prefijo_s3):
        for columna in ("s3_original", "s3_texto"):
            if columna in catalogo:
                anterior = catalogo[columna].str.startswith(PREFIJO_S3_ANTERIOR)
                catalogo.loc[anterior, columna] = catalogo.loc[anterior, columna].str.replace(
                    PREFIJO_S3_ANTERIOR, prefijo_s3, n=1, regex=False
                )
    if "fecha_publicacion" not in catalogo:
        raise ValueError("El catálogo debe incluir la columna fecha_publicacion")

    if corte_utc is not None:
        from ingesta.bancos_riesgo.sonda.corpus import filtrar_catalogo

        disponibles = filtrar_catalogo(catalogo, corte_utc, modo=modo)
        if corte_anterior_utc is not None:
            anteriores = filtrar_catalogo(catalogo, corte_anterior_utc, modo=modo)
            disponibles = disponibles.loc[~disponibles.index.isin(anteriores.index)]
        catalogo = disponibles

    dias = pd.to_datetime(catalogo["fecha_publicacion"].str.strip().str[:10],
                          format="%Y-%m-%d", errors="coerce")
    catalogo = catalogo.assign(dia_publicacion=dias.dt.strftime("%Y-%m-%d").where(dias.notna(), None))
    if desde is not None:
        catalogo = catalogo.loc[dias.ge(pd.Timestamp(date.fromisoformat(desde)))]
    if hasta is not None:
        catalogo = catalogo.loc[dias.le(pd.Timestamp(date.fromisoformat(hasta)))]

    return catalogo.sort_values("dia_publicacion", kind="stable").to_dict("records")


def leer_publicacion(
    publicacion: dict[str, str | None],
    *,
    raiz_local: str | Path | None = None,
) -> dict[str, str | bool | None]:
    """Lee el texto extraído de una fila devuelta por ``listar_publicaciones``.

    Por defecto abre ``s3_texto``. Para un espejo local, resuelve ``texto_key``
    bajo ``raiz_local``. En una revisión histórica, la fila debe venir del
    inventario que el sistema ya filtró con TimeGate.
    """
    requiere_revision_ocr = str(publicacion.get("requiere_revision_ocr")).lower() in ("true", "1")
    resultado = {
        "documento_id": publicacion.get("documento_id"),
        "version_id": publicacion.get("version_id"),
        "nombre": publicacion.get("nombre"),
        "fecha_publicacion": publicacion.get("fecha_publicacion"),
        "original": publicacion.get("s3_original") or publicacion.get("url"),
        "estado_extraccion": publicacion.get("estado_extraccion"),
        "requiere_revision_ocr": requiere_revision_ocr,
        "estado_lectura": "sin_texto",
        "aviso": "El catálogo no contiene texto extraído para esta versión.",
        "texto": None,
    }
    clave = publicacion.get("texto_key" if raiz_local is not None else "s3_texto")
    if not clave:
        return resultado

    try:
        if raiz_local is None:
            contenido = _leer_s3(clave)
        else:
            raiz = Path(raiz_local).resolve()
            ruta = (raiz / clave).resolve()
            if not ruta.is_relative_to(raiz):
                raise ValueError("La clave de texto apunta fuera del corpus local.")
            contenido = ruta.read_bytes()
        texto = contenido.decode("utf-8-sig")
    except (OSError, RuntimeError, ValueError) as error:
        return dict(resultado, estado_lectura="error_lectura", aviso=str(error))

    if not texto.strip():
        return dict(resultado, aviso="El archivo de texto extraído está vacío.")

    completo = str(publicacion.get("texto_completo")).lower() in ("true", "1")
    if completo and not requiere_revision_ocr:
        return dict(resultado, texto=texto, estado_lectura="completo", aviso=None)
    return dict(resultado, texto=texto, estado_lectura="parcial",
                aviso="La extracción requiere revisión del original.")


def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto.casefold()).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", sin_tildes))


def _terminos(texto: str) -> set[str]:
    palabras = _ALIAS.sub(lambda m: _NORMALIZAR_TERMINO[m.group()], _normalizar(texto))
    return set(palabras.split()) - _PALABRAS_COMUNES


def _pasaje(texto: str, consulta: set[str]) -> tuple[str | None, set[str]]:
    palabras = texto.split()
    mejor, coincidencias = None, set()
    for inicio in range(0, len(palabras), 40):
        fragmento = " ".join(palabras[inicio:inicio + 55])
        comunes = consulta & _terminos(fragmento)
        if len(comunes) > len(coincidencias):
            mejor, coincidencias = fragmento, comunes
        if coincidencias == consulta:
            break
    return mejor, coincidencias


def buscar_publicaciones(
    consulta: str,
    origen: str | Path = CATALOGO_S3,
    *,
    entidad: str | None = None,
    carpeta: str | None = None,
    desde: str | None = None,
    hasta: str | None = None,
    corte_utc: str | None = None,
    modo: str = "acreditado",
    lectura: ModoLectura = "ninguna",
    limite: int = 10,
    max_lecturas: int = 3,
    raiz_local: str | Path | None = None,
) -> list[dict]:
    """Busca publicaciones por título, carpeta original y entidad emisora.

    Los filtros de entidad y carpeta son explícitos. Un corte histórico aplica
    TimeGate antes de puntuar y antes de abrir cualquier TXT. ``confirmar`` busca
    pasajes en los primeros resultados. ``si_falta`` prueba los primeros candidatos
    cuando ninguna ficha cubre todos los términos. En ese modo, las fichas sin
    coincidencias solo se leen dentro de una entidad o carpeta solicitada y se
    devuelven si hay coincidencia textual. Se lee como máximo ``max_lecturas`` TXT.
    """
    terminos = _terminos(consulta)
    tematicos = {termino for termino in terminos if not termino.isdecimal()}
    if not tematicos:
        raise ConsultaVacia("Indica palabras sobre el tema, la entidad o el tipo de publicación.")
    if lectura not in ("ninguna", "si_falta", "confirmar"):
        raise ValueError("Lectura: ninguna, si_falta o confirmar.")
    if not 1 <= limite <= 20 or not 1 <= max_lecturas <= 10:
        raise ValueError("El límite debe estar entre 1 y 20 y las lecturas entre 1 y 10.")

    filas = listar_publicaciones(origen, desde=desde, hasta=hasta, corte_utc=corte_utc, modo=modo)
    entidad_busqueda = _terminos(entidad) if entidad else set()
    carpeta_busqueda = [_normalizar(parte) for parte in carpeta.strip("/").split("/")] if carpeta else []
    candidatos = []
    for fila in filas:
        clave = fila.get("original_key") or fila.get("s3_original") or ""
        ruta = clave.removeprefix("s3://").split("/", 1)[-1] if clave.startswith("s3://") else clave
        ruta = ruta.removeprefix(f"{PREFIJO_BANCOS}/")
        directorio = ruta.rpartition("/")[0] or fila.get("tipo_dato") or ""
        emisor = _terminos(fila.get("entidad") or "")
        if entidad_busqueda and not entidad_busqueda <= emisor:
            continue
        if carpeta_busqueda:
            partes = [_normalizar(parte) for parte in directorio.split("/")]
            if not (partes[:len(carpeta_busqueda)] == carpeta_busqueda
                    or len(carpeta_busqueda) == 1 and carpeta_busqueda[0] in partes):
                continue

        campos = (
            ("nombre", _terminos(fila.get("nombre") or ""), 6),
            ("carpeta", _terminos(directorio), 4),
            ("entidad", emisor | ({"eurozona"} if "bce" in emisor else set()), 3),
            ("familia", _terminos(fila.get("familia") or ""), 1),
        )
        coincidencias = {campo: sorted(tematicos & palabras) for campo, palabras, _ in campos
                         if tematicos & palabras}
        puntuacion = sum(peso * len(coincidencias.get(campo, ())) for campo, _, peso in campos)
        dia = fila.get("dia_publicacion") or ""
        if puntuacion and dia[:4] in terminos:
            puntuacion += 1
        if puntuacion or entidad_busqueda or carpeta_busqueda:
            ficha = {campo: fila.get(campo) for campo in (
                "documento_id", "version_id", "nombre", "entidad", "familia", "dia_publicacion", "url",
            )}
            ficha.update(carpeta=directorio, original=fila.get("s3_original") or fila.get("url"),
                         puntuacion=puntuacion, coincidencias=coincidencias)
            candidatos.append((ficha, fila))

    candidatos.sort(key=lambda par: (par[0]["puntuacion"], par[0]["dia_publicacion"] or ""), reverse=True)
    resultados = [ficha for ficha, _ in candidatos if ficha["puntuacion"]]
    if lectura == "confirmar":
        a_leer = candidatos[:min(len(resultados), limite, max_lecturas)]
    elif lectura == "si_falta" and not any(
        tematicos <= set().union(*ficha["coincidencias"].values()) for ficha in resultados[:limite]
    ):
        a_leer = candidatos[:max_lecturas]
    else:
        return resultados[:limite]

    for ficha, fila in a_leer:
        lectura_doc = leer_publicacion(fila, raiz_local=raiz_local)
        pasaje, comunes = _pasaje(lectura_doc["texto"] or "", tematicos)
        ficha.update(pasaje=pasaje, coincidencias_texto=sorted(comunes),
                     estado_lectura=lectura_doc["estado_lectura"], aviso_lectura=lectura_doc["aviso"])
        if comunes and not ficha["puntuacion"]:
            resultados.append(ficha)

    if lectura == "si_falta":
        resultados.sort(key=lambda ficha: (len(ficha.get("coincidencias_texto", ())), ficha["puntuacion"]), reverse=True)
    return resultados[:limite]
