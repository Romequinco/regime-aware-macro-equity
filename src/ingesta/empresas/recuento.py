"""Acciones de un informe puestas en los splits de una fecha.

La tabla de precios guarda en ``split`` todo lo que ajusta el precio: splits, contrasplits y escisiones. Solo los dos primeros
cambian el número de acciones, y el informe puede traerlas ya cambiadas (la portada las cuenta a veces con el split anunciado).
Por eso el factor no se aplica a ciegas: se compara el recuento con el del informe anterior. Si no se puede saber, no hay dato.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import pandas as pd

Ajuste = Literal["nada", "split", "escision", "mezcla"]
AJUSTE_MINIMO = 0.04
TOLERANCIA = 1e-3               # 1,99806 en Google (2014), 14,999925 en O'Reilly: la razón sale de dividir precios
TOLERANCIA_FRACCION = 5e-6      # 3:2 y 5:4 reales se desvían menos de 1e-6; la escisión de Kraft (2012), 1,49998, 1,2e-5
ESCISION_MAXIMA = 1.9           # más allá pueden cambiar las acciones: ITT, 2011 (3,02), o una clase nueva, Under Armour, 2016 (1,94)
DIAS_ANTICIPO = 45              # un informe no cuenta con un split que llega más tarde que esto
DESCUADRE = math.log(1.25)


def clasificar(razon: float) -> Ajuste:
    """Qué hay detrás de una razón de ajuste. ``mezcla``: el número de acciones ha cambiado y no se sabe cuánto (contrasplit y
    escisión el mismo día, canje en una fusión, reparto de una clase nueva)."""
    if not math.isfinite(razon) or razon <= 0 or abs(razon - 1.0) < AJUSTE_MINIMO:
        return "nada"
    x = max(razon, 1.0 / razon)
    if x > 1.9 and abs(x / round(x) - 1.0) < TOLERANCIA:
        return "split"
    if any(abs(razon / k - 1.0) < TOLERANCIA_FRACCION for k in (1.5, 1.25)):
        return "split"
    return "escision" if 1.0 < razon < ESCISION_MAXIMA else "mezcla"


def ajustes(precios: pd.DataFrame) -> list[tuple[pd.Timestamp, float, Ajuste]]:
    """``(sesión, razón, clase)`` de los ajustes que importan, en orden."""
    d = precios[(precios["split"] > 0) & (precios["split"] != 1.0)]
    todos = ((s, float(r), clasificar(float(r))) for s, r in zip(d["sesion"], d["split"], strict=True))
    return [a for a in todos if a[2] != "nada"]


def _dia(informe: Mapping[str, Any]) -> pd.Timestamp:
    """Día del recuento: el de la portada o, en el balance y la media, el cierre."""
    return pd.Timestamp(informe["fecha_acciones"] if informe["acciones_tipo"] == "portada" else informe["fin_periodo"])


def anterior_a_cotizar(informe: Mapping[str, Any], precios: pd.DataFrame) -> bool:
    """¿Se contaron las acciones antes de que esta empezara a cotizar? (Google clase C, 2014: el recuento es de antes de doblarse)."""
    return pd.notna(informe["acciones"]) and precios["sesion"].iloc[0] > _dia(informe) + pd.Timedelta(days=5)


def factor(informes: Sequence[Mapping[str, Any]], cambios: Sequence[tuple[pd.Timestamp, float, Ajuste]]
           ) -> tuple[float | None, str | None]:
    """``(factor, motivo)``: por cuánto multiplicar las acciones del último informe; ``None`` y el motivo si no se sabe.

    ``informes``: los visibles de la empresa, del más antiguo al más reciente. ``cambios``: ``ajustes`` de sus precios visibles."""
    x = informes[-1]
    if pd.isna(x["acciones"]):
        return None, "sin número de acciones"
    dia, presentado, portada = _dia(x), pd.Timestamp(x["presentado"]), x["acciones_tipo"] == "portada"
    if any(c == "mezcla" and d > (dia if portada else presentado) for d, _, c in cambios):
        return None, "un canje o contrasplit con escisión posterior al último recuento"
    pendientes = [(d, r) for d, r, c in cambios if c == "split" and d > dia]
    seguro = math.prod(r for d, r in pendientes if (d - presentado).days > DIAS_ANTICIPO)
    dudosos = [(d, r) for d, r in pendientes if (d - presentado).days <= DIAS_ANTICIPO]
    if not dudosos:
        return seguro, None
    split = math.prod(r for _, r in dudosos)
    previo = next((i for i in reversed(informes[:-1]) if pd.notna(i["acciones"])
                   and pd.Timestamp(i["fin_periodo"]) < pd.Timestamp(x["fin_periodo"])), None)
    if previo is None:
        if all(d > presentado for d, _ in dudosos):
            return seguro * split, None
        return (None, "un split que no se sabe si ya está contado") if portada else (seguro, None)
    entre = math.prod(r for d, r, c in cambios if c == "split" and _dia(previo) < d <= dia)
    razon = float(x["acciones"]) / float(previo["acciones"])
    sin, con = (min(abs(math.log(razon / (g * s))) for g in {1.0, entre}) for s in (1.0, split))
    if min(sin, con) > DESCUADRE:
        return None, "un split y un número de acciones que no cuadra con el informe anterior"
    return (seguro if con < sin else seguro * split), None
