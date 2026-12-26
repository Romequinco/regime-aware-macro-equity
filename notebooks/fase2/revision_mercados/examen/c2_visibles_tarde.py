"""Coste de la revisión externa C2 para el backtest: series con datos anteriores a 2006-07 que la curada no deja ver
hasta después de 2007-03 (lo anterior al primer vintage de ALFRED o a la primera edición se ve desde ese vintage).

``python -m examen.c2_visibles_tarde`` (desde ``notebooks/fase2/revision_mercados``, con la misma caché que el examen)
escribe ``resultados/c2_visibles_tarde.csv`` (solo fechas: serie, datos_desde, visible_desde). PRUEBA.
"""
from __future__ import annotations

import warnings

import pandas as pd

from . import contrato, universo
from .ejecutar import modulo
from .resultados import CARPETA as RESULTADOS

DATOS_ANTES_DE = pd.Timestamp("2006-07-01")
VISIBLE_DESPUES_DE = pd.Timestamp("2007-03-01")


def tabla() -> pd.DataFrame:
    filas = []
    for sid, e in universo.lista_curada()["series"].items():
        if e.get("decision") != "queda":
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                t = modulo(universo.meta(sid)["familia"]).cargar_muestra(sid, contrato.CORTE_MUESTRA)
        except Exception:  # noqa: BLE001 - pendiente del corpus
            continue
        t = t[t["valor"].notna()]
        if t.empty:
            continue
        d0, p0 = t["fecha_referencia"].min(), pd.Timestamp(t["fecha_publicacion"].min())
        if d0 < DATOS_ANTES_DE and p0 > VISIBLE_DESPUES_DE:
            filas.append({"serie": sid, "datos_desde": d0.date().isoformat(), "visible_desde": p0.date().isoformat()})
    return pd.DataFrame(filas, columns=["serie", "datos_desde", "visible_desde"]).sort_values("visible_desde")


if __name__ == "__main__":
    t = tabla()
    t.to_csv(RESULTADOS / "c2_visibles_tarde.csv", index=False)
    print(f"{len(t)} series visibles tarde por C2")
