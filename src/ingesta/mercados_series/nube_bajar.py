"""Baja de S3 los datos limpios del Tema 1, los verifica y los instala en el corpus local.

``python -m ingesta.mercados_series nube bajar [--destino DIR] [--version V] [--perfil P] [--comprobar]``

En el bucket (privado), ``mercados_series/limpios/vigente.json`` apunta a una versión y
``limpios/<version>/manifiesto.json`` lista sus ficheros con bytes y sha256. Aquí:

1. Todo se prepara en ``<corpus>/mercados_series/.nube_bajar/nueva`` (mismo disco). Lo que ya coincide en local
   se reutiliza; el resto se baja con la AWS CLI. Nada se coloca hasta verificar todos los ficheros.
2. ``series/``, ``precios_curados/`` y ``catalogo_agentes.csv`` se cambian por renombrado, con la copia anterior
   en ``.nube_bajar/previa``. ``version_instalada.json`` se escribe el último: es lo que da el cambio por hecho.
   Si algo falla se deshace en el momento; si el proceso muere a medias, lo deshace la siguiente ejecución.

Nunca escribe si existe ``series/base_series.parquet``: es el PC maestro, con los datos originales. No hay opción
para forzarlo. Tampoco si ``series/`` o ``precios_curados/`` tienen ficheros que no puso esta orden.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ingesta.comun import rutas
from ingesta.mercados_series import almacen

BUCKET = "tfm-rag-multiagent-327438741574"
REGION = "eu-west-3"
LIMPIOS = f"s3://{BUCKET}/{almacen.TEMA}/limpios"
PERFIL = "tfm"

CATALOGO = "catalogo_agentes.csv"
PIEZAS = ("series", almacen.CARPETA_PRECIOS_CURADOS, CATALOGO)   # lo que se cambia por renombrado
OBLIGATORIOS = (f"series/{almacen.FICHERO_SERIES_CURADA}", f"series/{almacen.FICHERO_ALIAS}",
                f"series/{almacen.FICHERO_PROYECCIONES}", "series/curada_manifiesto.json", CATALOGO)
INSTALADA = "version_instalada.json"
TRABAJO = ".nube_bajar"

_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_PARTE_RUTA = re.compile(r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*")   # sin '..', ':', '\\' ni comodines de la AWS CLI
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_MAX_ARGUMENTOS = 5_000    # caracteres de --include por orden (unos 100 ficheros; Windows admite 32.767)
_REINTENTOS = 5            # un antivirus puede tener abierto un fichero un instante


class ErrorBajada(RuntimeError):
    """No se pudo bajar, verificar o instalar; el mensaje es para la persona que lanza la orden."""


# --- AWS y ficheros -----------------------------------------------------------------------------
def _aws(argumentos: list[str], perfil: str) -> bytes:
    orden = ["aws", "s3", "cp", *argumentos, "--region", REGION, "--only-show-errors", "--cli-connect-timeout", "15"]
    if perfil:
        orden += ["--profile", perfil]
    try:
        return subprocess.run(orden, check=True, capture_output=True).stdout
    except FileNotFoundError:
        raise ErrorBajada("no se encuentra la AWS CLI (orden 'aws'): instálala y repite.") from None
    except subprocess.CalledProcessError as e:
        detalle = (e.stderr or b"").decode("utf-8", errors="replace").strip()[-600:]
        raise ErrorBajada(f"no se pudo leer de S3 (sin red, sin permiso o con la sesión caducada).\n  {detalle}\n"
                          f"  Si es la sesión: aws login --profile {perfil or PERFIL}") from None


def _sha256(ruta: Path) -> str:
    with ruta.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _coincide(ruta: Path, fichero: dict[str, Any]) -> bool:
    return ruta.is_file() and ruta.stat().st_size == fichero["bytes"] and _sha256(ruta) == fichero["sha256"]


def _mover(origen: Path, destino: Path) -> None:
    for intento in range(_REINTENTOS):
        try:
            os.rename(origen, destino)
            return
        except PermissionError:
            if intento == _REINTENTOS - 1:
                raise
            time.sleep(0.2 * (intento + 1))


def _en_disco(raiz: Path) -> set[str]:
    """Rutas (con '/') de los ficheros que hay en las piezas de ``raiz``."""
    hay = {f.relative_to(raiz).as_posix() for p in PIEZAS for f in (raiz / p).rglob("*") if f.is_file()}
    return hay | ({CATALOGO} if (raiz / CATALOGO).is_file() else set())


# --- Puntero y manifiesto -----------------------------------------------------------------------
def _json(datos: bytes, que: str) -> dict[str, Any]:
    try:
        d = json.loads(datos)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise ErrorBajada(f"{que} no es un JSON válido.")
    return d


def _validar_version(version: Any) -> str:
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ErrorBajada(f"versión no válida: {version!r}")
    return version


def _validar_ruta(ruta: Any) -> str:
    partes = ruta.split("/") if isinstance(ruta, str) else []
    if not partes or not all(_PARTE_RUTA.fullmatch(p) for p in partes):
        raise ErrorBajada(f"el manifiesto trae una ruta no permitida: {ruta!r}")
    dentro = ruta == CATALOGO or (len(partes) > 1 and partes[0] in PIEZAS[:2])
    if not dentro or ruta.casefold() == f"series/{almacen.FICHERO_SERIES}":
        raise ErrorBajada(f"el manifiesto trae un fichero que no es de los datos limpios: {ruta!r}")
    return ruta


def _validar_manifiesto(m: dict[str, Any], version: str) -> dict[str, Any]:
    if m.get("version") != version:
        raise ErrorBajada(f"el manifiesto es de la versión {m.get('version')!r}, no de {version!r}.")
    ficheros = m.get("ficheros")
    if not isinstance(ficheros, list) or not all(isinstance(f, dict) for f in ficheros):
        raise ErrorBajada("el manifiesto no trae la lista de ficheros.")
    vistas: set[str] = set()
    for f in ficheros:
        ruta = _validar_ruta(f.get("ruta"))
        if ruta.casefold() in vistas:
            raise ErrorBajada(f"el manifiesto repite {ruta!r} (Windows no distingue mayúsculas).")
        vistas.add(ruta.casefold())
        if type(f.get("bytes")) is not int or f["bytes"] < 0 or not _SHA256.fullmatch(str(f.get("sha256"))):
            raise ErrorBajada(f"el manifiesto no trae bytes y sha256 válidos de {ruta!r}.")
    faltan = [r for r in OBLIGATORIOS if r not in vistas]
    faltan += [f"{PIEZAS[1]}/{p}/" for p in ("yahoo", "coinbase")
               if not any(v.startswith(f"{PIEZAS[1]}/{p}/") for v in vistas)]
    if faltan:
        raise ErrorBajada(f"la versión {version} está incompleta en S3: faltan {faltan}.")
    return m


def _leer_manifiesto(version: str | None, perfil: str) -> tuple[dict[str, Any], str]:
    """Manifiesto validado de ``version`` (por defecto, la vigente) y su sha256."""
    puntero = _json(_aws([f"{LIMPIOS}/vigente.json", "-"], perfil), "vigente.json")
    vigente = _validar_version(puntero.get("version"))
    version = _validar_version(version) if version is not None else vigente
    datos = _aws([f"{LIMPIOS}/{version}/manifiesto.json", "-"], perfil)
    huella = hashlib.sha256(datos).hexdigest()
    if version != vigente:
        print(f"AVISO: {version} no es la versión vigente ({vigente}): no hay puntero con el que contrastar su "
              "manifiesto.")
    elif huella != puntero.get("manifiesto_sha256"):
        raise ErrorBajada("el sha256 del manifiesto no coincide con el de vigente.json: no se instala nada. "
                          "Puede haber una subida a medias: repite en unos minutos.")
    return _validar_manifiesto(_json(datos, "manifiesto.json"), version), huella


# --- Instalación --------------------------------------------------------------------------------
def _leer_instalada(raiz: Path) -> dict[str, Any] | None:
    ruta = raiz / INSTALADA
    if not ruta.exists():
        return None
    d = _json(ruta.read_bytes(), str(ruta))
    return _validar_manifiesto(d, _validar_version(d.get("version")))


def _es_maestro(raiz: Path) -> bool:
    return (raiz / "series" / almacen.FICHERO_SERIES).exists()


def _deshacer(raiz: Path) -> None:
    """Vuelve a la copia anterior si un cambio quedó a medias (sin ``version_instalada.json``). Se puede repetir."""
    nueva, previa = raiz / TRABAJO / "nueva", raiz / TRABAJO / "previa"
    if not previa.exists() or (raiz / INSTALADA).exists():
        return   # el cambio no empezó o terminó
    for pieza in PIEZAS:
        if (raiz / pieza).exists() and not (nueva / pieza).exists():   # la que está puesta es la nueva
            _mover(raiz / pieza, nueva / pieza)
        if (previa / pieza).exists():
            _mover(previa / pieza, raiz / pieza)
    if (previa / INSTALADA).exists():
        _mover(previa / INSTALADA, raiz / INSTALADA)
    previa.rmdir()


def _lotes(ficheros: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    lote: list[dict[str, Any]] = []
    largo = 0
    for f in ficheros:
        n = len(f["ruta"]) + len(" --include ")
        if lote and largo + n > _MAX_ARGUMENTOS:
            yield lote
            lote, largo = [], 0
        lote.append(f)
        largo += n
    if lote:
        yield lote


def _preparar(raiz: Path, m: dict[str, Any], perfil: str) -> None:
    """Deja en ``.nube_bajar/nueva`` exactamente los ficheros del manifiesto, verificados."""
    nueva = raiz / TRABAJO / "nueva"
    nueva.mkdir(parents=True, exist_ok=True)
    pendientes = []
    for f in m["ficheros"]:
        listo, local = nueva / f["ruta"], raiz / f["ruta"]
        if _coincide(listo, f):   # de una bajada anterior interrumpida
            continue
        listo.unlink(missing_ok=True)
        if not _coincide(local, f):
            pendientes.append(f)
            continue
        listo.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(local, listo)
        except OSError:   # disco sin enlaces duros
            shutil.copy2(local, listo)
    total = sum(f["bytes"] for f in pendientes)
    print(f"{len(m['ficheros']) - len(pendientes)} ficheros ya en local; por bajar, {len(pendientes)} "
          f"({total / 1e6:.0f} MB).", flush=True)
    if total > shutil.disk_usage(raiz).free:
        raise ErrorBajada(f"no hay sitio en el disco de {raiz}: hacen falta {total / 1e6:.0f} MB.")
    hechos = 0
    for lote in _lotes(pendientes):
        filtros = [x for f in lote for x in ("--include", f["ruta"])]
        _aws([f"{LIMPIOS}/{m['version']}/", str(nueva), "--recursive", "--exclude", "*", *filtros], perfil)
        malos = [f["ruta"] for f in lote if not _coincide(nueva / f["ruta"], f)]
        if malos:
            raise ErrorBajada(f"{len(malos)} ficheros bajados no coinciden con el manifiesto (p. ej. {malos[:3]}).")
        hechos += len(lote)
        print(f"  bajados y verificados {hechos} de {len(pendientes)}", flush=True)
    for sobra in _en_disco(nueva) - {f["ruta"] for f in m["ficheros"]}:
        (nueva / sobra).unlink()


def _colocar(raiz: Path, registro: dict[str, Any]) -> None:
    nueva, previa = raiz / TRABAJO / "nueva", raiz / TRABAJO / "previa"
    (nueva / INSTALADA).write_text(json.dumps(registro, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                   newline="\n")
    if previa.exists():   # resto de un cambio que sí terminó
        shutil.rmtree(previa)
    previa.mkdir()
    try:
        for pieza in (INSTALADA, *PIEZAS):   # el registro, el primero en salir y el último en entrar
            if (raiz / pieza).exists():
                _mover(raiz / pieza, previa / pieza)
        for pieza in (*PIEZAS, INSTALADA):
            _mover(nueva / pieza, raiz / pieza)
    except BaseException as e:
        _deshacer(raiz)
        if isinstance(e, PermissionError):
            raise ErrorBajada("otro programa tiene abiertos los datos (¿un notebook?): ciérralo y repite. "
                              "La copia anterior sigue como estaba.") from e
        raise
    shutil.rmtree(raiz / TRABAJO, ignore_errors=True)


def _exigir_sin_ajenos(raiz: Path, conocidos: set[str]) -> None:
    """No se escribe en el PC maestro ni donde haya ficheros que no puso esta orden."""
    if _es_maestro(raiz):
        raise ErrorBajada(f"{raiz} tiene la base original (series/{almacen.FICHERO_SERIES}): es el PC maestro y aquí "
                          "no se escribe. Usa --destino con otra carpeta.")
    ajenos = sorted(_en_disco(raiz) - conocidos)
    if ajenos:
        raise ErrorBajada(f"en {raiz} hay {len(ajenos)} ficheros que no puso esta orden (p. ej. {ajenos[:3]}): "
                          "no se tocan. Muévelos o usa --destino con otra carpeta.")


def bajar(raiz: Path, version: str | None, perfil: str) -> dict[str, Any]:
    """Instala en ``raiz`` (la carpeta ``mercados_series`` del corpus) la versión pedida y devuelve su registro."""
    if _es_maestro(raiz):   # antes de nada, sin red
        _exigir_sin_ajenos(raiz, set())
    _deshacer(raiz)
    instalada = _leer_instalada(raiz)
    m, huella = _leer_manifiesto(version, perfil)
    print(f"Versión {m['version']} (corte {m.get('corte')}) -> {raiz}")
    conocidos = {f["ruta"] for f in m["ficheros"] + (instalada or {}).get("ficheros", [])}
    _exigir_sin_ajenos(raiz, conocidos)
    if instalada and instalada.get("manifiesto_sha256") == huella and not _problemas(raiz, instalada):
        print("Ya estaba instalada y verificada: nada que bajar.")
        shutil.rmtree(raiz / TRABAJO, ignore_errors=True)
        return instalada
    _preparar(raiz, m, perfil)
    registro = {**m, "manifiesto_sha256": huella,
                "instalado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _exigir_sin_ajenos(raiz, conocidos)   # la bajada dura minutos: se vuelve a mirar
    _colocar(raiz, registro)
    print(f"Instalada y verificada: {len(m['ficheros'])} ficheros.")
    return registro


def _problemas(raiz: Path, registro: dict[str, Any]) -> list[str]:
    malos = [f"falta o no coincide: {f['ruta']}" for f in registro["ficheros"] if not _coincide(raiz / f["ruta"], f)]
    return malos + [f"sobra: {r}" for r in sorted(_en_disco(raiz) - {f["ruta"] for f in registro["ficheros"]})]


def comprobar(raiz: Path) -> dict[str, Any]:
    """Verifica sin red lo instalado en ``raiz`` y devuelve su registro."""
    registro = _leer_instalada(raiz)
    if registro is None:
        motivo = ("es el PC maestro, con los datos originales" if _es_maestro(raiz) else
                  "hay un cambio a medias: lánzala sin --comprobar" if (raiz / TRABAJO / "previa").exists() else
                  "lánzala sin --comprobar para bajar los datos")
        raise ErrorBajada(f"en {raiz} no hay ninguna versión instalada por esta orden ({motivo}).")
    problemas = _problemas(raiz, registro)
    if problemas:
        raise ErrorBajada(f"la versión {registro['version']} de {raiz} tiene {len(problemas)} problemas:\n  "
                          + "\n  ".join(problemas[:10]) + "\n  Para repararla, repite la orden sin --comprobar.")
    print(f"Correcta: versión {registro['version']} (corte {registro.get('corte')}), "
          f"{len(registro['ficheros'])} ficheros en {raiz}")
    return registro


# --- Contraste con el repo ----------------------------------------------------------------------
def _git(*argumentos: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(["git", "-C", str(rutas.ROOT), *argumentos], capture_output=True, text=True)
    except FileNotFoundError:
        return None


def avisos_repo(registro: dict[str, Any]) -> list[str]:
    """Diferencias entre el repo local y el que generó los datos (no toca el repo)."""
    avisos = []
    commit, cabeza = str(registro.get("commit")), _git("rev-parse", "HEAD")
    if not _COMMIT.fullmatch(commit) or cabeza is None or cabeza.returncode:
        avisos.append("no se puede comparar el commit de los datos con el del repo.")
    elif not cabeza.stdout.startswith(commit):
        antecesor = _git("merge-base", "--is-ancestor", commit, "HEAD")
        detalle = ("tu repo va por delante; suele ser normal" if antecesor and antecesor.returncode == 0
                   else "tu repo no lo incluye: haz git pull")
        avisos.append(f"los datos son del commit {commit[:7]} y tu repo está en {cabeza.stdout[:7]} ({detalle}).")
    local = rutas.RESULTS_INGESTA / almacen.TEMA / "tablas" / CATALOGO
    huella = next(f["sha256"] for f in registro["ficheros"] if f["ruta"] == CATALOGO)
    lf = local.read_bytes().replace(b"\r\n", b"\n") if local.is_file() else b""
    # Git puede cambiar los fines de línea al bajar el repo: valen los dos.
    if huella not in {hashlib.sha256(x).hexdigest() for x in (lf, lf.replace(b"\n", b"\r\n"))}:
        avisos.append(f"{CATALOGO} de tu repo no es el de estos datos: buscar_series puede no cuadrar con ellos. "
                      "Actualiza el repo o baja la versión que le corresponde (--version).")
    return avisos


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series nube bajar",
                                description="Baja de S3 los datos limpios del Tema 1, los verifica y los instala.")
    p.add_argument("--destino", type=Path, help="carpeta del corpus (por defecto, INGESTA_CORPUS_DIR)")
    p.add_argument("--version", help="versión concreta (por defecto, la vigente)")
    p.add_argument("--perfil", default=rutas.env("AWS_PROFILE", PERFIL),
                   help="perfil de la AWS CLI (por defecto, AWS_PROFILE o tfm)")
    p.add_argument("--comprobar", action="store_true", help="solo verifica lo instalado, sin red")
    a = p.parse_args(argv)
    raiz = rutas.corpus_dir(almacen.TEMA) if a.destino is None else (
        a.destino if a.destino.name == almacen.TEMA else a.destino / almacen.TEMA)
    raiz = raiz.resolve()
    try:
        registro = comprobar(raiz) if a.comprobar else bajar(raiz, a.version, a.perfil)
    except (ErrorBajada, OSError) as e:
        print(f"ERROR: {e}")
        if not a.comprobar and (raiz / INSTALADA).exists():
            print(f"La copia instalada en {raiz} no ha cambiado y se puede seguir usando.")
        return 1
    for aviso in avisos_repo(registro):
        print(f"AVISO: {aviso}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
