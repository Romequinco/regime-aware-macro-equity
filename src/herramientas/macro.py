"""Tools numéricas de macro (Tema 1): panel por zona, curva de tipos, condiciones financieras, volatilidad y divisas.

Las cuentas las hace la tool, no el LLM. Todo se lee de la base curada con ``ingesta.mercados_series.tools.get_serie``
(TimeGate, alias y avisos incluidos); las divisas, con ``ingesta.mercados_series.divisas``. Los cálculos libres sobre
series (revisiones, transformaciones, episodios parecidos) están en :mod:`herramientas.macro_calculo`.

Reglas comunes
--------------
- **Qué series**: solo las de las tablas ``PANEL``, ``CURVAS``, ``CONDICIONES``, ``VOLATILIDAD`` y ``DIVISAS``. Un test
  comprueba que todas están en el catálogo de agentes.
- **Medida**: ``nivel`` (tal cual), ``interanual`` (% frente al mismo periodo del año anterior) o ``cambio`` (frente al
  periodo anterior). Se calcula dentro de la foto visible en la fecha: numerador y denominador, de la misma foto.
- **Percentil**: % de la historia visible en la fecha con valor <= el último (100 = máximo). ``None`` con menos de
  ``MIN_PERCENTIL`` observaciones.
- **Dato viejo**: si el último dato visible tiene más de ``MAX_EDAD`` días (según su frecuencia) no se da por actual: se
  prueba la serie alternativa de la tabla y, si no la hay, va a ``faltan``.
- **Lo que falta** se nombra por concepto, nunca por el id: no se revela que una serie existirá.
- **Avisos**: las notas de calidad de cada serie, abreviadas (``MAX_NOTA`` caracteres) y agrupadas. El texto entero lo da
  ``get_serie``. Si la respuesta no cabe en ``TOPE_CARACTERES``, se quitan notas del final y se dice cuántas.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from threading import Lock
from typing import Literal, TypeVar

import numpy as np
import pandas as pd
from pydantic import Field, model_validator

from herramientas.contrato import Cita, EntradaTool, Modelo, SalidaTool
from herramientas.registro import registrar
from herramientas.series import (
    _cita_series,
    _dias,
    _fecha,
    _ficha_catalogo,
    _firma,
    _real,
    _recortar,
    _redondear,
    _texto,
    version_datos,
)
from ingesta.mercados_series import almacen, divisas, timegate
from ingesta.mercados_series import tools as _tools

MIN_PERCENTIL = 24
# Antigüedad máxima (días entre el periodo del último dato y la consulta) para darlo por actual, por frecuencia.
MAX_EDAD = {"diaria": 21, "semanal": 45, "mensual": 180, "trimestral": 330, "anual": 1000}
MAX_NOTA = 170   # caracteres de cada nota de calidad
# Series que solo traen los días en que cambia el tipo: el valor sigue en vigor hasta el siguiente cambio.
ESCALONES = ("ecb:DFR", "ecb:MRO")

Medida = Literal["nivel", "interanual", "cambio"]


# --- Lectura ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Visible:
    """Una serie tal como se veía en la fecha. ``datos``: solo filas con valor (``fecha_referencia``,
    ``fecha_publicacion``, ``valor``), en orden. No se modifica nunca (va en caché)."""

    id: str
    nombre: str | None
    unidad: str | None
    frecuencia: str
    divisa: str | None
    datos: pd.DataFrame
    avisos: tuple[str, ...]

    @property
    def ultima_publicacion(self) -> date | None:
        return _fecha(self.datos["fecha_publicacion"].max())


_CACHE: dict[tuple, Visible | None] = {}
_CERROJO = Lock()
_MAX_CACHE = 64
HILOS = 3   # lecturas a la vez
COLUMNAS = ["fecha_referencia", "fecha_publicacion", "valor"]


def frecuencia_de(id: str, referencias: pd.Series) -> str:
    """Frecuencia del catálogo; si no consta, por la separación mediana entre periodos."""
    declarada = _texto(_ficha_catalogo(id).get("frecuencia"))
    if declarada in MAX_EDAD:
        return declarada
    paso = float(np.median(np.diff(referencias.to_numpy("datetime64[D]")).astype(int))) if len(referencias) > 1 else 1.0
    return next((f for f, d in (("diaria", 4), ("semanal", 10), ("mensual", 45), ("trimestral", 130)) if paso <= d),
                "anual")


def leer(id: str, fecha: date) -> Visible | None:
    """``get_serie`` de la base curada en ``fecha``, en caché mientras no cambie el fichero. ``None`` si no hay nada
    publicado (no se distingue una serie desconocida de una futura)."""
    ruta = almacen.ruta_series(curada=True)
    clave = (id, fecha, str(ruta), _firma(ruta), _firma(almacen.ruta_alias()))
    with _CERROJO:
        if clave in _CACHE:
            return _CACHE[clave]
    leida = _leer(id, fecha)   # fuera del cerrojo: varias series a la vez
    with _CERROJO:
        while len(_CACHE) >= _MAX_CACHE:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[clave] = leida
    return leida


def precargar(ids: Iterable[str], fecha: date) -> None:
    """Lee ``ids`` a la vez y los deja en la caché (los índices re-estimados tienen un millón de filas cada uno)."""
    _tools.precargar_catalogos()   # si no, cada hilo leería los mismos YAML a la vez
    with ThreadPoolExecutor(HILOS) as hilos:
        list(hilos.map(lambda i: leer(i, fecha), ids))


def _leer(id: str, fecha: date) -> Visible | None:
    from ingesta.mercados_series.catalogo_agentes import sin_base_futura   # perezoso, como en series.py

    try:
        r = _tools.get_serie(id, fecha)
    except KeyError:
        return None
    datos = r.datos.loc[r.datos["valor"].notna(), COLUMNAS].reset_index(drop=True)
    if datos.empty:
        return None
    return Visible(id=r.serie, nombre=sin_base_futura(_texto(_ficha_catalogo(r.serie).get("nombre")), fecha),
                   unidad=sin_base_futura(r.unidad, fecha), frecuencia=frecuencia_de(r.serie, datos["fecha_referencia"]),
                   divisa=r.divisa, datos=datos, avisos=tuple(r.avisos))


def en_vigor(datos: pd.DataFrame, fecha: date) -> pd.DataFrame:
    """Una serie de ``ESCALONES`` día a día: cada día, el tipo en vigor (hasta ``fecha``)."""
    dias = pd.DataFrame({"dia": pd.date_range(datos["fecha_referencia"].iloc[0], pd.Timestamp(fecha), freq="D")})
    dias["dia"] = dias["dia"].astype(datos["fecha_referencia"].dtype)
    out = pd.merge_asof(dias, datos, left_on="dia", right_on="fecha_referencia")
    return out.assign(fecha_referencia=out["dia"])[COLUMNAS]


# --- Cálculo ------------------------------------------------------------------------------------
def hace_meses(datos: pd.DataFrame, meses: int) -> pd.DataFrame:
    """Para cada fila, la observación de hace ``meses`` (``valor`` y ``fecha_publicacion``; nulos si no la hay).

    Con periodos de día 1 (mensual, trimestral, anual), exactamente ese periodo: si falta, no se sustituye por el anterior.
    En diarias y semanales, la última observación de los 10 días anteriores a esa fecha (festivos).
    """
    ref = datos["fecha_referencia"]
    exacta = bool((ref.dt.day == 1).all())
    objetivo = pd.DataFrame({"objetivo": (ref - pd.DateOffset(months=meses)).astype(ref.dtype)})
    out = pd.merge_asof(objetivo, datos, left_on="objetivo", right_on="fecha_referencia",
                        tolerance=pd.Timedelta(days=0 if exacta else 10))
    return out[COLUMNAS].set_axis(datos.index)


def _con_base(datos: pd.DataFrame, base: pd.DataFrame, porcentaje: bool) -> pd.DataFrame:
    """Cambio de ``datos`` frente a ``base`` (mismas filas); la publicación es la más tardía de las dos."""
    v, b = datos["valor"], base["valor"]
    cambio = 100.0 * (v / b.where(b > 0) - 1.0) if porcentaje else v - b
    pub = datos["fecha_publicacion"].where(~(base["fecha_publicacion"] > datos["fecha_publicacion"]),
                                           base["fecha_publicacion"])
    out = pd.DataFrame({"fecha_referencia": datos["fecha_referencia"], "fecha_publicacion": pub, "valor": cambio})
    return out[np.isfinite(out["valor"])].reset_index(drop=True)


def transformar(datos: pd.DataFrame, medida: Medida) -> pd.DataFrame:
    if medida == "nivel":
        return datos
    if medida == "interanual":
        return _con_base(datos, hace_meses(datos, 12), porcentaje=True)
    return _con_base(datos, datos.shift(1), porcentaje=False)


def percentil(valores: pd.Series, ultimo: float) -> float | None:
    if len(valores) < MIN_PERCENTIL:
        return None
    return _redondear(100.0 * float((valores <= ultimo).mean()), 4)


def edad(datos: pd.DataFrame, fecha: date) -> int:
    return (fecha - _fecha(datos["fecha_referencia"].iloc[-1])).days


# --- Avisos y tamaño ----------------------------------------------------------------------------
def abreviar(texto: str, tope: int = MAX_NOTA) -> str:
    return texto if len(texto) <= tope else texto[:tope].rsplit(" ", 1)[0].rstrip(",;:(") + "…"


def notas(series: Sequence[Visible]) -> list[str]:
    """Notas de calidad de ``series``, abreviadas; las iguales (salvo el recuento de periodos), juntas."""
    grupos: dict[str, list[tuple[str, str]]] = {}
    for s in {s.id: s for s in series}.values():
        for aviso in s.avisos:
            texto = aviso.removeprefix(f"{s.id}: ")
            clave = abreviar(re.sub(r"\b\d+ periodos", "N periodos", texto))
            grupos.setdefault(clave, []).append((s.id, abreviar(texto)))
    return [f"{', '.join(i for i, _ in g)}: {g[0][1] if len(g) == 1 else clave}" for clave, g in grupos.items()]


Salida = TypeVar("Salida", bound=SalidaTool)


def ajustar(construir: Callable[[list[str]], Salida], fijos: list[str], calidad: list[str]) -> Salida:
    """``construir(avisos)`` con los avisos ``fijos`` y las notas de ``calidad`` que quepan."""
    def con(n: int) -> Salida:
        quitadas = [] if n == len(calidad) else [
            f"{len(calidad) - n} notas de calidad omitidas por tamaño: pide la serie con get_serie para verlas."]
        return construir(fijos + calidad[:n] + quitadas)
    return _recortar(con, len(calidad))


def citas_de(series: Sequence[Visible]) -> list[Cita]:
    return [_cita_series(s.id, s.ultima_publicacion) for s in {s.id: s for s in series}.values()]


# --- Indicadores (panel, condiciones y volatilidad) ----------------------------------------------
@dataclass(frozen=True)
class Def:
    """Un hueco de una tabla: concepto y series candidatas (id, medida), por orden de preferencia."""

    bloque: str
    concepto: str
    candidatas: tuple[tuple[str, Medida], ...]


class Indicador(Modelo):
    id: str
    bloque: str
    concepto: str
    nombre: str | None
    frecuencia: str
    unidad: str | None = Field(description="Unidad de todos los valores de esta ficha.")
    valor: float = Field(description="Último dato visible.")
    fecha_referencia: date = Field(description="Periodo del último dato.")
    fecha_publicacion: date
    dias_desde_publicacion: int
    valor_anterior: float | None = Field(description="Dato del periodo anterior.")
    valor_hace_un_anio: float | None
    percentil_historico: float | None = Field(description="% de la historia visible <= último (100 = máximo).")
    historia_desde: date


class IndicadorMercado(Indicador):
    valor_hace_un_mes: float | None
    valor_hace_tres_meses: float | None


UNIDAD_MEDIDA = {"interanual": "% interanual", "cambio": "{u}, cambio frente al periodo anterior"}


def _indicador(d: Def, s: Visible, medida: Medida, fecha: date, mercado: bool) -> Indicador | None:
    datos = transformar(s.datos, medida)
    if datos.empty:
        return None
    escalon = s.id in ESCALONES
    diaria = en_vigor(datos, fecha) if escalon else datos
    ult, valor = datos.iloc[-1], float(datos["valor"].iloc[-1])

    def antes(meses: int) -> float | None:
        cola = diaria[diaria["fecha_referencia"] >= diaria["fecha_referencia"].iloc[-1] - pd.DateOffset(months=meses + 2)]
        return _redondear(_real(hace_meses(cola, meses)["valor"].iloc[-1]))

    unidad = UNIDAD_MEDIDA[medida].format(u=s.unidad) if medida != "nivel" else s.unidad
    extra = {"valor_hace_un_mes": antes(1), "valor_hace_tres_meses": antes(3)} if mercado else {}
    return (IndicadorMercado if mercado else Indicador)(
        id=s.id, bloque=d.bloque, concepto=d.concepto, nombre=s.nombre, frecuencia=s.frecuencia, unidad=unidad,
        valor=_redondear(valor), fecha_referencia=_fecha(ult["fecha_referencia"]),
        fecha_publicacion=_fecha(ult["fecha_publicacion"]),
        dias_desde_publicacion=_dias(fecha, _fecha(ult["fecha_publicacion"])),
        valor_anterior=_redondear(_real(datos["valor"].iloc[-2])) if len(datos) > 1 else None,
        valor_hace_un_anio=antes(12), percentil_historico=percentil(diaria["valor"], valor),
        historia_desde=_fecha(datos["fecha_referencia"].iloc[0]), **extra)


def resolver(tabla: Sequence[Def], fecha: date, mercado: bool = False) -> tuple[list, list[Visible], list[str], list[str]]:
    """``(indicadores, series usadas, faltan, avisos)`` de una tabla: por concepto, la primera candidata con dato
    reciente visible."""
    precargar([d.candidatas[0][0] for d in tabla], fecha)
    fichas, usadas, faltan, avisos = [], [], [], []
    for d in tabla:
        viejos = []
        for id_, medida in d.candidatas:
            s = leer(id_, fecha)
            if s is None:
                continue
            if s.id not in ESCALONES and edad(s.datos, fecha) > MAX_EDAD[s.frecuencia]:
                viejos.append(_fecha(s.datos["fecha_referencia"].iloc[-1]))
                continue
            ficha = _indicador(d, s, medida, fecha, mercado)
            if ficha is None:
                continue
            fichas.append(ficha)
            usadas.append(s)
            if s.frecuencia == "anual":
                avisos.append(f"{s.id}: dato anual; no recoge los últimos meses")
            if s.id in ESCALONES:
                avisos.append(f"{s.id}: tipo en vigor; su fecha es la del último cambio, no un dato atrasado")
            break
        else:
            motivo = f"último dato visible de {max(viejos)}, demasiado antiguo" if viejos else "sin dato visible en la fecha"
            faltan.append(f"{d.bloque}, {d.concepto}: {motivo}")
    return fichas, usadas, faltan, avisos


# --- get_panel_macro ----------------------------------------------------------------------------
Zona = Literal["US", "EA", "GB", "JP", "CA", "CN", "DE", "FR", "IT", "AU", "EM", "WLD"]
BLOQUES = ("inflacion", "empleo", "actividad", "tipos")


def _pais(oecd: str, wb: str, *tipos: Def) -> tuple[Def, ...]:
    """País con IPC, paro y CLI de la OCDE y el Banco Mundial (anual) de reserva y para el PIB."""
    return (Def("inflacion", "IPC general", ((f"oecd:CP.{oecd}", "interanual"), (f"wb:{wb}.FP.CPI.TOTL.ZG", "nivel"))),
            Def("empleo", "tasa de paro", ((f"oecd:UNEMP.{oecd}", "nivel"), (f"wb:{wb}.SL.UEM.TOTL.ZS", "nivel"))),
            Def("actividad", "indicador adelantado", ((f"oecd:LI_AA.{oecd}", "nivel"),)),
            Def("actividad", "PIB real (anual)", ((f"wb:{wb}.NY.GDP.MKTP.KD.ZG", "nivel"),)), *tipos)


def _anual(wb: str) -> tuple[Def, ...]:
    return (Def("inflacion", "IPC general (anual)", ((f"wb:{wb}.FP.CPI.TOTL.ZG", "nivel"),)),
            Def("empleo", "tasa de paro (anual)", ((f"wb:{wb}.SL.UEM.TOTL.ZS", "nivel"),)),
            Def("actividad", "PIB real (anual)", ((f"wb:{wb}.NY.GDP.MKTP.KD.ZG", "nivel"),)))


def _tipo(concepto: str, id: str) -> Def:
    return Def("tipos", concepto, ((id, "nivel"),))


_BCE = _tipo("tipo oficial del BCE (facilidad de depósito)", "ecb:DFR")
PANEL: dict[str, tuple[Def, ...]] = {
    "US": (
        Def("inflacion", "IPC general", (("fred:CPIAUCSL", "interanual"),)),
        Def("inflacion", "IPC subyacente", (("fred:CPILFESL", "interanual"),)),
        Def("inflacion", "PCE subyacente", (("fred:PCEPILFE", "interanual"),)),
        Def("inflacion", "inflación esperada a 5 años dentro de 5", (("fred:T5YIFR", "nivel"),)),
        Def("empleo", "tasa de paro", (("fred:UNRATE", "nivel"),)),
        Def("empleo", "empleo no agrícola", (("fred:PAYEMS", "cambio"),)),
        Def("empleo", "peticiones semanales de subsidio de paro", (("fred:ICSA", "nivel"),)),
        Def("empleo", "salario medio por hora", (("fred:CES0500000003", "interanual"), ("fred:AHETPI", "interanual"))),
        Def("actividad", "PIB real", (("fred:GDPC1", "interanual"),)),
        Def("actividad", "producción industrial", (("fred:INDPRO", "interanual"),)),
        Def("actividad", "ventas minoristas", (("fred:RSAFS", "interanual"),)),
        Def("actividad", "confianza del consumidor", (("fred:UMCSENT", "nivel"),)),
        Def("actividad", "índice de actividad nacional (media de 3 meses)", (("fred:CFNAIMA3", "nivel"),)),
        _tipo("tipo efectivo de los fondos federales", "fred:DFF"),
        _tipo("bono a 10 años", "fred:DGS10"),
        _tipo("bono a 10 años, tipo real", "fred:DFII10")),
    "EA": (
        Def("inflacion", "IPC armonizado general",
            (("ecbrtd:M.S0.N.P_C_OV.A", "nivel"), ("wb:EMU.FP.CPI.TOTL.ZG", "nivel"))),
        Def("empleo", "tasa de paro", (("ecbrtd:M.S0.S.L_UNETO.F", "nivel"), ("wb:EMU.SL.UEM.TOTL.ZS", "nivel"))),
        Def("actividad", "PIB real", (("deriv:PIB_EA_VINTAGES", "nivel"), ("wb:EMU.NY.GDP.MKTP.KD.ZG", "nivel"))),
        Def("actividad", "indicador adelantado (cuatro grandes economías europeas)", (("oecd:LI_AA.G4E", "nivel"),)),
        _BCE,
        _tipo("tipo interbancario a un día", "ecb:ESTR"),
        _tipo("bono a 10 años (emisores AAA)", "ecb:YC.AAA.10Y")),
    "GB": _pais("GBR", "GBR", _tipo("tipo oficial", "bis:WS_CBPOL.M.GB"), _tipo("bono a 10 años", "boe:NOM.10Y")),
    "JP": _pais("JPN", "JPN", _tipo("tipo a un día", "boj:FM01.STRDCLUCON"), _tipo("bono a 10 años", "mof:JGB.10Y")),
    "CA": _pais("CAN", "CAN", Def("tipos", "tipo oficial", (("boc:V39079", "nivel"), ("bis:WS_CBPOL.M.CA", "nivel"))),
                _tipo("bono a 10 años", "boc:BD.CDN.10YR.DQ.YLD")),
    "CN": (Def("inflacion", "IPC general", (("oecd:CP.CHN", "interanual"), ("wb:CHN.FP.CPI.TOTL.ZG", "nivel"))),
           Def("empleo", "tasa de paro (anual)", (("wb:CHN.SL.UEM.TOTL.ZS", "nivel"),)),
           Def("actividad", "indicador adelantado", (("oecd:LI_AA.CHN", "nivel"),)),
           Def("actividad", "PIB real (anual)", (("wb:CHN.NY.GDP.MKTP.KD.ZG", "nivel"),)),
           _tipo("tipo oficial", "bis:WS_CBPOL.M.CN")),
    "DE": _pais("DEU", "DEU", _BCE, _tipo("bono a 10 años", "bbk:BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A")),
    "FR": _pais("FRA", "FRA", _BCE),
    "IT": _pais("ITA", "ITA", _BCE),
    "AU": (_tipo("tipo oficial", "rba:FIRMMCRTD"), _tipo("bono a 10 años", "rba:FCMYGBAG10D")),
    "EM": _anual("LMY"),
    "WLD": _anual("WLD"),
}
_HUECO_PAIS = "no hay inflación subyacente, salarios, producción industrial ni PIB trimestral de esta zona"
HUECOS: dict[str, tuple[str, ...]] = {
    "US": ("no hay encuestas PMI ni ISM",),
    "EA": ("no hay inflación subyacente, salarios ni producción industrial de la zona euro",),
    "GB": (_HUECO_PAIS,), "JP": (_HUECO_PAIS,), "CA": (_HUECO_PAIS,), "DE": (_HUECO_PAIS,),
    "FR": (_HUECO_PAIS, "no hay bono a 10 años de Francia"), "IT": (_HUECO_PAIS, "no hay bono a 10 años de Italia"),
    "CN": ("no hay paro mensual, producción industrial, PIB trimestral ni bonos de China",),
    "AU": ("de Australia solo hay tipos de interés: no hay inflación, empleo ni actividad",),
    "EM": ("de los emergentes solo hay tres series anuales; no hay tipos de interés",),
    "WLD": ("del mundo solo hay tres series anuales; no hay tipos de interés",),
}

AVISO_DESESTACIONALIZADO = ("las variaciones interanuales salen de series desestacionalizadas: pueden diferir una o dos décimas de "
                            "la cifra oficial de titular")


class EntradaPanel(EntradaTool):
    zona: Zona = Field(description="US, EA (zona euro), GB, JP, CA, CN, DE, FR, IT, AU, EM (emergentes) o WLD (mundo).")


class SalidaPanel(SalidaTool):
    zona: str
    indicadores: list[Indicador]
    faltan: list[str] = Field(description="Lo que no hay para esta zona en esta fecha. No lo rellenes.")


@registrar("get_panel_macro", EntradaPanel, version=version_datos, agentes=("macro", "cio"))
def get_panel_macro(entrada: EntradaPanel, fecha: date) -> SalidaPanel:
    """Foto macro de un país o zona en la fecha de consulta: inflación, empleo, actividad y tipos. Por indicador, último
    dato, anterior, hace un año, percentil histórico y días desde su publicación. 'faltan' dice lo que no hay.
    Úsala para empezar: «cómo está la economía de X» en una sola llamada.
    No la uses para un dato suelto o su historia (get_serie) ni para toda la curva (get_curva_tipos). Fuera de EE. UU. hay
    pocas series y algunas son anuales: mira la frecuencia antes de comparar zonas."""
    fichas, usadas, faltan, avisos = resolver(PANEL[entrada.zona], fecha)
    faltan += HUECOS.get(entrada.zona, ())
    if entrada.zona == "US":
        avisos.insert(0, AVISO_DESESTACIONALIZADO)
    return ajustar(lambda a: SalidaPanel(tool="get_panel_macro", fecha_consulta=fecha, zona=entrada.zona,
                                         indicadores=fichas, faltan=faltan, citas=citas_de(usadas) or [_cita_series(None, None)],
                                         avisos=a), avisos, notas(usadas))


# --- get_curva_tipos ----------------------------------------------------------------------------
ZonaCurva = Literal["US", "EA", "GB", "JP", "CA", "DE", "AU"]
CURVAS: dict[str, tuple[str, dict[str, str]]] = {
    "US": ("Tesoro de EE. UU., rendimiento a vencimiento constante",
           {"1m": "fred:DGS1MO", "3m": "fred:DGS3MO", "6m": "fred:DGS6MO", "1a": "fred:DGS1", "2a": "fred:DGS2",
            "3a": "fred:DGS3", "5a": "fred:DGS5", "7a": "fred:DGS7", "10a": "fred:DGS10", "20a": "ust:PAR.20Y",
            "30a": "fred:DGS30"}),
    "EA": ("zona euro, bonos de emisores AAA, tipo al contado (no es la deuda de Italia ni la de España)",
           {p: f"ecb:YC.AAA.{c}" for p, c in (("3m", "3M"), ("6m", "6M"), ("1a", "1Y"), ("2a", "2Y"), ("3a", "3Y"),
                                             ("5a", "5Y"), ("7a", "7Y"), ("10a", "10Y"), ("20a", "20Y"), ("30a", "30Y"))}),
    "GB": ("Reino Unido, curva nominal al contado del Banco de Inglaterra",
           {p: f"boe:NOM.{c}" for p, c in (("6m", "6M"), ("1a", "1Y"), ("2a", "2Y"), ("3a", "3Y"), ("5a", "5Y"),
                                           ("7a", "7Y"), ("10a", "10Y"), ("20a", "20Y"), ("30a", "30Y"))}),
    "JP": ("Japón, rendimiento de referencia de la deuda pública",
           {f"{n}a": f"mof:JGB.{n}Y" for n in (1, 2, 3, 5, 7, 10, 20, 30)}),
    "CA": ("Canadá, bonos de referencia del Gobierno",
           {"2a": "boc:BOND.2Y", "3a": "boc:BOND.3Y", "5a": "boc:BOND.5Y", "7a": "boc:BOND.7Y",
            "10a": "boc:BD.CDN.10YR.DQ.YLD", "largo": "boc:BOND.LONG"}),
    "DE": ("Alemania, deuda federal", {"10a": "bbk:BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A"}),
    "AU": ("Australia, bono del Gobierno", {"10a": "rba:FCMYGBAG10D"}),
}
PENDIENTES = (("10a", "2a"), ("10a", "3m"))


class EntradaCurva(EntradaTool):
    zona: ZonaCurva = Field(default="US", description="US, EA (zona euro, bonos AAA), GB, JP, CA, DE (solo 10 años) o AU "
                                                      "(solo 10 años).")


class PuntoCurva(Modelo):
    plazo: str = Field(description="'3m' = 3 meses, '10a' = 10 años, 'largo' = más de 10 años.")
    id: str
    valor: float = Field(description="% anual.")
    fecha_referencia: date
    fecha_publicacion: date
    cambio_1m_pb: float | None = Field(description="Puntos básicos frente a hace un mes.")
    cambio_3m_pb: float | None
    percentil_historico: float | None


class Pendiente(Modelo):
    nombre: str = Field(description="'10a-2a' = tipo a 10 años menos tipo a 2 años.")
    valor_pb: float = Field(description="Puntos básicos. Negativo = curva invertida.")
    fecha_referencia: date
    fecha_publicacion: date
    invertida: bool
    desde: date = Field(description="Primera sesión de la racha actual (invertida o no, según 'invertida').")
    desde_inicio_historia: bool = Field(description="True: la racha llega al primer dato; empezó ese día o antes.")
    ultima_inversion: date | None = Field(description="Última sesión con pendiente negativa.")
    cambio_1m_pb: float | None
    cambio_3m_pb: float | None
    percentil_historico: float | None


class SalidaCurva(SalidaTool):
    zona: str
    curva: str = Field(description="De quién es la deuda y qué tipo es.")
    puntos: list[PuntoCurva]
    pendientes: list[Pendiente]
    faltan: list[str]


def _pb(valor: float | None) -> float | None:
    return None if valor is None else round(100.0 * valor, 1)


def _cambios_pb(datos: pd.DataFrame) -> dict[str, float | None]:
    cola = datos.tail(150)   # de sobra para 3 meses de sesiones
    ultimo = float(datos["valor"].iloc[-1])
    antes = {m: _real(hace_meses(cola, m)["valor"].iloc[-1]) for m in (1, 3)}
    return {f"cambio_{m}m_pb": _pb(ultimo - b) if b is not None else None for m, b in antes.items()}


def restar(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """``a - b`` en los periodos que tienen los dos; la publicación, la más tardía."""
    j = a.merge(b, on="fecha_referencia", suffixes=("", "_b"))
    pub = j[["fecha_publicacion", "fecha_publicacion_b"]].max(axis=1)
    return pd.DataFrame({"fecha_referencia": j["fecha_referencia"], "fecha_publicacion": pub,
                         "valor": (j["valor"] - j["valor_b"]).round(6)})


def pendiente(nombre: str, d: pd.DataFrame) -> Pendiente:
    negativa = (d["valor"] < 0).to_numpy()
    cortes = np.flatnonzero(negativa != negativa[-1])
    inicio = int(cortes[-1]) + 1 if len(cortes) else 0
    invertidas = d.loc[negativa, "fecha_referencia"]
    ult = d.iloc[-1]
    return Pendiente(nombre=nombre, valor_pb=_pb(float(ult["valor"])), fecha_referencia=_fecha(ult["fecha_referencia"]),
                     fecha_publicacion=_fecha(ult["fecha_publicacion"]), invertida=bool(negativa[-1]),
                     desde=_fecha(d["fecha_referencia"].iloc[inicio]), desde_inicio_historia=inicio == 0,
                     ultima_inversion=_fecha(invertidas.iloc[-1]) if len(invertidas) else None,
                     percentil_historico=percentil(d["valor"], float(ult["valor"])), **_cambios_pb(d))


@registrar("get_curva_tipos", EntradaCurva, version=version_datos, agentes=("macro", "portfolio"))
def get_curva_tipos(entrada: EntradaCurva, fecha: date) -> SalidaCurva:
    """Curva de tipos de la deuda pública de una zona en la fecha de consulta: tipo por plazo, pendientes 10 años-2 años y
    10 años-3 meses, si está invertida y desde cuándo, y cambios a 1 y 3 meses en puntos básicos.
    Úsala para «¿está invertida la curva?» o «¿cuánto han subido los tipos largos?».
    No la uses para el tipo oficial del banco central (get_panel_macro) ni para bonos de empresas
    (get_condiciones_financieras). Alemania (DE) y Australia (AU) solo tienen el bono a 10 años: no hay pendiente ni la
    encontrarás en buscar_series. En las demás, lee 'faltan'."""
    descripcion, plazos = CURVAS[entrada.zona]
    vivas: dict[str, Visible] = {}
    faltan: list[str] = []
    precargar(plazos.values(), fecha)
    for plazo, id_ in plazos.items():
        s = leer(id_, fecha)
        if s is None or edad(s.datos, fecha) > MAX_EDAD["diaria"]:
            faltan.append(f"plazo {plazo}: sin dato reciente visible en la fecha")
        else:
            vivas[plazo] = s
    puntos = []
    for plazo, s in vivas.items():
        ult = s.datos.iloc[-1]
        puntos.append(PuntoCurva(plazo=plazo, id=s.id, valor=_redondear(float(ult["valor"])),
                                 fecha_referencia=_fecha(ult["fecha_referencia"]),
                                 fecha_publicacion=_fecha(ult["fecha_publicacion"]),
                                 percentil_historico=percentil(s.datos["valor"], float(ult["valor"])),
                                 **_cambios_pb(s.datos)))
    pendientes = []
    for largo, corto in PENDIENTES:
        d = restar(vivas[largo].datos, vivas[corto].datos) if largo in vivas and corto in vivas else None
        if d is None or d.empty or edad(d, fecha) > MAX_EDAD["diaria"]:
            faltan.append(f"pendiente {largo}-{corto}: falta alguno de los dos plazos")
        else:
            pendientes.append(pendiente(f"{largo}-{corto}", d))
    fijos = ["la racha de una pendiente se corta con una sola sesión de signo contrario: mira también "
             "'ultima_inversion'"] if pendientes else []
    usadas = list(vivas.values())
    return ajustar(lambda a: SalidaCurva(tool="get_curva_tipos", fecha_consulta=fecha, zona=entrada.zona, curva=descripcion,
                                         puntos=puntos, pendientes=pendientes, faltan=faltan, avisos=a,
                                         citas=citas_de(usadas) or [_cita_series(None, None)]), fijos, notas(usadas))


# --- get_condiciones_financieras ----------------------------------------------------------------
CONDICIONES: tuple[Def, ...] = (
    Def("credito", "diferencial Baa menos Tesoro a 10 años", (("deriv:DBAA-DGS10", "nivel"),)),
    Def("credito", "diferencial Baa menos Aaa", (("deriv:DBAA-DAAA", "nivel"),)),
    Def("financiacion", "tensión en la financiación a corto plazo", (("deriv:SOFR-EFFR", "nivel"), ("fred:TEDRATE", "nivel"))),
    Def("condiciones", "índice nacional de condiciones financieras", (("fred:NFCI", "nivel"),)),
    Def("condiciones", "condiciones financieras, ajustado por el ciclo", (("fred:ANFCI", "nivel"),)),
    Def("condiciones", "subíndice de riesgo", (("fred:NFCIRISK", "nivel"),)),
    Def("condiciones", "subíndice de crédito", (("fred:NFCICREDIT", "nivel"),)),
    Def("condiciones", "subíndice de apalancamiento", (("fred:NFCILEVERAGE", "nivel"),)),
    Def("estres", "estrés financiero, frecuencia alta", (("fred:STLFSI4", "nivel"), ("fred:CFSI", "nivel"))),
    Def("estres", "estrés financiero, mensual", (("fred:KCFSI", "nivel"),)),
)
AVISO_OAS = ("no hay diferenciales OAS de ICE BofA (licencia) ni de high yield: el crédito se mide con los bonos Baa y Aaa de "
             "Moody's, que son grado de inversión")


class EntradaVacia(EntradaTool):
    """Sin argumentos."""


class SalidaCondiciones(SalidaTool):
    zona: str = "US"
    sentido: str = Field(description="Cómo leer el signo de los indicadores.")
    indicadores: list[IndicadorMercado]
    faltan: list[str]


@registrar("get_condiciones_financieras", EntradaVacia, version=version_datos, agentes=("macro", "risk"))
def get_condiciones_financieras(entrada: EntradaVacia, fecha: date) -> SalidaCondiciones:
    """Crédito y condiciones financieras de EE. UU. en la fecha de consulta: diferenciales Baa, tensión de financiación,
    índice de condiciones financieras de la Fed de Chicago con sus subíndices y estrés financiero. Por indicador, último
    dato, hace 1, 3 y 12 meses y percentil.
    Úsala para «¿hay tensión en el crédito?» o «¿están las condiciones financieras apretadas?».
    No la uses para la volatilidad (get_volatilidad) ni para otras zonas: solo hay datos de EE. UU. No hay high yield ni OAS
    de ICE. Algunos índices empezaron a publicarse tarde: en fechas antiguas salen en 'faltan'."""
    fichas, usadas, faltan, avisos = resolver(CONDICIONES, fecha, mercado=True)
    return ajustar(lambda a: SalidaCondiciones(
        tool="get_condiciones_financieras", fecha_consulta=fecha, indicadores=fichas, faltan=faltan, avisos=a,
        sentido="En todos, más alto = más tensión. En los índices, 0 = media histórica.",
        citas=citas_de(usadas) or [_cita_series(None, None)]), [AVISO_OAS, *avisos], notas(usadas))


# --- get_volatilidad ----------------------------------------------------------------------------
VOLATILIDAD: tuple[Def, ...] = (
    Def("implicita", "S&P 500 a 30 días (VIX)", (("fred:VIXCLS", "nivel"),)),
    Def("implicita", "S&P 500 a 9 días", (("yf:^VIX9D", "nivel"),)),
    Def("implicita", "S&P 500 a 3 meses", (("yf:^VIX3M", "nivel"),)),
    Def("implicita", "S&P 500 a 6 meses", (("yf:^VIX6M", "nivel"),)),
    Def("implicita", "volatilidad del VIX", (("yf:^VVIX", "nivel"),)),
    Def("cola", "riesgo de cola del S&P 500 (SKEW)", (("yf:^SKEW", "nivel"),)),
    Def("bonos", "bonos del Tesoro (MOVE)", (("yf:^MOVE", "nivel"),)),
    Def("realizada", "S&P 500, últimas 21 sesiones", (("deriv:VOLREAL21_GSPC", "nivel"),)),
)
VIX, VIX3M, REALIZADA = "fred:VIXCLS", "yf:^VIX3M", "deriv:VOLREAL21_GSPC"


class Relacion(Modelo):
    """Dos indicadores comparados en su última sesión común."""

    nombre: str
    valor: float
    unidad: str
    fecha_referencia: date
    lectura: str
    percentil_historico: float | None


class SalidaVolatilidad(SalidaTool):
    indicadores: list[IndicadorMercado]
    relaciones: list[Relacion] = Field(description="Estructura temporal (VIX / VIX a 3 meses) y VIX menos realizada.")
    faltan: list[str]


def _relaciones(usadas: Sequence[Visible], fecha: date) -> tuple[list[Relacion], list[str]]:
    por_id = {s.id: s.datos for s in usadas}
    out, faltan = [], []
    for nombre, a, b in (("VIX / VIX a 3 meses", VIX, VIX3M), ("VIX - volatilidad realizada", VIX, REALIZADA)):
        j = por_id[a].merge(por_id[b], on="fecha_referencia", suffixes=("", "_b")) if a in por_id and b in por_id else None
        if j is None or j.empty or edad(j, fecha) > MAX_EDAD["diaria"]:
            faltan.append(f"relación {nombre}: falta alguno de los dos datos")
            continue
        cociente = b == VIX3M
        v = j["valor"] / j["valor_b"] if cociente else j["valor"] - j["valor_b"]
        ultimo = float(v.iloc[-1])
        if cociente:
            lectura = ("estructura temporal invertida: se teme más el corto plazo" if ultimo > 1
                       else "estructura temporal normal: el corto plazo por debajo de los 3 meses")
        else:
            lectura = ("el mercado espera más volatilidad que la reciente" if ultimo > 0
                       else "la volatilidad reciente supera a la que descuenta el mercado")
        out.append(Relacion(nombre=nombre, valor=_redondear(ultimo, 4), unidad="ratio" if cociente else "puntos",
                            fecha_referencia=_fecha(j["fecha_referencia"].iloc[-1]), lectura=lectura,
                            percentil_historico=percentil(v, ultimo)))
    return out, faltan


@registrar("get_volatilidad", EntradaVacia, version=version_datos, agentes=("risk",))
def get_volatilidad(entrada: EntradaVacia, fecha: date) -> SalidaVolatilidad:
    """Volatilidad de mercado en la fecha de consulta: VIX y sus plazos, SKEW, MOVE (bonos) y volatilidad realizada del
    S&P 500, con datos de hace 1, 3 y 12 meses y percentil. Dice si la estructura temporal del VIX está invertida.
    Úsala para «¿cuánto miedo hay en el mercado?».
    No la uses para la volatilidad de una acción o un ETF (get_precios) ni para el crédito (get_condiciones_financieras).
    MOVE va en puntos básicos y SKEW en puntos de índice: no los compares con el VIX, compara sus percentiles."""
    fichas, usadas, faltan, avisos = resolver(VOLATILIDAD, fecha, mercado=True)
    relaciones, sin_relacion = _relaciones(usadas, fecha)
    return ajustar(lambda a: SalidaVolatilidad(
        tool="get_volatilidad", fecha_consulta=fecha, indicadores=fichas, relaciones=relaciones,
        faltan=faltan + sin_relacion, avisos=a, citas=citas_de(usadas) or [_cita_series(None, None)]), avisos, notas(usadas))


# --- get_divisas --------------------------------------------------------------------------------
Divisa = Literal["USD", "EUR", "AUD", "BGN", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "GBP", "HKD", "HRK", "HUF", "IDR",
                 "ILS", "INR", "JPY", "KRW", "MXN", "MYR", "NOK", "NZD", "PHP", "PLN", "RON", "RUB", "SEK", "SGD", "THB",
                 "TRY", "TWD", "ZAR"]


class EntradaDivisas(EntradaTool):
    base: Divisa = Field(description="Divisa de la que se quiere saber el precio: 1 unidad de esta (ISO, p. ej. 'EUR').")
    cotizada: Divisa = Field(default="USD", description="Divisa en la que se expresa ese precio (ISO, p. ej. 'USD').")

    @model_validator(mode="after")
    def _distintas(self):
        if self.base == self.cotizada:
            raise ValueError("'base' y 'cotizada' tienen que ser distintas")
        return self


class CambioDivisa(Modelo):
    meses: int
    valor_entonces: float | None = Field(description="Tipo de cambio de entonces, en el mismo sentido.")
    fecha_entonces: date | None
    cambio_pct: float | None = Field(description="% de cambio. Positivo = la divisa base se ha apreciado.")


class SalidaDivisas(SalidaTool):
    base: str
    cotizada: str
    encontrado: bool
    lectura: str | None = Field(default=None, description="El tipo de cambio escrito en una frase.")
    valor: float | None = Field(default=None, description="Unidades de 'cotizada' por 1 unidad de 'base'.")
    unidad: str | None = None
    fecha_referencia: date | None = None
    fecha_publicacion: date | None = None
    dias_desde_publicacion: int | None = None
    cambios: list[CambioDivisa] = Field(default_factory=list)


def _ids_fx(divisa: str) -> set[str]:
    return divisas.series_fx([divisa])


def _tipo_cambio(base_fx: pd.DataFrame, base: str, cotizada: str, fecha: date) -> pd.DataFrame:
    """Unidades de ``cotizada`` por 1 ``base`` en los días con los dos fixings, con la fuente más lenta de las dos
    (``tope``: antigüedad máxima en días hábiles). ``KeyError`` si falta la serie de alguna."""
    tablas = {d: divisas.tabla_fx(base_fx, d, fecha) for d in (base, cotizada) if d != "USD"}
    out = pd.concat({d: t["usd"] for d, t in tablas.items()}, axis=1, join="inner")
    topes = pd.concat([t["fuente"].map(divisas.TOPE_DIAS_HABILES) for t in tablas.values()], axis=1, join="inner").max(axis=1)
    usd = {d: out[d] if d in out else 1.0 for d in (base, cotizada)}
    valor = usd[base] / usd[cotizada]
    return pd.DataFrame({"valor": valor, "tope": topes})


def _publicacion_fx(base_fx: pd.DataFrame, ids: set[str], ref: pd.Timestamp, fecha: date) -> dict[str, date]:
    """Publicación visible del fixing de ``ref`` en cada serie de ``ids`` que lo tiene."""
    filas = {i: timegate.as_of_series(base_fx, i, fecha) for i in sorted(ids)}
    return {i: _fecha(f.loc[f["fecha_referencia"] == ref, "fecha_publicacion"].iloc[0])
            for i, f in filas.items() if bool((f["fecha_referencia"] == ref).any())}


@registrar("get_divisas", EntradaDivisas, version=version_datos, agentes=("risk", "portfolio"))
def get_divisas(entrada: EntradaDivisas, fecha: date) -> SalidaDivisas:
    """Tipo de cambio entre dos divisas en la fecha de consulta, con su sentido escrito («1 EUR = X USD»), y su cambio a 1, 3
    y 12 meses: positivo = la divisa base se ha apreciado.
    Úsala para «¿a cuánto está el euro?» o «¿se ha depreciado el yen?». Vale cualquier par, también sin USD.
    No la uses para el índice dólar ni para la historia completa (get_serie), ni para cripto (get_precios). Son fixings
    diarios de referencia del BCE (de la Fed para el dólar taiwanés), no precios de mercado en tiempo real, y empiezan en
    1999."""
    base, cotizada = entrada.base, entrada.cotizada
    comun = {"tool": "get_divisas", "fecha_consulta": fecha, "base": base, "cotizada": cotizada}
    ids = _ids_fx(base) | _ids_fx(cotizada)
    base_fx = almacen.leer_series(sorted(ids), hasta=fecha, curada=True, validar=False)
    sin_dato = SalidaDivisas(**comun, encontrado=False, citas=[_cita_series(None, None)],
                             avisos=[f"sin tipo de cambio {base}/{cotizada} publicado hasta {fecha.isoformat()}."])
    try:
        t = _tipo_cambio(base_fx, base, cotizada, fecha)
    except KeyError:
        return sin_dato
    if t.empty:
        return sin_dato
    ref, valor, tope = t.index[-1], float(t["valor"].iloc[-1]), int(t["tope"].iloc[-1])
    antiguedad = int(np.busday_count(ref.date(), fecha))
    publicadas = _publicacion_fx(base_fx, ids, ref, fecha)
    citas = [_cita_series(i, p) for i, p in publicadas.items()]
    if antiguedad > tope:
        return SalidaDivisas(**comun, encontrado=False, citas=citas, avisos=[
            f"el último tipo de cambio {base}/{cotizada} visible es del {ref.date()} ({antiguedad} días hábiles antes de la "
            f"consulta, más de los {tope} admitidos): no se da por actual. Puede haberse dejado de publicar."])
    cambios = []
    for meses in (1, 3, 12):
        objetivo = ref - pd.DateOffset(months=meses)
        antes = t.loc[objetivo - pd.Timedelta(days=10):objetivo, "valor"]
        v = float(antes.iloc[-1]) if len(antes) else None
        cambios.append(CambioDivisa(meses=meses, valor_entonces=_redondear(v), cambio_pct=_redondear(
            100.0 * (valor / v - 1.0), 4) if v else None, fecha_entonces=antes.index[-1].date() if len(antes) else None))
    pub = max(publicadas.values())
    avisos = []
    if any(i in divisas.SERIES_SECUNDARIAS.values() for i in publicadas) and not all(
            divisas.SERIE_FX.format(divisa=d) in publicadas for d in (base, cotizada) if d not in ("USD", "EUR")):
        avisos.append("tipo de cambio de la Fed (H.10, semanal): el BCE no publica esta divisa en esa fecha")
    if base != "USD" and cotizada != "USD" and "EUR" not in (base, cotizada):
        avisos.append("cruce calculado con los fixings del mismo día de las dos divisas; no es una cotización directa")
    return SalidaDivisas(**comun, encontrado=True, valor=_redondear(valor), unidad=f"{cotizada} por 1 {base}",
                         lectura=f"1 {base} = {_redondear(valor)} {cotizada}", fecha_referencia=ref.date(),
                         fecha_publicacion=pub, dias_desde_publicacion=_dias(fecha, pub), cambios=cambios,
                         citas=citas, avisos=avisos)


def ids_declarados() -> set[str]:
    """Todos los ids de las tablas de este módulo (para el test del catálogo)."""
    fx = set().union(*(_ids_fx(d) for d in Divisa.__args__))
    defs = [*CONDICIONES, *VOLATILIDAD, *(d for tabla in PANEL.values() for d in tabla)]
    return fx | {i for d in defs for i, _ in d.candidatas} | {i for _, p in CURVAS.values() for i in p.values()}
