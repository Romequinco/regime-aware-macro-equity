"""Tools de cálculo sobre series del Tema 1: revisiones de un dato, operaciones cerradas y episodios parecidos.

Comparten lectura, avisos y tamaño con :mod:`herramientas.macro`. Reglas propias:

``get_revisiones``
    Ediciones de un periodo publicadas hasta la fecha. En una serie de nivel, un cambio de año base altera el nivel sin
    ser una corrección: por eso cada edición lleva también su variación interanual, calculada dentro de la edición.

``calcular_serie``
    Lista cerrada de operaciones sobre la foto visible en la fecha. Z-score y percentil de cada fila usan solo periodos
    anteriores o iguales al suyo. Dos series de frecuencia distinta se llevan a la más baja (media de la más frecuente en
    cada periodo completo). No se restan unidades distintas ni se mezclan importes en divisas distintas.

``comparar_episodios``
    Variables de ``EPISODIOS``, una foto por fin de mes. Cada foto pasada se reconstruye con las ediciones publicadas
    hasta ese mes (no con los valores revisados después). Se normaliza con la media y la desviación de las fotos hasta la
    fecha. La distancia es la raíz de la media de las diferencias al cuadrado, en desviaciones típicas.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import Field, model_validator

from herramientas.contrato import EntradaTool, Modelo, SalidaTool
from herramientas.macro import (
    ESCALONES,
    MAX_EDAD,
    Visible,
    _con_base,
    ajustar,
    citas_de,
    en_vigor,
    hace_meses,
    leer,
    notas,
    percentil,
    restar,
)
from herramientas.registro import registrar
from herramientas.series import (
    _cita_series,
    _dias,
    _fecha,
    _firma,
    _real,
    _recortar,
    _redondear,
    tipo_cambio,
    version_datos,
)
from ingesta.mercados_series import almacen


def _no_visible(id: str, fecha: date) -> str:
    """Aviso neutro: igual para una serie desconocida que para una que aún no se publicaba."""
    return (f"serie {id!r} sin datos publicados hasta {fecha.isoformat()} (desconocida, aún no publicada o no es una serie). "
            "Usa buscar_series para encontrar el id correcto.")


# --- get_revisiones -----------------------------------------------------------------------------
class EntradaRevisiones(EntradaTool):
    id: str = Field(min_length=1, description="Id de la serie (p. ej. 'fred:PAYEMS'), visto en buscar_series.")
    periodo: str | None = Field(default=None, pattern=r"^\d{4}(-(0[1-9]|1[0-2])(-\d{2})?|-T[1-4])?$",
                                description="Periodo del dato: 'AAAA-MM' (mes), 'AAAA-T1' a 'AAAA-T4' (trimestre), 'AAAA' "
                                            "(año) o 'AAAA-MM-DD' (día). Sin él, el último periodo publicado.")
    max_ediciones: int = Field(default=12, ge=1, le=120, description="Últimas ediciones que se devuelven; la primera va "
                                                                     "siempre aparte.")


class Edicion(Modelo):
    fecha_publicacion: date
    valor: float | None = Field(description="None: esa edición retiró el dato.")
    variacion_interanual: float | None = Field(default=None, description="% interanual según esa misma edición (solo niveles).")


class SalidaRevisiones(SalidaTool):
    id: str
    id_servido: str | None = None
    encontrado: bool = Field(description="False: no hay dato visible de ese periodo.")
    guarda_versiones: bool | None = Field(default=None, description="False: la serie solo tiene un valor por periodo.")
    nombre: str | None = None
    unidad: str | None = None
    periodo: date | None = Field(default=None, description="Fecha de referencia del dato.")
    n_ediciones: int = Field(default=0, description="Ediciones visibles con un valor distinto del anterior.")
    primera: Edicion | None = Field(default=None, description="Primera edición guardada.")
    ultima: Edicion | None = Field(default=None, description="Edición vigente en la fecha de consulta.")
    tipo_correccion: Literal["diferencia", "porcentaje"] | None = None
    correccion: float | None = Field(default=None, description="Última frente a primera, en la unidad de la serie o en %.")
    correccion_interanual_pp: float | None = Field(
        default=None, description="Lo que cambió la variación interanual, en puntos porcentuales. En niveles, úsala antes "
                                  "que 'correccion': no le afecta el cambio de año base.")
    ediciones: list[Edicion] = Field(default_factory=list, description="Las últimas, de más antigua a más reciente.")


def _rango(periodo: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Primer y último día de un periodo ya validado por el patrón (``ValueError`` si el día no existe)."""
    if m := re.fullmatch(r"(\d{4})-T([1-4])", periodo):
        inicio = pd.Timestamp(int(m[1]), 3 * int(m[2]) - 2, 1)
        return inicio, inicio + pd.offsets.MonthEnd(3)
    if len(periodo) == 10:
        dia = pd.Timestamp(date.fromisoformat(periodo))
        return dia, dia
    if len(periodo) == 7:
        inicio = pd.Timestamp(f"{periodo}-01")
        return inicio, inicio + pd.offsets.MonthEnd(1)
    return pd.Timestamp(f"{periodo}-01-01"), pd.Timestamp(f"{periodo}-12-31")


