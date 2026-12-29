"""Tools de cuentas de empresas (Fase 2): ``get_fundamentales`` y ``comparar_fundamentales``.

Leen ``<corpus>/datos_agentes/empresas`` (``ingesta.empresas.estados``, informes 10-K y 10-Q de la SEC) y, para las ratios
con precio, las tablas del S&P 500 histórico.

- **Sin fuga.** Un informe cuenta desde que se pudo leer (``fecha_publicacion``) y una corrección, desde la suya. La
  nota de resultados suele salir antes que el informe: las cifras se ven algo tarde, nunca antes.
- **Quién.** Solo empresas que son o han sido miembros del S&P 500 hasta la fecha: responder por otra diría que entrará.
- **Últimos doce meses** en ventas, beneficios y flujos; el balance es el del último cierre publicado.
- **Capitalización** = último cierre visto en pantalla × acciones del último informe, corregidas con los splits posteriores
  (``ingesta.empresas.recuento``). Si el recuento no cuadra, sale vacía. Tras una escisión grande no hay ratios con precio
  hasta el siguiente informe: compararían el precio de una empresa con las cuentas de otra.
- Ventas, EBITDA y deuda no significan lo mismo en un banco o una aseguradora: ahí esas ratios salen vacías.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Literal, NamedTuple

import numpy as np
import pandas as pd
from pydantic import Field

from herramientas.contrato import Cita, EntradaTool, Modelo, SalidaTool
from herramientas.mercado import DIAS_PARADO, leer_miembros
from herramientas.registro import registrar
from herramientas.series import Ticker, _fecha, _recortar, _redondear, huella_fichero, version_datos
from ingesta.empresas import estados, recuento
from ingesta.mercados_series import sp500_master

FUENTE = "datos_agentes/empresas"
CIFRAS = 4
DIAS_ATRASO = 200           # cierre más viejo que esto: las cuentas están atrasadas
DIAS_SPLITS = 420           # splits entre el recuento de acciones y la fecha
CORRECCION_MINIMA = 0.005   # cambio relativo que se cuenta como corrección
ANIOS_CORRECCIONES = 3
NOMBRES = {"inversion": "inversión", "amortizacion": "amortización", "ventas_anio_antes": "ventas de hace un año",
           "beneficio_neto_anio_antes": "beneficio neto de hace un año"}
AVISO_RECUENTO = ("capitalización con el último recuento de acciones publicado: se queda corta si después hubo una fusión pagada "
                  "con acciones o una emisión grande")
SALTO = 3.0                               # cambio de la inversión o los intereses entre dos informes que se avisa
SUBIDA_INVERSION, INFORMES_ANIO = 1.5, 4  # la subida se avisa antes, y dura lo que tarda en salir de los doce meses
INVERSION_AMPLIA = 2.0
INVERSION_BAJA, INTERES_BAJO = 0.12, 0.005              # inversión sobre amortización e intereses sobre deuda que no son creíbles
INMOBILIARIAS, MARGEN_INMOBILIARIA = (6500, 6799), 0.6
LIBROS_BAJO = 0.15
DEUDA_CASI_NADA = 0.01                    # deuda sobre pasivo que no es creíble sin mirar el informe
BASE_REHECHA, CRECIMIENTO_CON_BASE = 0.10, 0.20        # cambio de las ventas de hace un año, y crecimiento desde el que importa
CRECIMIENTO_SIN_BASE = 1.5                # veces que suben o bajan las ventas sin poder comparar con lo que se publicó hace un año
DEUDA_CAIDA, DEUDA_MINIMA = 0.6, 0.03     # caída de la deuda que se mira, y si pesaba algo en el pasivo
ESCISION_GRANDE = 1.25      # el precio ya no lleva un negocio que las cuentas de doce meses aún incluyen
PRIMER_ANIO = 2009
AVISO_HUECO = ("sin cuentas antes de 2009: la SEC no exigía datos estructurados. Las grandes empezaron en 2009 y el resto entre "
               "2010 y 2011. No las sustituyas por cifras que recuerdes")
_SECTORES = ((100, 999, "agricultura"), (1000, 1499, "minería y energía"), (1500, 1799, "construcción"),
             (2000, 3999, "industria manufacturera"), (4000, 4799, "transporte"), (4800, 4899, "comunicaciones"),
             (4900, 4999, "electricidad, gas y agua"), (5000, 5199, "comercio mayorista"), (5200, 5999, "comercio minorista"),
             (6000, 6299, "banca y mercados"), (6300, 6411, "seguros"), (6500, 6799, "inmobiliario y sociedades de inversión"),
             (7000, 8999, "servicios"))


# --- Cálculo ------------------------------------------------------------------------------------
def actividad(sic: float | None) -> str | None:
    """Gran grupo del código SIC que la SEC tenía puesto a la empresa en ese informe."""
    if sic is None or pd.isna(sic):
        return None
    return next((n for a, b, n in _SECTORES if a <= sic <= b), None)


def es_financiera(sic: float | None) -> bool:
    return sic is not None and not pd.isna(sic) and 6000 <= sic <= 6411


class Mercado(NamedTuple):
    """Lo que dan los precios sobre una empresa. Sin ``cap`` o con ``escision``, no hay ratios con precio."""

    cap: float | None
    motivo: str | None              # por qué falta ``cap``
    escision: float | None          # la mayor posterior al cierre de las cuentas (1,25: el precio bajó un 20 %)
    duda: str | None = None         # por qué desconfiar del recuento de acciones


def capitalizacion(informes: Sequence[Mapping[str, Any]], precios: pd.DataFrame, fecha: date) -> Mercado:
    """Último cierre visible × acciones del último informe, puestas en los splits de esa sesión (``recuento``)."""
    d = precios[precios["close"] > 0]
    cambios = recuento.ajustes(precios)
    grandes = [r if c == "escision" else math.inf for dia, r, c in cambios
               if c in ("escision", "mezcla") and dia > informes[-1]["fin_periodo"]]
    escision = max(grandes, default=None)
    if d.empty or (pd.Timestamp(fecha) - d["sesion"].iloc[-1]).days > DIAS_PARADO + 3:
        return Mercado(None, "sin precio reciente", escision)
    if recuento.anterior_a_cotizar(informes[-1], precios):
        return Mercado(None, "la acción empezó a cotizar después del último recuento", escision)
    k, motivo = recuento.factor(informes, cambios)
    if k is None:
        return Mercado(None, motivo, escision)
    return Mercado(float(d["close"].iloc[-1]) * float(informes[-1]["acciones"]) * k, None, escision, recuento.duda(informes, cambios))


def falta_deuda(informes: Sequence[Mapping[str, Any]]) -> tuple[float, date] | None:
    """Deuda y cierre de un informe reciente con mucha más, si el pasivo no ha bajado con ella: devolver deuda lo baja."""
    x = informes[-1]
    hoy, pasivo = _n(x["deuda"]), _n(x["pasivo"])
    if hoy is None or pasivo is None or es_financiera(x["sic"]):
        return None
    for i in reversed(informes[:-1]):
        antes, p = _n(i["deuda"]), _n(i["pasivo"])
        if antes and p and hoy < DEUDA_CAIDA * antes and antes > DEUDA_MINIMA * p and p - pasivo < 0.5 * (antes - hoy):
            return antes, _fecha(i["fin_periodo"])
    return None


def sube_la_inversion(informes: Sequence[Mapping[str, Any]]) -> bool:
    """¿Ha subido la inversión más de un 50 % entre dos de los últimos informes y sigue arriba? (Con Edison, 2018: 5.249 M entre 3.337 y
    3.676.) Puede ser una compra contada como inversión, y los doce meses la arrastran un año entero."""
    ultimos = informes[-INFORMES_ANIO - 1:]
    hoy, ventas = _n(informes[-1]["inversion"]), _n(informes[-1]["ventas"])
    if hoy is None or ventas is None:
        return False
    pares = ((_n(a["inversion"]), _n(b["inversion"])) for a, b in zip(ultimos, ultimos[1:], strict=False))
    return any(a and b and b > SUBIDA_INVERSION * a and b - a > 0.02 * ventas and hoy > (1 + 0.7 * (SUBIDA_INVERSION - 1)) * a for a, b in pares)


def base_dudosa(informes: Sequence[Mapping[str, Any]]) -> str | None:
    """Por qué desconfiar del crecimiento de las ventas: la cifra de hace un año no es la que se publicó entonces o no se puede saber."""
    f = informes[-1]
    hoy, antes = _n(f["ventas"]), _n(f["ventas_anio_antes"])
    if hoy is None or not antes or antes < 0:
        return None
    publicada = next((x for i in reversed(informes[:-1]) if 350 < (f["fin_periodo"] - i["fin_periodo"]).days < 380
                      and (x := _n(i["ventas"])) is not None), None)
    if publicada is None:
        if 1 / CRECIMIENTO_SIN_BASE <= hoy / antes <= CRECIMIENTO_SIN_BASE:
            return None
        return "ventas muy distintas de las de hace un año, que no se pueden contrastar: puede haber una fusión o una escisión por medio"
    if abs(hoy / antes - 1) > CRECIMIENTO_CON_BASE and abs(antes / publicada - 1) > BASE_REHECHA:
        return f"las ventas de hace un año se han rehecho: entonces se publicaron {_m(publicada):,.0f} millones y ahora son {_m(antes):,.0f}"
    return None


def cifras_dudosas(informes: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Cifras de las cuentas que se dan, pero que no casan del todo con las demás del informe o con las del anterior."""
    f, out = informes[-1], {}
    if base := base_dudosa(informes):
        out["crecimiento"] = base
    previo = informes[-2] if len(informes) > 1 else {}
    if es_financiera(f["sic"]):
        return out
    x = {c: _n(f.get(c)) for c in ("inversion", "inversion_amplia", "intereses", "amortizacion", "deuda", "pasivo", "ventas", "beneficio_operativo")}

    def salta(c: str, peso: float) -> bool:
        a, b = _n(previo.get(c)), x[c]
        return (a is not None and b is not None and x["ventas"] is not None and abs(b - a) > peso * x["ventas"]
                and not 1 / SALTO < (b / a if a else float("inf")) < SALTO)
    if x["inversion"] is not None and x["amortizacion"] is not None and x["inversion"] < INVERSION_BAJA * x["amortizacion"]:
        out["inversion"] = "inversión muy baja para la amortización: el flujo de caja libre puede salir de más"
    elif None not in (x["inversion"], x["inversion_amplia"]) and x["inversion_amplia"] > INVERSION_AMPLIA * x["inversion"]:
        out["inversion"] = (f"la empresa da otra cifra de inversión mucho mayor, {_m(x['inversion_amplia']):,.0f} millones: puede llevar "
                            f"compras de negocios o equipos para alquilar")
    elif salta("inversion", 0.02):
        out["inversion"] = "la inversión cambia más del triple desde el informe anterior"
    elif sube_la_inversion(informes):
        out["inversion"] = "la inversión ha subido más de un 50 % entre dos informes del último año: puede incluir la compra de un negocio"
    if x["deuda"] is not None and x["pasivo"] and x["deuda"] < DEUDA_CASI_NADA * x["pasivo"]:
        out["deuda"] = "la deuda no llega al 1 % del pasivo: puede faltar casi toda"
    if (None not in (x["intereses"], x["deuda"], x["pasivo"]) and x["deuda"] > DEUDA_MINIMA * x["pasivo"]
            and x["intereses"] < INTERES_BAJO * x["deuda"]):
        out["intereses"] = "intereses muy bajos para la deuda: pueden ser solo una parte"
    elif salta("intereses", 0.002):
        out["intereses"] = "los intereses cambian más del triple desde el informe anterior"
    if (None not in (x["beneficio_operativo"], x["ventas"]) and f["sic"] is not None and INMOBILIARIAS[0] <= f["sic"] <= INMOBILIARIAS[1]
            and x["beneficio_operativo"] > MARGEN_INMOBILIARIA * x["ventas"]):
        out["operativo"] = "en esta inmobiliaria el resultado operativo puede no restar la amortización o sumar ventas de edificios"
    return out


