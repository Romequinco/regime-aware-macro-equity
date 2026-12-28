"""Tipos comunes de las tools que consumen los agentes (ADR-012).

Toda tool recibe una ``EntradaTool`` (lo que elige el LLM) y la ``fecha`` de la decisión (la pone el
sistema, nunca el LLM: así ninguna tool puede mirar el futuro) y devuelve una ``SalidaTool`` con sus
citas. Los modelos prohíben campos extra para que un error de esquema falle en vez de colarse.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Modelo(BaseModel):
    """Base de todos los modelos del contrato: sin campos extra y valores inmutables."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Cita(Modelo):
    """De dónde sale un dato: lo que el memo final cita."""

    fuente: str = Field(description="Fichero, serie o documento de origen.")
    id: str | None = Field(default=None, description="Identificador del dato en el origen (serie, ticker, versión...).")
    fecha_publicacion: date | None = Field(default=None, description="Última fecha visible del dato.")
    url: str | None = None
    fragmento: str | None = None
    huella: str | None = Field(default=None, exclude=True, description="sha256 del fichero. No se serializa: cambia "
                               "al añadir datos posteriores a la consulta. ``invocar`` la pasa a la traza.")


class Traza(Modelo):
    """Para auditar y reproducir una llamada. No la ve el LLM: puede hablar de datos posteriores a la consulta."""

    argumentos: Any
    version_datos: dict[str, Any] | None = Field(default=None, description="Versión local de los datos, si se conoce.")
    huellas: dict[str, str] = Field(default_factory=dict, description="sha256 de cada fichero leído, por fuente.")
    detalle: str | None = Field(default=None, description="Texto técnico de un error.")


class EntradaTool(Modelo):
    """Argumentos que elige el LLM. Nunca incluye la fecha de la decisión."""


class SalidaTool(Modelo):
    """Respuesta común: qué tool, a qué fecha se consultó y con qué citas."""

    tool: str
    fecha_consulta: date
    citas: list[Cita] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)
    traza: Traza | None = Field(default=None, exclude=True, repr=False)


class SalidaError(SalidaTool):
    """La llamada no se pudo hacer; ``mensaje`` dice al LLM qué corregir. No es lo mismo que «no hay dato»."""

    error: Literal["entrada_no_valida", "tool_desconocida", "datos_no_disponibles"]
    mensaje: str


class ConsultaFallida(Exception):
    """La lanza una tool ante un fallo previsto; ``invocar`` la convierte en ``SalidaError``.

    ``mensaje`` lo lee el LLM: sin rutas ni datos posteriores a la consulta. ``detalle`` solo va a la traza.
    """

    def __init__(self, mensaje: str, *, error: Literal["entrada_no_valida", "datos_no_disponibles"] = "datos_no_disponibles",
                 detalle: str | None = None) -> None:
        super().__init__(mensaje)
        self.mensaje, self.error, self.detalle = mensaje, error, detalle
