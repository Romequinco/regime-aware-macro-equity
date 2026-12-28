"""Tablas del S&P 500 histórico (``sp500_master``) en S3: subir, bajar y comprobar.

    python -m ingesta.mercados_series.sp500_nube bajar                 # en cualquier PC: baja, verifica e instala
    python -m ingesta.mercados_series.sp500_nube comprobar             # sin red: lo instalado está entero
    python -m ingesta.mercados_series.sp500_nube subir [--ejecutar]    # sin --ejecutar solo simula

``<bucket>/sp500_historico/``: ``original/`` (el fichero del que sale todo), ``<versión>/`` (las tablas y su
``version.json`` con bytes y sha256; una versión no se modifica nunca) y ``vigente.json`` (qué versión usar; se
escribe al final). Nunca borra en S3 ni sale de su carpeta. Usa AWS CLI con la sesión de ``aws login --profile tfm``.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ingesta.comun import rutas
from ingesta.mercados_series import nube, nube_bajar, sp500_master

PREFIJO = "sp500_historico"
URL = f"s3://{nube.BUCKET}/{PREFIJO}"
FICHEROS = (*(f"{t}.parquet" for t in sp500_master.TABLAS), "manifiesto.json")
INSTALADA = "version_local.json"
ErrorBajada = nube_bajar.ErrorBajada


# --- Bajar --------------------------------------------------------------------------------------
def _validar(m: dict[str, Any], version: str) -> dict[str, Any]:
    ficheros = m.get("ficheros")
    if m.get("version") != version or not isinstance(ficheros, list):
        raise ErrorBajada(f"el manifiesto no es el de la versión {version!r}.")
    if sorted(str(f.get("ruta")) for f in ficheros) != sorted(FICHEROS):
        raise ErrorBajada(f"la versión {version} no trae los ficheros esperados: {sorted(FICHEROS)}.")
    return m


def bajar(raiz: Path, version: str | None, perfil: str) -> dict[str, Any]:
    """Instala en ``raiz`` la versión pedida (por defecto, la vigente) y devuelve su manifiesto."""
    puntero = nube_bajar._json(nube_bajar._aws([f"{URL}/vigente.json", "-"], perfil), "vigente.json")
    version = nube_bajar._validar_version(version or puntero.get("version"))
    datos = nube_bajar._aws([f"{URL}/{version}/version.json", "-"], perfil)
    if version == puntero.get("version") and hashlib.sha256(datos).hexdigest() != puntero.get("manifiesto_sha256"):
        raise ErrorBajada("el manifiesto no coincide con vigente.json: puede haber una subida a medias; repite luego.")
    m = _validar(nube_bajar._json(datos, "version.json"), version)
    faltan = [f for f in m["ficheros"] if not nube_bajar._coincide(raiz / f["ruta"], f)]
    print(f"Versión {version} -> {raiz}: por bajar {len(faltan)} de {len(m['ficheros'])} ficheros "
          f"({sum(f['bytes'] for f in faltan) / 1e6:.0f} MB)", flush=True)
    nueva = raiz / ".nueva"
    nueva.mkdir(parents=True, exist_ok=True)
    for f in faltan:
        if not nube_bajar._coincide(nueva / f["ruta"], f):
            nube_bajar._aws([f"{URL}/{version}/{f['ruta']}", str(nueva / f["ruta"])], perfil)
        if not nube_bajar._coincide(nueva / f["ruta"], f):
            raise ErrorBajada(f"{f['ruta']} no coincide con el manifiesto: no se ha instalado nada.")
    if faltan:
        # ``miembros`` sale primero y entra el último: si algo se corta, la fuente queda inactiva y no a medias.
        ultima = f"{sp500_master.TABLAS[0]}.parquet"
        if ultima not in {f["ruta"] for f in faltan}:      # la instalada es la buena: en .nueva puede haber una vieja
            shutil.copy2(raiz / ultima, nueva / ultima)
        (raiz / ultima).unlink(missing_ok=True)
        for ruta in [*(f["ruta"] for f in faltan if f["ruta"] != ultima), ultima]:
            os.replace(nueva / ruta, raiz / ruta)
    (raiz / INSTALADA).write_bytes(datos)
    shutil.rmtree(nueva, ignore_errors=True)
    print("Instalada y verificada.")
    return m


def comprobar(raiz: Path) -> dict[str, Any]:
    if not (raiz / INSTALADA).is_file():
        raise ErrorBajada(f"en {raiz} no hay ninguna versión bajada: lanza «{sp500_master.ORDEN_BAJAR}».")
    m = nube_bajar._json((raiz / INSTALADA).read_bytes(), INSTALADA)
    if malos := [f["ruta"] for f in m["ficheros"] if not nube_bajar._coincide(raiz / f["ruta"], f)]:
        raise ErrorBajada(f"no coinciden con la versión {m['version']}: {malos}. Repite la bajada.")
    print(f"Correcta: versión {m['version']}, {len(m['ficheros'])} ficheros en {raiz}")
    return m


# --- Subir --------------------------------------------------------------------------------------
def _publicar_puntero(version: str, sha: str, perfil: str | None) -> None:
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    nube._subir_json({"version": version, "manifiesto_sha256": sha, "publicado_utc": ahora},
                     f"{PREFIJO}/vigente.json", perfil)


def subir(raiz: Path, version: str, original: Path | None, perfil: str | None, ejecutar: bool,
          hacer_vigente: bool = False) -> int:
    """Sube la versión y la deja vigente. Si ya estaba publicada pero no es la vigente (una subida cortada o una versión
    antigua), no toca ``vigente.json`` sin ``hacer_vigente``: repetir una antigua no debe hacer retroceder a nadie."""
    locales = {f: raiz / f for f in FICHEROS}
    if faltan := [f for f, p in locales.items() if not p.is_file()]:
        raise FileNotFoundError(f"faltan tablas en {raiz}: {faltan}")
    grupos = {version: locales} | ({"original": {original.name: original}} if original else {})
    publicada = bool(nube.listar(f"{PREFIJO}/{version}/version.json", perfil))
    for carpeta, fs in grupos.items():
        prefijo = f"{PREFIJO}/{carpeta}"
        faltan = nube._pendientes(fs, prefijo, perfil)
        print(f"{URL}/{carpeta}/: {len(fs)} ficheros; por subir {len(faltan)} "
              f"({sum(fs[k].stat().st_size for k in faltan) / 1e6:.0f} MB)", flush=True)
        if faltan and carpeta == version and publicada:
            print("Versión ya publicada y distinta de lo local: usa otra --version.")
            return 1
        if ejecutar and faltan:
            nube.subir(fs, prefijo, faltan, raiz, perfil)
            if malos := nube._pendientes(fs, prefijo, perfil):
                print(f"FALLO: no coinciden {malos}")
                return 1
    if not ejecutar:
        print("Simulacro: no se ha subido nada. Añade --ejecutar.")
        return 0
    if not publicada:
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        sha = nube._subir_json({"version": version, "creado_utc": ahora, "ficheros": [
            {"ruta": k, "bytes": p.stat().st_size, "sha256": nube.sha256(p)} for k, p in locales.items()]},
            f"{PREFIJO}/{version}/version.json", perfil)
        _publicar_puntero(version, sha, perfil)
    else:
        hay = nube.listar(f"{PREFIJO}/vigente.json", perfil)
        vigente = nube_bajar._json(nube_bajar._aws([f"{URL}/vigente.json", "-"], perfil), "vigente.json") if hay else {}
        if vigente.get("version") != version:
            if not hacer_vigente:
                print(f"La versión {version} está subida, pero la vigente es {vigente.get('version')}: los demás bajan esa. "
                      f"Para cambiarla, repite con --hacer-vigente.")
                return 1
            datos = nube_bajar._aws([f"{URL}/{version}/version.json", "-"], perfil)
            _publicar_puntero(version, hashlib.sha256(datos).hexdigest(), perfil)
    print(f"Todo coincide con lo local; versión {version}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series.sp500_nube", description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("bajar", "comprobar", "subir"))
    p.add_argument("--destino", type=Path, help="carpeta de las tablas (por defecto, <corpus>/sp500_master)")
    p.add_argument("--version", help="bajar: la vigente por defecto; subir: obligatoria (p. ej. 2026-11-13_r1)")
    p.add_argument("--original", type=Path, help="subir: también el fichero original")
    p.add_argument("--ejecutar", action="store_true", help="subir de verdad")
    p.add_argument("--hacer-vigente", action="store_true", help="subir: usar esta versión, ya subida, en vez de la vigente")
    p.add_argument("--perfil", default=rutas.env("AWS_PROFILE", nube_bajar.PERFIL))
    a = p.parse_args(argv)
    raiz = (a.destino or sp500_master.carpeta()).resolve()
    try:
        if a.accion == "bajar":
            bajar(raiz, a.version, a.perfil)
        elif a.accion == "comprobar":
            comprobar(raiz)
        else:
            if not a.version:
                p.error("subir necesita --version")
            return subir(raiz, nube_bajar._validar_version(a.version), a.original, a.perfil, a.ejecutar,
                         a.hacer_vigente)
    except (ErrorBajada, OSError, RuntimeError) as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