def dudas(informes: Sequence[Mapping[str, Any]], m: Mercado) -> dict[str, str]:
    """Cifras de una empresa que no hay que tomar al pie de la letra (``acciones``, ``escision``, ``deuda``, ``patrimonio`` y las de
    :func:`cifras_dudosas`), con el motivo."""
    f, out = informes[-1], cifras_dudosas(informes)
    if m.cap is not None and (libros := _n(f["patrimonio"])) and 0 < m.cap < LIBROS_BAJO * libros:
        out["patrimonio"] = "vale en bolsa menos del 15 % de su patrimonio, que puede incluir acciones preferentes"
    if m.cap is not None and m.duda:
        out["acciones"] = m.duda
    elif m.cap is not None and f["acciones_tipo"] == "media_diluida":
        out["acciones"] = "acciones según la media diluida"
    if m.escision is not None and m.cap is not None:
        out["escision"] = "escisión o canje posterior a las cuentas"
    if not es_financiera(f["sic"]) and _n(f["deuda"]) is not None:
        if "deuda" not in out and falta_deuda(informes):
            out["deuda"] = "a la deuda le puede faltar una parte"
        elif "deuda" not in out and f["deuda_tipo"] == "parcial":
            out["deuda"] = "la deuda puede no incluir el corto plazo"
    return out


