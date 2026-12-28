"""Copia del Tema 1 en S3: subir y comprobar (la descarga está en ``nube_bajar``).

``<bucket>/mercados_series/``:

- ``limpios/<versión>/``: lo que leen los agentes. Una versión no se modifica nunca; lleva ``manifiesto.json``
  (bytes y sha256 de cada fichero).
- ``limpios/vigente.json``: qué versión usar. Se escribe al final, con todo comprobado; volver atrás es reescribirlo.
- ``originales/``: un solo espejo de las descargas y tablas de trabajo, que solo crece; lo que se rehace en cada corte
  va en ``originales/por_version/<versión>/``.

Nunca borra en S3 ni sale de su prefijo. Sin ``--ejecutar`` solo simula. El bucket es privado y debe seguir siéndolo
(licencias de Yahoo y FRED). Usa AWS CLI con la sesión de ``aws login --profile tfm``.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from ingesta.comun.rutas import ROOT, corpus_dir, env, resultados_dir
from ingesta.mercados_series import corte as corte_mod

TEMA = "mercados_series"
BUCKET = "tfm-rag-multiagent-327438741574"
PREFIJO = "mercados_series"
REGION = "eu-west-3"
SERIES_LIMPIAS = ("base_curada.parquet", "alias.parquet", "proyecciones.parquet", "curada_manifiesto.json")
SERIES_TRABAJO = ("base_series.parquet", "registro_cambios.parquet", "curvas_b6.parquet")
CARPETAS_ORIGINALES = ("crudo", "precios", "cartera", "constituyentes", "supervivencia", "bloque4", "control", "archivo")
_TROZO = 8 * 1024 * 1024  # tamaño de parte de AWS CLI: hace falta para recalcular el ETag


def aws(*args: str, perfil: str | None = None) -> str:
    """Ejecuta AWS CLI y devuelve su salida; el error sale con el mensaje de AWS."""
    orden = ["aws", *args, "--region", REGION, "--profile", perfil or os.environ.get("AWS_PROFILE") or "tfm"]
    r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"AWS CLI falló en {' '.join(args[:3])}: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout


def listar(prefijo: str, perfil: str | None = None) -> dict[str, tuple[int, str]]:
    """``{clave: (bytes, etag)}`` de los objetos bajo ``prefijo``."""
    texto = aws("s3api", "list-objects-v2", "--bucket", BUCKET, "--prefix", prefijo,
                "--query", "Contents[].[Key,Size,ETag]", "--output", "json", perfil=perfil)
    return {k: (int(n), e.strip('"')) for k, n, e in (json.loads(texto) or [])}


def etag(ruta: Path) -> str:
    """ETag que da S3 a un fichero subido con AWS CLI (MD5, o MD5 de los MD5 de sus partes)."""
    if ruta.stat().st_size < _TROZO:
        return hashlib.md5(ruta.read_bytes()).hexdigest()
    partes = []
    with ruta.open("rb") as f:
        while trozo := f.read(_TROZO):
            partes.append(hashlib.md5(trozo).digest())
    return f"{hashlib.md5(b''.join(partes)).hexdigest()}-{len(partes)}"


def sha256(ruta: Path) -> str:
    with ruta.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _bajo(carpeta: Path, destino: str) -> dict[str, Path]:
    return {f"{destino}/{p.relative_to(carpeta).as_posix()}": p for p in sorted(carpeta.rglob("*"))
            if p.is_file() and p.suffix not in (".tmp", ".part")}


def ficheros_limpios(base: Path, catalogo: Path) -> dict[str, Path]:
    """``{ruta dentro de la versión: fichero local}``; falla si algo no cuadra con el catálogo."""
    sal = {f"series/{n}": base / "series" / n for n in SERIES_LIMPIAS}
    sal["catalogo_agentes.csv"] = catalogo
    if faltan := [k for k, p in sal.items() if not p.is_file()]:
        raise FileNotFoundError(f"faltan datos limpios: {faltan}")
    precios = _bajo(base / "precios_curados", "precios_curados")
    with catalogo.open(encoding="utf-8", newline="") as f:
        esperados = sum(fila["tipo"] == "precio" for fila in csv.DictReader(f))
    if len(precios) != esperados:
        raise ValueError(f"el catálogo tiene {esperados} precios y hay {len(precios)} ficheros curados")
    return sal | precios


def ficheros_originales(base: Path, version: str) -> dict[str, Path]:
    """``{ruta dentro de originales/: fichero local}``. Sin respaldos, cachés ni registros de ejecución."""
    sal: dict[str, Path] = {}
    for c in CARPETAS_ORIGINALES:
        sal |= _bajo(base / c, c)
    for n in SERIES_TRABAJO:
        sal[f"por_version/{version}/{n}"] = base / "series" / n
    sal["registros/revisiones_precios_yahoo.csv"] = base / "logs" / "revisiones_precios_yahoo.csv"
    sal |= _bajo(ROOT / "data" / "raw", "fase1_raw")  # construir-base lo necesita
    if faltan := [k for k, p in sal.items() if not p.is_file()]:
        raise FileNotFoundError(f"faltan originales: {faltan}")
    return sal


def comparar(locales: dict[str, Path], remotos: dict[str, tuple[int, str]]) -> list[str]:
    """Claves que faltan en S3 o cuyo contenido no es el local (tamaño y ETag)."""
    malos = [k for k, p in locales.items() if k not in remotos or remotos[k][0] != p.stat().st_size]
    resto = [k for k in locales if k not in set(malos)]
    with ThreadPoolExecutor(4) as ex:
        malos += [k for k, e in zip(resto, ex.map(lambda k: etag(locales[k]), resto)) if e != remotos[k][1]]
    return sorted(malos)


def _pendientes(locales: dict[str, Path], prefijo: str, perfil: str | None) -> list[str]:
    n = len(prefijo) + 1
    return comparar(locales, {k[n:]: v for k, v in listar(prefijo + "/", perfil).items()})


def subir(locales: dict[str, Path], prefijo: str, claves: Iterable[str], temporal: Path,
          perfil: str | None = None) -> None:
    """Sube ``claves`` en un solo envío (AWS CLI comprueba la integridad de cada fichero).

    Monta en ``temporal`` una carpeta con enlaces duros (o copias, si es otro disco) con la forma del destino.
    """
    with tempfile.TemporaryDirectory(dir=temporal, prefix="_subida_") as d:
        for k in claves:
            q = Path(d) / k
            q.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(locales[k], q)
            except OSError:
                shutil.copy2(locales[k], q)
        aws("s3", "cp", d, f"s3://{BUCKET}/{prefijo}/", "--recursive", "--only-show-errors", perfil=perfil)


def _subir_json(datos: dict, clave: str, perfil: str | None) -> str:
    """Sube ``datos`` y devuelve el sha256 del fichero."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "x.json"
        p.write_bytes(json.dumps(datos, ensure_ascii=False, indent=1).encode("utf-8"))
        aws("s3", "cp", str(p), f"s3://{BUCKET}/{clave}", "--content-type", "application/json", "--only-show-errors",
            perfil=perfil)
        if listar(clave, perfil)[clave][1] != etag(p):
            raise RuntimeError(f"{clave}: lo subido no coincide con lo local")
        return sha256(p)


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit_de_los_datos() -> str:
    """Último commit de ``origin/main`` con el código, la configuración y el catálogo de estos datos."""
    c = _git("merge-base", "HEAD", "origin/main")
    codigo = ["src/ingesta/comun", "src/ingesta/mercados_series", "tests/ingesta/mercados_series",
              "notebooks/fase2/revision_mercados/examen"]
    cambios = _git("diff", "--name-only", c, "--", *codigo, "results/ingesta/mercados_series/tablas/catalogo_agentes.csv")
    if cambios := cambios.split() + _git("ls-files", "--others", "--exclude-standard", "--", *codigo).split():
        raise RuntimeError(f"código, configuración o catálogo sin llevar a main: {cambios[:10]}")
    return c


