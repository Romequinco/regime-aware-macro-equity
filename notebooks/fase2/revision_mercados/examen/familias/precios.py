"""Familia 8 · precios en agregado: los 1.491 tickers curados y las 26 series de Yahoo de ``get_serie`` (PRUEBA).

Los precios de Yahoo **no se descargan** aquí (términos de uso personal y ``robots.txt``): sin el corpus, las 26 series
``yf:`` de ``get_serie`` quedan ``Pendiente`` y los tickers se examinan con las tablas de METADATOS versionadas del
Tema 1 (``results/ingesta/mercados_series/tablas/``: recuentos, fechas y %, ningún precio): ``examen.precios``
(``tabla_tickers`` y ``agregados``). Con el corpus (``INGESTA_CORPUS_DIR``), ``tabla_tickers(corpus=True)`` añade las
medidas sobre las velas curadas y ``referencia`` contrasta cada serie ``yf:`` de la base curada con el mismo ticker del
almacén de precios curados (P21: esas series se rehacen desde el almacén). Ese camino está escrito pero sin probar.
"""
from __future__ import annotations

import os
import time

import numpy as np
import pandas as pd

from .. import contrato
from .. import universo as uni
from ..motivos import Motivo
from ..precios import agregados, medidas_corpus, tabla_tickers  # noqa: F401 — se reexportan para ``ejecutar``
from . import Pendiente, Referencia

FAMILIAS = (8,)

DESCRIPCION = {8: (
    "**Precios y Yahoo (1.491 tickers curados y 26 series `yf:` de `get_serie`).** El pipeline baja de Yahoo las velas "
    "as-traded (deshace el ajuste por split), las cura hasta el corte (quita velas de relleno, anula aperturas planas, "
    "rellena huecos de ≤ 5 sesiones, corrige picos aislados y registra splits omitidos) y reconstruye el ajuste a "
    "fecha con los eventos visibles. Sus términos impiden bajarlos aquí: sin el corpus se examinan **en agregado** "
    "con las tablas de metadatos (recuentos, fechas y %): una fila por ticker con su semáforo (lo declarado en L1–L6, "
    "L14–L17 o en la lista curada es «conocido»), cobertura por mercado y clase, saltos > 50 % por tipo y década, "
    "UCITS y la cobertura del S&P 500 punto en el tiempo con su sesgo de supervivencia (L2). Las 26 series `yf:`, "
    "pendientes del corpus."
)}

PENDIENTE = "precios de Yahoo: solo con el corpus"


def _fila(sid: str, estado: str, motivo: str) -> dict:
    return {"serie": sid, "estado": estado, "motivo": motivo, "peticiones": 0, "segundos": 0.0}


def descargar(ids: list[str] | None = None) -> pd.DataFrame:
    """Nada que bajar: las series ``yf:`` (y los tickers) solo se leen del corpus."""
    ids = ids if ids is not None else uni.de_familia(8)
    return pd.DataFrame([_fila(i, "pendiente_corpus", PENDIENTE) for i in ids],
                        columns=["serie", "estado", "motivo", "peticiones", "segundos"])


def cargar_muestra(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    raise Pendiente(PENDIENTE)


def _ticker(id_: str) -> str:
    return id_.split(":", 1)[1] if id_.startswith("yf:") else id_


def referencia(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> Referencia:
    """Con el corpus: la serie ``yf:`` de la base curada frente al mismo ticker del almacén de precios curados
    (cierre por sesión y fecha de publicación). SIN PROBAR (no hay corpus en la nube). Sin corpus: ``Pendiente``."""
    if not os.environ.get("INGESTA_CORPUS_DIR"):
        raise Pendiente(PENDIENTE)
    from ingesta.mercados_series import curada_precios
    ref = Referencia()
    p = curada_precios.leer_precios_curados(_ticker(id_), "yahoo")
    if p.empty:
        for v in ref.metricas:
            ref.metricas[v] = {"ref_fuente": "precios curados (sin fichero)", "ref_periodos": 0}
            ref.motivos[v] = [Motivo("REF_NO_MEDIBLE", "ámbar", f"{_ticker(id_)} no está en los precios curados")]
        return ref
    pc = pd.DataFrame({"fecha_referencia": pd.to_datetime(p["sesion"]).dt.normalize(), "close": p["close"],
                       "pub_precio": pd.to_datetime(p["fecha_publicacion"])})
    v = tabla.dropna(subset=["valor"]).sort_values("fecha_publicacion").groupby("fecha_referencia").tail(1)
    j = v.merge(pc, on="fecha_referencia", how="inner")
    for nombre, (desde, hasta) in contrato.ventanas(corte).items():
        w = j[(j["fecha_referencia"] <= hasta) & ((j["fecha_referencia"] >= desde) if desde is not None else True)]
        dist = ~np.isclose(w["valor"].to_numpy(float), w["close"].to_numpy(float), rtol=1e-6, atol=1e-9)
        antes = (pd.to_datetime(w["fecha_publicacion"]) < w["pub_precio"]).to_numpy()
        m = {"ref_fuente": "almacén de precios curados (mismo ticker)", "ref_periodos": int(len(w)),
             "ref_n_antes": int(antes.sum()), "ref_pct_antes": round(100 * float(antes.mean()), 3) if len(w) else None,
             "x_pct_distintos": round(100 * float(dist.mean()), 3) if len(w) else None}
        ref.metricas[nombre] = m
        ms = []
        if m["ref_n_antes"]:
            ms.append(Motivo("LA_REF_ANTES", "rojo", f"{m['ref_n_antes']} sesiones visibles en get_serie antes que en "
                                                     "el almacén de precios"))
        if len(w) and dist.mean() > 0.001:
            ms.append(Motivo("DISTINTO_REF", "ámbar", f"{m['x_pct_distintos']} % de sesiones con cierre distinto del "
                                                     "almacén de precios curados"))
        ref.motivos[nombre] = ms
    return ref


if __name__ == "__main__":
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_colwidth", 120)
    t0 = time.monotonic()
    print(descargar().groupby("estado").size())
    t = tabla_tickers()
    print(len(t), "tickers ·", round(time.monotonic() - t0, 1), "s")
    print(t["semaforo"].value_counts())
    ag = agregados(t)
    for k, df in ag.items():
        print(f"\n--- {k} ({len(df)} filas)")
        print(df.head(45).to_string(index=False))