def _n(x: Any) -> float | None:
    return None if x is None or pd.isna(x) else float(x)


def _cociente(a: Any, b: Any, por: float = 1.0) -> float | None:
    """``a/b``, nulo si falta algo o el denominador no es positivo (una ratio sobre pérdidas no dice nada)."""
    a, b = _n(a), _n(b)
    return None if a is None or b is None or b <= 0 else por * a / b


def ratios(f: Mapping[str, Any], mercado: Mercado) -> dict[str, float | None]:
    """Márgenes, crecimiento y ratios de una foto. En % los márgenes, crecimientos y rentabilidades."""
    fin = es_financiera(f["sic"])
    cap = None if (mercado.escision or 0.0) >= ESCISION_GRANDE else mercado.cap
    fcl = None if fin or _n(f["flujo_operativo"]) is None or _n(f["inversion"]) is None else (
        float(f["flujo_operativo"]) - float(f["inversion"]))
    deuda = None if fin else _n(f["deuda"])
    neta = None if deuda is None or _n(f["caja"]) is None else deuda - float(f["caja"]) - (_n(f["inversiones_corto"]) or 0.0)
    crece = _cociente(f["ventas"], f["ventas_anio_antes"], 100.0)
    crece_b = _cociente(f["beneficio_neto"], f["beneficio_neto_anio_antes"], 100.0)
    return {
        "margen_bruto": None if fin else _cociente(f["beneficio_bruto"], f["ventas"], 100.0),
        "margen_operativo": None if fin else _cociente(f["beneficio_operativo"], f["ventas"], 100.0),
        "margen_neto": _cociente(f["beneficio_neto"], f["ventas"], 100.0),
        "crecimiento_ventas": None if crece is None else crece - 100.0,
        "crecimiento_beneficio": None if crece_b is None else crece_b - 100.0,
        "rentabilidad_patrimonio": _cociente(f["beneficio_neto"], f["patrimonio"], 100.0),
        "flujo_caja_libre": fcl, "deuda_neta": neta, "deuda": deuda,
        "deuda_ebitda": _cociente(deuda, f["ebitda"]),
        "cobertura_intereses": None if fin else _cociente(f["beneficio_operativo"], f["intereses"]),
        "per": _cociente(cap, f["beneficio_neto"]),
        "precio_valor_libros": _cociente(cap, f["patrimonio"]),
        "precio_ventas": _cociente(cap, f["ventas"]),
        "flujo_caja_libre_sobre_precio": _cociente(fcl, cap, 100.0)}


