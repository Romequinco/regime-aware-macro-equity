"""Tests de ``nube_bajar`` (baja de S3 de los datos limpios) y de la base ausente en ``almacen``. Sin red: la AWS CLI
es un doble que sirve una carpeta de ``tmp_path``."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ingesta.mercados_series import almacen, nube_bajar, tools

V1, V2 = "2026-11-13_r1", "2026-12-11_r1"
AAA = "precios_curados/yahoo/AAA.parquet"
CONTENIDO = {
    "series/base_curada.parquet": b"base", "series/alias.parquet": b"alias",
    "series/proyecciones.parquet": b"proyecciones", "series/curada_manifiesto.json": b"{}",
    AAA: b"aaa", "precios_curados/yahoo/~5EGSPC.parquet": b"indice",
    "precios_curados/coinbase/cb~3ABTC-USD.parquet": b"btc", "catalogo_agentes.csv": b"id,tipo\nx,serie\n",
}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class S3Falso:
    """``subprocess.run`` para ``aws s3 cp`` sobre una carpeta; el resto (git) pasa de largo."""

    def __init__(self, raiz: Path, real) -> None:
        self.raiz, self.real = raiz, real
        self.bajados: list[str] = []
        self.ordenes: list[list[str]] = []
        self.sin_red = False
        self.corta_en: int | None = None   # la bajada falla tras tantos ficheros

    def publicar(self, version: str, contenido: dict[str, bytes], vigente: bool = True, **cambios) -> dict:
        carpeta = self.raiz / version
        for ruta, datos in contenido.items():
            (carpeta / ruta).parent.mkdir(parents=True, exist_ok=True)
            (carpeta / ruta).write_bytes(datos)
        m = {"version": version, "corte": version[:10], "commit": "a" * 40, "creado_utc": "x",
             "ficheros": [{"ruta": r, "bytes": len(d), "sha256": _sha(d)} for r, d in contenido.items()], **cambios}
        datos = json.dumps(m).encode()
        (carpeta / "manifiesto.json").write_bytes(datos)
        if vigente:
            (self.raiz / "vigente.json").write_text(json.dumps(
                {"version": version, "corte": m["corte"], "commit": m["commit"], "manifiesto_sha256": _sha(datos)}))
        return m

    def __call__(self, orden, **kw):
        if orden[0] != "aws":
            return self.real(orden, **kw)
        self.ordenes.append(orden)
        assert orden[:3] == ["aws", "s3", "cp"] and orden[3].startswith(nube_bajar.LIMPIOS)
        origen = self.raiz / orden[3].removeprefix(nube_bajar.LIMPIOS).strip("/")
        if self.sin_red or not origen.exists():
            raise subprocess.CalledProcessError(1, orden, stderr=b"Could not connect to the endpoint URL")
        if orden[4] == "-":
            return subprocess.CompletedProcess(orden, 0, stdout=origen.read_bytes())
        patrones = [orden[i + 1] for i, x in enumerate(orden) if x == "--include"]
        for f in sorted(p for p in origen.rglob("*") if p.is_file()):
            ruta = f.relative_to(origen).as_posix()
            if any(fnmatch.fnmatch(ruta, p) for p in patrones):
                if self.corta_en is not None and len(self.bajados) >= self.corta_en:
                    raise subprocess.CalledProcessError(1, orden, stderr=b"Connection was closed")
                destino = Path(orden[4]) / ruta
                destino.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(f, destino)
                self.bajados.append(ruta)
        return subprocess.CompletedProcess(orden, 0, stdout=b"")


@pytest.fixture
def s3(tmp_path, monkeypatch) -> S3Falso:
    falso = S3Falso(tmp_path / "s3", subprocess.run)
    monkeypatch.setattr(subprocess, "run", falso)
    falso.publicar(V1, CONTENIDO)
    return falso


@pytest.fixture
def raiz(tmp_path) -> Path:
    return tmp_path / "corpus" / "mercados_series"


def _bajar(raiz: Path, *extra: str) -> int:
    return nube_bajar.main(["--destino", str(raiz.parent), "--perfil", "prueba", *extra])


def _arbol(raiz: Path) -> dict[str, bytes]:
    return {f.relative_to(raiz).as_posix(): f.read_bytes() for f in raiz.rglob("*") if f.is_file()}


def _instalado(raiz: Path) -> dict[str, bytes]:
    return {r: d for r, d in _arbol(raiz).items() if r != nube_bajar.INSTALADA}


# --- Camino bueno -------------------------------------------------------------------------------
def test_instala_y_no_repite(s3, raiz):
    assert _bajar(raiz) == 0
    assert _instalado(raiz) == CONTENIDO   # y ni rastro de la carpeta de trabajo
    registro = json.loads((raiz / nube_bajar.INSTALADA).read_text(encoding="utf-8"))
    assert registro["version"] == V1 and registro["commit"] == "a" * 40
    assert all(o[o.index("--profile") + 1] == "prueba" and nube_bajar.REGION in o for o in s3.ordenes)
    s3.bajados.clear()
    assert _bajar(raiz) == 0 and s3.bajados == []


def test_version_nueva_solo_baja_lo_que_cambia(s3, raiz):
    _bajar(raiz)
    nuevo = {r: d for r, d in CONTENIDO.items() if r != AAA} | {"series/base_curada.parquet": b"base 2"}
    s3.publicar(V2, nuevo)
    s3.bajados.clear()
    assert _bajar(raiz) == 0
    assert s3.bajados == ["series/base_curada.parquet"]
    assert _instalado(raiz) == nuevo   # el ticker retirado no se queda


def test_version_concreta(s3, raiz, capsys):
    s3.publicar(V2, CONTENIDO | {"series/alias.parquet": b"otro"})
    assert _bajar(raiz, "--version", V1) == 0
    assert "no es la versión vigente" in capsys.readouterr().out
    assert _instalado(raiz) == CONTENIDO


def test_lotes_por_largo_de_la_orden(s3, raiz, monkeypatch):
    monkeypatch.setattr(nube_bajar, "_MAX_ARGUMENTOS", 60)
    assert _bajar(raiz) == 0 and _instalado(raiz) == CONTENIDO
    assert len([o for o in s3.ordenes if "--recursive" in o]) > 2


# --- Negativas ----------------------------------------------------------------------------------
def test_pc_maestro_no_se_toca(s3, raiz):
    (raiz / "series").mkdir(parents=True)
    (raiz / "series" / "base_series.parquet").write_bytes(b"original")
    antes = _arbol(raiz)
    assert _bajar(raiz) == 1
    assert nube_bajar.main(["--destino", str(raiz)]) == 1   # también dando la carpeta del tema
    assert _arbol(raiz) == antes and s3.ordenes == []


def test_ficheros_ajenos_no_se_tocan(s3, raiz, capsys):
    (raiz / "series").mkdir(parents=True)
    (raiz / "series" / "base_series_previa.parquet").write_bytes(b"mio")
    assert _bajar(raiz) == 1
    assert "base_series_previa" in capsys.readouterr().out
    assert _arbol(raiz) == {"series/base_series_previa.parquet": b"mio"} and s3.bajados == []


@pytest.mark.parametrize("ruta", [
    "../fuera.parquet", "series/../../fuera.parquet", "/series/x.parquet", "C:/x.parquet", "series\\x.parquet",
    "series/./x.parquet", "series//x.parquet", "series/*.parquet", "otra/x.parquet", "series", "", None,
    "series/base_series.parquet", "series/BASE_series.parquet", "series/ALIAS.parquet"])
def test_rutas_del_manifiesto_rechazadas(s3, raiz, ruta):
    ficheros = [{"ruta": r, "bytes": len(d), "sha256": _sha(d)} for r, d in CONTENIDO.items()]
    s3.publicar(V1, CONTENIDO, ficheros=[*ficheros, {"ruta": ruta, "bytes": 1, "sha256": "0" * 64}])
    assert _bajar(raiz) == 1
    assert _arbol(raiz) == {} and s3.bajados == []


def test_version_con_ruta_rechazada(s3, raiz):
    assert _bajar(raiz, "--version", "../x") == 1 and _arbol(raiz) == {}


def test_version_incompleta_en_s3(s3, raiz, capsys):
    s3.publicar(V2, {r: d for r, d in CONTENIDO.items() if "coinbase" not in r})
    assert _bajar(raiz) == 1 and "incompleta" in capsys.readouterr().out


def test_manifiesto_que_no_es_el_del_puntero(s3, raiz):
    with (s3.raiz / V1 / "manifiesto.json").open("ab") as f:
        f.write(b" ")
    assert _bajar(raiz) == 1 and _arbol(raiz) == {}


# --- Fallos a mitad -----------------------------------------------------------------------------
def test_fichero_corrupto_deja_la_copia_anterior(s3, raiz):
    _bajar(raiz)
    s3.publicar(V2, CONTENIDO | {AAA: b"nuevo"})
    (s3.raiz / V2 / AAA).write_bytes(b"nuevO")   # mismos bytes, otro contenido
    assert _bajar(raiz) == 1
    assert {r: d for r, d in _instalado(raiz).items() if not r.startswith(".")} == CONTENIDO
    assert _bajar(raiz, "--comprobar") == 0


def test_corte_de_red_y_reanudacion(s3, raiz, capsys):
    _bajar(raiz)
    nuevo = {r: d + b" 2" for r, d in CONTENIDO.items()}
    s3.publicar(V2, nuevo)
    s3.bajados.clear()
    s3.corta_en = 3
    assert _bajar(raiz) == 1
    assert "no ha cambiado" in capsys.readouterr().out and _bajar(raiz, "--comprobar") == 0
    s3.corta_en = None
    assert _bajar(raiz) == 0
    assert _instalado(raiz) == nuevo and sorted(s3.bajados) == sorted(nuevo)   # nada se baja dos veces


@pytest.mark.parametrize("con_copia", [True, False])
@pytest.mark.parametrize("paso", range(1, 9))
def test_fallo_al_colocar_se_deshace(s3, raiz, monkeypatch, paso, con_copia):
    if con_copia:
        _bajar(raiz)
    elif paso > 4:
        pytest.skip("sin copia anterior solo hay cuatro movimientos")
    s3.publicar(V2, {r: d + b" 2" for r, d in CONTENIDO.items()})
    real, n = nube_bajar._mover, 0

    def falla(origen, destino):
        nonlocal n
        n += 1
        if n == paso:
            raise PermissionError("en uso")
        real(origen, destino)

    monkeypatch.setattr(nube_bajar, "_mover", falla)
    assert _bajar(raiz) == 1
    fuera = {r: d for r, d in _instalado(raiz).items() if not r.startswith(nube_bajar.TRABAJO)}
    assert fuera == (CONTENIDO if con_copia else {})


@pytest.mark.parametrize("paso", range(1, 9))
def test_proceso_muerto_al_colocar_se_recupera_sin_red(s3, raiz, monkeypatch, paso):
    _bajar(raiz)
    s3.publicar(V2, {r: d + b" 2" for r, d in CONTENIDO.items()})
    real, n = nube_bajar._mover, 0

    def muere(origen, destino):
        nonlocal n
        n += 1
        if n >= paso:   # tampoco puede deshacer: como un apagón
            raise KeyboardInterrupt
        real(origen, destino)

    with monkeypatch.context() as mp:
        mp.setattr(nube_bajar, "_mover", muere)
        with pytest.raises(KeyboardInterrupt):
            _bajar(raiz)
    s3.sin_red = True
    assert _bajar(raiz) == 1   # recupera la copia anterior y dice que no hay red
    assert _bajar(raiz, "--comprobar") == 0
    s3.sin_red = False
    assert _bajar(raiz) == 0
    assert _instalado(raiz) == {r: d + b" 2" for r, d in CONTENIDO.items()}


# --- Sin red y comprobar ------------------------------------------------------------------------
def test_sin_red(s3, raiz, capsys):
    s3.sin_red = True
    assert _bajar(raiz) == 1
    assert "sin red" in (salida := capsys.readouterr().out) and "se puede seguir usando" not in salida
    s3.sin_red = False
    _bajar(raiz)
    s3.sin_red = True
    assert _bajar(raiz) == 1 and "se puede seguir usando" in capsys.readouterr().out
    assert _instalado(raiz) == CONTENIDO


def test_sin_aws_cli(raiz, monkeypatch, capsys):
    def no_esta(*_a, **_k):
        raise FileNotFoundError
    monkeypatch.setattr(subprocess, "run", no_esta)
    assert _bajar(raiz) == 1 and "AWS CLI" in capsys.readouterr().out


def test_comprobar(s3, raiz, capsys):
    assert _bajar(raiz, "--comprobar") == 1   # nada instalado
    _bajar(raiz)
    s3.ordenes.clear()
    assert _bajar(raiz, "--comprobar") == 0 and s3.ordenes == []
    (raiz / AAA).write_bytes(b"aax")
    (raiz / "precios_curados" / "yahoo" / "ZZZ.parquet").write_bytes(b"z")
    capsys.readouterr()
    assert _bajar(raiz, "--comprobar") == 1
    salida = capsys.readouterr().out
    assert "AAA.parquet" in salida and "sobra: precios_curados/yahoo/ZZZ.parquet" in salida


# --- Contraste con el repo ----------------------------------------------------------------------
def _git_falso(monkeypatch, cabeza: str, antecesor: bool) -> None:
    monkeypatch.setattr(nube_bajar, "_git", lambda orden, *_a: subprocess.CompletedProcess(
        [], 0 if orden == "rev-parse" or antecesor else 1, stdout=cabeza + "\n"))


@pytest.mark.parametrize("cabeza, antecesor, texto", [
    ("a" * 40, True, None), ("b" * 40, True, "por delante"), ("b" * 40, False, "git pull")])
def test_aviso_de_commit(s3, raiz, monkeypatch, tmp_path, capsys, cabeza, antecesor, texto):
    _git_falso(monkeypatch, cabeza, antecesor)
    tabla = tmp_path / "results" / "mercados_series" / "tablas" / "catalogo_agentes.csv"
    tabla.parent.mkdir(parents=True)
    tabla.write_bytes(CONTENIDO["catalogo_agentes.csv"].replace(b"\n", b"\r\n"))   # git con autocrlf
    monkeypatch.setattr(nube_bajar.rutas, "RESULTS_INGESTA", tmp_path / "results")
    assert _bajar(raiz) == 0
    salida = capsys.readouterr().out
    assert (texto in salida) if texto else "AVISO" not in salida
    tabla.write_bytes(b"id,tipo\ny,serie\n")
    assert _bajar(raiz) == 0 and "buscar_series puede no cuadrar" in capsys.readouterr().out
    assert tabla.read_bytes() == b"id,tipo\ny,serie\n"


# --- Base ausente en almacen --------------------------------------------------------------------
@pytest.fixture
def pc_sin_datos(tmp_path, monkeypatch):
    def corpus_dir(tema=None):
        p = tmp_path / "vacio" / (tema or "")
        p.mkdir(parents=True, exist_ok=True)
        return p
    monkeypatch.setattr(almacen, "corpus_dir", corpus_dir)


@pytest.mark.parametrize("consulta", [
    lambda: tools.get_serie("fred:DGS10", "2020-03-16"),
    lambda: tools.get_precios("SPY", "2020-03-16"),
    lambda: tools.get_precios("cb:BTC-USD", "2020-03-16", proveedor="coinbase"),
    lambda: tools.get_proyeccion("fred:FEDTARMD", "2020-03-16"),
    lambda: almacen.leer_series(curada=True),
    lambda: almacen.tickers_guardados(curada=True),
])
def test_sin_datos_se_dice_como_bajarlos(pc_sin_datos, consulta):
    with pytest.raises(almacen.BaseNoInstalada, match="no está instalada.*nube bajar"):
        consulta()


def test_sin_base_de_trabajo_sigue_vacia(pc_sin_datos, tmp_path):
    """La construcción parte de tablas vacías: solo la curada, la que usan las tools, exige datos."""
    assert almacen.leer_series().empty and almacen.leer_ultimas("fred:DGS10", "2020-03-16").empty
    assert almacen.leer_precios("SPY").empty and almacen.tickers_guardados() == []
    assert almacen.leer_series(ruta=tmp_path / "no.parquet", curada=True).empty