def _vigente(filas: pd.DataFrame, publicada: pd.Timestamp) -> float | None:
    """Valor vigente en ``publicada`` según ``filas`` (un periodo, ordenadas por publicación)."""
    v = filas.loc[filas["fecha_publicacion"] <= publicada, "valor"]
    return _real(v.iloc[-1]) if len(v) else None


@registrar("get_revisiones", EntradaRevisiones, version=version_datos, agentes=("macro",))
def get_revisiones(entrada: EntradaRevisiones, fecha: date) -> SalidaRevisiones:
    """Qué valor tuvo un mismo dato en cada edición publicada hasta la fecha de consulta y cuánto se ha corregido (p. ej. el
    empleo de marzo, primero y después de sus revisiones).
    Úsala para «¿se ha revisado el PIB?» o para saber si un dato reciente es fiable.
    No la uses para ver la evolución de una serie en el tiempo (get_serie). Los precios de mercado y algunas series no
    guardan versiones: entonces 'guarda_versiones' es false."""
    comun = {"tool": "get_revisiones", "fecha_consulta": fecha, "id": entrada.id}

    def nada(aviso: str, s: Visible | None = None) -> SalidaRevisiones:
        extra = {"id_servido": s.id, "nombre": s.nombre, "unidad": s.unidad} if s else {}
        return SalidaRevisiones(**comun, **extra, encontrado=False, avisos=[aviso],
                                citas=citas_de([s]) if s else [_cita_series(None, None)])

    s = leer(entrada.id, fecha)
    if s is None:
        return nada(_no_visible(entrada.id, fecha))
    refs = s.datos["fecha_referencia"]
    if entrada.periodo is None:
        ref = refs.iloc[-1]
    else:
        try:
            desde, hasta = _rango(entrada.periodo)
        except ValueError:
            return nada(f"{entrada.periodo!r} no es una fecha real", s)
        dentro = refs[(refs >= desde) & (refs <= hasta)]
        if dentro.empty:
            return nada(f"{s.id} no tiene dato visible de {entrada.periodo!r}: es una serie {s.frecuencia} y lo visible va de "
                        f"{refs.iloc[0].date()} a {refs.iloc[-1].date()}", s)
        if len(dentro) > 1:
            return nada(f"{entrada.periodo!r} tiene {len(dentro)} datos en esta serie {s.frecuencia}: concreta uno, p. ej. "
                        f"'{dentro.iloc[-1].date()}'", s)
        ref = dentro.iloc[0]

    todas = almacen.leer_series(s.id, hasta=fecha, curada=True, validar=False)
    versiones = bool((todas["vintage"] != "unico").any())
    orden = todas.sort_values(["fecha_publicacion", "vintage"], kind="mergesort")
    filas = orden[orden["fecha_referencia"] == ref]
    tipo = tipo_cambio(s.unidad, s.datos["valor"])
    previo = orden.iloc[0:0]
    if tipo == "porcentaje" and versiones and s.frecuencia in ("mensual", "trimestral", "anual"):
        previo = orden[orden["fecha_referencia"] == ref - pd.DateOffset(years=1)]
    ediciones: list[Edicion] = []
    for f in filas.itertuples(index=False):
        valor = _real(f.valor)
        if ediciones and ediciones[-1].valor == valor:
            continue
        base = _vigente(previo, f.fecha_publicacion)
        ediciones.append(Edicion(fecha_publicacion=_fecha(f.fecha_publicacion), valor=valor, variacion_interanual=_redondear(
            100.0 * (valor / base - 1.0), 4) if valor is not None and base else None))
    con_valor = [e for e in ediciones if e.valor is not None]
    primera, ultima = con_valor[0], con_valor[-1]
    base = _vigente(previo, pd.Timestamp(fecha))   # la base pudo corregirse después de la última edición de este periodo
    if base:
        ultima = ultima.model_copy(update={"variacion_interanual": _redondear(100.0 * (ultima.valor / base - 1.0), 4)})
    correccion = 100.0 * (ultima.valor / primera.valor - 1.0) if tipo == "porcentaje" else ultima.valor - primera.valor
    interanual = (round(ultima.variacion_interanual - primera.variacion_interanual, 2)
                  if None not in (ultima.variacion_interanual, primera.variacion_interanual) else None)

    fijos = []
    if not versiones:
        fijos.append("esta serie no guarda versiones: solo hay un valor por periodo, así que no se puede saber si se corrigió")
    else:
        estrenos = orden.drop_duplicates("fecha_referencia")
        retraso = (estrenos["fecha_publicacion"] - estrenos["fecha_referencia"]).dt.days
        tipico = float(retraso.tail(24).median())
        if (pd.Timestamp(primera.fecha_publicacion) - ref).days > 2 * tipico + 31:
            fijos.append("la primera edición guardada es muy posterior al periodo: no es la publicación original y las "
                         "correcciones anteriores no constan")
        if tipo == "porcentaje" and len(ediciones) > 1:
            fijos.append("en un nivel, la corrección puede deberse a un cambio de año base: mira 'correccion_interanual_pp'")
    calidad = notas([s])
    pedidas = min(entrada.max_ediciones, len(ediciones))

    def construir(n: int) -> SalidaRevisiones:
        recorte = [] if n == len(ediciones) else [
            f"{len(ediciones) - n} ediciones más antiguas no se muestran; 'primera' es siempre la primera guardada"]
        return SalidaRevisiones(
            **comun, id_servido=s.id, encontrado=True, guarda_versiones=versiones, nombre=s.nombre, unidad=s.unidad,
            periodo=_fecha(ref), n_ediciones=len(ediciones), primera=primera, ultima=ultima, tipo_correccion=tipo,
            correccion=_redondear(correccion, 4), correccion_interanual_pp=interanual,
            ediciones=ediciones[len(ediciones) - n:], citas=citas_de([s]), avisos=fijos + recorte + calidad)
    return _recortar(construir, pedidas)