def _r(x: float | None) -> float | None:
    return _redondear(x, CIFRAS)


def _m(x: Any) -> float | None:
    """Millones de USD."""
    x = _n(x)
    return None if x is None else _r(x / 1e6)


def _cita(tabla: str, id_: str | None, publicada: date | None) -> Cita:
    return Cita(fuente=f"{FUENTE}/{tabla}.parquet", id=id_, fecha_publicacion=publicada,
                huella=huella_fichero(estados.carpeta() / f"{tabla}.parquet"))


def _cita_precios(id_: str, publicada: date | None) -> Cita:
    return Cita(fuente=f"{sp500_master.FUENTE}/precios_empresa.parquet", id=id_, fecha_publicacion=publicada,
                huella=huella_fichero(sp500_master.ruta("precios_empresa")))


def _version() -> dict[str, Any] | None:
    return version_datos()


# --- get_fundamentales --------------------------------------------------------------------------
class EntradaFundamentales(EntradaTool):
    tickers: list[Ticker] = Field(min_length=1, max_length=8, description="Tickers de acciones del S&P 500 (p. ej. 'AAPL', "
                                  "'BRK-B') o códigos de empresa ('EMP' y siete cifras). Entre 1 y 8.")
    trimestres: int = Field(default=4, ge=0, le=12, description="Últimos trimestres sueltos por empresa; 0: solo el resumen.")


class Trimestre(Modelo):
    fin: date
    ventas_musd: float | None
    beneficio_operativo_musd: float | None
    beneficio_neto_musd: float | None


class Correccion(Modelo):
    """Una cifra ya publicada que un informe posterior cambió con la misma etiqueta contable."""

    cifra: str
    inicio: date
    fin: date
    antes_musd: float | None
    despues_musd: float | None
    publicada: date


class Fundamentales(Modelo):
    ticker: str
    codigo: str | None = Field(default=None, description="Código de la empresa.")
    encontrado: bool
    actividad: str | None = Field(default=None, description="Gran grupo de actividad según la SEC en ese informe.")
    informe: str | None = Field(default=None, description="10-K: anual; 10-Q: trimestral; /A: corregido.")
    cierre_cuentas: date | None = Field(default=None, description="Fin del último periodo publicado.")
    publicado: date | None = Field(default=None, description="Desde cuándo se podía leer.")
    doce_meses_musd: dict[str, float | None] = Field(default_factory=dict, description="Últimos doce meses, millones de USD.")
    balance_musd: dict[str, float | None] = Field(default_factory=dict, description="A cierre_cuentas, millones de USD.")
    acciones_millones: float | None = Field(default=None, description="Del informe, sin ajustar por splits posteriores.")
    acciones_a: date | None = Field(default=None, description="Día del recuento. Si después hubo una fusión o una emisión grande, "
                                    "la capitalización se queda corta.")
    capitalizacion_musd: float | None = None
    porcentajes: dict[str, float | None] = Field(default_factory=dict, description="En % (5 es 5 %).")
    veces: dict[str, float | None] = Field(default_factory=dict, description="Ratios en número de veces.")
    trimestres: list[Trimestre] = Field(default_factory=list, description="El más reciente primero.")
    correcciones: list[Correccion] = Field(default_factory=list, description="Las más recientes primero.")


class SalidaFundamentales(SalidaTool):
    empresas: list[Fundamentales]


PORCENTAJES = ("margen_bruto", "margen_operativo", "margen_neto", "crecimiento_ventas", "crecimiento_beneficio",
               "rentabilidad_patrimonio", "flujo_caja_libre_sobre_precio")
VECES = ("per", "precio_valor_libros", "precio_ventas", "deuda_ebitda", "cobertura_intereses")
_CORREGIBLES = {"ventas": "ventas", "beneficio_operativo": "beneficio_operativo", "beneficio_neto": "beneficio_neto"}


def _trimestres(hechos: pd.DataFrame, fin: date, n: int, sin_ventas: bool) -> tuple[list[Trimestre], set[str], bool]:
    """Los trimestres, las cifras vaciadas porque no cuadran con los doce meses y si las ventas son las de un banco."""
    v = estados.vista_en(hechos)
    filas, vacias = estados.trimestres(v, fin, n)
    if sin_ventas and estados.ventas_doce(v, fin) is not None:         # la foto las quitó: la etiqueta solo recoge una partida
        vacias |= {"ventas"} if any(t["ventas"] is not None for t in filas) else set()
        filas = [{**t, "ventas": None} for t in filas]
    return ([Trimestre(fin=t["fin"], **{f"{c}_musd": _m(t[c]) for c in _CORREGIBLES}) for t in filas], vacias,
            estados.ventas_de_banco(v, fin))


