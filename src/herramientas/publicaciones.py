"""Búsqueda de publicaciones del Tema 2 para los agentes del TFM."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from pydantic import Field

from herramientas.contrato import Cita, EntradaTool, Modelo, SalidaTool
from herramientas.registro import registrar
from skills_agentes import ModoLectura, buscar_publicaciones as _buscar


class EntradaPublicaciones(EntradaTool):
    consulta: str = Field(min_length=1, max_length=240, description="Palabras del tema, en español o inglés.")
    entidad: str | None = Field(default=None, description="Emisor, por ejemplo BCE, Fed o BoE.")
    carpeta: str | None = Field(default=None, description="Carpeta del original, por ejemplo politica_monetaria.")
    desde: date | None = Field(default=None, description="Día inicial de publicación, incluido.")
    hasta: date | None = Field(default=None, description="Día final de publicación, incluido.")
    lectura: ModoLectura = Field(
        default="ninguna",
        description="ninguna: catálogo. si_falta: prueba TXT con metadatos insuficientes. "
                    "confirmar: busca pasajes en los primeros resultados. Lee hasta tres TXT.",
    )
    limite: int = Field(default=10, ge=1, le=20)


class FichaPublicacion(Modelo):
    documento_id: str | None
    version_id: str | None
    nombre: str | None
    entidad: str | None
    familia: str | None
    dia_publicacion: date | None
    url: str | None
    carpeta: str
    original: str | None
    puntuacion: int
    coincidencias: dict[str, list[str]]
    pasaje: str | None = None
    coincidencias_texto: list[str] = Field(default_factory=list)
    estado_lectura: str | None = None
    aviso_lectura: str | None = None


class SalidaPublicaciones(SalidaTool):
    fichas: list[FichaPublicacion] = Field(default_factory=list)


@registrar("buscar_publicaciones", EntradaPublicaciones, agentes=("macro", "equity", "risk", "portfolio", "cio"))
def buscar_publicaciones(entrada: EntradaPublicaciones, fecha: date) -> SalidaPublicaciones:
    """Busca documentos de bancos centrales y riesgo por título, carpeta y emisor, con lectura opcional de pasajes."""
    corte = datetime.combine(fecha, time(16, 30), tzinfo=ZoneInfo("America/New_York"))
    salida = {"tool": "buscar_publicaciones", "fecha_consulta": fecha}
    try:
        resultados = _buscar(
            entrada.consulta, entidad=entrada.entidad, carpeta=entrada.carpeta,
            desde=entrada.desde.isoformat() if entrada.desde is not None else None,
            hasta=entrada.hasta.isoformat() if entrada.hasta is not None else None,
            corte_utc=corte.isoformat(), lectura=entrada.lectura, limite=entrada.limite,
        )
    except (OSError, RuntimeError, ValueError) as error:
        return SalidaPublicaciones(**salida, avisos=[str(error)])

    fichas = [FichaPublicacion.model_validate(resultado) for resultado in resultados]
    citas = [Cita(fuente=ficha.original or ficha.nombre or "Catálogo documental S3",
                  id=ficha.version_id, fecha_publicacion=ficha.dia_publicacion,
                  url=ficha.url, fragmento=ficha.pasaje) for ficha in fichas]
    return SalidaPublicaciones(**salida, fichas=fichas, citas=citas)
