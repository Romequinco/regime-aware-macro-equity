"""Tests de la base común de la Fase 2 (``ingesta.comun``)."""
from datetime import date

import pytest
import requests

from ingesta.comun.esquema import Documento, FichaFuente, doc_id
from ingesta.comun.fichas import cargar_fichas, guardar_ficha
from ingesta.comun import http
from ingesta.comun.http import sin_clave
from ingesta.comun.rutas import TEMAS, corpus_dir, resultados_dir


def _ficha(**kw):
    base = dict(fuente="prueba", nombre="Prueba", tema="empresas", agentes=["equity"], rag="cajon", url="u",
                acceso="api", autenticacion="ninguna", coste="0 €", licencia_y_terminos="dominio público",
                cobertura_inicio="1994-01-01", cobertura_fin=None, frecuencia="por evento",
                retraso_publicacion="0 d", formato="html", volumen_estimado="10 MB", limites="ninguno",
                estado_sonda="ok")
    base.update(kw)
    return FichaFuente(**base)


def test_doc_id_estable_y_por_contenido():
    assert doc_id("hola") == doc_id(b"hola")
    assert doc_id("hola") != doc_id("adios")
    assert len(doc_id("x")) == 24


def test_documento_serializa_fechas():
    d = Documento(doc_id="a", fuente="f", tipo_documento="t", titulo="T",
                  fecha_publicacion=date(2020, 3, 15), url="u", agente="macro", rag="cajon")
    assert d.to_dict()["fecha_publicacion"] == "2020-03-15"


def test_guardar_y_cargar_ficha(tmp_path):
    guardar_ficha(_ficha(), tmp_path)
    (fila,) = cargar_fichas(carpeta=tmp_path)
    assert fila["fuente"] == "prueba" and fila["tema"] == "empresas"


def test_sin_clave_enmascara():
    assert sin_clave("https://x/api?id=A&api_key=abc123&f=json") == "https://x/api?id=A&api_key=***&f=json"


CONTACTO = "Nombre de prueba contacto@ejemplo.test"


@pytest.fixture
def enviado(monkeypatch):
    """Red simulada: apunta (URL, User-Agent) de cada petición que saldría, con sus redirecciones."""
    monkeypatch.setattr(http, "env", lambda n, d=None: CONTACTO if n == "SEC_EDGAR_USER_AGENT" else d)
    monkeypatch.setattr(http, "_esperar", lambda *_a: None)
    http._robots.cache_clear()
    salidas, saltos = [], {}

    def send(self, peticion, **_kw):
        salidas.append((peticion.url, peticion.headers["User-Agent"]))
        r = requests.Response()
        r.status_code, r.url, r.request, r._content = 200, peticion.url, peticion, b""
        r.raw = type("Raw", (), {"release_conn": lambda _s: None, "close": lambda _s: None, "_original_response": None})()
        if peticion.url in saltos:
            r.status_code, r.headers["Location"] = 302, saltos[peticion.url]
        return r
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    yield salidas, saltos
    http._robots.cache_clear()


@pytest.mark.parametrize(("url", "contacto"), [
    ("https://sec.gov/a", True),
    ("https://www.sec.gov/a", True),
    ("https://DATA.SEC.GOV:443/a", True),
    ("https://api.stlouisfed.org/a", False),
    ("https://sec.gov.ejemplo.com/a", False),
    ("https://notsec.gov/a", False),
    ("https://ejemplo.com/sec.gov?u=https://www.sec.gov", False),
    ("https://www.sec.gov@ejemplo.com/a", False),
    ("https://ejemplo.com\\@www.sec.gov/a", False),
])
def test_el_contacto_solo_va_a_la_sec(enviado, url, contacto):
    salidas, _ = enviado
    http.get(url)
    http.robots_permite(url)
    assert len(salidas) == 2 and {ua for _, ua in salidas} == {CONTACTO if contacto else http.UA_DEFECTO}


def test_el_contacto_no_sigue_una_redireccion(enviado):
    salidas, saltos = enviado
    saltos["https://www.sec.gov/a"] = "https://sec.gov.ejemplo.com/b"
    saltos["https://sec.gov.ejemplo.com/b"] = "https://data.sec.gov/c"
    http.get("https://www.sec.gov/a")
    assert [ua for _, ua in salidas] == [CONTACTO, http.UA_DEFECTO, CONTACTO]
    salidas.clear()
    saltos["https://www.sec.gov/robots.txt"] = "https://otro.com/robots.txt"
    http.robots_permite("https://www.sec.gov/x")
    assert [ua for _, ua in salidas] == [CONTACTO, http.UA_DEFECTO]


def test_robots_403_solo_se_exceptua_la_api_del_banco_de_canada(monkeypatch):
    estado, texto = [403], [""]
    monkeypatch.setattr(http, "_pedir", lambda *_a, **_k: type("R", (), {"status_code": estado[0], "text": texto[0]})())
    http._robots.cache_clear()
    valet = "https://www.bankofcanada.ca/valet/observations/V39079/json"
    assert http.robots_permite(valet)
    for otra in ("https://www.bankofcanada.ca/rates/", "https://www.bankofcanada.ca/valetudo", "https://www.rba.gov.au/valet/",
                 "https://www.bankofcanada.ca.ejemplo.com/valet/x", "http://www.bankofcanada.ca/valet/x"):
        assert not http.robots_permite(otra), otra
    http._robots.cache_clear()
    estado[0], texto[0] = 200, "User-agent: *\nDisallow: /valet/"          # si se lee y lo prohíbe, se respeta
    assert not http.robots_permite(valet)
    http._robots.cache_clear()


def test_una_cabecera_propia_se_respeta(enviado):
    salidas, saltos = enviado
    saltos["https://a.com/1"] = "https://b.com/2"
    http.get("https://a.com/1", headers={"User-Agent": "propio"})
    assert [ua for _, ua in salidas] == ["propio", "propio"]


def test_rutas_por_tema(tmp_path, monkeypatch):
    monkeypatch.setenv("INGESTA_CORPUS_DIR", str(tmp_path))
    monkeypatch.setattr("ingesta.comun.rutas.ENV_FILE", tmp_path / "no_existe.env")
    assert corpus_dir("noticias_alt") == tmp_path / "noticias_alt"
    assert resultados_dir("empresas").name == "empresas"
    assert set(TEMAS) == {"mercados_series", "bancos_riesgo", "empresas", "noticias_alt"}
    with pytest.raises(ValueError):
        corpus_dir("tema_inexistente")