def _correcciones(hechos: pd.DataFrame, fecha: date, maximo: int = 4, sin_ventas: bool = False) -> list[Correccion]:
    h = hechos[hechos["concepto"].isin([c for c in _CORREGIBLES if not (sin_ventas and c == "ventas")])].copy()
    # Con otra etiqueta no es una corrección: la empresa informa de otra magnitud (con o sin minoritarios, por ejemplo).
    h["antes"] = h.groupby(["concepto", "inicio", "fin", "etiqueta"], sort=False, observed=True, dropna=False)["valor"].shift()
    cambia = (h["valor"] - h["antes"]).abs() > CORRECCION_MINIMA * h["antes"].abs()
    h = h[cambia & (h["fecha_publicacion"] > pd.Timestamp(fecha) - pd.DateOffset(years=ANIOS_CORRECCIONES))]
    h = h.sort_values(["fecha_publicacion", "fin", "inicio"], ascending=[False, False, True], kind="mergesort")
    return [Correccion(cifra=_CORREGIBLES[r.concepto], inicio=r.inicio, fin=r.fin, antes_musd=_m(r.antes),
                       despues_musd=_m(r.valor), publicada=_fecha(r.fecha_publicacion)) for r in h.head(maximo).itertuples()]


def _empresa(pedido: str, id_: str, informes: Sequence[Mapping[str, Any]], hechos: pd.DataFrame, precios: pd.DataFrame, fecha: date,
             n: int) -> tuple[Fundamentales, list[str]]:
    avisos, f = [], informes[-1]
    m = capitalizacion(informes, precios, fecha)
    r = ratios(f, m)
    atraso = (pd.Timestamp(fecha) - f["fin_periodo"]).days
    if atraso > DIAS_ATRASO:
        avisos.append(f"{pedido}: las últimas cuentas que tenemos son de hace {atraso} días; puede haber informes posteriores que "
                      f"no están aquí")
    if m.cap is None:
        avisos.append(f"{pedido}: no hay capitalización ni ratios con precio ({m.motivo})")
    if m.escision is not None:
        avisos.append(f"{pedido}: se ha separado un negocio o ha habido un canje después del cierre de las cuentas, que aún no lo "
                      f"reflejan" + ("; sin ratios con precio" if m.escision >= ESCISION_GRANDE else ""))
    if m.duda:
        avisos.append(f"{pedido}: {m.duda} (fusión, recompra, split o errata del informe): capitalización dudosa")
    if f["acciones_tipo"] == "media_diluida":
        avisos.append(f"{pedido}: acciones = media diluida del periodo (varias clases o sin recuento en portada): "
                      f"capitalización aproximada")
    if f["deuda_tipo"] == "no_cuadra" and not es_financiera(f["sic"]):
        avisos.append(f"{pedido}: la deuda del informe no cuadra con sus intereses o su pasivo; no se da")
    if falta := falta_deuda(informes):
        avisos.append(f"{pedido}: a la deuda le puede faltar una parte: a {falta[1]} era de {_m(falta[0]):,.0f} millones y el pasivo no "
                      f"ha bajado con ella")
    if f["deuda_tipo"] == "parcial" and not es_financiera(f["sic"]):
        avisos.append(f"{pedido}: la deuda puede no incluir la parte a corto plazo")
    avisos += [f"{pedido}: {texto}" for texto in cifras_dudosas(informes).values()]
    if isinstance(vaciadas := f.get("no_cuadra"), str):
        cuales = ", ".join(NOMBRES.get(c, c.replace("_", " ")) for c in vaciadas.split(","))
        avisos.append(f"{pedido}: no se da {cuales}: las cifras de los informes no casan entre sí")
    if es_financiera(f["sic"]):
        avisos.append(f"{pedido}: es un banco, una aseguradora o similar; no se dan margen operativo, deuda ni flujo de caja libre")
    doce = {c: _m(f[c]) for c in ("ventas", "beneficio_bruto", "beneficio_operativo", "ebitda", "beneficio_neto", "intereses",
                                  "flujo_operativo", "inversion")}
    doce["flujo_caja_libre"] = _m(r["flujo_caja_libre"])
    balance = {c: _m(f[c]) for c in ("activo", "pasivo", "patrimonio", "caja", "inversiones_corto")}
    balance |= {"deuda": _m(r["deuda"]), "deuda_neta": _m(r["deuda_neta"])}
    trimestres, vacias, banco = _trimestres(hechos, _fecha(f["fin_periodo"]), n, _n(f["ventas"]) is None)
    if vacias:
        avisos.append(f"{pedido}: los trimestres no suman los doce meses en {', '.join(sorted(vacias)).replace('_', ' ')}: vacío")
    if len(trimestres) < n:
        avisos.append(f"{pedido}: solo se pueden separar {len(trimestres)} de los {n} trimestres pedidos")
    return Fundamentales(
        ticker=pedido, codigo=id_, encontrado=True, actividad=actividad(f["sic"]), informe=f["form"],
        cierre_cuentas=_fecha(f["fin_periodo"]), publicado=_fecha(f["fecha_publicacion"]), doce_meses_musd=doce,
        balance_musd=balance, acciones_millones=_m(f["acciones"]),
        acciones_a=None if m.cap is None else _fecha(f["fecha_acciones"]) or _fecha(f["fin_periodo"]), capitalizacion_musd=_m(m.cap),
        porcentajes={k: _r(r[k]) for k in PORCENTAJES}, veces={k: _r(r[k]) for k in VECES},
        trimestres=trimestres, correcciones=_correcciones(hechos, fecha, sin_ventas=banco)), avisos


