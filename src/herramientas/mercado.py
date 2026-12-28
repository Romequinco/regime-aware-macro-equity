"""Tools numéricas de mercado y cartera (Fase 2, Tema 1): las cuentas las hace la tool, no el LLM.

``get_resumen_mercado``, ``get_riesgo``, ``get_correlaciones``, ``get_momentum``, ``get_constituyentes``,
``get_amplitud``, ``comparar_acciones`` y ``simular_cartera``. Leen la base curada con las funciones del Tema 1 (``tools.get_precios``,
``catalogo_agentes``, ``cartera``): aquí solo se calcula sobre lo visible en la fecha y se decide qué ve el LLM.

Reglas comunes
--------------
- **Sin fuga.** Precios con ``fecha_publicacion <= fecha`` y ajustados solo con los splits y dividendos visibles.
  Un activo sin nada publicado recibe el aviso neutro de ``get_precios``; en los conjuntos declarados aquí
  (``ACTIVOS_RESUMEN``, ``GRUPOS``) se omite sin nombrarlo: decir su ticker revelaría que existirá.
- **Qué rentabilidad** (``rentabilidad``): ``total`` (splits y dividendos reinvertidos) en acciones, ETF y fondos;
  ``precio`` en índices, futuros, divisas y cripto (no hay dividendos que sumar; ``^SP500TR`` ya los lleva dentro);
  ``nivel`` en lo que no es un activo (volatilidad, tipos de interés): es la variación relativa del nivel.
- **Divisa.** USD por defecto, con el FX visible en la fecha. Un tipo de cambio (``CAD=X``) nunca se convierte.
- **Husos.** Si dos mercados cierran con más de ``MAX_HORAS_CIERRE`` horas de diferencia, sus rentabilidades diarias
  no miden el mismo tramo: la beta y las correlaciones pasan a rentabilidades semanales, con aviso.
- Fechas de las ventanas: meses de calendario hacia atrás desde la última sesión visible, como ``get_precios``.
- Porcentajes en % (5 es 5 %). Las pérdidas (VaR, cola, caídas) salen en negativo.

``get_amplitud`` y ``comparar_acciones`` piden a disco solo las filas ya publicadas y las columnas que usan, sin la
validación completa de ``almacen.leer_precios`` (los ficheros ya se validaron al escribirse), y ajustan con
``timegate.cierres_a_fecha``. No guardan precios entre consultas.

``simular_cartera`` usa el motor de ``cartera.baselines`` sin tocarlo. Los controles son el primer fin de mes y las
fechas de rebalanceo: el valor diario entre controles es un cociente de precios ajustados, así que la curva es la
misma que con controles mensuales (lo comprueba un test).
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
from pydantic import Field, WithJsonSchema, field_validator, model_validator

from herramientas.contrato import Cita, EntradaTool, Modelo, SalidaTool
from herramientas.registro import registrar
from herramientas.series import (
    AVISO_RESERVA,
    FUENTE_PRECIOS,
    FUENTE_SERIES,
    MIN_RENDIMIENTOS_VOL,
    SESIONES_ANIO,
    SESIONES_ANIO_CRIPTO,
    TOLERANCIA_PRECIO_DIAS,
    Ticker,
    _dias,
    _fecha,
    _proveedor,
    _recortar,
    _redondear,
    _rentabilidad,
    _servido,
    aviso_codigo,
    aviso_reserva,
    cita_precio,
    huella_fichero,
    huella_salida,
    version_datos,
)
from ingesta.mercados_series import almacen, sp500_master, timegate, visibilidad
from ingesta.mercados_series import tools as _tools
from ingesta.mercados_series.timegate import CierresAjustados

log = logging.getLogger(__name__)
CIFRAS_PCT = 4              # cifras significativas de los porcentajes que ve el LLM
MAX_HORAS_CIERRE = 2.0      # más diferencia entre cierres: mercados no simultáneos
DIAS_SIN_DATOS = 15         # última sesión más vieja: el activo no entra en comparaciones
DIAS_PARADO = 7             # última sesión más vieja: se avisa de que puede estar suspendido
MIN_OBS_COLA = {95: 60, 99: 250}   # rentabilidades diarias mínimas para el VaR y la cola
FUENTE_CONSTITUYENTES = "mercados_series/constituyentes"
FUENTE_PRECIOS_MIEMBROS = f"{FUENTE_PRECIOS}/yahoo"

Rentabilidad = Literal["total", "precio", "nivel"]
Divisa = Literal["USD", "original"]


# --- Tablas declaradas --------------------------------------------------------------------------
@dataclass(frozen=True)
class ActivoDeclarado:
    ticker: str
    clase: str
    nombre: str
    puntos: bool = False   # el cambio va en puntos, no en %


#: Foto del mercado: ETF de EE. UU. (mismo cierre, USD, con dividendos) y, donde el ETF no vale, el precio directo.
ACTIVOS_RESUMEN: tuple[ActivoDeclarado, ...] = (
    ActivoDeclarado("SPY", "bolsa", "Bolsa EE. UU. (S&P 500)"),
    ActivoDeclarado("QQQ", "bolsa", "Bolsa EE. UU. tecnológica (Nasdaq-100)"),
    ActivoDeclarado("IWM", "bolsa", "Bolsa EE. UU. pequeñas empresas (Russell 2000)"),
    ActivoDeclarado("EZU", "bolsa", "Bolsa zona euro"),
    ActivoDeclarado("EWJ", "bolsa", "Bolsa Japón"),
    ActivoDeclarado("EEM", "bolsa", "Bolsa emergentes"),
    ActivoDeclarado("SHY", "bonos", "Bonos del Tesoro de EE. UU. a 1-3 años"),
    ActivoDeclarado("IEF", "bonos", "Bonos del Tesoro de EE. UU. a 7-10 años"),
    ActivoDeclarado("TLT", "bonos", "Bonos del Tesoro de EE. UU. a más de 20 años"),
    ActivoDeclarado("LQD", "bonos", "Bonos de empresas de EE. UU. con grado de inversión"),
    ActivoDeclarado("HYG", "bonos", "Bonos de empresas de EE. UU. de alto riesgo"),
    ActivoDeclarado("GLD", "oro", "Oro"),
    ActivoDeclarado("CL=F", "petroleo", "Petróleo WTI (futuro continuo)"),
    ActivoDeclarado("DX-Y.NYB", "dolar", "Dólar frente a seis divisas (DXY)"),
    ActivoDeclarado("^VIX", "volatilidad", "Volatilidad implícita del S&P 500 (VIX)", puntos=True),
)

#: Grupos de ``get_momentum``: ETF cotizados en EE. UU., en USD y con dividendos.
GRUPOS: dict[str, dict[str, str]] = {
    "sectores": {
        "XLB": "Materiales", "XLE": "Energía", "XLF": "Financiero", "XLI": "Industrial", "XLK": "Tecnología",
        "XLP": "Consumo básico", "XLU": "Servicios públicos", "XLV": "Salud", "XLY": "Consumo discrecional",
        "XLRE": "Inmobiliario", "XLC": "Comunicaciones"},
    "regiones": {
        "SPY": "EE. UU.", "EWC": "Canadá", "EZU": "Zona euro", "EWU": "Reino Unido", "EWJ": "Japón",
        "EWA": "Australia", "EWH": "Hong Kong", "EWY": "Corea del Sur", "EWT": "Taiwán", "FXI": "China",
        "INDA": "India", "EWZ": "Brasil", "EWW": "México", "EEM": "Emergentes (conjunto)"},
    "clases_de_activo": {
        "SPY": "Bolsa EE. UU.", "EFA": "Bolsa desarrollada fuera de EE. UU.", "EEM": "Bolsa emergente",
        "BIL": "Letras del Tesoro de EE. UU.", "IEF": "Tesoro de EE. UU. a 7-10 años",
        "TLT": "Tesoro de EE. UU. a más de 20 años", "TIP": "Bonos ligados a la inflación",
        "LQD": "Bonos de empresas con grado de inversión", "HYG": "Bonos de empresas de alto riesgo",
        "EMB": "Bonos emergentes en USD", "VNQ": "Inmobiliario cotizado", "GLD": "Oro", "DBC": "Materias primas"},
    "factores": {
        "IWF": "Crecimiento (Russell 1000)", "IWD": "Valor (Russell 1000)", "IWM": "Pequeñas empresas",
        "RSP": "S&P 500 equiponderado", "MTUM": "Momentum", "QUAL": "Calidad", "USMV": "Mínima volatilidad",
        "SPHB": "Beta alta"},
}
Grupo = Literal["sectores", "regiones", "clases_de_activo", "factores"]

INDICES: dict[str, str] = {
    "sp500": "S&P 500", "aex": "AEX", "cac40": "CAC 40", "dax": "DAX", "ftse100": "FTSE 100", "ftse_mib": "FTSE MIB",
    "hang_seng": "Hang Seng", "ibex35": "IBEX 35", "kospi200": "KOSPI 200", "nifty50": "NIFTY 50", "smi": "SMI"}
Indice = Literal["sp500", "aex", "cac40", "dax", "ftse100", "ftse_mib", "hang_seng", "ibex35", "kospi200", "nifty50",
                 "smi"]

#: 60/40 de comparación: el de ``baselines.sesenta_cuarenta`` (VBMFX mientras AGG no cotiza).
COMPARADOR = {"SPY": 0.6, "AGG": 0.4}
COMPARADOR_SUSTITUTOS = {"AGG": ("AGG", "VBMFX")}

VENTANAS: dict[str, int] = {"3m": 3, "6m": 6, "1a": 12, "3a": 36, "5a": 60, "10a": 120}   # meses


def tickers_declarados() -> set[str]:
    """Todos los tickers escritos a mano en este módulo (un test comprueba que están en el catálogo)."""
    return ({a.ticker for a in ACTIVOS_RESUMEN} | {t for g in GRUPOS.values() for t in g} | set(COMPARADOR)
            | {t for s in COMPARADOR_SUSTITUTOS.values() for t in s})


# --- Carga común --------------------------------------------------------------------------------
@dataclass
class Activo:
    """Un ticker con lo visible en la fecha."""

    pedido: str
    ticker: str
    cierres: pd.Series          # por sesión, ordenada, solo valores > 0
    mercado: str
    divisa: str
    clase: str | None
    nombre: str | None
    rentabilidad: Rentabilidad
    ultima_sesion: pd.Timestamp          # la última con precio > 0
    fecha_publicacion: date | None
    sin_valor: pd.Series        # cierres visibles <= 0, fuera de ``cierres``

    @property
    def falta_reciente(self) -> bool:
        """¿Hay un cierre <= 0 después del penúltimo válido? Entonces no hay cambio frente a la sesión anterior."""
        return len(self.sin_valor) > 0 and len(self.cierres) > 1 and self.sin_valor.index[-1] > self.cierres.index[-2]


@dataclass
class Carga:
    activos: dict[str, Activo] = field(default_factory=dict)   # por ticker pedido
    faltan: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    citas: list[Cita] = field(default_factory=list)


def _pct(valor: float | None) -> float | None:
    return _redondear(valor, CIFRAS_PCT)


def _lista(tickers: Iterable[str], maximo: int = 8) -> str:
    t = list(tickers)
    return ", ".join(t[:maximo]) + (f" y {len(t) - maximo} más" if len(t) > maximo else "")


def _fichas(tickers: Iterable[str], fecha: date | None = None) -> dict[str, dict[str, Any]]:
    """Ficha del catálogo de agentes por ticker (solo metadatos). Con ``fecha``, las acciones que ese día salen del
    histórico del S&P 500 van sin nombre ni avisos: el catálogo solo tiene las que siguen vivas y eso las delataría."""
    from ingesta.mercados_series import catalogo_agentes   # perezoso, como en series.py

    cat = catalogo_agentes.cargar_catalogo()
    tickers = list(tickers)
    d = cat[(cat["tipo"] == "precio") & cat["id"].isin(tickers)]
    fichas = {str(f["id"]): f for f in d.to_dict("records")}
    for tk in tickers if fecha is not None else ():
        if _proveedor(tk) == "yahoo" and sp500_master.identificar(tk, fecha):
            fichas[tk] = {"id": tk, "clase": "accion"}
    return fichas


#: Índices que ya llevan los dividendos dentro: el DAX y el Ibovespa se publican así en su versión habitual.
INDICES_TOTAL = frozenset({"^SP500TR", "^GDAXI", "^BVSP"})


def _tipo_rentabilidad(ticker: str, ficha: dict[str, Any]) -> Rentabilidad:
    clase = ficha.get("clase")
    if ticker in INDICES_TOTAL:
        return "total"
    if clase == "volatilidad" or (clase == "indice" and ficha.get("subtema") not in ("indices", "precios")):
        return "nivel"
    return "precio" if clase in ("indice", "futuro", "divisa", "cripto") else "total"


_AVISO_INVERSION = re.compile(r"^(ETF de EE\. UU\.|no invertible|equivalente UCITS|alias informativo|índice: no inv)")


#: Avisos internos del catálogo que dicen lo mismo, en palabras que el LLM entiende.
_AVISOS_CLAROS = dict.fromkeys(("serie sospechosa", "serie sospechosa del EDA", "limitación declarada (F3)"),
                               "sus precios pueden tener errores del proveedor, úsalos con cautela")


def _avisos_catalogo(tickers: Iterable[str], fecha: date, *, inversion: bool = False) -> list[str]:
    """Avisos de calidad del catálogo que se sabían en ``fecha``, agrupados: «aviso: T1, T2». Los de si un producto
    es comprable (``_AVISO_INVERSION``) solo con ``inversion``."""
    from ingesta.mercados_series import catalogo_agentes

    grupos: dict[str, list[str]] = {}
    for tk, ficha in _fichas(tickers, fecha).items():
        texto = catalogo_agentes.avisos_en_fecha(ficha.get("avisos"), pd.Timestamp(fecha))
        for a in dict.fromkeys(_AVISOS_CLAROS.get(a, a) for a in (texto or "").split("; ")):
            if a and (inversion or not _AVISO_INVERSION.match(a)):
                grupos.setdefault(a, []).append(tk)
    return [f"{a}: {_lista(tks)}" for a, tks in grupos.items()]


_APERTURA_NULA = re.compile(r"^(.+?): \d+ sesiones con apertura nula")
_SIN_CAMBIO = re.compile(r"^\d+ filas en (\w+) sin fixing del BCE visible")
_CAMBIO_ANTERIOR = re.compile(r"^\d+ filas en (\w+) posteriores al último fixing visible")


def _compactar(avisos: Iterable[str]) -> list[str]:
    """Sin repetidos, y en una sola línea los que se repiten por ticker o divisa: apertura nula (aquí solo cuentan los
    cierres), historia sin tipo de cambio y tramo final con el último tipo de cambio publicado."""
    grupos = [
        (_APERTURA_NULA, "algunas sesiones sin apertura fiable en {}: no afecta, aquí solo se usan cierres"),
        (_SIN_CAMBIO, "los precios en {} anteriores al primer tipo de cambio disponible no cuentan en USD"),
        (_CAMBIO_ANTERIOR, "las últimas sesiones en {} se pasan a USD con el último tipo de cambio publicado")]
    juntos: list[list[str]] = [[] for _ in grupos]
    out = []
    for a in dict.fromkeys(avisos):
        for (patron, _), lista in zip(grupos, juntos, strict=True):
            if m := patron.match(a):
                lista.append(m.group(1))
                break
        else:
            out.append(a)
    return out + [texto.format(_lista(lista)) for (_, texto), lista in zip(grupos, juntos, strict=True) if lista]


def _servidos(tickers: Iterable[str]) -> dict[str, str]:
    """``{pedido: ticker del almacén}`` sin distinguir mayúsculas (regla de ``series._servido``)."""
    out: dict[str, str] = {}
    pedidos = list(dict.fromkeys(tickers))
    for proveedor in ("yahoo", "coinbase"):
        lista = [t for t in pedidos if _proveedor(t) == proveedor]
        if not lista:
            continue
        guardados: dict[str, list[str]] = {}
        for g in almacen.tickers_guardados(proveedor, curada=True):
            guardados.setdefault(g.lower(), []).append(g)
        out |= {t: _servido(t, guardados) for t in lista}
    return {t: out[t] for t in pedidos}


def _aviso_sin_datos(pedido: str, fecha: date) -> str:
    return aviso_codigo(pedido) or (f"{pedido}: sin sesiones publicadas hasta {fecha.isoformat()} (ticker desconocido o aún sin datos). Usa "
            f"buscar_series para encontrar el ticker.")


def _cargar(tickers: Iterable[str], fecha: date, *, divisa: Divisa = "USD") -> Carga:
    """Cierres con ajuste total visibles en ``fecha`` (``tools.get_precios``), con avisos y citas."""
    servidos = _servidos(tickers)
    # dos pedidos del mismo ticker ('spy' y 'SPY'): uno
    servidos = {next(p for p, s in servidos.items() if s == u): u for u in dict.fromkeys(servidos.values())}
    fichas = _fichas(servidos.values(), fecha)
    carga = Carga()
    lotes: dict[tuple[str, str], list[str]] = {}
    cambios = [s for s in servidos.values() if fichas.get(s, {}).get("clase") == "divisa"]
    for s in servidos.values():
        lotes.setdefault((_proveedor(s), "original" if s in cambios else divisa), []).append(s)
    tablas: dict[str, pd.DataFrame] = {}
    avisos: list[str] = []
    for (proveedor, div), lista in lotes.items():
        r = _tools.get_precios(lista, fecha, proveedor=proveedor, divisa=div, ajuste="total")
        for tk, d in r.datos.groupby("ticker", sort=False):
            tablas[str(tk)] = d
        avisos += [a for a in r.avisos if not any(a.startswith(f"{s}: sin sesiones") for s in lista)]
    for pedido, s in servidos.items():
        d = tablas.get(s)
        if d is None or d.empty:
            carga.faltan.append(pedido)
            carga.avisos.append(_aviso_sin_datos(pedido, fecha))
            continue
        d = d.sort_values("sesion", kind="mergesort")
        cierres = pd.Series(d["close"].to_numpy(dtype=float), index=pd.DatetimeIndex(d["sesion"]), name=s)
        sin_valor = cierres[cierres <= 0]
        if n := len(sin_valor):
            avisos.append(f"{s}: {n} {'sesión' if n == 1 else 'sesiones'} con precio cero o negativo, fuera del cálculo "
                          f"porque no da un porcentaje; {'es la' if n == 1 else 'la última, la'} del "
                          f"{sin_valor.index[-1].date()} (cierre {sin_valor.iloc[-1]:.2f})")
        validos = (cierres > 0).to_numpy()
        ficha, ultima = fichas.get(s, {}), d.iloc[-1]
        publicacion = _fecha(d.loc[validos, "fecha_publicacion"].iloc[-1] if validos.any() else
                             ultima["fecha_publicacion"])
        if not validos.any():
            avisos.append(f"{s}: sin ningún cierre en {divisa} visible en la fecha")
            carga.faltan.append(pedido)
            continue
        nombre = ficha.get("nombre")
        carga.activos[pedido] = Activo(
            pedido=pedido, ticker=s, cierres=cierres[validos], mercado=str(ultima["mercado"]),
            divisa=str(ultima["divisa"]), clase=ficha.get("clase"), nombre=nombre if isinstance(nombre, str) else None,
            rentabilidad=_tipo_rentabilidad(s, ficha), ultima_sesion=cierres[validos].index[-1],
            fecha_publicacion=publicacion, sin_valor=sin_valor)
        carga.citas.append(cita_precio(s, fecha, publicacion))
    vistos = [a.ticker for a in carga.activos.values()]
    carga.avisos = [*aviso_reserva(servidos), *carga.avisos]
    if parados := [f"{a.ticker} ({a.ultima_sesion.date()})" for a in carga.activos.values()
                   if (pd.Timestamp(fecha) - a.ultima_sesion).days > DIAS_PARADO]:
        avisos.append(f"sin cotizar desde hace más de {DIAS_PARADO} días, su último precio puede no valer ya: "
                      f"{_lista(parados)}")
    if convertidos := [t for t in cambios if t in vistos] if divisa == "USD" else []:
        avisos.append(f"tipo de cambio, no un importe: {_lista(convertidos)} va en su cotización, sin convertir a USD")
    if niveles := [a.ticker for a in carga.activos.values() if a.rentabilidad == "nivel"]:
        avisos.append(f"no es un activo sino un nivel (volatilidad o tipo de interés): {_lista(niveles)}; sus "
                      f"variaciones no son rentabilidades que se puedan ganar")
    carga.avisos += _compactar([*avisos, *_avisos_catalogo(vistos, fecha)])
    return carga


def _separar_parados(carga: Carga, fecha: date) -> dict[str, Activo]:
    """Activos con sesión en los últimos ``DIAS_SIN_DATOS`` días; del resto, un aviso (no se pueden comparar)."""
    limite = pd.Timestamp(fecha) - pd.Timedelta(days=DIAS_SIN_DATOS)
    vivos = {p: a for p, a in carga.activos.items() if a.ultima_sesion >= limite}
    if parados := [a.ticker for p, a in carga.activos.items() if p not in vivos]:
        carga.avisos.insert(0, f"fuera de la comparación por no tener precio en los últimos {DIAS_SIN_DATOS} días: "
                               f"{_lista(parados)}")
    return vivos


def _momento_cierre(mercado: str, sesion: pd.Timestamp) -> pd.Timestamp | None:
    try:
        return visibilidad.disponible_cierre(sesion, mercado)
    except (KeyError, ValueError):
        return None


def simultaneos(activos: Iterable[Activo], sesion: pd.Timestamp) -> bool:
    """¿Cierran todos a la vez (hasta ``MAX_HORAS_CIERRE`` de diferencia) en ``sesion``? Sin horario conocido, no
    cuenta."""
    horas = [h for m in {a.mercado for a in activos} if (h := _momento_cierre(m, sesion)) is not None]
    return not horas or (max(horas) - min(horas)) <= pd.Timedelta(hours=MAX_HORAS_CIERRE)


def _semanal(cierres: pd.DataFrame | pd.Series):
    """Último cierre de cada semana (hasta el viernes)."""
    return cierres.groupby(cierres.index.to_period("W-FRI")).last()


def _recorte(cierres: pd.Series, inicio: pd.Timestamp | None, fin: pd.Timestamp | None = None) -> pd.Series:
    """Cierres de ``(inicio, fin]`` más el último anterior (la base de la primera rentabilidad)."""
    c = cierres if fin is None else cierres[cierres.index <= fin]
    if inicio is None:
        return c
    return pd.concat([c[c.index <= inicio].tail(1), c[c.index > inicio]])


def peor_caida(valores: pd.Series) -> tuple[float, pd.Timestamp, pd.Timestamp, pd.Timestamp | None]:
    """``(caída en %, fecha del máximo previo, fecha del mínimo, fecha de recuperación o None)``."""
    caida = valores / valores.cummax() - 1.0
    minimo = caida.idxmin()
    maximo = valores[:minimo].idxmax()
    despues = valores[minimo:]
    recuperada = despues[despues >= valores[maximo]]
    return (100.0 * float(caida[minimo]), maximo, minimo,
            recuperada.index[0] if len(recuperada) and caida[minimo] < 0 else None)


def cola(rentabilidades: np.ndarray, nivel: int) -> tuple[float | None, float | None]:
    """VaR y pérdida media en la cola a 1 día, históricos, en % (negativo = pérdida). ``None`` con pocas
    observaciones (``MIN_OBS_COLA``)."""
    if len(rentabilidades) < MIN_OBS_COLA[nivel]:
        return None, None
    var = float(np.quantile(rentabilidades, 1.0 - nivel / 100.0))
    return 100.0 * var, 100.0 * float(rentabilidades[rentabilidades <= var].mean())


def _avisos_divisa(activos: Iterable[Activo]) -> list[str]:
    divisas = sorted({a.divisa for a in activos if a.clase != "divisa"})
    return [f"divisas distintas ({', '.join(divisas)}): cada activo va en la suya y no son comparables como "
            f"inversión; para compararlos usa divisa='USD'"] if len(divisas) > 1 else []


# --- get_resumen_mercado ------------------------------------------------------------------------
class EntradaResumen(EntradaTool):
    pass


class FilaResumen(Modelo):
    ticker: str
    nombre: str
    clase: str
    rentabilidad: Rentabilidad = Field(description="'total' (con dividendos o cupones), 'precio' o 'nivel'.")
    unidad_cambio: Literal["%", "puntos"]
    ultima_sesion: date
    ultimo_cierre: float | None = Field(description="Solo donde el nivel se lee tal cual (petróleo, dólar, VIX).")
    cambio_1d: float | None = Field(description="Frente a la sesión anterior; null si alguna de las dos cerró "
                                                     "a cero o en negativo.")
    cambio_1m: float | None
    cambio_3m: float | None
    cambio_12m: float | None
    distancia_maximo_12m: float | None = Field(description="% desde el máximo de cierre de 12 meses (<= 0).")
    distancia_maximo_historico: float | None = Field(description="% desde el máximo de toda la historia visible.")


class SalidaResumen(SalidaTool):
    divisa: str = "USD"
    activos: list[FilaResumen]


def _cierre_hace(cierres: pd.Series, meses: int) -> float | None:
    """Último cierre ``<=`` hace ``meses``, como mucho ``TOLERANCIA_PRECIO_DIAS`` antes (regla de ``get_precios``)."""
    objetivo = cierres.index[-1] - pd.DateOffset(months=meses)
    previos = cierres[(cierres.index <= objetivo)
                      & (cierres.index >= objetivo - pd.Timedelta(days=TOLERANCIA_PRECIO_DIAS))]
    return float(previos.iloc[-1]) if len(previos) else None


def _fila_resumen(a: Activo, d: ActivoDeclarado) -> FilaResumen:
    c = a.cierres
    ultimo = float(c.iloc[-1])
    if d.puntos:
        previos = [float(c.iloc[-2]) if len(c) > 1 else None, *(_cierre_hace(c, m) for m in (1, 3, 12))]
        cambios = [None if p is None else _pct(ultimo - p) for p in previos]
    else:
        dia = 100.0 * (ultimo / float(c.iloc[-2]) - 1.0) if len(c) > 1 else None
        cambios = [_pct(dia), *(_pct(_rentabilidad(c, m)) for m in (1, 3, 12))]
    if a.falta_reciente:
        cambios[0] = None
    maximo = float(c[c.index >= c.index[-1] - pd.DateOffset(months=12)].max())
    return FilaResumen(
        ticker=d.ticker, nombre=d.nombre, clase=d.clase, rentabilidad=a.rentabilidad,
        unidad_cambio="puntos" if d.puntos else "%", ultima_sesion=_fecha(a.ultima_sesion),
        ultimo_cierre=_redondear(ultimo) if a.rentabilidad != "total" else None,
        cambio_1d=cambios[0], cambio_1m=cambios[1], cambio_3m=cambios[2], cambio_12m=cambios[3],
        distancia_maximo_12m=_pct(100.0 * (ultimo / maximo - 1.0)),
        distancia_maximo_historico=_pct(100.0 * (ultimo / float(c.max()) - 1.0)))


@registrar("get_resumen_mercado", EntradaResumen, version=version_datos, agentes=("macro", "equity", "cio"))
def get_resumen_mercado(entrada: EntradaResumen, fecha: date) -> SalidaResumen:
    """Foto del mercado en la fecha de consulta con un conjunto fijo de activos: bolsas, bonos, oro, petróleo, dólar y
    volatilidad. De cada uno, cambio a 1 día y a 1, 3 y 12 meses y distancia a máximos, en USD.
    Úsala para empezar un análisis o para «¿cómo está el mercado?». No tiene argumentos.
    No la uses para un activo concreto o para ver su historia (get_precios) ni para datos macro (get_serie).
    'rentabilidad' dice si el cambio incluye dividendos ('total') o no ('precio'); el VIX va en puntos, no en %."""
    carga = _cargar([a.ticker for a in ACTIVOS_RESUMEN], fecha)
    limite = pd.Timestamp(fecha) - pd.Timedelta(days=DIAS_SIN_DATOS)
    filas, sin_dato = [], []
    for d in ACTIVOS_RESUMEN:
        a = carga.activos.get(d.ticker)
        if a is None or a.ultima_sesion < limite:
            sin_dato.append(d)
        else:
            filas.append(_fila_resumen(a, d))
    fuera = {d.ticker for d in sin_dato}
    # Ni el ticker ni el aviso de un activo del conjunto que aún no cotiza: revelarían que existirá.
    avisos = [a for a in carga.avisos if not any(a.startswith(f"{t}: ") for t in fuera)]
    clases = {f.clase for f in filas}
    if vacias := [c for c in dict.fromkeys(d.clase for d in ACTIVOS_RESUMEN) if c not in clases]:
        avisos.insert(0, f"sin dato visible en la fecha para: {', '.join(vacias)}")
    for f in filas:
        v = carga.activos[f.ticker].sin_valor
        if len(v) and _fecha(v.index[-1]) > f.ultima_sesion:
            avisos.insert(0, f"{f.ticker}: su último cierre publicado, el {v.index[-1].date()}, fue {v.iloc[-1]:.2f}; su "
                             f"fila se queda en el {f.ultima_sesion.isoformat()} y no recoge ese movimiento")
    if len({f.ultima_sesion for f in filas}) > 1:
        ultima = max(f.ultima_sesion for f in filas)
        atrasados = [f.ticker for f in filas if f.ultima_sesion < ultima]
        negativos = [t for t in atrasados if len(v := carga.activos[t].sin_valor) and _fecha(v.index[-1]) > _fecha(
            carga.activos[t].ultima_sesion)]
        if otros := [t for t in atrasados if t not in negativos]:
            avisos.append(f"no todos llegan a la misma sesión: {_lista(otros)} acaba antes del {ultima.isoformat()} (su "
                          f"cierre se conoce al día siguiente o hubo festivo)")
    return SalidaResumen(tool="get_resumen_mercado", fecha_consulta=fecha, avisos=avisos, activos=filas,
                         citas=[c for c in carga.citas if c.id not in fuera])


# --- get_riesgo ---------------------------------------------------------------------------------
class EntradaRiesgo(EntradaTool):
    tickers: list[Ticker] = Field(min_length=1, max_length=10, description="Entre 1 y 10 tickers de Yahoo (p. ej. "
                                  "'SPY') o de Coinbase con prefijo 'cb:' (p. ej. 'cb:BTC-USD').")
    ventana: Literal["3m", "6m", "1a", "3a", "5a", "10a", "todo"] = Field(
        default="1a", description="Meses (m) o años (a) hacia atrás; 'todo' es toda la historia visible. Las crisis "
                                  "solo cuentan si caen dentro.")
    indice: Ticker | None = Field(default="SPY", description="Ticker de referencia para la beta; null para no "
                                                             "calcularla.")
    divisa: Divisa = Field(default="USD", description="'USD' convierte con el tipo de cambio visible; 'original' deja "
                                                      "la divisa de cotización.")


class RiesgoTicker(Modelo):
    ticker: str = Field(description="Ticker pedido.")
    encontrado: bool
    nombre: str | None = None
    rentabilidad: Rentabilidad | None = None
    divisa: str | None = None
    desde: date | None = Field(default=None, description="Sesión de partida de la ventana.")
    hasta: date | None = None
    n_rentabilidades: int = 0
    volatilidad_anual: float | None = Field(default=None, description="% anualizado, de rentabilidades diarias.")
    peor_caida: float | None = Field(default=None, description="% de máximo a mínimo dentro de la ventana (<= 0).")
    peor_caida_maximo: date | None = Field(default=None, description="Sesión del máximo previo.")
    peor_caida_minimo: date | None = None
    peor_caida_recuperada: date | None = Field(default=None, description="Sesión en que volvió al máximo; null si aún "
                                                                         "no lo ha hecho.")
    var_95_1d: float | None = Field(default=None, description="% a un día que solo se empeora 1 de cada 20 días.")
    perdida_media_cola_95_1d: float | None = Field(default=None, description="Media (%) de ese 5 % de peores días.")
    var_99_1d: float | None = None
    perdida_media_cola_99_1d: float | None = None
    beta: float | None = None
    correlacion_indice: float | None = None


class SalidaRiesgo(SalidaTool):
    ventana: str
    indice: str | None
    frecuencia_beta: Literal["diaria", "semanal"] | None = None
    tickers: list[RiesgoTicker]


def _pareja(a: pd.Series, b: pd.Series, *, semanal: bool) -> pd.DataFrame:
    """Rentabilidades de ``a`` y ``b`` entre sesiones comunes (cada una mide el mismo tramo en los dos)."""
    comunes = pd.concat([a.rename("a"), b.rename("b")], axis=1, join="inner").dropna()
    return (_semanal(comunes) if semanal else comunes).pct_change().dropna()


def _riesgo(a: Activo, ventana: str, indice: Activo | None, semanal: bool, avisos: list[str]) -> RiesgoTicker:
    fin = a.ultima_sesion
    inicio = None if ventana == "todo" else fin - pd.DateOffset(months=VENTANAS[ventana])
    c = _recorte(a.cierres, inicio)
    if inicio is not None and c.index[0] > inicio + pd.Timedelta(days=DIAS_SIN_DATOS):
        avisos.append(f"{a.ticker}: su historia visible empieza el {c.index[0].date()}, no cubre toda la ventana {ventana}")
    r = c.pct_change().dropna().to_numpy()
    base = {"ticker": a.pedido, "encontrado": True, "nombre": a.nombre, "rentabilidad": a.rentabilidad,
            "divisa": a.divisa, "desde": _fecha(c.index[0]), "hasta": _fecha(fin), "n_rentabilidades": len(r)}
    if len(r) < MIN_RENDIMIENTOS_VOL:
        avisos.append(f"{a.ticker}: solo {len(r)} rentabilidades en la ventana (mínimo {MIN_RENDIMIENTOS_VOL}): sin métricas")
        return RiesgoTicker(**base)
    anual = SESIONES_ANIO_CRIPTO if a.mercado.upper() == "CRYPTO" else SESIONES_ANIO
    caida, maximo, minimo, recuperada = peor_caida(c)
    (var95, cola95), (var99, cola99) = cola(r, 95), cola(r, 99)
    beta = corr = None
    if indice is not None:
        p = _pareja(c, _recorte(indice.cierres, inicio), semanal=semanal)
        if len(p) >= MIN_RENDIMIENTOS_VOL and p["b"].var() > 0:
            beta = float(p["a"].cov(p["b"]) / p["b"].var())
            corr = float(p["a"].corr(p["b"])) if p["a"].var() > 0 else None
        elif len(p) < MIN_RENDIMIENTOS_VOL:
            avisos.append(f"{a.ticker}: sin beta ni correlación: solo {len(p)} rentabilidades "
                          f"{'semanales' if semanal else 'diarias'} comunes con {indice.ticker} (mínimo "
                          f"{MIN_RENDIMIENTOS_VOL}); prueba una ventana más larga")
        else:
            avisos.append(f"{a.ticker}: sin beta ni correlación: {indice.ticker} no se movió en la ventana")
    return RiesgoTicker(
        **base, volatilidad_anual=_pct(100.0 * float(np.std(np.log1p(r), ddof=1)) * math.sqrt(anual)),
        peor_caida=_pct(caida), peor_caida_maximo=_fecha(maximo), peor_caida_minimo=_fecha(minimo),
        peor_caida_recuperada=_fecha(recuperada), var_95_1d=_pct(var95), perdida_media_cola_95_1d=_pct(cola95),
        var_99_1d=_pct(var99), perdida_media_cola_99_1d=_pct(cola99), beta=_redondear(beta, 3),
        correlacion_indice=_redondear(corr, 3))


@registrar("get_riesgo", EntradaRiesgo, version=version_datos, agentes=("equity", "risk", "portfolio"))
def get_riesgo(entrada: EntradaRiesgo, fecha: date) -> SalidaRiesgo:
    """Riesgo histórico de hasta 10 activos con lo conocido en la fecha de consulta: volatilidad anualizada, peor caída
    con sus fechas, beta y correlación frente a un índice, VaR y pérdida media en la cola a un día.
    Úsala para «¿cuánto puede perder?» o para comparar el riesgo de varios activos en la misma ventana.
    No la uses para el riesgo de una cartera con pesos (simular_cartera) ni para cómo se mueven entre sí
    (get_correlaciones). Si no sabes el ticker, búscalo con buscar_series.
    Es el pasado de la ventana, no una previsión: una ventana sin crisis da un riesgo demasiado bajo. Las pérdidas
    salen en negativo."""
    pedidos = list(dict.fromkeys(entrada.tickers))
    carga = _cargar([*pedidos, *([entrada.indice] if entrada.indice else [])], fecha, divisa=entrada.divisa)
    por_ticker = {a.ticker: a for a in carga.activos.values()}
    servidos = _servidos([*pedidos, *([entrada.indice] if entrada.indice else [])])
    indice = por_ticker.get(servidos[entrada.indice]) if entrada.indice else None
    avisos = list(carga.avisos)
    activos = {p: por_ticker[servidos[p]] for p in pedidos if servidos[p] in por_ticker}
    semanal = False
    if entrada.indice and indice is None:
        avisos.insert(0, f"sin beta: el índice {entrada.indice!r} no tiene datos en la fecha")
    elif indice is not None and activos:
        semanal = not simultaneos([indice, *activos.values()], indice.ultima_sesion)
        if semanal:
            avisos.insert(0, "mercados que cierran a horas distintas: la beta y la correlación usan rentabilidades "
                             "semanales (con diarias saldrían demasiado bajas)")
    if entrada.divisa == "original":
        avisos += _avisos_divisa([*activos.values(), *([indice] if indice else [])])
    filas = []
    for p in pedidos:
        if p not in activos:
            filas.append(RiesgoTicker(ticker=p, encontrado=False))
        else:
            filas.append(_riesgo(replace(activos[p], pedido=p), entrada.ventana, indice, semanal, avisos))
    return SalidaRiesgo(
        tool="get_riesgo", fecha_consulta=fecha, citas=carga.citas, avisos=avisos, ventana=entrada.ventana,
        indice=indice.ticker if indice else None,
        frecuencia_beta=None if indice is None else ("semanal" if semanal else "diaria"), tickers=filas)


# --- get_correlaciones --------------------------------------------------------------------------
class EntradaCorrelaciones(EntradaTool):
    tickers: list[Ticker] = Field(min_length=2, max_length=12, description="Entre 2 y 12 tickers de Yahoo o de "
                                                                           "Coinbase (prefijo 'cb:').")
    ventana: Literal["3m", "6m", "1a", "3a", "5a"] = Field(
        default="1a", description="Meses (m) o años (a). Se compara con la ventana igual de larga justo anterior.")
    divisa: Divisa = Field(default="USD", description="'USD' mide lo que ve un inversor en dólares (incluye la "
                                                      "divisa); 'original', cada activo en la suya.")


class ParCorrelacion(Modelo):
    a: str
    b: str
    correlacion: float
    anterior: float | None = Field(description="En la ventana anterior.")


class SalidaCorrelaciones(SalidaTool):
    ventana: str
    frecuencia: Literal["diaria", "semanal"] | None = Field(default=None, description="De las rentabilidades.")
    divisa: str
    desde: date | None = None
    hasta: date | None = None
    n_rentabilidades_min: int = Field(default=0, description="Del par con menos datos en la ventana.")
    orden: list[str] = Field(default_factory=list, description="Tickers de las filas y columnas de las matrices.")
    matriz: list[list[float | None]] = Field(default_factory=list, description="Correlaciones de la ventana.")
    cambio: list[list[float | None]] = Field(default_factory=list,
                                             description="Correlación de la ventana menos la de la anterior.")
    media: float | None = Field(default=None, description="Media de los pares distintos.")
    media_anterior: float | None = Field(default=None, description="La misma media en la ventana anterior.")
    par_mas_alto: ParCorrelacion | None = None
    par_mas_bajo: ParCorrelacion | None = None
    par_que_mas_cambia: ParCorrelacion | None = None


def _correlacion(a: Activo, b: Activo, inicio: pd.Timestamp, fin: pd.Timestamp, semanal: bool
                 ) -> tuple[float | None, int]:
    p = _pareja(_recorte(a.cierres, inicio, fin), _recorte(b.cierres, inicio, fin), semanal=semanal)
    if len(p) < MIN_RENDIMIENTOS_VOL or p["a"].std() < 1e-12 or p["b"].std() < 1e-12:
        return None, len(p)
    return float(p["a"].corr(p["b"])), len(p)


@registrar("get_correlaciones", EntradaCorrelaciones, version=version_datos, agentes=("risk", "portfolio"))
def get_correlaciones(entrada: EntradaCorrelaciones, fecha: date) -> SalidaCorrelaciones:
    """Matriz de correlaciones de 2 a 12 activos con lo conocido en la fecha de consulta y cuánto ha cambiado frente a la
    ventana anterior: sirve para ver si la cartera está diversificada o si todo empieza a moverse a la vez.
    Úsala con activos que ya hayas elegido. Lee 'frecuencia' y los avisos: con mercados de husos distintos usa
    rentabilidades semanales.
    No la uses para la beta o la volatilidad (get_riesgo) ni con series macro (get_serie). Si no sabes el ticker,
    búscalo con buscar_series. Una correlación no dice cuál causa cuál y sube en las crisis."""
    comun = {"tool": "get_correlaciones", "fecha_consulta": fecha, "ventana": entrada.ventana, "divisa": entrada.divisa}
    carga = _cargar(entrada.tickers, fecha, divisa=entrada.divisa)
    vivos = list(_separar_parados(carga, fecha).values())
    avisos = list(carga.avisos)
    if len(vivos) < 2:
        return SalidaCorrelaciones(**comun, citas=carga.citas,
                                   avisos=["hacen falta al menos 2 activos con datos en la fecha", *avisos])
    fin = min(a.ultima_sesion for a in vivos)
    meses = VENTANAS[entrada.ventana]
    inicio, previo = fin - pd.DateOffset(months=meses), fin - pd.DateOffset(months=2 * meses)
    semanal = not simultaneos(vivos, fin)
    if semanal:
        avisos.insert(0, "mercados que cierran a horas distintas: se usan rentabilidades semanales (con diarias las "
                         "correlaciones saldrían demasiado bajas)")
        if meses * 52 / 12 < MIN_RENDIMIENTOS_VOL:
            avisos.insert(0, f"la ventana {entrada.ventana} tiene muy pocas semanas: pide al menos '6m'")
    if len({a.mercado == "CRYPTO" for a in vivos}) > 1:
        avisos.append("cripto cotiza todos los días: solo cuentan las sesiones comunes con los demás mercados")
    if entrada.divisa == "original":
        avisos += _avisos_divisa(vivos)
    n = len(vivos)
    matriz: list[list[float | None]] = [[1.0 if i == j else None for j in range(n)] for i in range(n)]
    cambio: list[list[float | None]] = [[0.0 if i == j else None for j in range(n)] for i in range(n)]
    pares, observaciones, cortos = [], [], []
    for i in range(n):
        for j in range(i + 1, n):
            r, obs = _correlacion(vivos[i], vivos[j], inicio, fin, semanal)
            antes, _ = _correlacion(vivos[i], vivos[j], previo, inicio, semanal)
            observaciones.append(obs)
            if r is None:
                cortos.append(f"{vivos[i].ticker}/{vivos[j].ticker}")
                continue
            matriz[i][j] = matriz[j][i] = round(r, 2)
            if antes is not None:
                cambio[i][j] = cambio[j][i] = round(r - antes, 2)
            pares.append((vivos[i].ticker, vivos[j].ticker, r, antes))
    if cortos:
        avisos.append(f"sin correlación por falta de datos (mínimo {MIN_RENDIMIENTOS_VOL}) o de movimiento: {_lista(cortos, 5)}")
    if tarde := [a.ticker for a in vivos if a.cierres.index[0] > inicio + pd.Timedelta(days=DIAS_SIN_DATOS)]:
        avisos.append(f"historia visible más corta que la ventana en {_lista(tarde)}: sus pares usan menos datos")
    con_antes = [p for p in pares if p[3] is not None]
    if pares and len(con_antes) < len(pares):
        avisos.append(f"{len(pares) - len(con_antes)} de {len(pares)} pares sin dato en la ventana anterior: las dos "
                      f"medias solo son comparables si están los mismos pares")

    def par(p: tuple[str, str, float, float | None] | None) -> ParCorrelacion | None:
        return None if p is None else ParCorrelacion(a=p[0], b=p[1], correlacion=round(p[2], 2),
                                                     anterior=None if p[3] is None else round(p[3], 2))
    return SalidaCorrelaciones(
        **comun, citas=carga.citas, avisos=avisos, frecuencia="semanal" if semanal else "diaria",
        desde=_fecha(inicio), hasta=_fecha(fin), n_rentabilidades_min=min(observaciones),
        orden=[a.ticker for a in vivos], matriz=matriz, cambio=cambio,
        media=round(float(np.mean([p[2] for p in pares])), 2) if pares else None,
        media_anterior=round(float(np.mean([p[3] for p in con_antes])), 2) if con_antes else None,
        par_mas_alto=par(max(pares, key=lambda p: p[2], default=None)),
        par_mas_bajo=par(min(pares, key=lambda p: p[2], default=None)),
        par_que_mas_cambia=par(max(con_antes, key=lambda p: abs(p[2] - p[3]), default=None)))


# --- get_momentum -------------------------------------------------------------------------------
class EntradaMomentum(EntradaTool):
    grupo: Grupo | None = Field(default=None, description="Conjunto ya preparado de ETF: 'sectores' (EE. UU.), "
                                "'regiones', 'clases_de_activo' o 'factores'. O grupo o tickers, no los dos.")
    tickers: list[Ticker] | None = Field(default=None, min_length=2, max_length=30,
                                         description="Lista propia de 2 a 30 tickers, en vez de grupo.")
    orden: Literal["12-1", "12m", "6m", "3m", "1m"] = Field(
        default="12-1", description="Ventana que ordena. '12-1' es de hace 12 meses a hace 1 mes: salta el último mes, "
                                    "que suele revertir.")

    @model_validator(mode="after")
    def _uno(self):
        if (self.grupo is None) == (self.tickers is None):
            raise ValueError("pasa 'grupo' o 'tickers', uno de los dos y solo uno")
        return self


class FilaMomentum(Modelo):
    puesto: int | None = Field(description="1 es el mejor; null sin historia suficiente para la ventana que ordena.")
    ticker: str
    nombre: str | None
    rentabilidad: Rentabilidad
    momentum_12_1: float | None = Field(description="% de hace 12 meses a hace 1 mes.")
    rentabilidad_1m: float | None
    rentabilidad_3m: float | None
    rentabilidad_6m: float | None
    rentabilidad_12m: float | None


class SalidaMomentum(SalidaTool):
    grupo: str | None
    orden: str
    divisa: str = "USD"
    filas: list[FilaMomentum]


def momentum_12_1(cierres: pd.Series) -> float | None:
    """% entre el cierre de hace 12 meses y el de hace 1 mes."""
    antes, despues = _cierre_hace(cierres, 12), _cierre_hace(cierres, 1)
    return None if antes is None or despues is None else 100.0 * (despues / antes - 1.0)


@registrar("get_momentum", EntradaMomentum, version=version_datos, agentes=("equity", "portfolio"))
def get_momentum(entrada: EntradaMomentum, fecha: date) -> SalidaMomentum:
    """Ordena activos de más fuerte a más débil por su rentabilidad pasada, en USD y con lo conocido en la fecha de
    consulta: 12-1 meses (la medida habitual de momentum) y 1, 3, 6 y 12 meses.
    Úsala con un grupo ya preparado (sectores, regiones, clases_de_activo, factores) o con tu lista de tickers para
    «¿qué sectores lideran?».
    No la uses para un solo activo (get_precios) ni como previsión: el momentum se da la vuelta de golpe tras las
    caídas fuertes. Si no sabes un ticker, búscalo con buscar_series."""
    nombres = GRUPOS[entrada.grupo] if entrada.grupo else {}
    carga = _cargar(nombres or entrada.tickers, fecha)
    ausentes = [t for t in nombres if t not in carga.activos]
    vivos = _separar_parados(carga, fecha)
    # En un grupo declarado no se nombra lo que aún no cotiza (revelaría que existirá).
    avisos = [a for a in carga.avisos if not any(a.startswith(f"{t}: ") for t in ausentes)]
    if entrada.grupo:
        avisos.append("el grupo son los ETF de la lista fija del sistema con precio en la fecha, no todo el mercado"
                      if vivos else "ningún activo del grupo tiene datos en la fecha")
    calculo = {"12-1": momentum_12_1, **{f"{m}m": (lambda c, m=m: _rentabilidad(c, m)) for m in (1, 3, 6, 12)}}
    valores = {p: {k: f(a.cierres) for k, f in calculo.items()} for p, a in vivos.items()}
    clave = entrada.orden
    con = sorted((p for p in vivos if valores[p][clave] is not None), key=lambda p: (-valores[p][clave], p))
    sin = sorted(p for p in vivos if valores[p][clave] is None)
    if sin:
        avisos.append(f"sin historia para ordenar por {clave}: {_lista(sin)}")
    filas = [FilaMomentum(
        puesto=con.index(p) + 1 if p in con else None, ticker=vivos[p].ticker, nombre=nombres.get(p) or vivos[p].nombre,
        rentabilidad=vivos[p].rentabilidad, momentum_12_1=_pct(valores[p]["12-1"]), rentabilidad_1m=_pct(valores[p]["1m"]),
        rentabilidad_3m=_pct(valores[p]["3m"]), rentabilidad_6m=_pct(valores[p]["6m"]),
        rentabilidad_12m=_pct(valores[p]["12m"])) for p in [*con, *sin]]

    def construir(n: int) -> SalidaMomentum:
        recorte = [] if n == len(filas) else [
            f"respuesta recortada por tamaño: los {n} primeros de {len(filas)}. Pide menos tickers para ver el resto."]
        return SalidaMomentum(tool="get_momentum", fecha_consulta=fecha, citas=carga.citas, avisos=recorte + avisos,
                              grupo=entrada.grupo, orden=clave, filas=filas[:n])
    return _recortar(construir, len(filas))


# --- Constituyentes -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Tramo:
    ticker: str            # símbolo de Yahoo
    desde: pd.Timestamp    # desde cuándo se sabe que es miembro
    hasta: pd.Timestamp | None


def _fuente_local(indice: str) -> bool:
    """El S&P 500 sale de las tablas locales de ``sp500_master`` si están; si no, de fja05680 y Yahoo."""
    return indice == "sp500" and sp500_master.activa()


def _ruta_constituyentes(indice: str):
    return almacen.ruta_series(curada=True).parent.parent / "constituyentes" / f"{indice}.parquet"


def _tramos_visibles(indice: str, fecha: date) -> list[Tramo]:
    """Tramos de pertenencia conocidos en ``fecha`` (``catalogo_agentes._componentes_indices``): las altas futuras no
    salen y una baja futura se ve como tramo abierto."""
    from ingesta.mercados_series import catalogo_agentes as ca

    ruta = _ruta_constituyentes(indice)
    if not ruta.is_file():
        raise FileNotFoundError(f"no está {ruta}")
    conf = ca.cargar_config()["constituyentes"][indice]
    crudos = ca._componentes_indices(ruta.parent, {"constituyentes": {indice: conf}})
    f = pd.Timestamp(fecha)
    return sorted((Tramo(tk, d, h if h is not None and h <= f else None)
                   for tk, partes in crudos.items() if tk != "_nombres"
                   for parte in partes for _, d, h in ca.tramos_indices(parte) if d <= f),
                  key=lambda t: (t.ticker, t.desde))


def _identificador_posterior(ticker: str) -> bool:
    """Ticker con el sufijo Q de quiebra, que fja05680 pone también en los años anteriores: revela el futuro."""
    from ingesta.mercados_series.fuentes import constituyentes as c

    return ticker not in c.TICKERS_Q_DE_EPOCA and bool(c.PATRON_TICKER_POSTERIOR.match(ticker))


def _cita_constituyentes(indice: str, tramos: Sequence[Tramo]) -> Cita:
    ultima = max((max(t.desde, t.hasta or t.desde) for t in tramos), default=None)
    if _fuente_local(indice):
        return Cita(fuente=f"{sp500_master.FUENTE}/miembros.parquet", id=indice, fecha_publicacion=_fecha(ultima),
                    huella=huella_fichero(sp500_master.ruta("miembros")))
    return Cita(fuente=f"{FUENTE_CONSTITUYENTES}/{indice}.parquet", id=indice, fecha_publicacion=_fecha(ultima),
                huella=huella_fichero(_ruta_constituyentes(indice)))


def leer_miembros(indice: str, fecha: date) -> tuple[list[str], list[Tramo], Cita]:
    """ÚNICO punto de lectura de la composición: ``(miembros en la fecha, tramos conocidos hasta ella, cita)``.

    Para cambiar de fuente basta con devolver lo mismo: tickers de Yahoo y nada que se supiera después de ``fecha``.
    Dependen también de la fuente ``_identificador_posterior`` y ``_avisos_composicion``."""
    if _fuente_local(indice):
        tramos = [Tramo(r.clave, r.desde, None if pd.isna(r.hasta) else r.hasta)
                  for r in sp500_master.tramos_en(fecha).itertuples()]
    else:
        tramos = _tramos_visibles(indice, fecha)
    tramos.sort(key=lambda t: (sp500_master.es_codigo(t.ticker), t.ticker, t.desde))   # los códigos, al final
    return list(dict.fromkeys(t.ticker for t in tramos if t.hasta is None)), tramos, _cita_constituyentes(indice, tramos)


def _aviso_sin_composicion(indice: str) -> str:
    if indice == "sp500":
        anio = 1990 if _fuente_local(indice) else 1996
        return f"sin composición visible del S&P 500 en esta fecha: su historia empieza en enero de {anio}"
    return (f"sin composición visible del {INDICES[indice]} en esta fecha: solo el S&P 500 tiene historia. No la "
            f"sustituyas por la que recuerdes")


def _avisos_composicion(indice: str, fecha: date) -> list[str]:
    if indice != "sp500":
        return [f"la composición del {INDICES[indice]} es una única foto: no hay altas ni bajas, ni vale para fechas "
                f"anteriores (sesgo de supervivencia)"]
    from ingesta.mercados_series import estado_3b as e

    if _fuente_local(indice):
        avisos = ["un cambio de ticker no aparece como alta ni como baja"]
        if pd.Timestamp(fecha) < sp500_master.LISTAS[0]:
            avisos.append("los tickers anteriores a 2007 no están todos comprobados: alguno puede ser posterior; no "
                          "deduzcas nada de él")
        if pd.Timestamp(fecha) > sp500_master.FIN_ORIGEN:
            avisos.append(f"composición y precios de dos fuentes, unidas el {sp500_master.FIN_ORIGEN:%Y-%m-%d}")
        return avisos
    avisos = ["algunas empresas figuran con un ticker posterior al de entonces (cambio de nombre): no deduzcas nada de él"]
    if not sp500_master.obligada_fja():
        log.warning("faltan las tablas del S&P 500 histórico: se usa la fuente de reserva. Bájalas con: %s",
                    sp500_master.ORDEN_BAJAR)
        avisos.insert(0, AVISO_RESERVA)
    tramos = _tramos_visibles(indice, fecha) if _ruta_constituyentes(indice).is_file() else []
    ultimo = max((f"{max(t.desde, t.hasta or t.desde):%Y-%m-%d}" for t in tramos), default="")
    pendientes = [(d, a, b) for d, a, b in e.CAMBIOS_SP500_POSTERIORES if ultimo < d <= fecha.isoformat()]
    if not pendientes:
        return avisos
    detalle = "; ".join(f"{d}: entran {', '.join(a) or 'ninguno'}, salen {', '.join(b) or 'ninguno'}"
                        for d, a, b in pendientes)
    return [*avisos, f"la fuente no recoge los cambios del S&P 500 posteriores al {e.ULTIMO_CAMBIO_FJA}; estos faltan en la "
            f"lista: {detalle}"]


class EntradaConstituyentes(EntradaTool):
    indice: Indice = Field(description="Índice. Solo 'sp500' tiene historia; los demás son una foto reciente.")
    meses_cambios: int = Field(default=12, ge=0, le=60, description="Meses hacia atrás de altas y bajas.")


class CambioIndice(Modelo):
    fecha: date
    altas: list[str]
    bajas: list[str]


class SalidaConstituyentes(SalidaTool):
    indice: str
    nombre: str
    encontrado: bool
    n_miembros: int = Field(default=0, description="Tickers; una empresa con dos clases de acciones cuenta dos veces.")
    miembros: list[str] = Field(default_factory=list, description="Tickers para get_precios. Los 'EMP' con siete cifras "
                                "son códigos de empresa: valen igual que un ticker. Estar aquí no garantiza que haya "
                                "precio.")
    miembros_sin_ticker: int = Field(default=0, description="Miembros cuyo ticker de entonces no se conoce: salen con su "
                                                            "código de empresa, si lo hay.")
    ultimo_cambio: date | None = Field(default=None, description="Último cambio de composición conocido.")
    cambios: list[CambioIndice] = Field(default_factory=list, description="Los más recientes primero.")


@registrar("get_constituyentes", EntradaConstituyentes, version=version_datos, agentes=("equity",))
def get_constituyentes(entrada: EntradaConstituyentes, fecha: date) -> SalidaConstituyentes:
    """Empresas que formaban un índice en la fecha de consulta, con las altas y bajas recientes. El S&P 500 tiene
    historia desde 1990; de los demás solo hay una foto del 2026-10-13 y antes de ese día no devuelve nada.
    Úsala para saber qué acciones podías elegir entonces, sin usar la lista de hoy.
    No la uses para el sector ni el peso de cada empresa (no los hay), para precios (get_precios) ni para la salud del
    índice (get_amplitud). Para el ticker de una empresa, buscar_series.
    Un cambio de ticker puede aparecer como una baja y un alta del mismo día."""
    comun = {"tool": "get_constituyentes", "fecha_consulta": fecha, "indice": entrada.indice,
             "nombre": INDICES[entrada.indice]}
    miembros, tramos, cita = leer_miembros(entrada.indice, fecha)
    if not miembros:
        return SalidaConstituyentes(**comun, encontrado=False, citas=[cita],
                                    avisos=[_aviso_sin_composicion(entrada.indice)])
    avisos = _avisos_composicion(entrada.indice, fecha)
    ocultos = [t for t in miembros if _identificador_posterior(t)]
    if codigos := sum(map(sp500_master.es_codigo, miembros)):
        avisos.append(f"{codigos} miembros van con un código de empresa (EMP…) porque su ticker de entonces no está "
                      f"comprobado: úsalo como un ticker y no intentes adivinar qué empresa es")
    if ocultos:
        avisos.append(f"{len(ocultos)} miembros sin ticker de la época en la fuente: cuentan, pero no se nombran")
    corte = pd.Timestamp(fecha) - pd.DateOffset(months=entrada.meses_cambios)
    inicio = min(t.desde for t in tramos)   # la carga inicial no son altas
    dias: dict[pd.Timestamp, tuple[list[str], list[str]]] = {}
    ultimo = None
    for t in tramos:
        for dia, lado in ((t.desde if t.desde > inicio else None, 0), (t.hasta, 1)):
            if dia is None:
                continue
            ultimo = dia if ultimo is None else max(ultimo, dia)
            if dia > corte:
                dias.setdefault(dia, ([], []))[lado].append(
                    "(sin ticker de la época)" if _identificador_posterior(t.ticker) else t.ticker)
    cambios = [CambioIndice(fecha=_fecha(d), altas=sorted(a), bajas=sorted(b)) for d, (a, b) in
               sorted(dias.items(), reverse=True)]

    def construir(n: int) -> SalidaConstituyentes:
        recorte = [] if n == len(cambios) else [
            f"respuesta recortada por tamaño: los {n} cambios más recientes de {len(cambios)}; baja meses_cambios"]
        return SalidaConstituyentes(
            **comun, encontrado=True, citas=[cita], avisos=recorte + avisos, n_miembros=len(miembros),
            miembros=[m for m in miembros if m not in ocultos], miembros_sin_ticker=len(ocultos) + codigos,
            ultimo_cambio=_fecha(ultimo), cambios=cambios[:n])
    return _recortar(construir, len(cambios))


# --- get_amplitud -------------------------------------------------------------------------------
SESIONES_MEDIA = 200
SESIONES_52S = 252
DIAS_LECTURA = 450   # días naturales: cubre 252 sesiones con holgura


class EntradaAmplitud(EntradaTool):
    indice: Indice = Field(default="sp500", description="Índice. Solo 'sp500' tiene historia.")


class CoberturaIndice(Modelo):
    miembros: int = Field(description="Miembros del índice en la fecha.")
    con_precio: int = Field(description="Con precio reciente y fiable.")
    con_media_200: int = Field(description=f"Con {SESIONES_MEDIA} sesiones: base de pct_sobre_media_200.")
    con_52_semanas: int = Field(description=f"Con {SESIONES_52S} sesiones: base de los máximos y mínimos.")
    pct_con_precio: float


class SalidaAmplitud(SalidaTool):
    indice: str
    nombre: str
    encontrado: bool
    ultima_sesion: date | None = None
    cobertura: CoberturaIndice | None = None
    pct_sobre_media_200: float | None = Field(default=None, description="% de miembros con el cierre por encima de su "
                                                                        "media de 200 sesiones.")
    pct_sobre_media_50: float | None = None
    nuevos_maximos_52s: int | None = Field(default=None, description="Miembros cuyo cierre es el más alto de 252 "
                                                                     "sesiones.")
    nuevos_minimos_52s: int | None = None
    pct_suben_dia: float | None = Field(default=None, description="% que cerró por encima de la sesión anterior.")


def _leer_ventana(ticker: str, fecha: date) -> pd.DataFrame | None:
    """Filas de ``ticker`` publicadas en los ``DIAS_LECTURA`` días hasta ``fecha`` (el futuro no sale del disco)."""
    import pyarrow.parquet as pq

    f = pd.Timestamp(fecha)
    filtros = [("fecha_publicacion", "<=", f.to_datetime64()),
               ("fecha_publicacion", ">", (f - pd.Timedelta(days=DIAS_LECTURA)).to_datetime64())]
    d = pq.read_table(almacen.ruta_precios("yahoo", ticker, curada=True), columns=list(timegate.COLUMNAS_CIERRES),
                      filters=filtros).to_pandas()
    return d if len(d) else None


def leer_precios_miembros(miembros: Iterable[str], fecha: date) -> Iterator[tuple[str, pd.DataFrame, str]]:
    """ÚNICO punto de lectura de los precios de los miembros: ``(ticker, precios, huella)`` de los que los tienen.

    Para cambiar de fuente basta con dar ``timegate.COLUMNAS_CIERRES`` del contrato (as-traded), de un ticker y solo con ``fecha_publicacion <= fecha``, y poner su nombre en ``FUENTE_PRECIOS_MIEMBROS``."""
    miembros = list(miembros)
    if _fuente_local("sp500"):
        t = sp500_master.tramos_en(fecha)
        ids = dict(zip(t.loc[t["hasta"].isna(), "clave"], t.loc[t["hasta"].isna(), "id"], strict=True))
        propios = {tk: ids[tk] for tk in miembros if tk in ids}
        ventana = sp500_master.leer_ventana(list(propios.values()), fecha, DIAS_LECTURA, timegate.COLUMNAS_CIERRES)
        huella = huella_fichero(sp500_master.ruta("precios")) or sp500_master.FUENTE
        yield from ((tk, ventana[i], huella) for tk, i in propios.items() if i in ventana)
        miembros = [tk for tk in miembros if tk not in propios]
    guardados = set(almacen.tickers_guardados("yahoo", curada=True))
    for tk in miembros:
        if tk in guardados and not _identificador_posterior(tk) and (d := _leer_ventana(tk, fecha)) is not None:
            yield tk, d, huella_fichero(almacen.ruta_precios("yahoo", tk, curada=True)) or tk


def _amplitud_de(aj: CierresAjustados) -> dict[str, Any]:
    """Señales de un miembro con el cierre ajustado por splits (rentabilidad de precio)."""
    c = aj.close_aj_splits
    c = c[c > 0]
    anio = c[-SESIONES_52S:]
    return {
        "sesion": aj.sesion[-1],
        "m200": c[-1] > c[-SESIONES_MEDIA:].mean() if len(c) >= SESIONES_MEDIA else None,
        "m50": c[-1] > c[-50:].mean() if len(c) >= 50 else None,
        "maximo": c[-1] >= anio.max() if len(c) >= SESIONES_52S else None,
        "minimo": c[-1] <= anio.min() if len(c) >= SESIONES_52S else None,
        "sube": c[-1] > c[-2] if len(c) > 1 else None}


def _mediana(x: np.ndarray) -> float:
    """Mediana sin contar los nulos (la de pandas); nulo si no queda nada."""
    x = x[~np.isnan(x)]
    return float(np.median(x)) if len(x) else math.nan


def _miembros_fiables(indice: str, miembros: Sequence[str], fecha: date) -> tuple[dict[str, tuple[CierresAjustados, str]], int]:
    """``({ticker: (precios ajustados a la fecha, huella)}, dudosos)`` de los miembros con precio vivo.

    Dudoso: con la fuente de reserva, un precio que no parece el suyo (serie sospechosa u otra empresa con el mismo
    ticker). Con la principal no los hay: cada precio es de su empresa."""
    from ingesta.mercados_series import supervivencia as s

    filtrar = not _fuente_local(indice)
    sospechosos = {t for t, x in _fichas(miembros).items()
                   if "serie sospechosa" in str(x.get("avisos") or "")} if filtrar else set()
    buenos: dict[str, tuple[CierresAjustados, str]] = {}
    dudosos = 0
    for tk, d, huella in leer_precios_miembros(miembros, fecha):
        aj = timegate.cierres_a_fecha(d, fecha)
        if not len(aj.sesion) or (pd.Timestamp(fecha) - pd.Timestamp(aj.fecha_publicacion[-1])).days >= s.DIAS_VIVO:
            continue
        if not (aj.close_aj_splits > 0).any():
            continue
        if tk in sospechosos or (filtrar and indice == "sp500" and (
                _mediana(aj.close) < s.CIERRE_MINIMO or _mediana(aj.close * aj.volume) < s.EFECTIVO_MINIMO)):
            dudosos += 1
            continue
        buenos[tk] = aj, huella
    return buenos, dudosos


def _avisos_cobertura(n: int, con: int, dudosos: int) -> list[str]:
    avisos = [f"sesgo de supervivencia: {n - con} de {n} miembros de la fecha no tienen precio utilizable "
              f"({100.0 * (n - con) / n:.1f} %) y no cuentan. Suelen ser empresas compradas o quebradas después: el "
              f"resultado puede parecer mejor de lo que fue"] if con < n else []
    if 100.0 * con / n < 60:
        avisos.insert(0, "cobertura baja: usa el resultado solo como orientación")
    if dudosos:
        avisos.append(f"{dudosos} de ellos tienen un precio que no parece el suyo (serie dudosa u otra empresa con el "
                      f"mismo ticker) y quedan fuera")
    return avisos


def _cita_miembros(indice: str, fiables: dict[str, tuple[CierresAjustados, str]]) -> Cita:
    h = hashlib.sha256()
    for tk in sorted(fiables):
        h.update(fiables[tk][1].encode())
    return Cita(fuente=f"{sp500_master.FUENTE}/precios.parquet" if _fuente_local(indice) else FUENTE_PRECIOS_MIEMBROS,
                id=f"{len(fiables)} miembros", huella=h.hexdigest(),
                fecha_publicacion=_fecha(max(aj.fecha_publicacion[-1] for aj, _ in fiables.values())))


def _porcentaje(valores: list[bool]) -> float | None:
    return round(100.0 * sum(valores) / len(valores), 1) if valores else None


@registrar("get_amplitud", EntradaAmplitud, version=version_datos, agentes=("equity", "risk"))
def get_amplitud(entrada: EntradaAmplitud, fecha: date) -> SalidaAmplitud:
    """Amplitud de un índice en la fecha de consulta: qué parte de sus miembros de entonces cotiza por encima de su media
    de 200 y de 50 sesiones y cuántos marcan máximos o mínimos de 52 semanas.
    Úsala para saber si una subida o una caída es general o de pocas empresas.
    No la uses para la rentabilidad del índice (get_precios o get_resumen_mercado) ni para la lista de miembros
    (get_constituyentes). Solo el S&P 500 tiene historia (desde 1990).
    Mira siempre 'cobertura': faltan precios de empresas que salieron del índice, sobre todo en años antiguos, y eso
    hace que el resultado parezca mejor de lo que fue. Usa precios sin dividendos."""
    comun = {"tool": "get_amplitud", "fecha_consulta": fecha, "indice": entrada.indice,
             "nombre": INDICES[entrada.indice]}
    miembros, _, cita = leer_miembros(entrada.indice, fecha)
    if not miembros:
        return SalidaAmplitud(**comun, encontrado=False, citas=[cita], avisos=[_aviso_sin_composicion(entrada.indice)])
    fiables, dudosos = _miembros_fiables(entrada.indice, miembros, fecha)
    senales = {tk: _amplitud_de(aj) for tk, (aj, _) in fiables.items()}

    def valores(campo: str) -> list[bool]:
        return [bool(x[campo]) for x in senales.values() if x[campo] is not None]
    n, con = len(miembros), len(senales)
    cobertura = CoberturaIndice(miembros=n, con_precio=con, con_media_200=len(valores("m200")),
                                con_52_semanas=len(valores("maximo")), pct_con_precio=round(100.0 * con / n, 1))
    avisos = _avisos_cobertura(n, con, dudosos)
    avisos += _avisos_composicion(entrada.indice, fecha)
    if not senales:
        return SalidaAmplitud(**comun, encontrado=True, citas=[cita], avisos=avisos, cobertura=cobertura)
    return SalidaAmplitud(
        **comun, encontrado=True, citas=[cita, _cita_miembros(entrada.indice, fiables)], avisos=avisos,
        cobertura=cobertura, ultima_sesion=_fecha(max(x["sesion"] for x in senales.values())),
        pct_sobre_media_200=_porcentaje(valores("m200")), pct_sobre_media_50=_porcentaje(valores("m50")),
        nuevos_maximos_52s=sum(valores("maximo")) if valores("maximo") else None,
        nuevos_minimos_52s=sum(valores("minimo")) if valores("minimo") else None,
        pct_suben_dia=_porcentaje(valores("sube")))


# --- comparar_acciones --------------------------------------------------------------------------
Medida = Literal["momentum_12_1", "rentabilidad_12m", "rentabilidad_6m", "rentabilidad_3m", "rentabilidad_1m",
                 "volatilidad_12m", "caida_desde_maximo_12m", "distancia_media_200", "efectivo_diario_musd"]
MEDIDAS: tuple[str, ...] = Medida.__args__
SESIONES_EFECTIVO_3M = 63      # ``efectivo_diario_musd``
MIN_OBS_VOL_ANUAL = 200


class EntradaComparar(EntradaTool):
    ordenar_por: Medida = Field(default="momentum_12_1", description="Medida que ordena. 'momentum_12_1': de hace 12 "
                                "meses a hace 1. 'distancia_media_200': % del cierre sobre su media de 200 sesiones. "
                                "'efectivo_diario_musd': millones de USD negociados al día.")
    sentido: Literal["mayor_a_menor", "menor_a_mayor"] = "mayor_a_menor"
    n: int = Field(default=20, ge=1, le=50, description="Cuántas acciones devolver.")
    volatilidad_max: float | None = Field(default=None, gt=0, description="Solo acciones con volatilidad_12m hasta este %.")
    efectivo_min_musd: float | None = Field(default=None, gt=0, description="Solo acciones con al menos este efectivo "
                                                                            "diario, en millones de USD.")
    solo_sobre_media_200: bool = Field(default=False, description="Solo acciones por encima de su media de 200 sesiones.")
    incluir: list[Ticker] | None = Field(default=None, max_length=10, description="Tickers o códigos que quieres ver "
                                         "aunque no estén entre los primeros (p. ej. los que ya tienes en cartera).")


class FilaAccion(Modelo):
    puesto: int | None = Field(description="1 es la primera en el orden pedido; null si no pasa los filtros o le falta "
                                           "historia.")
    ticker: str
    momentum_12_1: float | None
    rentabilidad_1m: float | None
    rentabilidad_3m: float | None
    rentabilidad_6m: float | None
    rentabilidad_12m: float | None
    volatilidad_12m: float | None = Field(description="Anualizada, de rentabilidades diarias.")
    caida_desde_maximo_12m: float | None
    distancia_media_200: float | None
    efectivo_diario_musd: float | None = Field(description="Mediana de 3 meses.")


class Reparto(Modelo):
    """Dónde cae el conjunto de los miembros: 25 %, mitad y 75 %."""

    medida: str
    p25: float
    mediana: float
    p75: float


class SalidaComparar(SalidaTool):
    encontrado: bool
    ordenado_por: str
    sentido: str
    ultima_sesion: date | None = None
    miembros: int = Field(default=0, description="Miembros del S&P 500 en la fecha.")
    comparados: int = Field(default=0, description="Con precio, historia suficiente y dentro de los filtros.")
    reparto: list[Reparto] = Field(default_factory=list, description="Sobre todos los miembros con precio, sin filtros.")
    acciones: list[FilaAccion] = Field(default_factory=list)


@lru_cache(maxsize=256)
def _hace_meses(fin: np.datetime64, meses: int) -> np.datetime64:
    """``fin`` menos ``meses`` de calendario (casi todos los miembros comparten la última sesión)."""
    return (pd.Timestamp(fin) - pd.DateOffset(months=meses)).to_datetime64()


def _medidas_accion(aj: CierresAjustados) -> dict[str, float | None]:
    """Medidas de una acción con el cierre de ajuste total (dividendos reinvertidos); todo en %, salvo el efectivo."""
    validos = aj.close_aj_total > 0
    v, dias = aj.close_aj_total[validos], aj.sesion[validos]
    fin = dias[-1]

    def hace(meses: int) -> int | None:
        """Posición del último cierre de hace ``meses`` (la regla de ``_cierre_hace``, sin recorrer la serie)."""
        objetivo = _hace_meses(fin, meses)
        i = int(dias.searchsorted(objetivo, side="right")) - 1
        return i if i >= 0 and dias[i] >= objetivo - np.timedelta64(TOLERANCIA_PRECIO_DIAS, "D") else None

    def rent(desde: int | None, hasta: int | None) -> float | None:
        return None if desde is None or hasta is None else 100.0 * (float(v[hasta]) / float(v[desde]) - 1.0)
    pos = {m: hace(m) for m in (1, 3, 6, 12)}
    ultimo, anio = float(v[-1]), v[max(int(dias.searchsorted(_hace_meses(fin, 12), side="right")) - 1, 0):]
    r = np.diff(np.log(anio))
    # el volumen as-traded va con el cierre as-traded
    efectivo = _mediana((aj.close * aj.volume)[-SESIONES_EFECTIVO_3M:])
    return {
        "momentum_12_1": rent(pos[12], pos[1]), **{f"rentabilidad_{m}m": rent(i, -1) for m, i in pos.items()},
        "volatilidad_12m": 100.0 * float(np.std(r, ddof=1)) * math.sqrt(SESIONES_ANIO)
        if len(r) >= MIN_OBS_VOL_ANUAL else None,
        "caida_desde_maximo_12m": 100.0 * (ultimo / float(anio.max()) - 1.0),
        "distancia_media_200": 100.0 * (ultimo / float(v[-SESIONES_MEDIA:].mean()) - 1.0)
        if len(v) >= SESIONES_MEDIA else None,
        "efectivo_diario_musd": None if math.isnan(efectivo) else efectivo / 1e6}


@registrar("comparar_acciones", EntradaComparar, version=version_datos, agentes=("equity", "portfolio"))
def comparar_acciones(entrada: EntradaComparar, fecha: date) -> SalidaComparar:
    """Compara a la vez todas las acciones que formaban el S&P 500 en la fecha de consulta y las ordena por la medida que
    elijas: momentum, rentabilidad, volatilidad, caída desde máximos, distancia a su media de 200 sesiones o efectivo
    negociado. En USD y con dividendos.
    Úsala para elegir candidatas entre las que se podían comprar entonces y para saber en qué puesto está una acción.
    No la uses para sectores, países u otros activos (get_momentum), para un solo activo (get_precios) ni como previsión:
    son datos pasados. No da valoración ni beneficios.
    'reparto' dice qué es normal ese día. Un ticker 'EMP' con siete cifras es un código de empresa y vale en get_precios."""
    comun = {"tool": "comparar_acciones", "fecha_consulta": fecha, "ordenado_por": entrada.ordenar_por,
             "sentido": entrada.sentido}
    miembros, _, cita = leer_miembros("sp500", fecha)
    if not miembros:
        return SalidaComparar(**comun, encontrado=False, citas=[cita], avisos=[_aviso_sin_composicion("sp500")])
    fiables, dudosos = _miembros_fiables("sp500", miembros, fecha)
    avisos = [*_avisos_cobertura(len(miembros), len(fiables), dudosos), *_avisos_composicion("sp500", fecha)]
    if not fiables:
        return SalidaComparar(**comun, encontrado=True, citas=[cita], avisos=avisos, miembros=len(miembros))
    valores = {tk: _medidas_accion(aj) for tk, (aj, _) in fiables.items()}
    clave = entrada.ordenar_por

    def pasa(v: dict[str, float | None]) -> bool:
        vol, efectivo, media = v["volatilidad_12m"], v["efectivo_diario_musd"], v["distancia_media_200"]
        return (v[clave] is not None
                and (entrada.volatilidad_max is None or (vol is not None and vol <= entrada.volatilidad_max))
                and (entrada.efectivo_min_musd is None or (efectivo is not None and efectivo >= entrada.efectivo_min_musd))
                and (not entrada.solo_sobre_media_200 or (media is not None and media > 0)))
    signo = -1.0 if entrada.sentido == "mayor_a_menor" else 1.0
    orden = sorted((tk for tk, v in valores.items() if pasa(v)), key=lambda tk: (signo * valores[tk][clave], tk))
    if sin := sum(v[clave] is None for v in valores.values()):
        avisos.append(f"{sin} miembros sin historia suficiente para {clave}: fuera del orden")
    if not orden:
        avisos.insert(0, "ninguna acción cumple los filtros: relájalos")
    puestos = {tk: i for i, tk in enumerate(orden, 1)}
    extra = []
    for pedido in dict.fromkeys(entrada.incluir or ()):
        tk = next((x for x in valores if x.lower() == pedido.lower()), None)
        if tk is None and (id_ := sp500_master.identificar(pedido.upper(), fecha)) in valores:
            tk = id_
            avisos.append(f"{pedido} figura con su código de empresa: {id_}")
        if tk is None:
            avisos.append(f"{pedido}: no era miembro del S&P 500 con precio en la fecha")
        elif puestos.get(tk, entrada.n + 1) > entrada.n:
            extra.append(tk)
    reparto = []
    for medida in MEDIDAS:
        x = [v[medida] for v in valores.values() if v[medida] is not None]
        if x:
            p25, p50, p75 = (_pct(float(q)) for q in np.percentile(x, (25, 50, 75)))
            reparto.append(Reparto(medida=medida, p25=p25, mediana=p50, p75=p75))

    def construir(n: int) -> SalidaComparar:
        recorte = [] if n == min(entrada.n, len(orden)) else [f"respuesta recortada por tamaño: las {n} primeras"]
        vistas = [*orden[:n], *(tk for tk in extra if tk not in orden[:n])]
        return SalidaComparar(
            **comun, encontrado=True, citas=[cita, _cita_miembros("sp500", fiables)], avisos=recorte + avisos,
            ultima_sesion=_fecha(max(aj.sesion[-1] for aj, _ in fiables.values())), miembros=len(miembros),
            comparados=len(orden), reparto=reparto, acciones=[
                FilaAccion(puesto=puestos.get(tk), ticker=tk, **{k: _pct(v) for k, v in valores[tk].items()})
                for tk in vistas])
    return _recortar(construir, min(entrada.n, len(orden)))


# --- simular_cartera ----------------------------------------------------------------------------
MESES_REBALANCEO = {"mensual": 1, "trimestral": 3, "anual": 12, "nunca": 12}
MAX_CONTROLES = 800         # controles por ticker: unos 12 s de cálculo
ANIOS_POR_DEFECTO = 10
DIAS_MINIMOS = 90
DIAS_HUECO_FX = 21          # días sin publicar un tipo de cambio que ya son un hueco (el de la Fed es semanal)
_CLASES_NO_INVERTIBLES = ("indice", "volatilidad", "divisa", "futuro")
_CLASE_COSTE = {"accion": "EQUITY", "etf": "ETF", "etp": "ETF_UCITS", "fondo": "MUTUALFUND", "cripto": "CRYPTO"}
_MERCADOS_EEUU = ("ARCX", "XNAS", "XNYS", "BATS", "NAV_US")
_MESES_ANCLA = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
EFECTIVO_MINIMO_OPERAR = 100_000.0   # USD al día: mediana de las últimas ``SESIONES_OPERABLE`` sesiones
CIERRE_MINIMO_OPERAR = 1.0            # USD, el que se vio en pantalla
SESIONES_OPERABLE = 21                # un mes
AVISO_HISTORIA = ("es historia hasta la fecha de consulta, no una predicción: que una cartera fuera bien no dice que "
                  "vaya a ir bien, y elegir los pesos mirando estos resultados los hace parecer mejores")


#: Los límites se comprueban en el validador (mensaje en claro); aquí, solo para el esquema que ve el LLM.
Peso = Annotated[float, WithJsonSchema({"type": "number", "exclusiveMinimum": 0, "maximum": 100})]


class EntradaSimular(EntradaTool):
    pesos: dict[str, Peso] = Field(
        min_length=1, max_length=10, description="Peso de cada ticker en %, positivos y que sumen 100. Ejemplo: "
                                                 "{\"SPY\": 60, \"IEF\": 40}. Para dejar liquidez, usa un ETF de "
                                                 "letras como BIL.")
    rebalanceo: Literal["mensual", "trimestral", "anual", "nunca"] = Field(
        default="anual", description="Cada cuánto se vuelve a los pesos pedidos, contando desde el inicio.")
    desde: date | None = Field(default=None, description=f"Inicio (AAAA-MM-DD); se invierte al primer fin de mes desde "
                                                         f"ese día. Para «desde enero de 2010» pasa 2010-01-01: invierte el "
                                                         f"2010-01-29. Di en la respuesta el `desde` que devuelve la tool. Sin "
                                                         f"él, {ANIOS_POR_DEFECTO} años antes de la consulta.")
    broker: Literal["degiro", "ibkr", "sin_costes"] = Field(
        default="degiro", description="Tarifa de los costes. 'sin_costes' solo para medir cuánto pesan.")

    @field_validator("pesos")
    @classmethod
    def _suman_100(cls, pesos: dict[str, float]) -> dict[str, float]:
        limpios: dict[str, float] = {}
        for t, w in pesos.items():
            if not t.strip():
                raise ValueError("hay un ticker vacío")
            if not 0 < w <= 100:
                raise ValueError(f"el peso de {t.strip()} es {w:g} y tiene que ser mayor que 0 y como mucho 100 (no hay "
                                 f"posiciones cortas ni apalancamiento)")
            limpios[t.strip()] = limpios.get(t.strip(), 0.0) + w
        suma = sum(limpios.values())
        if abs(suma - 100.0) > 0.5:
            pista = " (van en %: 60, no 0.6)" if abs(suma - 1.0) < 0.01 else ""
            raise ValueError(f"los pesos suman {suma:g} y tienen que sumar 100{pista}")
        return limpios


class MetricasCartera(Modelo):
    rentabilidad_anual: float = Field(description="% anual compuesto, total (con dividendos) y después de costes.")
    rentabilidad_acumulada: float = Field(description="% de todo el periodo.")
    volatilidad_anual: float
    peor_caida: float = Field(description="% de máximo a mínimo (<= 0).")
    peor_caida_maximo: date
    peor_caida_minimo: date
    peor_caida_recuperada: date | None = Field(description="null si aún no ha vuelto al máximo.")
    n_operaciones: int = Field(description="Compra inicial más cada fecha de rebalanceo, aunque ese día no hiciera "
                                           "falta mover nada.")
    coste_total_usd: float
    coste_total_pct: float = Field(description="Coste total en % del capital inicial.")


class AnioCartera(Modelo):
    anio: int
    cartera: float
    sesenta_cuarenta: float | None


class SalidaSimular(SalidaTool):
    simulada: bool
    divisa: str = "USD"
    ejecucion: str = "se decide al cierre de un día y se opera a la apertura de la sesión siguiente"
    broker: str
    rebalanceo: str
    capital_inicial_eur: float | None = None
    desde: date | None = Field(default=None, description="Inicio real de la simulación.")
    hasta: date | None = None
    cartera: MetricasCartera | None = None
    comparacion_60_40: MetricasCartera | None = Field(
        default=None, description="60 % SPY y 40 % AGG con rebalanceo anual, mismas fechas y costes.")
    por_anio: list[AnioCartera] = Field(default_factory=list, description="% de cada año; el primero y el último "
                                                                          "pueden ser parciales.")


def _frecuencia(rebalanceo: str, inicio: pd.Timestamp) -> str:
    """Frecuencia de los controles anclada en el mes de ``inicio`` (que es el primer control)."""
    if rebalanceo == "mensual":
        return "BME"
    return f"{'BQE' if rebalanceo == 'trimestral' else 'BYE'}-{_MESES_ANCLA[inicio.month - 1]}"


def _agrupar_motor(avisos: Iterable[str]) -> list[str]:
    """Avisos del motor (uno por control) en una línea por tipo."""
    tipos = {
        "se ejecuta a su cierre": "veces sin apertura fiable: se operó al cierre de esa sesión, nunca al del día de la "
                                  "decisión",
        "espera al control siguiente": "órdenes aplazadas por falta de sesión para operar",
        "se congela su valor": "tramos con algún activo sin precio: se mantuvo su último valor",
        "se usa ese fixing": "conversiones a USD con el último tipo de cambio publicado",
        "FX secundario": "tramos convertidos con el tipo de cambio de la Fed",
    }
    cuenta: dict[str, int] = {}
    otros = []
    for a in avisos:
        tipo = next((t for t in tipos if t in a), None)
        if tipo is None:
            otros.append(a)
        else:
            cuenta[tipo] = cuenta.get(tipo, 0) + 1
    otros = list(dict.fromkeys(otros))
    return [f"{n} {tipos[t]}" for t, n in cuenta.items()] + otros[:3] + (
        [f"y {len(otros) - 3} avisos más del simulador"] if len(otros) > 3 else [])


def _metricas(resultado, capital: float) -> MetricasCartera:
    from ingesta.mercados_series.cartera import baselines as b

    m = b.metricas(resultado)
    curva = resultado.curva.dropna()
    caida, maximo, minimo, recuperada = peor_caida(curva)
    return MetricasCartera(
        rentabilidad_anual=_pct(100.0 * float(m["cagr"])),
        rentabilidad_acumulada=_pct(100.0 * float(curva.iloc[-1] / curva.iloc[0] - 1.0)),
        volatilidad_anual=_pct(100.0 * float(m["vol"])), peor_caida=_pct(caida), peor_caida_maximo=_fecha(maximo),
        peor_caida_minimo=_fecha(minimo), peor_caida_recuperada=_fecha(recuperada), n_operaciones=int(m["rebalanceos"]),
        coste_total_usd=round(float(m["coste_total_usd"]), 2),
        coste_total_pct=_pct(100.0 * float(m["coste_total_usd"]) / capital))


def _por_anio(curva: pd.Series) -> dict[int, float]:
    cierre = curva.groupby(curva.index.year).last()
    base = cierre.shift(1)
    base.iloc[0] = curva.iloc[0]
    return {int(a): 100.0 * float(v) for a, v in (cierre / base - 1.0).items()}


def _no_operable(d: pd.DataFrame, fecha: pd.Timestamp) -> bool:
    """¿Una acción de EE. UU. no se podía comprar a su precio con lo sabido en ``fecha``? De céntimos, casi sin
    negociarse o suspendida (más de dos días hábiles sin sesión)."""
    v = d[d["fecha_publicacion"] <= fecha].tail(SESIONES_OPERABLE)
    if v.empty:
        return True
    return bool(v["close"].iloc[-1] < CIERRE_MINIMO_OPERAR or (v["close"] * v["volume"]).median() < EFECTIVO_MINIMO_OPERAR
                or len(pd.bdate_range(v["sesion"].iloc[-1], fecha)) > 4)


def _primer_cambio(precios: dict[str, pd.DataFrame], fx: pd.DataFrame, f: pd.Timestamp
                   ) -> dict[str, tuple[str, pd.Timestamp | None]]:
    """``{ticker: (divisa, primera sesión que se puede pasar a USD)}`` de los que no cotizan en USD, con lo publicado hasta
    ``f``; None si aún no hay tipo de cambio."""
    from ingesta.mercados_series import divisas

    out = {}
    for t, d in precios.items():
        d = d.loc[d["divisa"].notna(), ["sesion", "divisa"]].sort_values("sesion")
        if not set(d["divisa"]) <= {"USD"}:
            con = d.loc[divisas.a_usd(d, [], "divisa", fx, f, "sesion")["fx_usd"].notna(), "sesion"]
            out[t] = str(d["divisa"].iloc[-1]), None if con.empty else con.iloc[0]
    return out


def _hueco_de_cambio(precios: dict[str, pd.DataFrame], fx: pd.DataFrame, dia: pd.Timestamp) -> str:
    """Por qué no hay valor en ``dia`` y desde cuándo vuelve a publicarse el tipo de cambio (``fx``: solo lo ya publicado)."""
    otras = {t: str(d["divisa"].iloc[-1]) for t, d in precios.items() if d["divisa"].iloc[-1] != "USD"}
    vuelve = []
    for _, publicadas in fx.groupby("serie")["fecha_publicacion"]:
        p = pd.Series(publicadas.drop_duplicates().sort_values().to_numpy())
        vuelve += list(p[(p.diff() > pd.Timedelta(days=DIAS_HUECO_FX)) & (p >= dia)])
    return (f"el {dia.date()} no había un tipo de cambio reciente para pasar a USD "
            + _lista(f"{t} ({x})" for t, x in otras.items())
            + (f". Lo vuelve a haber desde el {max(vuelve).date()}: pide 'desde' a partir de ese día" if vuelve else ""))


@registrar("simular_cartera", EntradaSimular, version=version_datos, agentes=("risk", "portfolio", "cio"))
def simular_cartera(entrada: EntradaSimular, fecha: date) -> SalidaSimular:
    """Cómo habría ido hasta la fecha de consulta una cartera de pesos fijos, con costes de bróker, operando al día
    siguiente de decidir: rentabilidad anual, volatilidad, peor caída, coste total y comparación con una 60/40. En USD
    y con dividendos.
    Úsala para contrastar una propuesta de pesos. Los pesos van en % y suman 100.
    No la uses como previsión (es solo historia), con índices, futuros o divisas (usa un ETF) ni para el riesgo de un
    activo suelto (get_riesgo). Si no sabes un ticker, búscalo con buscar_series.
    Empieza cuando todos los activos tienen precio y tipo de cambio: mira 'desde', que puede ser posterior al pedido."""
    from ingesta.mercados_series.cartera import baselines as b
    from ingesta.mercados_series.cartera import costes as c
    from ingesta.mercados_series.cartera import informe

    comun = {"tool": "simular_cartera", "fecha_consulta": fecha, "broker": entrada.broker,
             "rebalanceo": entrada.rebalanceo}
    f = pd.Timestamp(fecha)

    def no(*motivos: str, citas: Sequence[Cita] = ()) -> SalidaSimular:
        return SalidaSimular(**comun, simulada=False, citas=list(citas), avisos=list(motivos))
    if entrada.desde is not None and (fecha - entrada.desde).days < DIAS_MINIMOS:
        return no(f"'desde' tiene que ser al menos {DIAS_MINIMOS} días anterior a la fecha de consulta "
                  f"({fecha.isoformat()})")
    servidos = _servidos(entrada.pesos)
    pesos: dict[str, float] = {}
    for pedido, w in entrada.pesos.items():
        pesos[servidos[pedido]] = pesos.get(servidos[pedido], 0.0) + w / 100.0
    pedido_de = {s: p for p, s in servidos.items()}

    # Solo lo publicado hasta la fecha entra en memoria del simulador.
    precios: dict[str, pd.DataFrame] = {}
    avisos_carga: list[str] = []
    necesarios = list(dict.fromkeys([*pesos, *COMPARADOR, *(t for s in COMPARADOR_SUSTITUTOS.values() for t in s)]))
    del_sp500 = {t: i for t in necesarios if _proveedor(t) == "yahoo" and (i := sp500_master.identificar(t, fecha))}
    precios |= {t: sp500_master.leer_empresa(i, fecha, t) for t, i in del_sp500.items()}
    for proveedor in ("yahoo", "coinbase"):
        lista = [t for t in necesarios if _proveedor(t) == proveedor and t not in del_sp500]
        if lista:
            tablas, avisos = informe.cargar_precios(lista, proveedor)
            avisos_carga += [a for a in avisos if "sin fichero" not in a]
            precios |= {t: v for t, d in tablas.items() if len(v := d[d["fecha_publicacion"] <= f])}
    if faltan := [t for t in pesos if t not in precios]:
        return no("no se ha simulado: faltan precios", *(_aviso_sin_datos(pedido_de[t], fecha) for t in faltan))
    fichas = _fichas(precios, fecha)
    if malos := [t for t in pesos if fichas.get(t, {}).get("clase") in _CLASES_NO_INVERTIBLES]:
        return no(f"no se ha simulado: {_lista(malos)} no se puede comprar como tal (índice, volatilidad, futuro o "
                  f"divisa). Usa un ETF: búscalo con buscar_series, tipo 'precio'")
    citas = [cita_precio(t, fecha, _fecha(d["fecha_publicacion"].max())) for t, d in precios.items()]

    primeras = {t: precios[t]["fecha_publicacion"].min() for t in pesos}
    pedido = pd.Timestamp(entrada.desde) if entrada.desde else f - pd.DateOffset(years=ANIOS_POR_DEFECTO)
    inicio = pd.offsets.BMonthEnd().rollforward(max(pedido, *primeras.values()))
    avisos = [AVISO_HISTORIA, *aviso_reserva(pesos)]
    if (tarde := max(primeras, key=primeras.get)) and primeras[tarde] > pedido:
        avisos.append(f"{tarde} no tiene precio hasta el {primeras[tarde].date()}: la simulación empieza después de lo "
                      f"pedido ({pedido.date()}) y puede saltarse crisis anteriores")
    fx = informe.base_fx({t: precios[t] for t in pesos})
    fx = fx[fx["fecha_publicacion"] <= f]
    cambio = _primer_cambio({t: precios[t] for t in pesos}, fx, f)
    if nunca := [f"{t} cotiza en {x} y no hay tipo de cambio publicado hasta la fecha de consulta"
                 for t, (x, dia) in cambio.items() if dia is None]:
        return no("no se ha simulado: falta el tipo de cambio a USD", *nunca, citas=citas)
    if tarde_fx := {t: (x, dia) for t, (x, dia) in cambio.items() if dia > inicio}:
        motivos = [f"{t} cotiza en {x} y solo hay tipo de cambio desde el {dia.date()}" for t, (x, dia) in tarde_fx.items()]
        if entrada.desde is not None:   # la fecha que pide quien pregunta no se cambia
            return no("no se ha simulado: falta el tipo de cambio a USD al empezar",
                      *(f"{x}: pide 'desde' a partir de ese día" for x in motivos), citas=citas)
        inicio = pd.offsets.BMonthEnd().rollforward(max(dia for _, dia in tarde_fx.values()))
        avisos += [f"{x}: la simulación empieza después de los {ANIOS_POR_DEFECTO} años habituales y puede saltarse crisis "
                   f"anteriores" for x in motivos]
    if (f - inicio).days < DIAS_MINIMOS:
        return no(*avisos[1:], f"no se ha simulado: quedan menos de {DIAS_MINIMOS} días de historia común hasta la fecha",
                  citas=citas)
    frecuencia = _frecuencia(entrada.rebalanceo, inicio)
    n_controles = len(b.fechas_control(inicio, f, frecuencia))
    if n_controles * len(pesos) > MAX_CONTROLES:
        return no(f"no se ha simulado: demasiado cálculo ({n_controles} fechas por {len(pesos)} activos). Usa un "
                  f"rebalanceo menos frecuente o un 'desde' más reciente", citas=citas)

    eur = informe._eur_usd()
    if isinstance(eur, pd.Series):
        eur = eur[eur.index <= f]
        eur = eur if len(eur) else c.ModeloCostes.eur_usd
    capital = informe.CAPITAL_EUR * c.valor_en(eur, inicio, c.ModeloCostes.eur_usd)
    modelo = None
    if entrada.broker != "sin_costes":
        info = {}
        for t, d in precios.items():
            mercado, clase = str(d["mercado"].iloc[-1]), _CLASE_COSTE.get(fichas.get(t, {}).get("clase"), "ETF")
            if clase == "ETF" and mercado not in _MERCADOS_EEUU:
                clase = "ETF_UCITS"
            divisa = str(d["divisa"].iloc[-1])
            info[t] = {"mercado": mercado, "divisa": divisa, "clase": clase}
        m = (c.multiplicador_crisis(precios["SPY"]).set_index("fecha_publicacion")["m"] if "SPY" in precios else None)
        modelo = c.ModeloCostes(broker=c.BROKERS[entrada.broker], info=info, multiplicador=m, eur_usd=eur)

    mes = 0 if entrada.rebalanceo == "nunca" else None   # 0: ningún mes; None: en todos los controles
    fija = b.cartera_fija("cartera", pesos, mes_rebalanceo=mes)
    sueltas = [t for t in pesos if fichas.get(t, {}).get("clase") == "accion"
               and precios[t]["mercado"].iloc[-1] in _MERCADOS_EEUU and precios[t]["divisa"].iloc[-1] == "USD"]
    bloqueos: dict[str, list[pd.Timestamp]] = {}

    def decidir(dia, vistas, actuales):
        nuevo = fija.pesos(dia, vistas, actuales)
        malas = [t for t in sueltas if _no_operable(precios[t], dia)] if nuevo else []
        for t in malas:
            bloqueos.setdefault(t, []).append(dia)
        return None if malas else nuevo
    r = b.simular(replace(fija, pesos=decidir), precios, inicio, f, capital=capital,
                  costes=modelo, base_fx=fx, frecuencia=frecuencia)
    if bloqueos:
        avisos.append("a menos de 1 USD, casi sin negociarse o suspendida: esos días no se compra ni se rebalancea y se "
                      "mantiene lo que hay. " + _lista(f"{t} ({len(x)} fechas, la primera el {x[0].date()})"
                                                       for t, x in bloqueos.items()))
    if len(r.curva) < 2 or r.rebalanceos.empty:
        return no("no se ha simulado: en las fechas de compra no había precio reciente de todos los activos",
                  *avisos[1:], *_agrupar_motor(r.avisos), citas=citas)
    if r.curva.isna().any():   # se operó sin tipo de cambio reciente: no se inventa
        return no("no se ha simulado: " + _hueco_de_cambio({t: precios[t] for t in pesos}, fx, r.curva.index[r.curva.isna()][0]),
                  citas=citas)
    empieza = r.curva.index[0]
    ref = b.simular(b.cartera_fija("60/40", COMPARADOR, mes_rebalanceo=None, sustitutos=COMPARADOR_SUSTITUTOS), precios,
                    empieza, f, capital=capital, costes=modelo, frecuencia=_frecuencia("anual", empieza))
    comparable = len(ref.curva) > 1 and not ref.rebalanceos.empty and ref.curva.index[0] == empieza
    if not comparable:
        avisos.append("sin comparación con la 60/40: sus ETF no tienen precio en todo el periodo")
    if parados := [t for t in pesos if (f - precios[t]["fecha_publicacion"].max()).days > DIAS_PARADO]:
        avisos.append("sin precios recientes, se mantiene al último valor y sin rebalancear desde entonces: " + _lista(
            f"{t} (hasta {precios[t]['sesion'].max().date()})" for t in parados))
    if modelo is None:
        avisos.append("sin costes: en la práctica el resultado habría sido peor")
    else:
        avisos.append(f"costes de {entrada.broker} para {int(informe.CAPITAL_EUR)} € de capital: comisión, cambio de "
                      f"divisa y horquilla, con tarifas actuales sin verificar; no incluye impuestos")
    if acciones := [t for t in pesos if fichas.get(t, {}).get("clase") == "accion"]:
        avisos.append(f"acciones sueltas ({_lista(acciones)}): elegirlas sabiendo cómo les fue da un resultado mejor del "
                      f"que se podía lograr entonces" + ("" if set(acciones) <= set(del_sp500) else
                                                        "; además, faltan en la base empresas que desaparecieron"))
    if otras := sorted({str(precios[t]["divisa"].iloc[-1]) for t in pesos} - {"USD"}):
        avisos.append(f"activos en {', '.join(otras)} pasados a USD: el resultado incluye el movimiento de la divisa")
        citas.append(Cita(fuente=FUENTE_SERIES, id="tipos de cambio", fecha_publicacion=_fecha(
            fx["fecha_publicacion"].max()), huella=huella_salida("base_curada", almacen.ruta_series(curada=True))))
    avisos += _agrupar_motor(r.avisos) + avisos_carga[:3] + _avisos_catalogo(pesos, fecha, inversion=True)
    anios, anios_ref = _por_anio(r.curva), _por_anio(ref.curva) if comparable else {}
    filas = [AnioCartera(anio=a, cartera=_pct(v), sesenta_cuarenta=_pct(anios_ref.get(a))) for a, v in anios.items()]
    return SalidaSimular(
        **comun, simulada=True, citas=citas, avisos=avisos, capital_inicial_eur=informe.CAPITAL_EUR,
        desde=_fecha(empieza), hasta=_fecha(r.curva.index[-1]), cartera=_metricas(r, capital),
        comparacion_60_40=_metricas(ref, capital) if comparable else None, por_anio=filas)
