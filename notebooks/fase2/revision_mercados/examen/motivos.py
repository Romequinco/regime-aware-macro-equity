"""Motivos del semáforo con código, y la clase «ámbar conocido» (PRUEBA).

Cada medida (genérica o de familia) devuelve sus motivos como ``Motivo(codigo, gravedad, texto)``. El semáforo de una
serie en una ventana sale de ellos:

- 🔴 **rojo**: algún motivo rojo que no está declarado (los de look-ahead de FECHA solo se rebajan si la referencia
  externa demuestra que no hay fuga: encuestas y previsiones que se publican durante su periodo);
- 🟠 **ámbar**: algún motivo ámbar NUEVO (no declarado en L1–L17 ni en la lista curada);
- 🟡 **ámbar conocido**: todos los motivos están ya declarados (limitación L1–L17, aviso o nota de la lista curada,
  hueco declarado). Se ve en la tabla, pero NO cuenta como hallazgo;
- 🟢 **verde**: ningún motivo;
- ⚪ **pendiente**: la serie no se ha podido examinar sin el corpus (licencia, fuente bloqueada o sin API abierta).

Los picos de la COVID (2020-03 → 2020-12) y los ya revisados (``picos_revisados``) no generan motivo.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

ICONO = {"verde": "🟢 verde", "ámbar conocido": "🟡 ámbar conocido", "ámbar": "🟠 ámbar", "rojo": "🔴 rojo",
         "pendiente": "⚪ pendiente"}
ORDEN_COLOR = {"rojo": 0, "ámbar": 1, "ámbar conocido": 2, "verde": 3, "pendiente": 4}

#: códigos (prefijo LA_ = look-ahead de fecha: solo se rebaja a «conocido» si la referencia externa lo respalda)
CODIGOS = {
    # genéricos
    "LA_INVARIANTE": "un invariante del TimeGate falla (get_serie, solo crece, corte, disponible_utc)",
    "LA_FIN_PERIODO": "filas visibles antes de que acabe su periodo",
    "HUECOS": "huecos de calendario en la vista al corte",
    "NULOS": "nulos en la vista al corte",
    "PICO_AISLADO": "salto extremo que se deshace en el periodo siguiente (posible error de dato)",
    "EDICION_RARA": "una edición revisa la historia y casi no se parece a la anterior (¿desplazada o en otra escala?)",
    "NOTA_FUGA": "filas con la nota «posible fuga de revisiones» (valor de hoy con fecha antigua)",
    "NOTA_NO_MEDIBLE": "filas con fecha por regla, no medida («fecha no medible»)",
    "ESTANCADA": "la serie no trae periodos nuevos desde hace mucho (parada o retrasada)",
    # de familia (referencia externa)
    "LA_REF_ANTES": "periodos visibles antes de lo que respalda la referencia de fechas (fuga de fecha)",
    "FUGA_VALOR": "valor de hoy servido con fecha antigua, medido contra una referencia con vintages",
    "ANTERIOR_REF": "periodos anteriores a la primera vintage de la referencia con el valor ya revisado",
    "CAMBIO_BASE": "cambio de base entre vintages sin marcar",
    "PRUDENCIA": "exceso de prudencia: la fecha va muy por detrás de la publicación real",
    "REF_NO_MEDIBLE": "la referencia no permite medir la fecha (sin vintages, sin calendario oficial)",
    "REF_VIEJA": "la referencia se bajó antes que parte de lo publicado: esos valores quedan sin juzgar",
    "CATALOGO": "metadato del catálogo de los agentes erróneo",
    "DISTINTO_REF": "los valores no coinciden con la fuente oficial o con un segundo camino",
    "SALTO_REAL": "precio: salto de más del 50 % sin split que el curado deja como real",
    "DIVIDENDO": "precio: dividendos anormalmente altos (¿unidad o divisa?)",
    "UCITS": "precio: réplica UCITS con historia recortada o poco parecida",
    "SUPERVIVENCIA": "precio: cobertura parcial como miembro del S&P 500",
    "OTRO": "otro motivo",
}


@dataclass
class Motivo:
    codigo: str
    gravedad: str          # "rojo" | "ámbar"
    texto: str
    conocido: bool = False
    limitacion: str = ""   # L1…L17, «lista curada», «hueco declarado»…

    def es_fecha(self) -> bool:
        return self.codigo.startswith("LA_")


def a_filas(serie: str, ventana: str, motivos: list[Motivo]) -> list[dict]:
    return [{"serie": serie, "ventana": ventana} | asdict(m) for m in motivos]


def color(motivos: list[Motivo]) -> str:
    """Color de una serie en una ventana a partir de sus motivos ya clasificados (``conocido``)."""
    if any(m.gravedad == "rojo" and not m.conocido for m in motivos):
        return "rojo"
    if any(not m.conocido for m in motivos):
        return "ámbar"
    if motivos:
        return "ámbar conocido"
    return "verde"


def texto(motivos: list[Motivo], solo_nuevos: bool = False) -> str:
    ms = [m for m in motivos if not (solo_nuevos and m.conocido)]
    return " | ".join(f"{m.codigo}: {m.texto}" + (f" [{m.limitacion}]" if m.conocido else "") for m in ms)


def tabla(filas: list[dict]) -> pd.DataFrame:
    cols = ["serie", "ventana", "codigo", "gravedad", "texto", "conocido", "limitacion"]
    return pd.DataFrame(filas, columns=cols)