@registrar("get_fundamentales", EntradaFundamentales, version=_version, agentes=("equity", "risk"))
def get_fundamentales(entrada: EntradaFundamentales, fecha: date) -> SalidaFundamentales:
    """Cuentas de hasta 8 empresas del S&P 500 según los informes 10-K y 10-Q ya presentados en la fecha de consulta: ventas,
    beneficios, márgenes, caja, deuda y flujo de caja de los últimos doce meses, crecimiento, PER, precio sobre valor en
    libros, deuda/EBITDA, últimos trimestres y cifras que la empresa corrigió después.
    Úsala para saber si una empresa gana dinero, crece, está cara o está endeudada.
    No la uses para ordenar todo el índice (comparar_fundamentales), para precios (get_precios) ni para previsiones: son
    cuentas pasadas. No hay datos antes de 2009. Un null es un dato que la empresa no dio con una etiqueta estándar: no
    lo inventes. El informe llega días después de la nota de resultados: una cifra muy reciente puede faltar."""
    estados.leer("foto")   # FileNotFoundError si faltan los datos
    pedidos = list(dict.fromkeys(entrada.tickers))
    ids = {t: sp500_master.identificar(t.upper(), fecha) for t in pedidos}
    fotos = estados.informes_en([i for i in ids.values() if i], fecha)
    empresas, avisos, citas = [], [], []
    for t in pedidos:
        id_ = ids[t]
        if id_ is None:
            avisos.append(f"{t}: no es ni ha sido miembro del S&P 500 hasta la fecha, o el ticker no es ese")
        elif id_ not in fotos:
            avisos.append(f"{t}: sin cuentas publicadas en la fecha" + (
                f"; {AVISO_HUECO}" if fecha.year < PRIMER_ANIO + 3 else ""))
        else:
            f = fotos[id_][-1]
            precios = sp500_master.leer_empresa(id_, fecha)
            e, suyos = _empresa(t, id_, fotos[id_], estados.hechos_en(id_, fecha), precios, fecha, entrada.trimestres)
            empresas.append(e)
            avisos += suyos
            # Sin el número de registro de la SEC: suele llevar el CIK, que identifica a la empresa de hoy.
            citas += [_cita("foto", f"{id_}:{f['form']}:{_fecha(f['fin_periodo'])}", _fecha(f["fecha_publicacion"]))]
            if e.capitalizacion_musd is not None:
                citas.append(_cita_precios(id_, _fecha(precios["fecha_publicacion"].max())))
            continue
        empresas.append(Fundamentales(ticker=t, encontrado=False))
    if any(e.capitalizacion_musd is not None for e in empresas):
        avisos.append(AVISO_RECUENTO)

    def construir(n: int) -> SalidaFundamentales:
        recorte = [] if n == entrada.trimestres else [
            f"respuesta recortada por tamaño: {n} trimestres por empresa; pide menos empresas por llamada"]
        return SalidaFundamentales(tool="get_fundamentales", fecha_consulta=fecha, citas=citas, avisos=recorte + avisos,
                                   empresas=[e.model_copy(update={"trimestres": e.trimestres[:n]}) for e in empresas])
    return _recortar(construir, entrada.trimestres)


# --- comparar_fundamentales ---------------------------------------------------------------------
Medida = Literal["per", "precio_valor_libros", "precio_ventas", "flujo_caja_libre_sobre_precio", "margen_operativo",
                 "margen_neto", "crecimiento_ventas", "crecimiento_beneficio", "rentabilidad_patrimonio", "deuda_ebitda",
                 "cobertura_intereses", "capitalizacion_musd"]
MEDIDAS: tuple[str, ...] = Medida.__args__
Actividad = Literal[tuple(n for _, _, n in _SECTORES)]
#: Qué dudas tocan a cada medida, además de las del precio.
AFECTA = {"deuda_ebitda": ("deuda",), "cobertura_intereses": ("intereses", "operativo"), "margen_operativo": ("operativo",), "margen_neto": ("operativo",),
          "flujo_caja_libre_sobre_precio": ("inversion",), "precio_valor_libros": ("patrimonio",),
          "rentabilidad_patrimonio": ("patrimonio",), "crecimiento_ventas": ("crecimiento",), "crecimiento_beneficio": ("crecimiento",)}
