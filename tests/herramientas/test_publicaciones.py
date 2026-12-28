import csv
from datetime import date
from io import StringIO

import subprocess

import pytest

from herramientas import invocar
from herramientas.contrato import SalidaError
import skills_agentes


def test_busqueda_catalogo_respaldo_y_confirmacion(monkeypatch):
    base = {
        "entidad": "BCE",
        "fecha_publicacion": "2024-09-12",
        "disponible_desde_utc": "2024-09-12T12:00:00Z",
        "apto_historico_acreditado": "true",
        "version_acreditada": "true",
        "evidencia_version": "Test",
        "texto_completo": "true",
        "original_disponible": "true",
        "requiere_revision_ocr": "false",
    }
    filas = []
    for doc, titulo, carpeta, disponible in [
        ("acta", "Monetary policy decisions", "politica_monetaria", "2024-09-12T12:00:00Z"),
        ("discurso", "Inflation outlook", "politica_monetaria", "2024-09-12T12:00:00Z"),
        ("tardio", "Services inflation", "politica_monetaria", "2024-09-12T21:00:00Z"),
        ("cartera", "Services inflation in portfolios", "literatura", "2024-09-12T12:00:00Z"),
        ("acta2", "Monetary policy decisions", "politica_monetaria", "2024-09-12T12:00:00Z"),
        ("acta3", "Monetary policy decisions", "politica_monetaria", "2024-09-12T12:00:00Z"),
    ]:
        filas.append(dict(base, nombre=titulo, documento_id=doc, version_id=doc,
                          original_key=f"{carpeta}/bce/{doc}.pdf", s3_texto=f"s3://bucket/{doc}.txt",
                          disponible_desde_utc=disponible))
    catalogo = StringIO()
    writer = csv.DictWriter(catalogo, fieldnames=list(filas[0]))
    writer.writeheader()
    writer.writerows(filas)
    lecturas = []

    def leer_s3(uri):
        if uri == skills_agentes.CATALOGO_S3:
            return catalogo.getvalue().encode()
        lecturas.append(uri)
        return b"Services inflation remained elevated." if uri.endswith("acta.txt") else b"Inflation eased."

    monkeypatch.setattr(skills_agentes, "_leer_s3", leer_s3)
    fecha = date(2024, 9, 12)
    entrada = {"consulta": "inflación de servicios", "entidad": "ECB", "carpeta": "politica_monetaria"}

    catalogo_solo = invocar("buscar_publicaciones", entrada, fecha=fecha)
    assert [ficha.documento_id for ficha in catalogo_solo.fichas] == ["discurso"]
    assert lecturas == []

    respaldo = invocar("buscar_publicaciones", dict(entrada, lectura="si_falta"), fecha=fecha)
    assert lecturas == ["s3://bucket/discurso.txt", "s3://bucket/acta.txt", "s3://bucket/acta2.txt"]
    assert [ficha.documento_id for ficha in respaldo.fichas][:2] == ["acta", "discurso"]
    assert respaldo.citas[0].fragmento == "Services inflation remained elevated."

    lecturas.clear()
    confirmado = invocar("buscar_publicaciones", dict(entrada, lectura="confirmar", limite=1), fecha=fecha)
    assert lecturas == ["s3://bucket/discurso.txt"]
    assert confirmado.fichas[0].coincidencias_texto == ["inflacion"]

    assert confirmado.avisos == []
    vacia = invocar("buscar_publicaciones", entrada, fecha=date(2024, 9, 11))
    assert vacia.fichas == [] and "acreditada" in vacia.avisos[0]

    lecturas.clear()
    invocar("buscar_publicaciones", dict(entrada, consulta="inflación", lectura="si_falta"), fecha=fecha)
    assert lecturas == []

    def leer_s3_sin_textos(uri):
        if uri == skills_agentes.CATALOGO_S3:
            return catalogo.getvalue().encode()
        raise RuntimeError(f"No se pudo leer {uri}. AccessDenied")

    monkeypatch.setattr(skills_agentes, "_leer_s3", leer_s3_sin_textos)
    sin_texto = invocar("buscar_publicaciones", dict(entrada, lectura="confirmar"), fecha=fecha)
    assert "no cites su contenido" in sin_texto.fichas[0].aviso_lectura
    assert "AccessDenied" not in sin_texto.model_dump_json()


@pytest.mark.parametrize("fallo", [
    subprocess.CalledProcessError(255, "aws", stderr=b"Token has expired: bucket secreto"),   # sesión caducada
    FileNotFoundError("aws: secreto"),   # sin la CLI de AWS
])
def test_sin_s3_no_lanza_ni_muestra_la_ruta(monkeypatch, fallo):
    def ejecutar(*_, **__):
        raise fallo

    monkeypatch.setattr(skills_agentes.subprocess, "run", ejecutar)
    s = invocar("buscar_publicaciones", {"consulta": "tipos de interés"}, fecha=date(2024, 9, 12))
    assert isinstance(s, SalidaError) and s.error == "datos_no_disponibles"
    assert not any(x in s.model_dump_json() for x in ("s3://", "secreto", "tfm-rag", "expired"))
    assert "secreto" in s.traza.detalle


def test_consulta_sin_palabras_utiles():
    s = invocar("buscar_publicaciones", {"consulta": "de la 2024"}, fecha=date(2024, 9, 12))
    assert isinstance(s, SalidaError) and s.error == "entrada_no_valida" and "Indica palabras" in s.mensaje