# --- calcular_serie -----------------------------------------------------------------------------
Operacion = Literal["variacion_interanual", "variacion_mensual", "diferencia", "media_movil", "z_score", "percentil", "resta",
                    "cociente"]
DOS_SERIES = ("resta", "cociente")
CON_VENTANA = ("media_movil", "z_score", "percentil")
ORDEN_FRECUENCIA = ("diaria", "semanal", "mensual", "trimestral", "anual")
MESES = {"mensual": 1, "trimestral": 3, "anual": 12}
MIN_OBS = 24   # z-score y percentil sin ventana


class EntradaCalculo(EntradaTool):
    id: str = Field(min_length=1, description="Id de la serie (p. ej. 'fred:CPIAUCSL'), visto en buscar_series.")
    operacion: Operacion = Field(description=(
        "variacion_interanual y variacion_mensual: % en niveles, diferencia en tipos y porcentajes. diferencia: frente al "
        "periodo anterior. media_movil: de las últimas 'ventana' observaciones. z_score y percentil: frente a su historia "
        "visible o a las últimas 'ventana' observaciones. resta: id - id2. cociente: id / id2."))
    id2: str | None = Field(default=None, min_length=1, description="Segunda serie; solo en resta y cociente.")
    ventana: int | None = Field(default=None, ge=2, le=5000, description="Número de observaciones (no de días). Obligatoria "
                                "en media_movil; opcional en z_score y percentil (sin ella, toda la historia visible).")
    max_filas: int = Field(default=12, ge=1, le=120, description="Últimas filas del resultado.")

    @model_validator(mode="after")
    def _coherente(self):
        if (self.operacion in DOS_SERIES) != (self.id2 is not None):
            raise ValueError("'id2' es obligatorio en resta y cociente, y no se admite en las demás operaciones")
        if self.operacion == "media_movil" and self.ventana is None:
            raise ValueError("media_movil necesita 'ventana' (número de observaciones)")
        if self.ventana is not None and self.operacion not in CON_VENTANA:
            raise ValueError(f"'ventana' solo se admite en {', '.join(CON_VENTANA)}")
        if self.ventana is not None and self.operacion != "media_movil" and self.ventana < MIN_OBS:
            raise ValueError(f"'ventana' mínima en {self.operacion}: {MIN_OBS} observaciones")
        return self


class FilaCalculo(Modelo):
    fecha_referencia: date
    fecha_publicacion: date = Field(description="Cuándo se conoció el último de los datos que entran en el cálculo.")
    valor: float


class Operando(Modelo):
    id: str
    nombre: str | None
    unidad: str | None
    frecuencia: str
    ultimo_valor: float
    fecha_referencia: date


class SalidaCalculo(SalidaTool):
    operacion: str
    calculado: bool = Field(description="False: no se ha podido calcular; el motivo está en 'avisos'.")
    formula: str | None = Field(default=None, description="Qué se ha calculado, en palabras.")
    unidad: str | None = Field(default=None, description="Unidad del resultado.")
    frecuencia: str | None = None
    operandos: list[Operando] = Field(default_factory=list, description="Último dato visible de cada serie, sin transformar.")
    valor: float | None = Field(default=None, description="Último resultado.")
    fecha_referencia: date | None = None
    fecha_publicacion: date | None = None
    dias_desde_publicacion: int | None = None
    percentil_historico: float | None = Field(default=None, description="% de la historia del resultado <= último.")
    n_resultados: int = 0
    filas: list[FilaCalculo] = Field(default_factory=list)


class NoCalculable(Exception):
    """La operación no tiene sentido con estas series; el mensaje es para el LLM."""


@dataclass(frozen=True)
class Resultado:
    datos: pd.DataFrame
    unidad: str
    formula: str
    frecuencia: str
    avisos: tuple[str, ...] = ()


def _con_valor(datos: pd.DataFrame, valor: pd.Series) -> pd.DataFrame:
    return datos.assign(valor=valor)[np.isfinite(valor)].reset_index(drop=True)