def _version(revision: int) -> tuple[str, str]:
    """``(corte, versión)`` de los datos del corpus. El corte es el de la curada, no el que diga la configuración: así una
    pasada con un corte nuevo no se sube con el nombre del anterior."""
    corte = corte_mod.corte_vigente().date().isoformat()
    manifiesto = corpus_dir(TEMA) / "series" / "curada_manifiesto.json"
    if manifiesto.is_file():
        real = json.loads(manifiesto.read_text(encoding="utf-8")).get("corte_g2")
        if real and real != corte:
            raise RuntimeError(f"la curada del corpus es del corte {real} y se pide publicar el {corte}: revisa el corte "
                               f"o INGESTA_CORPUS_DIR")
    return corte, f"{corte}_r{revision}"


def _publicar(locales: dict[str, Path], version: str, corte: str, perfil: str | None) -> None:
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    comun = {"version": version, "corte": corte, "commit": commit_de_los_datos()}
    ficheros = [{"ruta": k, "bytes": p.stat().st_size, "sha256": sha256(p)} for k, p in locales.items()]
    sha = _subir_json(comun | {"creado_utc": ahora, "ficheros": ficheros},
                      f"{PREFIJO}/limpios/{version}/manifiesto.json", perfil)
    _subir_json(comun | {"manifiesto_sha256": sha, "publicado_utc": ahora}, f"{PREFIJO}/limpios/vigente.json", perfil)


