"""Datos añadidos para los agentes (cuentas de empresas, calendario e incertidumbre) en S3: subir, bajar y comprobar.

    python -m ingesta.comun.datos_agentes_nube bajar                               # baja, verifica e instala la vigente
    python -m ingesta.comun.datos_agentes_nube comprobar                           # sin red: lo instalado está entero
    python -m ingesta.comun.datos_agentes_nube subir --version V [--ejecutar]      # sin --ejecutar solo simula

``<bucket>/datos_agentes/``: ``<versión>/`` (las tablas y su ``version.json`` con bytes y sha256; una versión publicada no se
modifica nunca) y ``vigente.json`` (qué versión usar; se escribe al final). Mismo esquema que ``sp500_nube``: nunca borra en
S3 ni sale de su carpeta. Los originales no se suben: ``companyfacts`` y los demás se vuelven a bajar de su fuente.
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
from ingesta.mercados_series import nube, nube_bajar

PREFIJO = "datos_agentes"
URL = f"s3://{nube.BUCKET}/{PREFIJO}"
FICHEROS = ("empresas/hechos.parquet", "empresas/foto.parquet", "calendario/calendario.parquet",
            "incertidumbre/series.parquet")
INSTALADA = "version_local.json"
ErrorBajada = nube_bajar.ErrorBajada


def carpeta() -> Path:
    return rutas.corpus_dir() / "datos_agentes"


def _validar(m: dict[str, Any], version: str) -> dict[str, Any]:
    ficheros = m.get("ficheros")
    if m.get("version") != version or not isinstance(ficheros, list):
        raise ErrorBajada(f"el manifiesto no es el de la versión {version!r}.")
    if sorted(str(f.get("ruta")) for f in ficheros) != sorted(FICHEROS):
        raise ErrorBajada(f"la versión {version} no trae los ficheros esperados: {sorted(FICHEROS)}.")
    return m


def bajar(raiz: Path, version: str | None, perfil: str) -> dict[str, Any]:
    """Instala una versión. Todo se verifica en ``.nueva`` antes de tocar lo instalado."""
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
    for f in faltan:
        destino = nueva / f["ruta"]
        destino.parent.mkdir(parents=True, exist_ok=True)
        if not nube_bajar._coincide(destino, f):
            nube_bajar._aws([f"{URL}/{version}/{f['ruta']}", str(destino)], perfil)
        if not nube_bajar._coincide(destino, f):
            raise ErrorBajada(f"{f['ruta']} no coincide con el manifiesto: no se ha instalado nada.")
    for f in faltan:
        (raiz / f["ruta"]).parent.mkdir(parents=True, exist_ok=True)
        os.replace(nueva / f["ruta"], raiz / f["ruta"])
    raiz.mkdir(parents=True, exist_ok=True)
    (raiz / INSTALADA).write_bytes(datos)
    shutil.rmtree(nueva, ignore_errors=True)
    print("Instalada y verificada.")
    return m


def comprobar(raiz: Path) -> dict[str, Any]:
    if not (raiz / INSTALADA).is_file():
        raise ErrorBajada(f"en {raiz} no hay ninguna versión bajada: lanza «python -m ingesta.comun.datos_agentes_nube bajar».")
    m = nube_bajar._json((raiz / INSTALADA).read_bytes(), INSTALADA)
    if malos := [f["ruta"] for f in m["ficheros"] if not nube_bajar._coincide(raiz / f["ruta"], f)]:
        raise ErrorBajada(f"no coinciden con la versión {m['version']}: {malos}. Repite la bajada.")
    print(f"Correcta: versión {m['version']}, {len(m['ficheros'])} ficheros en {raiz}")
    return m


def _publicar_puntero(version: str, sha: str, perfil: str | None) -> None:
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    nube._subir_json({"version": version, "manifiesto_sha256": sha, "publicado_utc": ahora}, f"{PREFIJO}/vigente.json", perfil)


def _reparar_puntero(version: str, perfil: str | None, ejecutar: bool, hacer_vigente: bool) -> int:
    """La versión ya está subida e intacta. Si ``vigente.json`` no la señala, la subida se cortó o es una versión antigua."""
    hay = nube.listar(f"{PREFIJO}/vigente.json", perfil)
    vigente = nube_bajar._json(nube_bajar._aws([f"{URL}/vigente.json", "-"], perfil), "vigente.json") if hay else {}
    if vigente.get("version") == version:
        return 0
    if not (ejecutar and hacer_vigente):
        print(f"La versión {version} está subida, pero la vigente es {vigente.get('version')}: los demás bajan esa. "
              f"Para cambiarla, repite con --ejecutar --hacer-vigente.")
        return 1
    datos = nube_bajar._aws([f"{URL}/{version}/version.json", "-"], perfil)
    _publicar_puntero(version, hashlib.sha256(datos).hexdigest(), perfil)
    print(f"La vigente es ahora {version}.")
    return 0


def subir(raiz: Path, version: str, perfil: str | None, ejecutar: bool, hacer_vigente: bool = False) -> int:
    """Sube la versión y la deja vigente. Una versión ya publicada no se toca; ``vigente.json``, solo con ``hacer_vigente``:
    repetir una antigua no debe hacer retroceder a nadie."""
    locales = {f: raiz / f for f in FICHEROS}
    if faltan := [f for f, p in locales.items() if not p.is_file()]:
        raise FileNotFoundError(f"faltan tablas en {raiz}: {faltan}")
    prefijo = f"{PREFIJO}/{version}"
    publicada = bool(nube.listar(f"{prefijo}/version.json", perfil))
    pendientes = nube._pendientes(locales, prefijo, perfil)
    for f, p in locales.items():
        print(f"  {f}: {p.stat().st_size / 1e6:.1f} MB{' (por subir)' if f in pendientes else ''}")
    print(f"{URL}/{version}/: {len(locales)} ficheros; por subir {len(pendientes)} "
          f"({sum(locales[k].stat().st_size for k in pendientes) / 1e6:.1f} MB)", flush=True)
    if publicada:
        print("Versión ya publicada" + (" y distinta de lo local: usa otra --version." if pendientes else ": coincide con lo local."))
        return 1 if pendientes else _reparar_puntero(version, perfil, ejecutar, hacer_vigente)
    if not ejecutar:
        print("Simulacro: no se ha subido nada. Añade --ejecutar.")
        return 0
    if pendientes:
        nube.subir(locales, prefijo, pendientes, raiz, perfil)
        if malos := nube._pendientes(locales, prefijo, perfil):
            print(f"FALLO: no coinciden {malos}")
            return 1
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    sha = nube._subir_json({"version": version, "creado_utc": ahora, "ficheros": [
        {"ruta": k, "bytes": p.stat().st_size, "sha256": nube.sha256(p)} for k, p in locales.items()]},
        f"{prefijo}/version.json", perfil)
    _publicar_puntero(version, sha, perfil)
    print(f"Todo coincide con lo local; versión {version}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.comun.datos_agentes_nube", description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("bajar", "comprobar", "subir"))
    p.add_argument("--destino", type=Path, help="carpeta de las tablas (por defecto, <corpus>/datos_agentes)")
    p.add_argument("--version", help="bajar: la vigente por defecto; subir: obligatoria (p. ej. 2026-11-13_r1)")
    p.add_argument("--ejecutar", action="store_true", help="subir de verdad")
    p.add_argument("--hacer-vigente", action="store_true", help="subir: usar esta versión, ya subida, en vez de la vigente")
    p.add_argument("--perfil", default=rutas.env("AWS_PROFILE", nube_bajar.PERFIL))
    a = p.parse_args(argv)
    raiz = (a.destino or carpeta()).resolve()
    try:
        if a.accion == "bajar":
            bajar(raiz, a.version, a.perfil)
        elif a.accion == "comprobar":
            comprobar(raiz)
        else:
            if not a.version:
                p.error("subir necesita --version")
            return subir(raiz, nube_bajar._validar_version(a.version), a.perfil, a.ejecutar, a.hacer_vigente)
    except (ErrorBajada, OSError, RuntimeError) as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