def _una(s: Visible, datos: pd.DataFrame, operacion: str, ventana: int | None) -> Resultado:
    v = datos["valor"]
    tipo = tipo_cambio(s.unidad, v)
    unidad = s.unidad or "unidad de la serie"
    if operacion in ("variacion_interanual", "variacion_mensual", "diferencia"):
        if operacion == "variacion_mensual" and s.frecuencia in ("trimestral", "anual"):
            raise NoCalculable(f"{s.id} es {s.frecuencia}: no tiene variación mensual. Usa diferencia o variacion_interanual.")
        if operacion == "diferencia":
            return Resultado(_con_base(datos, datos.shift(1), False), f"diferencia, en {unidad}",
                             "dato menos el del periodo anterior", s.frecuencia)
        meses, que = (12, "hace un año") if operacion == "variacion_interanual" else (1, "hace un mes")
        pct = tipo == "porcentaje"
        return Resultado(_con_base(datos, hace_meses(datos, meses), pct), "%" if pct else f"diferencia, en {unidad}",
                         f"cambio en % frente a {que}" if pct else f"dato menos el de {que} (diferencia, no %)", s.frecuencia)
    if operacion == "media_movil":
        return Resultado(_con_valor(datos, v.rolling(ventana).mean()), unidad,
                         f"media de las últimas {ventana} observaciones", s.frecuencia)
    marco = v.rolling(ventana) if ventana else v.expanding(MIN_OBS)
    frente = f"las últimas {ventana} observaciones" if ventana else "toda su historia visible hasta cada periodo"
    if operacion == "z_score":
        # Una racha constante deja en ``std`` un resto de coma flotante, no un cero: sin variación no hay z-score.
        desv = marco.std()
        z = (v - marco.mean()) / desv.where(desv > 1e-9 * v.abs().max())
        return Resultado(_con_valor(datos, z), "desviaciones típicas", f"distancia a la media de {frente}", s.frecuencia)
    return Resultado(_con_valor(datos, 100.0 * marco.rank(method="max", pct=True)), "percentil (0-100)",
                     f"% de {frente} con valor menor o igual", s.frecuencia)


def _escala(unidad: str) -> tuple[float, str]:
    """``'miles de millones de USD'`` → ``(1e9, 'USD')``."""
    for prefijo, factor in (("miles de millones de ", 1e9), ("millones de ", 1e6), ("miles de ", 1e3), ("número de ", 1.0)):
        if unidad.startswith(prefijo):
            return factor, unidad.removeprefix(prefijo)
    return 1.0, unidad


def _es_porcentaje(unidad: str) -> bool:
    return "%" in unidad or unidad.startswith("puntos porcentuales")


def _divisa_importe(s: Visible) -> str | None:
    """Divisa de un importe (``None`` si no lo es). Los importes en euros no la llevan en su columna: está en la unidad."""
    unidad = s.unidad or ""
    if " por 1 " in unidad:
        return None
    return s.divisa or ("EUR" if "euros" in unidad else None)


def agregar(fina: pd.DataFrame, frecuencia: str, periodos: pd.Series, destino: str, fecha: date) -> pd.DataFrame:
    """Media de ``fina`` en cada uno de ``periodos`` (fechas de referencia de la serie de frecuencia ``destino``).

    Mes, trimestre y año: desde su primer día hasta el último. Semana: los 7 días que acaban en su fecha. Solo periodos
    completos: acabados en ``fecha`` (la mensual puede publicarse antes de fin de mes), ``fina`` tiene que llegar al final (con el margen de su propio paso) y, si es mensual o trimestral, traer
    todos sus meses o trimestres.
    """
    if destino == "semanal":
        desde, hasta = periodos - pd.Timedelta(days=6), periodos
    else:
        desde, hasta = periodos, periodos + pd.DateOffset(months=MESES[destino]) - pd.Timedelta(days=1)
    margen = {"diaria": 5, "semanal": 7, "mensual": 31, "trimestral": 92}[frecuencia]
    minimo = MESES[destino] // MESES[frecuencia] if frecuencia in MESES else 1
    refs = fina["fecha_referencia"].to_numpy()
    i, j = refs.searchsorted(desde.to_numpy(), "left"), refs.searchsorted(hasta.to_numpy(), "right")
    completo = ((j - i >= minimo) & (hasta.to_numpy() <= np.datetime64(fecha)) & (hasta.to_numpy() - refs[-1] < np.timedelta64(margen, "D"))
                & (refs[0] - desde.to_numpy() < np.timedelta64(margen, "D")))
    if frecuencia == "diaria":   # el último día laborable puede publicarse más tarde: tiene que estar, o haber uno posterior
        fin_de_semana = pd.to_timedelta((hasta.dt.dayofweek - 4).clip(lower=0), unit="D")
        completo &= refs[-1] >= (hasta - fin_de_semana).to_numpy()
    suma = np.r_[0.0, np.cumsum(fina["valor"].to_numpy(float))]
    n = np.maximum(j - i, 1)
    pub = fina["fecha_publicacion"].to_numpy()
    publicada = [pub[a:b].max() if ok else np.datetime64("NaT") for a, b, ok in zip(i, j, completo, strict=True)]
    out = pd.DataFrame({"fecha_referencia": periodos.to_numpy(), "fecha_publicacion": np.array(publicada, dtype=pub.dtype),
                        "valor": (suma[j] - suma[i]) / n})
    return out[completo].reset_index(drop=True)


