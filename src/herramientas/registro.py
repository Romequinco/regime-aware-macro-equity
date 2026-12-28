"""Catálogo de tools: registro, JSON schema para el LLM e invocación con fecha impuesta.

Uso::

    @registrar("get_regimen", EntradaRegimen, agentes=("macro", "risk", "portfolio"))
    def _regimen(entrada: EntradaRegimen, fecha: date) -> SalidaRegimen: ...

    esquema = json_schema("get_regimen")          # lo que ve el LLM (sin fecha)
    salida = invocar("get_regimen", {"pista": "B"}, fecha=date(2020, 3, 16))
    salida.model_dump_json()                      # lo que se pasa al LLM (sin la traza)
    salida.traza.model_dump()                     # lo que se guarda para auditoría

El docstring entero de la función es la descripción que ve el LLM. ``invocar`` no lanza por un error del LLM
(tool inexistente, argumentos que no validan), ni porque falten los datos locales (``FileNotFoundError``), ni por un
fallo que la tool ya prevé (``ConsultaFallida``): devuelve ``SalidaError``. Cualquier otro error es un fallo del código y
se propaga.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import ValidationError

from herramientas.contrato import ConsultaFallida, EntradaTool, SalidaError, SalidaTool, Traza


@dataclass(frozen=True)
class Tool:
    nombre: str
    entrada: type[EntradaTool]
    funcion: Callable[[EntradaTool, date], SalidaTool]
    agentes: tuple[str, ...]
    descripcion: str
    version: Callable[[], dict[str, Any] | None] | None = None


_CATALOGO: dict[str, Tool] = {}


def registrar(nombre: str, entrada: type[EntradaTool], *, agentes: tuple[str, ...] = (),
              version: Callable[[], dict[str, Any] | None] | None = None):
    """Decorador: añade la función al catálogo con su modelo de entrada.

    ``version``: función opcional que da la versión de los datos que lee la tool; solo va a la traza.
    """
    if "fecha" in entrada.model_fields:
        raise ValueError(f"{nombre}: la fecha la pone el sistema; no puede ser un argumento del LLM")

    def decorar(funcion: Callable[[EntradaTool, date], SalidaTool]):
        if nombre in _CATALOGO:
            raise ValueError(f"tool repetida: {nombre}")
        descripcion = " ".join((funcion.__doc__ or "").split())
        _CATALOGO[nombre] = Tool(nombre, entrada, funcion, tuple(agentes), descripcion, version)
        return funcion

    return decorar


def catalogo(agente: str | None = None) -> list[Tool]:
    """Tools registradas (todas, o las de un agente), por nombre."""
    return sorted((t for t in _CATALOGO.values() if agente is None or agente in t.agentes),
                  key=lambda t: t.nombre)


def json_schema(nombre: str) -> dict[str, Any]:
    """Esquema de la tool tal como lo ve el LLM: nombre, descripción y parámetros (sin fecha)."""
    t = _CATALOGO[nombre]
    return {"name": t.nombre, "description": t.descripcion, "parameters": t.entrada.model_json_schema()}


def _explicar(e: dict[str, Any], entrada: type[EntradaTool]) -> str:
    """Un error de pydantic en una frase que el LLM puede corregir."""
    campo = ".".join(str(x) for x in e["loc"])
    tipo, ctx = e["type"], e.get("ctx") or {}
    if tipo == "extra_forbidden":
        if campo == "fecha":
            return "'fecha' no es un argumento: la fecha de consulta la pone el sistema"
        return f"{campo!r} no existe; argumentos válidos: {', '.join(entrada.model_fields)}"
    motivo = {
        "missing": "falta y es obligatorio",
        "literal_error": f"valores válidos: {str(ctx.get('expected')).replace(' or ', ' o ')}",
        "greater_than_equal": f"mínimo {ctx.get('ge')}",
        "less_than_equal": f"máximo {ctx.get('le')}",
        "too_long": f"máximo {ctx.get('max_length')} elementos por llamada; reparte el resto en otras llamadas",
        "too_short": f"mínimo {ctx.get('min_length')} elementos",
        "string_too_short": "no puede estar vacío",
        "list_type": "tiene que ser una lista",
        "string_type": "tiene que ser un texto",
    }.get(tipo)
    if motivo is None and tipo.startswith("date"):
        motivo = "tiene que ser una fecha AAAA-MM-DD"
    if motivo is None and tipo == "value_error":
        motivo = str(ctx.get("error"))
    return f"{campo!r}: {motivo or e['msg']}" if campo else str(motivo or e["msg"])


def _traza(argumentos: Any, version: dict[str, Any] | None = None, salida: SalidaTool | None = None,
           detalle: str | None = None) -> Traza:
    return Traza(argumentos=argumentos, version_datos=version, detalle=detalle,
                 huellas={c.fuente: c.huella for c in salida.citas if c.huella} if salida else {})


def invocar(nombre: str, argumentos: dict[str, Any], *, fecha: date) -> SalidaTool:
    """Valida los argumentos del LLM e invoca la tool con la ``fecha`` que fija el sistema (ver el módulo)."""
    comun = {"tool": str(nombre), "fecha_consulta": fecha}
    t = _CATALOGO.get(nombre)
    if t is None:
        return SalidaError(**comun, error="tool_desconocida", traza=_traza(argumentos),
                           mensaje=f"No existe la tool {nombre!r}. Tools: {', '.join(sorted(_CATALOGO))}.")
    try:
        entrada = t.entrada.model_validate(argumentos)
    except ValidationError as e:
        motivos = "; ".join(_explicar(x, t.entrada) for x in e.errors())
        return SalidaError(**comun, error="entrada_no_valida", traza=_traza(argumentos),
                           mensaje=f"Argumentos no válidos. {motivos}. Corrígelo y vuelve a llamar.")
    version = t.version() if t.version else None
    try:
        salida = t.funcion(entrada, fecha)
    except ConsultaFallida as e:
        return SalidaError(**comun, error=e.error, mensaje=e.mensaje, traza=_traza(argumentos, version, detalle=e.detalle))
    except FileNotFoundError as e:   # el detalle (rutas, órdenes) es para quien opera el sistema, no para el LLM
        return SalidaError(**comun, error="datos_no_disponibles", traza=_traza(argumentos, version, detalle=str(e)),
                           mensaje="Faltan los datos locales que lee esta tool. No significa que el dato no exista. "
                                   "No lo reintentes ni lo sustituyas: di que no has podido consultarlo.")
    return salida.model_copy(update={"traza": _traza(argumentos, version, salida)})
