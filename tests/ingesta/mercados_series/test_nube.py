"""Subida a S3 con un AWS falso en disco: sin red ni datos reales."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from ingesta.mercados_series import nube, nube_bajar
from ingesta.mercados_series.corte import corte_vigente


@pytest.fixture
def s3(tmp_path, monkeypatch):
    """Corpus de juguete y un «S3» que es una carpeta; guarda las llamadas a AWS."""
    base, raiz, tablas, cubo = (tmp_path / n for n in ("corpus", "repo", "res", "cubo"))
    for n in (*nube.SERIES_LIMPIAS, *nube.SERIES_TRABAJO, "respaldo_x.parquet"):
        _f(base / "series" / n, n)
    _f(base / "series/curada_manifiesto.json", json.dumps({"corte_g2": corte_vigente().date().isoformat()}))
    _f(base / "precios_curados/yahoo/AAA.parquet", "a")
    _f(base / "crudo/fred/x.json.gz", "x")
    _f(base / "logs/revisiones_precios_yahoo.csv", "y")
    _f(raiz / "data/raw/fred/z.csv", "z")
    _f(tablas / "tablas/catalogo_agentes.csv", "id,tipo\nAAA,precio\nBBB,serie\n")
    llamadas = []

    def aws(*args, perfil=None):
        llamadas.append(args)
        if args[1] == "list-objects-v2":
            pre = args[args.index("--prefix") + 1]
            return json.dumps([[k, p.stat().st_size, f'"{nube.etag(p)}"'] for p in cubo.rglob("*") if p.is_file()
                               and (k := p.relative_to(cubo).as_posix()).startswith(pre)] or None)
        assert args[:2] == ("s3", "cp")
        destino = cubo / args[3].removeprefix(f"s3://{nube.BUCKET}/")
        if "--recursive" in args:
            shutil.copytree(args[2], destino, dirs_exist_ok=True)
        else:
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(args[2], destino)
        return ""

    monkeypatch.setattr(nube, "aws", aws)
    monkeypatch.setattr(nube_bajar, "_aws", lambda a, _p: (cubo / a[0].removeprefix(f"s3://{nube.BUCKET}/")).read_bytes())
    monkeypatch.setattr(nube, "ROOT", raiz)
    monkeypatch.setattr(nube, "corpus_dir", lambda tema: base)
    monkeypatch.setattr(nube, "resultados_dir", lambda tema: tablas)
    monkeypatch.setattr(nube, "commit_de_los_datos", lambda: "abc")
    return base, cubo, llamadas


def _f(p: Path, texto: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto, encoding="utf-8")


def test_sin_ejecutar_no_escribe(s3):
    _, cubo, llamadas = s3
    assert nube.main(["limpios"]) == 0
    assert not cubo.exists() and all(c[0] == "s3api" for c in llamadas)


def test_publica_con_el_puntero_al_final(s3):
    base, cubo, llamadas = s3
    assert nube.main(["limpios", "--ejecutar"]) == 0
    raiz = cubo / "mercados_series/limpios"
    vigente = json.loads((raiz / "vigente.json").read_text(encoding="utf-8"))
    man = raiz / vigente["version"] / "manifiesto.json"
    assert vigente["manifiesto_sha256"] == nube.sha256(man)
    ficheros = json.loads(man.read_text(encoding="utf-8"))["ficheros"]
    assert {f["ruta"] for f in ficheros} == {*(f"series/{n}" for n in nube.SERIES_LIMPIAS), "catalogo_agentes.csv",
                                             "precios_curados/yahoo/AAA.parquet"}
    assert all(nube.sha256(man.parent / f["ruta"]) == f["sha256"] for f in ficheros)
    assert [c for c in llamadas if c[0] == "s3"][-1][3].endswith("limpios/vigente.json")
    assert not list(base.glob("_subida_*"))


def test_una_version_publicada_no_se_toca(s3):
    base, cubo, llamadas = s3
    nube.main(["limpios", "--ejecutar"])
    antes = {p: p.read_bytes() for p in cubo.rglob("*") if p.is_file()}
    assert nube.main(["limpios", "--ejecutar"]) == 0
    _f(base / "precios_curados/yahoo/AAA.parquet", "b")
    assert nube.main(["limpios", "--ejecutar"]) == 1
    assert {p: p.read_bytes() for p in cubo.rglob("*") if p.is_file()} == antes


def test_subida_cortada_antes_del_puntero(s3, capsys):
    """Con el manifiesto subido y ``vigente.json`` sin cambiar, repetir no puede decir «intacta»."""
    base, cubo, _ = s3
    vigente = cubo / "mercados_series/limpios/vigente.json"
    assert nube.main(["limpios", "--ejecutar"]) == 0
    v1 = vigente.read_bytes()
    _f(base / "precios_curados/yahoo/AAA.parquet", "b")
    assert nube.main(["limpios", "--revision", "2", "--ejecutar"]) == 0
    v2 = json.loads(vigente.read_text(encoding="utf-8"))
    for resto in (v1, None):                                                 # se quedó el anterior, o no había ninguno
        vigente.write_bytes(resto) if resto else vigente.unlink()
        assert nube.main(["limpios", "--revision", "2", "--ejecutar"]) == 1
        assert "--hacer-vigente" in capsys.readouterr().out and (vigente.read_bytes() if resto else None) == resto
        assert nube.main(["limpios", "--revision", "2", "--hacer-vigente"]) == 0        # simulacro: no lo cambia
        assert (vigente.read_bytes() if resto else None) == resto and vigente.exists() == bool(resto)
        assert nube.main(["limpios", "--revision", "2", "--ejecutar", "--hacer-vigente"]) == 0
        nuevo = json.loads(vigente.read_text(encoding="utf-8"))
        assert {k: nuevo[k] for k in nuevo if k != "publicado_utc"} == {k: v2[k] for k in v2 if k != "publicado_utc"}
    assert nube.main(["limpios", "--revision", "2", "--ejecutar"]) == 0


def test_originales_sin_respaldos_y_solo_lo_cambiado(s3):
    base, cubo, _ = s3
    assert nube.main(["originales", "--ejecutar"]) == 0
    claves = {p.relative_to(cubo / "mercados_series/originales").as_posix() for p in cubo.rglob("*") if p.is_file()}
    assert {"crudo/fred/x.json.gz", "fase1_raw/fred/z.csv", "registros/revisiones_precios_yahoo.csv"} < claves
    assert not any("respaldo" in k for k in claves)
    _f(base / "crudo/fred/x.json.gz", "y")  # mismo tamaño, otro contenido
    assert nube._pendientes(nube.ficheros_originales(base, "v"), "mercados_series/originales", None)[0] == "crudo/fred/x.json.gz"


def test_fallo_de_subida_no_publica(s3, monkeypatch):
    _, cubo, _ = s3
    monkeypatch.setattr(nube, "subir", lambda *a, **k: None)
    assert nube.main(["limpios", "--ejecutar"]) == 1
    assert not (cubo / "mercados_series/limpios/vigente.json").exists()


def test_la_version_es_la_de_los_datos(s3, monkeypatch, capsys):
    """Con ``T1_CORTE`` (la pasada) la versión es la de ese corte, y no se sube una curada de otro corte."""
    base, _, _ = s3
    monkeypatch.setenv("T1_CORTE", "2030-01-04")
    with pytest.raises(RuntimeError, match="2030-01-04"):
        nube.main(["limpios"])
    _f(base / "series/curada_manifiesto.json", json.dumps({"corte_g2": "2030-01-04"}))
    assert nube.main(["limpios", "--revision", "2"]) == 0
    assert "limpios/2030-01-04_r2/" in capsys.readouterr().out


def test_sin_llevar_a_main_se_simula_pero_no_se_publica(s3, monkeypatch, capsys):
    _, cubo, _ = s3

    def sin_llevar():
        raise RuntimeError("configuración o catálogo sin llevar a main: ['x']")
    monkeypatch.setattr(nube, "commit_de_los_datos", sin_llevar)
    assert nube.main(["limpios"]) == 0 and "AVISO" in capsys.readouterr().out
    with pytest.raises(RuntimeError, match="a main"):
        nube.main(["limpios", "--ejecutar"])
    assert not cubo.exists()


def test_etag_por_partes(tmp_path):
    import hashlib

    p = tmp_path / "g.bin"
    p.write_bytes(b"0" * (nube._TROZO + 1))
    m = hashlib.md5(hashlib.md5(b"0" * nube._TROZO).digest() + hashlib.md5(b"0").digest()).hexdigest()
    assert nube.etag(p) == f"{m}-2"


def test_catalogo_y_precios_deben_cuadrar(s3):
    base, _, _ = s3
    _f(base / "precios_curados/yahoo/OTRO.parquet", "o")
    with pytest.raises(ValueError, match="catálogo"):
        nube.main(["limpios"])