def _alinear(a: Visible, da: pd.DataFrame, b: Visible, db: pd.DataFrame, fecha: date
             ) -> tuple[pd.DataFrame, pd.DataFrame, str, list[str]]:
    """Las dos series en los mismos periodos (la frecuencia más baja), la frecuencia y los avisos."""
    pa, pb = ORDEN_FRECUENCIA.index(a.frecuencia), ORDEN_FRECUENCIA.index(b.frecuencia)
    if pa == pb:
        if a.frecuencia == "semanal":   # semanas que acaban en días distintos: la última de ``b`` ya acabada
            db = pd.merge_asof(da[["fecha_referencia"]], db.assign(ref_b=db["fecha_referencia"]), on="fecha_referencia",
                               tolerance=pd.Timedelta(days=6)).dropna(subset=["valor"])
        return da, db[["fecha_referencia", "fecha_publicacion", "valor"]], a.frecuencia, []
    baja, fina = (a, b) if pa > pb else (b, a)
    aviso = [f"frecuencias distintas: {fina.id} ({fina.frecuencia}) se ha llevado a {baja.frecuencia} con la media de cada "
             f"periodo completo; el resultado es {baja.frecuencia}"]
    if pa > pb:
        return da, agregar(db, b.frecuencia, da["fecha_referencia"], a.frecuencia, fecha), a.frecuencia, aviso
    return agregar(da, a.frecuencia, db["fecha_referencia"], b.frecuencia, fecha), db, b.frecuencia, aviso


def _dos(a: Visible, da: pd.DataFrame, b: Visible, db: pd.DataFrame, operacion: str, fecha: date) -> Resultado:
    ua, ub = a.unidad or "", b.unidad or ""
    (fa, base_a), (fb, base_b) = _escala(ua), _escala(ub)
    pct = _es_porcentaje(ua) and _es_porcentaje(ub)
    avisos = []
    div_a, div_b = _divisa_importe(a), _divisa_importe(b)
    if div_a and div_b and div_a != div_b:
        raise NoCalculable(f"{a.id} va en {div_a} y {b.id} en {div_b}: no se mezclan importes en divisas distintas.")
    if operacion == "resta" and not pct and (base_a != base_b or not base_a):
        raise NoCalculable(f"no se pueden restar unidades distintas: {a.id} va en «{ua}» y {b.id} en «{ub}».")
    if pct and ua != ub:
        avisos.append(f"las dos van en %, pero no miden lo mismo: «{ua}» y «{ub}». Comprueba que la comparación tiene sentido")
    if "año base" in ua + ub or (ua != ub and "= 100" in ua + ub):
        avisos.append("hay índices cuyo nivel depende de su año base: compara variaciones, no niveles")
    da, db, frecuencia, extra = _alinear(a, da, b, db, fecha)
    avisos += extra
    misma = base_a == base_b and bool(base_a) and not pct
    if misma and fa != fb:
        db = db.assign(valor=db["valor"] * (fb / fa))
        avisos.append(f"{b.id} se ha pasado de «{ub}» a «{ua}» antes de operar")
    if operacion == "resta":
        return Resultado(restar(da, db), "puntos porcentuales" if pct else ua, f"{a.id} - {b.id}", frecuencia, tuple(avisos))
    j = da.merge(db, on="fecha_referencia", suffixes=("", "_b"))
    pub = j[["fecha_publicacion", "fecha_publicacion_b"]].max(axis=1)
    cociente = j["valor"] / j["valor_b"].where(j["valor_b"] != 0)
    datos = _con_valor(j[["fecha_referencia"]].assign(fecha_publicacion=pub, valor=0.0), cociente)
    if not misma and (div_a or div_b) and base_a.split(" de ")[0] == base_b.split(" de ")[0]:
        avisos.append(f"mezcla importes nominales y reales, o de años base distintos: «{ua}» y «{ub}»")
    return Resultado(datos, "ratio (sin unidad)" if misma or pct else f"({ua}) / ({ub})", f"{a.id} / {b.id}", frecuencia,
                     tuple(avisos))