CON_PRECIO = ("per", "precio_valor_libros", "precio_ventas", "flujo_caja_libre_sobre_precio", "capitalizacion_musd")
SIN_VALOR = ("per", "precio_valor_libros", "rentabilidad_patrimonio", "deuda_ebitda")


class EntradaCompararFundamentales(EntradaTool):
    ordenar_por: Medida = Field(description="Medida que ordena. PER, deuda_ebitda y precio_valor_libros, en veces; "
                                            "márgenes, crecimientos y rentabilidades, en %.")
    sentido: Literal["mayor_a_menor", "menor_a_mayor"] = "mayor_a_menor"
    n: int = Field(default=15, ge=1, le=40, description="Cuántas empresas devolver.")
    actividad: Actividad | None = Field(default=None, description="Solo empresas de esta actividad (código SIC del informe).")
    solo_con_beneficio: bool = Field(default=False, description="Solo empresas con beneficio neto positivo en doce meses.")
    deuda_ebitda_max: float | None = Field(default=None, gt=0, description="Solo empresas con deuda/EBITDA hasta este valor.")
    incluir: list[Ticker] | None = Field(default=None, max_length=8, description="Tickers o códigos que quieres ver aunque no "
                                         "estén entre los primeros.")


class FilaFundamental(Modelo):
    puesto: int | None = Field(description="1 es la primera; null si no pasa los filtros o le falta la medida.")
    ticker: str
    actividad: str | None
    cierre_cuentas: date
    per: float | None
    precio_valor_libros: float | None
    precio_ventas: float | None
    flujo_caja_libre_sobre_precio: float | None
    margen_operativo: float | None
    margen_neto: float | None
    crecimiento_ventas: float | None
    crecimiento_beneficio: float | None
    rentabilidad_patrimonio: float | None
    deuda_ebitda: float | None
    cobertura_intereses: float | None
    capitalizacion_musd: float | None
    dudas: list[str] = Field(default_factory=list, description="Por qué no fiarse del todo de alguna cifra de esta fila.")


class RepartoFundamental(Modelo):
    """Dónde cae el conjunto de los miembros: 25 %, mitad y 75 %."""

    medida: str
    empresas: int
    p25: float
    mediana: float
    p75: float


class SalidaCompararFundamentales(SalidaTool):
    encontrado: bool
    ordenado_por: str
    sentido: str
    miembros: int = Field(default=0, description="Miembros del S&P 500 en la fecha.")
    con_cuentas: int = Field(default=0, description="Con cuentas publicadas y no atrasadas.")
    comparados: int = Field(default=0, description="Con la medida pedida y dentro de los filtros.")
    reparto: list[RepartoFundamental] = Field(default_factory=list, description="Sobre todos los que tienen cuentas, sin filtros.")
    empresas: list[FilaFundamental] = Field(default_factory=list)


def _precios_recientes(fotos: pd.DataFrame, fecha: date) -> dict[str, pd.DataFrame]:
    """Cierres y splits de cada empresa desde poco antes de su último recuento de acciones."""
    return sp500_master.leer_ventana(list(fotos.index), fecha, DIAS_SPLITS) if len(fotos) else {}


