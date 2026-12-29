"""Subida y bajada de los datos añadidos para los agentes, con un S3 de mentira (sin red ni AWS)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ingesta.comun import datos_agentes_nube as dn


@pytest.fixture
def s3(monkeypatch) -> dict[str, bytes]:
    s: dict[str, bytes] = {}

    def subir(locales, prefijo, claves, temporal, perfil=None):  # noqa: ARG001
        s.update({f"{prefijo}/{k}": Path(locales[k]).read_bytes() for k in claves})

    def subir_json(datos, clave, perfil):  # noqa: ARG001
        s[clave] = json.dumps(datos).encode()
        return hashlib.sha256(s[clave]).hexdigest()

    def leer(args, perfil):  # noqa: ARG001
        datos = s[args[0].removeprefix(f"s3://{dn.nube.BUCKET}/")]
        if args[1] == "-":
            return datos
        Path(args[1]).write_bytes(datos)
        return b""
    monkeypatch.setattr(dn.nube, "listar", lambda p, perfil=None: {
        k: (len(v), hashlib.md5(v).hexdigest()) for k, v in s.items() if k.startswith(p)})
    monkeypatch.setattr(dn.nube, "subir", subir)
    monkeypatch.setattr(dn.nube, "_subir_json", subir_json)
    monkeypatch.setattr(dn.nube_bajar, "_aws", leer)
    return s


@pytest.fixture
def local(tmp_path) -> Path:
    raiz = tmp_path / "local"
    for i, f in enumerate(dn.FICHEROS):
        (raiz / f).parent.mkdir(parents=True, exist_ok=True)
        (raiz / f).write_bytes(b"x" * (i + 1))
    return raiz


def test_sin_ejecutar_no_sube_nada(s3, local) -> None:
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=False) == 0 and s3 == {}


def test_ida_y_vuelta_y_una_version_no_se_pisa(s3, local, tmp_path) -> None:
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=True) == 0
    assert all(k.startswith("datos_agentes/") for k in s3)
    destino = tmp_path / "otro"
    dn.bajar(destino, None, "x")
    dn.comprobar(destino)
    assert [(destino / f).read_bytes() for f in dn.FICHEROS] == [(local / f).read_bytes() for f in dn.FICHEROS]
    antes = dict(s3)
    (local / dn.FICHEROS[0]).write_bytes(b"cambiado")
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=True) == 1 and s3 == antes
    (destino / dn.FICHEROS[1]).write_bytes(b"roto")
    with pytest.raises(dn.ErrorBajada, match="no coinciden"):
        dn.comprobar(destino)


def test_subida_cortada_antes_del_puntero_se_repara(s3, local, tmp_path, capsys) -> None:
    dn.subir(local, "2026-11-13_r1", None, ejecutar=True)
    del s3["datos_agentes/vigente.json"]                                        # se cortó entre los dos JSON
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=True) == 1 and "datos_agentes/vigente.json" not in s3
    assert "--hacer-vigente" in capsys.readouterr().out
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=False, hacer_vigente=True) == 1      # simulacro
    assert "datos_agentes/vigente.json" not in s3
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=True, hacer_vigente=True) == 0
    dn.bajar(tmp_path / "otro", None, "x")


def test_repetir_una_version_antigua_no_retrocede(s3, local) -> None:
    dn.subir(local, "2026-11-13_r1", None, ejecutar=True)
    (local / dn.FICHEROS[0]).write_bytes(b"nuevo")
    dn.subir(local, "2026-11-13_r2", None, ejecutar=True)
    (local / dn.FICHEROS[0]).write_bytes(b"x")
    assert dn.subir(local, "2026-11-13_r1", None, ejecutar=True) == 1
    assert json.loads(s3["datos_agentes/vigente.json"])["version"] == "2026-11-13_r2"


def test_un_fichero_alterado_en_s3_no_se_instala(s3, local, tmp_path) -> None:
    dn.subir(local, "2026-11-13_r1", None, ejecutar=True)
    s3[f"datos_agentes/2026-11-13_r1/{dn.FICHEROS[2]}"] = b"otra cosa"
    with pytest.raises(dn.ErrorBajada, match="no se ha instalado"):
        dn.bajar(tmp_path / "otro", None, "x")
    assert not (tmp_path / "otro" / dn.FICHEROS[0]).exists()