@registrar("calcular_serie", EntradaCalculo, version=version_datos, agentes=("macro",))
def calcular_serie(entrada: EntradaCalculo, fecha: date) -> SalidaCalculo:
    """Hace una cuenta sobre una o dos series con lo publicado hasta la fecha de consulta: variación interanual o mensual,
    diferencia, media móvil, z-score, percentil, resta o cociente. Devuelve el último resultado, su unidad y las últimas filas.
    Úsala siempre que necesites calcular con series: no hagas la cuenta tú.
    No la uses si el dato ya existe: get_serie da el cambio anual y el percentil, y la curva y los diferenciales de crédito
    tienen su tool. No admite fórmulas ni encadenar operaciones, ni precios de acciones o ETF (get_precios)."""
    comun = {"tool": "calcular_serie", "fecha_consulta": fecha, "operacion": entrada.operacion}
    ids = [entrada.id] + ([entrada.id2] if entrada.id2 else [])
    series = [leer(i, fecha) for i in ids]
    vistas = [s for s in series if s is not None]
    if len(vistas) < len(ids):
        return SalidaCalculo(**comun, calculado=False, citas=citas_de(vistas) or [_cita_series(None, None)],
                             avisos=[_no_visible(i, fecha) for i, s in zip(ids, series, strict=True) if s is None])
    operandos = [Operando(id=s.id, nombre=s.nombre, unidad=s.unidad, frecuencia=s.frecuencia,
                          ultimo_valor=_redondear(float(s.datos["valor"].iloc[-1])),
                          fecha_referencia=_fecha(s.datos["fecha_referencia"].iloc[-1])) for s in vistas]
    datos = [en_vigor(s.datos, fecha) if s.id in ESCALONES else s.datos for s in vistas]
    comun |= {"operandos": operandos, "citas": citas_de(vistas)}
    try:
        r = (_dos(vistas[0], datos[0], vistas[1], datos[1], entrada.operacion, fecha) if entrada.id2
             else _una(vistas[0], datos[0], entrada.operacion, entrada.ventana))
        if r.datos.empty:
            raise NoCalculable("no hay bastantes datos visibles (o periodos comunes) para esta operación")
    except NoCalculable as e:
        return SalidaCalculo(**comun, calculado=False, avisos=[str(e)])
    d, ult = r.datos, r.datos.iloc[-1]
    pub = _fecha(ult["fecha_publicacion"])
    fijos = list(r.avisos)
    edad = (fecha - _fecha(ult["fecha_referencia"])).days
    if edad > MAX_EDAD[r.frecuencia]:
        fijos.append(f"el último resultado es de {_fecha(ult['fecha_referencia'])}: no es un dato actual")
    if entrada.operacion in ("z_score", "percentil"):
        fijos.append("cada fila usa solo periodos anteriores o iguales, con los valores revisados que se veían en la fecha de "
                     "consulta")
    calidad = notas(vistas)
    pedidas = min(entrada.max_filas, len(d))

    def construir(n: int) -> SalidaCalculo:
        filas = [FilaCalculo(fecha_referencia=_fecha(f.fecha_referencia), fecha_publicacion=_fecha(f.fecha_publicacion),
                             valor=_redondear(float(f.valor))) for f in d.tail(n).itertuples(index=False)] if n else []
        recorte = [] if n == pedidas else [f"respuesta recortada por tamaño: {n} filas de las {pedidas} pedidas"]
        return SalidaCalculo(
            **comun, calculado=True, formula=r.formula, unidad=r.unidad, frecuencia=r.frecuencia,
            valor=_redondear(float(ult["valor"])), fecha_referencia=_fecha(ult["fecha_referencia"]), fecha_publicacion=pub,
            dias_desde_publicacion=_dias(fecha, pub), n_resultados=len(d), filas=filas, avisos=fijos + recorte + calidad,
            percentil_historico=None if entrada.operacion == "percentil" else percentil(d["valor"], float(ult["valor"])))
    return _recortar(construir, pedidas)


# --- comparar_episodios -------------------------------------------------------------------------
@dataclass(frozen=True)
class VariableDef:
    clave: str
    nombre: str
    unidad: str
    id: str
    medida: Literal["nivel", "interanual"]
    frecuencia: str


# Pocas y con ediciones o fechas fiables desde los años ochenta: las que empiezan a verse más tarde (NFCI, tipos del
# Tesoro en FRED) acortarían la historia. La que manda es el diferencial Baa - Aaa (1986).
EPISODIOS: tuple[VariableDef, ...] = (
    VariableDef("inflacion", "IPC de EE. UU.", "% interanual", "fred:CPIAUCSL", "interanual", "mensual"),
    VariableDef("paro", "tasa de paro de EE. UU.", "% de la población activa", "fred:UNRATE", "nivel", "mensual"),
    VariableDef("industria", "producción industrial de EE. UU.", "% interanual", "fred:INDPRO", "interanual", "mensual"),
    VariableDef("tipo_corto", "letra del Tesoro a 3 meses", "% anual", "yf:^IRX", "nivel", "diaria"),
    VariableDef("pendiente", "Tesoro 10 años menos 3 meses", "puntos porcentuales", "fred:T10Y3M", "nivel", "diaria"),
    VariableDef("credito", "diferencial Baa menos Aaa", "puntos porcentuales", "deriv:DBAA-DAAA", "nivel", "diaria"),
    VariableDef("volatilidad", "volatilidad realizada del S&P 500", "% anualizado", "deriv:VOLREAL21_GSPC", "nivel", "diaria"),
    VariableDef("bolsa", "S&P 500 (índice de precio, sin dividendos)", "% interanual", "yf:^GSPC", "interanual", "diaria"),
)
BOLSA = "yf:^GSPC"
INICIO_FOTOS = pd.Timestamp("1960-01-31")
MIN_FOTOS = 120          # diez años de fotos completas para poder normalizar
MESES_EXCLUIDOS = 12     # el último año es el propio episodio actual
MESES_SEPARACION = 12    # entre dos episodios de la lista
DISTANCIA_PARECIDO = 0.75   # por encima, ni el más cercano se parece de verdad