@registrar("comparar_fundamentales", EntradaCompararFundamentales, version=_version, agentes=("equity", "portfolio"))
def comparar_fundamentales(entrada: EntradaCompararFundamentales, fecha: date) -> SalidaCompararFundamentales:
    """Compara a la vez las cuentas de todas las empresas que formaban el S&P 500 en la fecha de consulta y las ordena por la
    medida que elijas: PER, precio sobre valor en libros, márgenes, crecimiento, rentabilidad, deuda/EBITDA o tamaño.
    Úsala para buscar empresas baratas, rentables o poco endeudadas entre las que se podían comprar entonces, y para saber si
    una cifra es alta o baja ('reparto' dice qué es normal ese día).
    No la uses para el detalle de una empresa (get_fundamentales) ni para momentum o volatilidad (comparar_acciones). Un PER
    bajo puede ser un beneficio que ya no se repetirá: míralo antes de recomendar. No hay datos antes de 2009."""
    comun = {"tool": "comparar_fundamentales", "fecha_consulta": fecha, "ordenado_por": entrada.ordenar_por,
             "sentido": entrada.sentido}
    estados.leer("foto")
    claves, _, cita = leer_miembros("sp500", fecha)
    if not claves or not sp500_master.activa():
        return SalidaCompararFundamentales(**comun, encontrado=False, citas=[cita], miembros=len(claves), avisos=[
            "sin composición del S&P 500 en la fecha o sin sus tablas históricas: no se puede comparar"])
    t = sp500_master.tramos_en(fecha)
    t = t[t["hasta"].isna()].drop_duplicates("id")
    clave = dict(zip(t["id"], t["clave"], strict=True))
    fotos = estados.fotos_en(clave, fecha)
    vigentes = fotos[fotos["fin_periodo"] >= pd.Timestamp(fecha) - pd.Timedelta(days=DIAS_ATRASO)]
    avisos = []
    if (sin := len(clave) - len(vigentes)):
        avisos.append(f"{sin} de {len(clave)} miembros sin cuentas recientes en nuestros datos: no cuentan")
    if vigentes.empty:
        return SalidaCompararFundamentales(**comun, encontrado=False, citas=[cita], miembros=len(clave),
                                           avisos=[AVISO_HUECO] if fecha.year <= PRIMER_ANIO + 2 else avisos)
    if len(vigentes) < 0.8 * len(clave):
        avisos.insert(0, "cobertura parcial: el orden y el reparto no representan a todo el índice")
    precios = _precios_recientes(vigentes, fecha)
    vacio = pd.DataFrame({"sesion": pd.Series(dtype="datetime64[ns]"), "close": pd.Series(dtype=float),
                          "split": pd.Series(dtype=float)})
    informes = estados.informes_en(vigentes.index, fecha)
    valores: dict[str, dict[str, Any]] = {}
    for id_, f in zip(vigentes.index, vigentes.to_dict("records"), strict=True):
        d = precios.get(id_, vacio)
        m_ = capitalizacion(informes[id_], d, fecha)
        valores[id_] = {**ratios(f, m_), "capitalizacion_musd": None if m_.cap is None else m_.cap / 1e6,
                        "actividad": actividad(f["sic"]), "cierre_cuentas": _fecha(f["fin_periodo"]),
                        "gana": (_n(f["beneficio_neto"]) or 0.0) > 0, "dudas": dudas(informes[id_], m_)}
    m = entrada.ordenar_por

    def pasa(v: dict[str, Any]) -> bool:
        return (v[m] is not None and (entrada.actividad is None or v["actividad"] == entrada.actividad)
                and (not entrada.solo_con_beneficio or v["gana"])
                and (entrada.deuda_ebitda_max is None or (v["deuda_ebitda"] is not None
                                                          and v["deuda_ebitda"] <= entrada.deuda_ebitda_max)))
    signo = -1.0 if entrada.sentido == "mayor_a_menor" else 1.0
    orden = sorted((i for i, v in valores.items() if pasa(v)), key=lambda i: (signo * valores[i][m], clave[i]))
    if sin := sum(v[m] is None for v in valores.values()):
        motivo = " (o con pérdidas o patrimonio negativo, donde no tiene sentido)" if m in SIN_VALOR else ""
        avisos.append(f"{sin} empresas sin {m}{motivo}: fuera del orden")
    if m in CON_PRECIO:
        avisos.append(AVISO_RECUENTO)
    afecta = {*(("acciones",) if m in CON_PRECIO else ()), *AFECTA.get(m, ())}
    dudosas = [clave[i] for i in orden[:entrada.n] if afecta & set(valores[i]["dudas"])]
    if dudosas:
        avisos.insert(0, f"{m} dudoso en {len(dudosas)} de las primeras ({', '.join(dudosas[:8])}{'...' if len(dudosas) > 8 else ''}): "
                         f"mira 'dudas' antes de usarlas")
    if not orden:
        avisos.insert(0, "ninguna empresa cumple los filtros: relájalos")
    puestos = {i: k for k, i in enumerate(orden, 1)}
    extra = []
    for pedido in dict.fromkeys(entrada.incluir or ()):
        id_ = sp500_master.identificar(pedido.upper(), fecha)
        if id_ not in valores:
            avisos.append(f"{pedido}: no era miembro del S&P 500 con cuentas recientes en la fecha")
        elif puestos.get(id_, entrada.n + 1) > entrada.n:
            extra.append(id_)
    reparto = []
    for medida in MEDIDAS:
        x = [v[medida] for v in valores.values() if v[medida] is not None]
        if x:
            p25, p50, p75 = (_r(float(q)) for q in np.percentile(x, (25, 50, 75)))
            reparto.append(RepartoFundamental(medida=medida, empresas=len(x), p25=p25, mediana=p50, p75=p75))
    citas = [cita, _cita("foto", f"{len(vigentes)} empresas", _fecha(vigentes["fecha_publicacion"].max()))]
    if precios:
        citas.append(Cita(fuente=f"{sp500_master.FUENTE}/precios.parquet", id=f"{len(precios)} empresas",
                          fecha_publicacion=_fecha(max(d["fecha_publicacion"].max() for d in precios.values())),
                          huella=huella_fichero(sp500_master.ruta("precios"))))

    def construir(n: int) -> SalidaCompararFundamentales:
        recorte = [] if n == min(entrada.n, len(orden)) else [f"respuesta recortada por tamaño: las {n} primeras"]
        vistas = [*orden[:n], *(i for i in extra if i not in orden[:n])]
        return SalidaCompararFundamentales(
            **comun, encontrado=True, citas=citas, avisos=recorte + avisos, miembros=len(clave), con_cuentas=len(vigentes),
            comparados=len(orden), reparto=reparto, empresas=[
                FilaFundamental(puesto=puestos.get(i), ticker=clave[i], actividad=valores[i]["actividad"],
                                cierre_cuentas=valores[i]["cierre_cuentas"], dudas=list(valores[i]["dudas"].values()), **{k: _r(valores[i][k]) for k in MEDIDAS})
                for i in vistas])
    return _recortar(construir, min(entrada.n, len(orden)))
