"""Contrato de tools (``herramientas``): registro, esquema para el LLM y ``get_regimen`` tipado."""
from __future__ import annotations

from datetime import date

import pytest

from herramientas import catalogo, invocar, json_schema
from herramientas import registro
from herramientas.contrato import Cita, EntradaTool, SalidaError, SalidaTool
from herramientas.registro import registrar
from regimenes import rutas


def test_catalogo_registra_get_regimen_para_sus_agentes() -> None:
    assert "get_regimen" in [t.nombre for t in catalogo()]
    assert "get_regimen" in [t.nombre for t in catalogo("macro")]
    assert "get_regimen" not in [t.nombre for t in catalogo("equity")]


def test_el_esquema_que_ve_el_llm_no_tiene_fecha() -> None:
    esquema = json_schema("get_regimen")
    assert esquema["name"] == "get_regimen" and esquema["description"]
    assert "fecha" not in esquema["parameters"].get("properties", {})


def test_registrar_rechaza_una_fecha_elegida_por_el_llm() -> None:
    class ConFecha(EntradaTool):
        fecha: date

    with pytest.raises(ValueError, match="fecha"):
        registrar("tool_tramposa", ConFecha)


def test_invocar_valida_los_argumentos_del_llm() -> None:
    """Un error del LLM no lanza: devuelve un mensaje que puede corregir."""
    f = date(2020, 3, 16)
    s = invocar("get_regimen", {"pista": "Z"}, fecha=f)
    assert isinstance(s, SalidaError) and s.error == "entrada_no_valida"
    assert "'pista'" in s.mensaje and "'A' o 'B'" in s.mensaje
    s = invocar("get_regimen", {"inventado": 1}, fecha=f)
    assert "'inventado' no existe" in s.mensaje and "pista" in s.mensaje
    assert "la pone el sistema" in invocar("get_regimen", {"fecha": "2030-01-01"}, fecha=f).mensaje
    s = invocar("get_inflacion", {}, fecha=f)
    assert s.error == "tool_desconocida" and "get_serie" in s.mensaje


@pytest.fixture
def tool_de_prueba(monkeypatch):
    monkeypatch.setattr(registro, "_CATALOGO", {})

    class Entrada(EntradaTool):
        fallo: str = ""

    @registrar("prueba", Entrada, version=lambda: {"version": "v9"})
    def prueba(entrada: Entrada, fecha: date) -> SalidaTool:
        """Qué hace.

        Cuándo no usarla."""
        if entrada.fallo:
            raise {"base": FileNotFoundError, "codigo": ValueError}[entrada.fallo]("C:/ruta/secreta v9")
        return SalidaTool(tool="prueba", fecha_consulta=fecha, citas=[Cita(fuente="f", id="x", huella="ab12")])


def test_la_descripcion_es_el_docstring_entero(tool_de_prueba) -> None:
    assert json_schema("prueba")["description"] == "Qué hace. Cuándo no usarla."


def test_la_traza_no_la_ve_el_llm(tool_de_prueba) -> None:
    s = invocar("prueba", {}, fecha=date(2020, 3, 16))
    assert s.traza.version_datos == {"version": "v9"} and s.traza.huellas == {"f": "ab12"}
    assert not any(x in s.model_dump_json() for x in ("v9", "ab12", "traza", "huella"))


def test_base_ausente_no_es_dato_inexistente(tool_de_prueba) -> None:
    s = invocar("prueba", {"fallo": "base"}, fecha=date(2020, 3, 16))
    assert s.error == "datos_no_disponibles" and "secreta" in s.traza.detalle
    assert "secreta" not in s.model_dump_json() and "desconocid" not in s.mensaje
    with pytest.raises(ValueError):   # un fallo del código no se disfraza
        invocar("prueba", {"fallo": "codigo"}, fecha=date(2020, 3, 16))


_PANELES = rutas.RESULTS_BENCHMARK / "panels"


@pytest.mark.resultados
@pytest.mark.skipif(not (_PANELES / "B_D05.parquet").is_file(), reason="falta el panel B_D05 versionado")
def test_get_regimen_tipado_coincide_con_la_fase1() -> None:
    from regimenes.regimen import get_regimen

    salida = invocar("get_regimen", {}, fecha=date(2020, 3, 16))
    bruto = get_regimen("2020-03-16")
    assert isinstance(salida, SalidaTool)
    assert (salida.estado, salida.detector, salida.pista) == (bruto["estado"], bruto["detector"], bruto["pista"])
    assert salida.fecha_dato <= salida.fecha_consulta
    assert salida.citas and salida.citas[0].id == bruto["fuente"]["sha256"]
    assert salida.model_dump_json()  # serializable para el grafo de agentes


@pytest.mark.resultados
@pytest.mark.skipif(not (_PANELES / "B_D05.parquet").is_file(), reason="falta el panel B_D05 versionado")
@pytest.mark.parametrize("args", [{}, {"pista": "A"}, {"pista": "B"}])
def test_regimen_que_no_llega_a_la_fecha(args: dict) -> None:
    """Pasado el último día del panel no lanza ni deja hueco para que el agente ponga su opinión."""
    s = invocar("get_regimen", args, fecha=date(2100, 1, 4))
    assert isinstance(s, SalidaError) and s.error == "datos_no_disponibles"
    assert "calculado hasta el" in s.mensaje and "no lo sustituyas" in s.mensaje
    assert "posterior al último dato" in s.traza.detalle


@pytest.mark.resultados
@pytest.mark.skipif(not (_PANELES / "B_D05.parquet").is_file(), reason="falta el panel B_D05 versionado")
@pytest.mark.parametrize("args, fecha", [({}, date(1960, 1, 4)), ({"pista": "B"}, date(1995, 1, 4))])
def test_regimen_antes_de_que_empiece(args: dict, fecha: date) -> None:
    """No dice cuándo empieza: en la fecha de consulta, eso es futuro."""
    s = invocar("get_regimen", args, fecha=fecha)
    assert isinstance(s, SalidaError) and s.error == "datos_no_disponibles"
    assert ("sin 'pista'" in s.mensaje) == bool(args)
    assert not any(a in s.model_dump_json() for a in ("1970", "2010")) and "anterior al inicio" in s.traza.detalle


def test_docstring_de_get_regimen_dice_que_cuentan_sus_numeros() -> None:
    d = json_schema("get_regimen")["description"]
    assert "NO cuentan al principal" in d and "no es una probabilidad" in d