def como_se_veia(filas: pd.DataFrame, cortes: Sequence[pd.Timestamp], medida: str, frecuencia: str) -> np.ndarray:
    """En cada fecha de ``cortes`` (en orden), el último dato publicado hasta ese día, con la edición de ese día.

    ``filas``: todas las ediciones de una serie. ``interanual``: numerador y base, los dos tal como se veían en el corte.
    ``NaN`` si no había dato, si faltaba la base o si el último era más viejo que ``MAX_EDAD``.
    """
    orden = filas.sort_values(["fecha_publicacion", "vintage", "fecha_referencia"], kind="mergesort")
    pubs = orden["fecha_publicacion"].to_numpy("datetime64[D]").astype(int).tolist()
    refs = orden["fecha_referencia"].to_numpy("datetime64[D]").astype(int).tolist()
    valores = orden["valor"].tolist()
    margen = 0 if frecuencia in MESES else 10
    vistos: dict[int, float] = {}
    ultimo, i, out = -(10**9), 0, []
    for corte in cortes:
        dia = int(np.datetime64(corte, "D").astype(int))
        while i < len(pubs) and pubs[i] <= dia:
            if valores[i] == valores[i]:
                vistos[refs[i]] = valores[i]
                ultimo = max(ultimo, refs[i])
            elif vistos.pop(refs[i], None) is not None and refs[i] == ultimo:   # dato retirado
                ultimo = max(vistos, default=-(10**9))
            i += 1
        if dia - ultimo > MAX_EDAD[frecuencia]:
            out.append(np.nan)
            continue
        valor = vistos[ultimo]
        if medida == "interanual":
            objetivo = int(np.datetime64(pd.Timestamp(ultimo, unit="D") - pd.DateOffset(years=1), "D").astype(int))
            base = next((vistos[objetivo - k] for k in range(margen + 1) if objetivo - k in vistos), None)
            valor = 100.0 * (valor / base - 1.0) if base else np.nan
        out.append(valor)
    return np.array(out, dtype=float)


_CACHE_FOTOS: dict[tuple, tuple[pd.DataFrame, pd.DataFrame, dict[str, date]]] = {}


def fotos(fecha: date) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, date]]:
    """``(fotos, bolsa, publicaciones)``: una fila por fin de mes más la de ``fecha`` (la última), con las variables tal
    como se veían; las filas visibles del S&P 500; y la última publicación visible de cada serie. En caché."""
    ruta = almacen.ruta_series(curada=True)
    clave = (fecha, str(ruta), _firma(ruta))
    if clave not in _CACHE_FOTOS:
        hoy = pd.Timestamp(fecha)
        cortes = [*(c for c in pd.date_range(INICIO_FOTOS, hoy, freq=pd.offsets.MonthEnd()) if c < hoy), hoy]
        todas = almacen.leer_series([v.id for v in EPISODIOS], hasta=fecha, curada=True, validar=False)
        por_id = {i: g for i, g in todas.groupby("serie", sort=False)}
        vacia = todas.iloc[0:0]
        tabla = pd.DataFrame({v.clave: como_se_veia(por_id.get(v.id, vacia), cortes, v.medida, v.frecuencia)
                              for v in EPISODIOS}, index=pd.DatetimeIndex(cortes))
        while len(_CACHE_FOTOS) >= 8:
            _CACHE_FOTOS.pop(next(iter(_CACHE_FOTOS)), None)
        _CACHE_FOTOS[clave] = (tabla, por_id.get(BOLSA, vacia),
                               {i: _fecha(g["fecha_publicacion"].max()) for i, g in por_id.items()})
    return _CACHE_FOTOS[clave]


class EntradaEpisodios(EntradaTool):
    n: int = Field(default=5, ge=1, le=8, description="Número de episodios.")
    incluir_despues: bool = Field(default=False, description="True añade lo que hizo el S&P 500 en los 3 y 12 meses siguientes "
                                                             "a cada episodio (siempre tramos ya terminados).")


class VariableActual(Modelo):
    clave: str
    id: str
    nombre: str
    unidad: str
    valor: float
    z: float = Field(description="Desviaciones típicas frente a la media de las fotos mensuales hasta la fecha.")


class Despues(Modelo):
    sp500_3m_pct: float | None = Field(description="% del S&P 500 en los 3 meses siguientes, sin dividendos.")
    sp500_12m_pct: float | None = Field(description="% del S&P 500 en los 12 meses siguientes, sin dividendos.")


class Episodio(Modelo):
    fecha: date = Field(description="Fin de mes de la foto.")
    distancia: float = Field(description="Diferencia media con hoy, en desviaciones típicas. 0 = idéntico.")
    valores: dict[str, float] = Field(description="Lo que se veía entonces, por 'clave' y en la misma unidad que hoy.")
    mas_distintas: list[str] = Field(description="Las dos variables que más lo separan de hoy.")
    despues: Despues | None = None


