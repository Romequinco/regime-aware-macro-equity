"""Tool ``get_calendario`` (Fase 2): publicaciones macro y reuniones de bancos centrales, con lo que se sabía en la fecha.

Lee ``<corpus>/datos_agentes/calendario`` (``ingesta.mercados_series.fuentes.calendario``). Cada evento tiene versiones con
su ``conocido_desde``: una fecha programada solo sale si ya estaba anunciada, un cambio de fecha se ve desde que se avisó y
una reunión de urgencia, desde que se anunció. Lo que aún no se había anunciado no se nombra: solo se avisa de que la lista
puede estar incompleta.
"""
from __future__ import annotations

import functools
from datetime import date
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import Field

from herramientas.contrato import Cita, EntradaTool, Modelo, SalidaTool
from herramientas.registro import registrar
from herramientas.series import _fecha, _recortar, _texto, huella_fichero, version_datos
from ingesta.comun import rutas
from ingesta.mercados_series.fuentes import calendario as fuente

FUENTE = "datos_agentes/calendario/calendario.parquet"
SIN_PRUEBA = fuente.MISMO_DIA
Zona = Literal["US", "EA", "UK", "JP"]


def ruta() -> Path:
    return rutas.corpus_dir() / "datos_agentes" / "calendario" / "calendario.parquet"


@functools.lru_cache(maxsize=2)
def _leer(p: str, firma: tuple[int, int]) -> pd.DataFrame:
    d = pd.read_parquet(p)
    for c in ("fecha_evento", "conocido_desde"):
        d[c] = pd.to_datetime(d[c])
    return d


def leer() -> pd.DataFrame:
    p = ruta()
    st = p.stat()                      # FileNotFoundError si no está
    return _leer(str(p), (st.st_mtime_ns, st.st_size))


class EntradaCalendario(EntradaTool):
    zonas: list[Zona] | None = Field(default=None, min_length=1, description="US, EA (zona euro), UK o JP; por defecto, todas. "
                                     "De UK y JP solo hay reuniones del banco central.")
    tipo: Literal["publicacion", "reunion"] | None = Field(default=None, description="'publicacion': datos macro; 'reunion': "
                                                           "decisiones de tipos de Fed, BCE, BoE y BoJ. Por defecto, los dos.")
    dias_adelante: int = Field(default=30, ge=1, le=180, description="Días naturales hacia delante.")
    dias_atras: int = Field(default=14, ge=0, le=120, description="Días naturales hacia atrás.")


class EventoCalendario(Modelo):
    evento: str
    zona: str
    tipo: str
    fecha: date
    hora_local: str | None = Field(description="Hora del lugar que publica; null si no consta.")
    periodo: str | None = Field(description="Mes o trimestre del dato (2013-09; 2013T3-1 es la primera "
                                "estimación del trimestre); null en las reuniones.")
    estado: Literal["programado", "realizado", "extraordinario", "anulado"] = Field(
        description="'extraordinario': comunicado fuera de calendario, no siempre de tipos; 'anulado': no salió ese día. "
                    "Un 'programado' ya pasado está sin confirmar.")
    conocido_desde: date = Field(description="Desde cuándo se sabía esta fecha.")
    fecha_anterior: date | None = Field(default=None, description="Fecha que tenía antes de moverse.")


class SalidaCalendario(SalidaTool):
    encontrado: bool
    proximos: list[EventoCalendario] = Field(default_factory=list, description="El más cercano primero.")
    recientes: list[EventoCalendario] = Field(default_factory=list, description="El más reciente primero; incluye hoy.")


def _evento(r: Any, antes: dict[tuple[str, str], pd.Timestamp]) -> EventoCalendario:
    return EventoCalendario(
        evento=r.nombre, zona=r.zona, tipo=r.tipo, fecha=_fecha(r.fecha_evento), hora_local=_texto(r.hora_local),
        periodo=_texto(r.ocurrencia) if r.tipo == "publicacion" else None, estado=r.estado,
        conocido_desde=_fecha(r.conocido_desde),
        fecha_anterior=_fecha(antes.get((r.evento, r.ocurrencia))))


@registrar("get_calendario", EntradaCalendario, version=version_datos, agentes=("macro", "risk", "portfolio", "cio"))
def get_calendario(entrada: EntradaCalendario, fecha: date) -> SalidaCalendario:
    """Calendario conocido en la fecha de consulta: próximas publicaciones macro (IPC, empleo, PIB, PCE, ventas minoristas,
    producción industrial, paro) de EE. UU. y la zona euro, próximas reuniones de la Fed, el BCE, el Banco de Inglaterra y el
    Banco de Japón, y lo que acaba de pasar.
    Úsala para saber qué dato o decisión puede mover el mercado antes de tomar una decisión, o si un dato ya ha salido.
    No la uses para el valor publicado (get_serie, get_panel_macro) ni para lo que se espera que salga: no hay previsiones.
    Que un evento no aparezca no prueba que no lo haya: de algunos no se sabe cuándo se anunció la fecha."""
    t = leer()
    f = pd.Timestamp(fecha)
    conocido = t[t["conocido_desde"] <= f]
    if entrada.zonas is not None:
        conocido = conocido[conocido["zona"].isin(entrada.zonas)]
    if entrada.tipo is not None:
        conocido = conocido[conocido["tipo"] == entrada.tipo]
    v = fuente.vista_a_fecha(conocido, f)
    comun = {"tool": "get_calendario", "fecha_consulta": fecha}
    cita = Cita(fuente=FUENTE, id=None, fecha_publicacion=_fecha(v["conocido_desde"].max()) if len(v) else None,
                huella=huella_fichero(ruta()))
    en = v[(v["fecha_evento"] > f - pd.Timedelta(days=entrada.dias_atras + 1))
           & (v["fecha_evento"] <= f + pd.Timedelta(days=entrada.dias_adelante))]
    avisos = []
    if len(sin := sorted(set(v.loc[v["metodo_conocido"] == SIN_PRUEBA, "nombre"]) - set(
            v.loc[(v["fecha_evento"] > f) & (v["estado"] == "programado"), "nombre"]))):
        avisos.append("sin próxima fecha conocida, puede faltar en la lista: " + "; ".join(sin))
    if en.empty:
        return SalidaCalendario(**comun, encontrado=False, citas=[cita] if len(v) else [], avisos=[
            *avisos, "ningún evento conocido en esa ventana; no significa que no lo hubiera"])
    # La última fecha distinta que tuvo cada evento antes de la vigente.
    h = conocido.merge(en[["evento", "ocurrencia", "fecha_evento"]].rename(columns={"fecha_evento": "vigente"}),
                       on=["evento", "ocurrencia"])
    h = h[h["fecha_evento"] != h["vigente"]].sort_values("version")
    antes = dict(zip(zip(h["evento"], h["ocurrencia"], strict=True), h["fecha_evento"], strict=True))
    eventos = [_evento(r, antes) for r in en.itertuples()]
    proximos = [e for e in eventos if e.fecha > fecha]
    recientes = [e for e in reversed(eventos) if e.fecha <= fecha]

    def construir(n: int) -> SalidaCalendario:
        recorte = [] if n >= len(eventos) else ["respuesta recortada por tamaño: faltan los eventos más lejanos; baja los días"]
        a = proximos[:n]
        return SalidaCalendario(**comun, encontrado=True, citas=[cita], avisos=recorte + avisos, proximos=a,
                                recientes=recientes[:max(n - len(a), 0)])
    return _recortar(construir, len(eventos))