def _revisar_vigente(version: str, corte: str, perfil: str | None, ejecutar: bool, hacer_vigente: bool) -> int:
    """La versión ya está publicada: comprueba que ``vigente.json`` la señala. Si no (una subida cortada entre los dos
    ficheros, o una versión antigua), solo lo cambia con ``hacer_vigente``: repetir una antigua no debe hacer retroceder a
    nadie."""
    from ingesta.mercados_series import nube_bajar
    raiz = f"s3://{BUCKET}/{PREFIJO}/limpios"
    perfil_bajar = perfil or env("AWS_PROFILE", nube_bajar.PERFIL)
    datos = nube_bajar._aws([f"{raiz}/{version}/manifiesto.json", "-"], perfil_bajar)
    puntero = {"version": version, "corte": corte, "commit": nube_bajar._json(datos, "manifiesto.json").get("commit"),
               "manifiesto_sha256": hashlib.sha256(datos).hexdigest()}
    hay = listar(f"{PREFIJO}/limpios/vigente.json", perfil)
    vigente = nube_bajar._json(nube_bajar._aws([f"{raiz}/vigente.json", "-"], perfil_bajar), "vigente.json") if hay else {}
    if all(vigente.get(k) == puntero[k] for k in ("version", "manifiesto_sha256")):
        print("Versión ya publicada: intacta y vigente.")
        return 0
    if not (ejecutar and hacer_vigente):
        print(f"La versión {version} está subida, pero la vigente es {vigente.get('version')}: los demás bajan esa. Para "
              f"cambiarla: python -m ingesta.mercados_series nube subir limpios --revision {version.rsplit('_r', 1)[1]} "
              f"--ejecutar --hacer-vigente")
        return int(ejecutar)
    _subir_json(puntero | {"publicado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                f"{PREFIJO}/limpios/vigente.json", perfil)
    print(f"Versión vigente: {version}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series nube subir", description=__doc__.split("\n")[0])
    p.add_argument("que", choices=("limpios", "originales"))
    p.add_argument("--revision", type=int, default=1, help="N de la versión <corte>_rN")
    p.add_argument("--ejecutar", action="store_true", help="sube de verdad (por defecto solo simula)")
    p.add_argument("--hacer-vigente", action="store_true", help="limpios: usar esta versión, ya subida, en vez de la vigente")
    p.add_argument("--perfil", default=None)
    a = p.parse_args(argv)
    (corte, version), base = _version(a.revision), corpus_dir(TEMA)
    if a.que == "limpios":
        locales = ficheros_limpios(base, resultados_dir(TEMA) / "tablas" / "catalogo_agentes.csv")
        prefijo = f"{PREFIJO}/limpios/{version}"
        try:
            commit_de_los_datos()
        except RuntimeError as e:
            if a.ejecutar:
                raise RuntimeError(f"{e}. Lleva antes estos cambios a main (PR) y repite la publicación") from None
            print(f"AVISO, para publicar de verdad falta un paso: {e}")
        publicada = bool(listar(f"{prefijo}/manifiesto.json", a.perfil))
    else:
        locales, prefijo, publicada = ficheros_originales(base, version), f"{PREFIJO}/originales", False
    faltan = _pendientes(locales, prefijo, a.perfil)
    megas = sum(locales[k].stat().st_size for k in faltan) / 1e6
    total = sum(f.stat().st_size for f in locales.values()) / 1e6
    print(f"s3://{BUCKET}/{prefijo}/: {len(locales)} ficheros ({total:.0f} MB); por subir {len(faltan)} ({megas:.0f} MB)")
    if publicada:
        if faltan:
            print("Versión ya publicada: NO coincide con lo local; usa otra --revision.")
            return 1
        return _revisar_vigente(version, corte, a.perfil, a.ejecutar, a.hacer_vigente)
    if not a.ejecutar:
        print("Simulacro: no se ha subido nada. Añade --ejecutar.")
        return 0
    if faltan:
        subir(locales, prefijo, faltan, base, a.perfil)
    if malos := _pendientes(locales, prefijo, a.perfil):
        print(f"FALLO: {len(malos)} ficheros no coinciden, p. ej. {malos[:5]}")
        return 1
    if a.que == "limpios":
        _publicar(locales, version, corte, a.perfil)
    print("Todo coincide con lo local" + (f"; versión vigente: {version}" if a.que == "limpios" else "") + ".")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