class SalidaEpisodios(SalidaTool):
    encontrado: bool
    actual: list[VariableActual] = Field(default_factory=list)
    episodios: list[Episodio] = Field(default_factory=list, description="Del más parecido al menos.")
    fotos_desde: date | None = Field(default=None, description="Primer mes comparado.")
    n_fotos: int = 0


def _despues(bolsa: pd.DataFrame, mes: pd.Timestamp, fecha: date) -> Despues:
    """S&P 500 en los 3 y 12 meses siguientes a ``mes``; ``None`` si el tramo no había terminado en ``fecha``."""
    cierres = pd.Series(bolsa["valor"].to_numpy(float), index=pd.DatetimeIndex(bolsa["fecha_referencia"])).dropna().sort_index()

    def cierre(dia: pd.Timestamp) -> float | None:
        previos = cierres.loc[dia - pd.Timedelta(days=10):dia]
        return float(previos.iloc[-1]) if len(previos) else None

    inicio, out = cierre(mes), {}
    for m in (3, 12):
        final = mes + pd.DateOffset(months=m)
        v = cierre(final) if final <= pd.Timestamp(fecha) else None
        out[f"sp500_{m}m_pct"] = _redondear(100.0 * (v / inicio - 1.0), 4) if v and inicio else None
    return Despues(**out)


@registrar("comparar_episodios", EntradaEpisodios, version=version_datos, agentes=("macro", "risk", "cio"))
def comparar_episodios(entrada: EntradaEpisodios, fecha: date) -> SalidaEpisodios:
    """A qué meses del pasado se parece el momento actual de EE. UU., según ocho variables fijas: inflación, paro, producción
    industrial, tipo a 3 meses, pendiente de la curva, crédito, volatilidad y bolsa. Cada mes se describe con lo que se veía
    entonces, no con datos revisados después.
    Úsala para poner el momento en perspectiva: «¿cuándo se vio algo así?».
    No la uses como predicción ni para saber el régimen (get_regimen). Mira la distancia: el más parecido puede parecerse
    poco. Son parecidos estadísticos entre pocos casos; no expliques las causas a partir de ellos."""
    tabla, bolsa, publicadas = fotos(fecha)
    comun = {"tool": "comparar_episodios", "fecha_consulta": fecha,
             "citas": [_cita_series(i, p) for i, p in publicadas.items()] or [_cita_series(None, None)]}
    completas = tabla.dropna()
    hoy = tabla.index[-1]
    if completas.empty or completas.index[-1] != hoy or len(completas) <= MIN_FOTOS:
        sin = [v.nombre for v in EPISODIOS if np.isnan(tabla[v.clave].iloc[-1])]
        motivo = (f"sin dato reciente visible de: {', '.join(sin)}" if sin
                  else f"menos de {MIN_FOTOS} meses con todas las variables visibles")
        return SalidaEpisodios(**comun, encontrado=False, avisos=[f"no se puede comparar en esta fecha: {motivo}"])
    media, desv = completas.mean(), completas.std(ddof=0)
    z = (completas - media) / desv.where(desv > 0, 1.0)
    dif = (z - z.iloc[-1]).iloc[:-1]
    dif = dif[dif.index <= hoy - pd.DateOffset(months=MESES_EXCLUIDOS)]
    distancia = np.sqrt((dif**2).mean(axis=1)).sort_values(kind="mergesort")
    elegidos: list[pd.Timestamp] = []
    for mes in distancia.index:
        if all(abs((mes.year - e.year) * 12 + mes.month - e.month) >= MESES_SEPARACION for e in elegidos):
            elegidos.append(mes)
        if len(elegidos) == entrada.n:
            break
    episodios = [Episodio(
        fecha=mes.date(), distancia=_redondear(float(distancia[mes]), 3),
        valores={c: _redondear(float(v), 4) for c, v in completas.loc[mes].items()},
        mas_distintas=dif.loc[mes].abs().sort_values(ascending=False, kind="mergesort").index[:2].tolist(),
        despues=_despues(bolsa, mes, fecha) if entrada.incluir_despues else None) for mes in elegidos]
    avisos = [f"parecido estadístico con {len(EPISODIOS)} variables de EE. UU. y una foto al mes; no es una predicción",
              f"solo se comparan meses de hace más de {MESES_EXCLUIDOS} meses, separados al menos {MESES_SEPARACION} entre sí"]
    if distancia.iloc[0] > DISTANCIA_PARECIDO:
        avisos.insert(0, f"ningún mes se parece mucho a hoy: el más cercano está a {distancia.iloc[0]:.2f} desviaciones típicas "
                         f"de media")
    if entrada.incluir_despues:
        avisos.append("'despues' es el S&P 500 de precio, sin dividendos. Son pocos casos y no independientes: no lo uses como previsión")
    actual = [VariableActual(clave=v.clave, id=v.id, nombre=v.nombre, unidad=v.unidad,
                             valor=_redondear(float(completas[v.clave].iloc[-1]), 4),
                             z=_redondear(float(z[v.clave].iloc[-1]), 3)) for v in EPISODIOS]
    return SalidaEpisodios(**comun, encontrado=True, actual=actual, episodios=episodios, avisos=avisos,
                           fotos_desde=completas.index[0].date(), n_fotos=len(completas))
