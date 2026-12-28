"""Cuentas de empresas y calendario para las soluciones del examen, sin las tools ni su código.

Dos caminos, según la pregunta:

- **Una empresa:** el ``companyfacts`` crudo de la SEC (``<corpus>/empresas/sec/companyfacts``), con la etiqueta contable
  puesta a mano en cada solución. Un informe cuenta desde el día siguiente al de su presentación.
- **Todo el índice:** ``hechos.parquet`` (cifras sueltas por informe). No se lee ``foto.parquet``, que es lo que usan las tools.

Doce meses = año completo o, a mitad de ejercicio, año anterior + lo que va de este - lo mismo del año anterior.
"""
from __future__ import annotations

import gzip
import json
from functools import lru_cache

import lectura_directa as d
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

DATOS = d.CORPUS / "datos_agentes"
MARGEN = 12          # días: ejercicios de 52-53 semanas


# --- Una empresa, del crudo de la SEC -----------------------------------------------------------
@lru_cache(maxsize=None)
def _crudo(cik: int) -> dict:
    with gzip.open(d.CORPUS / "empresas" / "sec" / "companyfacts" / f"CIK{cik:010d}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)["facts"]


def hechos(cik: int, etiqueta: str, fecha: str) -> pd.DataFrame:
    """``inicio, fin, valor, form, presentado`` de una etiqueta con lo presentado antes de ``fecha``: por periodo, lo último."""
    facts = _crudo(cik)
    info = facts.get("us-gaap", {}).get(etiqueta) or facts.get("dei", {}).get(etiqueta)
    if info is None:
        return pd.DataFrame(columns=["inicio", "fin", "valor", "form", "presentado"])
    x = pd.DataFrame([(h.get("start"), h["end"], float(h["val"]), h["form"], h["filed"]) for u in info["units"].values() for h in u],
                     columns=["inicio", "fin", "valor", "form", "presentado"])
    for c in ("inicio", "fin", "presentado"):
        x[c] = pd.to_datetime(x[c])
    x = x[(x["presentado"] < pd.Timestamp(fecha)) & x["form"].str.startswith("10-")].sort_values("presentado", kind="mergesort")
    return x.drop_duplicates(["inicio", "fin"], keep="last").sort_values("fin", kind="mergesort").reset_index(drop=True)


def saldo(cik: int, etiqueta: str, fecha: str) -> float:
    return float(hechos(cik, etiqueta, fecha)["valor"].iloc[-1])


def cierre(cik: int, fecha: str) -> pd.Timestamp:
    """Cierre de las últimas cuentas presentadas."""
    return hechos(cik, "Assets", fecha)["fin"].max()


def doce(x: pd.DataFrame, fin: pd.Timestamp) -> float | None:
    """Doce meses que acaban en ``fin``, de una tabla ``inicio, fin, valor``."""
    x = x.assign(dias=(x["fin"] - x["inicio"]).dt.days + 1)

    def periodo(b: pd.Timestamp, a: int, z: int) -> pd.Series | None:
        y = x[((x["fin"] - b).abs().dt.days <= MARGEN) & x["dias"].between(a, z)]
        return None if y.empty else y.loc[y["dias"].idxmax()]
    if (anio := periodo(fin, 350, 380)) is not None:
        return float(anio["valor"])
    va = periodo(fin, 75, 349)
    if va is None:
        return None
    anterior = periodo(va["inicio"] - pd.Timedelta(days=1), 350, 380)
    mismo = periodo(va["fin"] - pd.DateOffset(years=1), va["dias"] - 14, va["dias"] + 14)
    return None if anterior is None or mismo is None else float(anterior["valor"] + va["valor"] - mismo["valor"])


def doce_meses(cik: int, etiqueta: str, fecha: str) -> float | None:
    return doce(hechos(cik, etiqueta, fecha), cierre(cik, fecha))


def ultimo_cierre(ticker: str, fecha: str) -> float:
    """Último cierre visto en pantalla (Yahoo, sin ajustar)."""
    return float(d.cotizado(ticker, fecha)["close"].iloc[-1])


# --- Todo el índice -----------------------------------------------------------------------------
@lru_cache(maxsize=2)
def _del_indice(fecha: str) -> pd.DataFrame:
    f = pd.Timestamp(fecha)
    x = pq.read_table(DATOS / "empresas" / "hechos.parquet", columns=["id", "concepto", "inicio", "fin", "valor", "form", "presentado", "fecha_publicacion"],
                      filters=[("fecha_publicacion", "<=", f), ("fin", ">=", f - pd.Timedelta(days=1000)),
                               ("id", "in", list(d.miembros(fecha)["id"]))]).to_pandas()
    x["concepto"] = x["concepto"].astype(str)
    return x.sort_values(["fecha_publicacion", "presentado"], kind="mergesort").drop_duplicates(["id", "concepto", "inicio", "fin"], keep="last")


def indice(fecha: str, flujos: tuple[str, ...], saldos: tuple[str, ...] = ()) -> pd.DataFrame:
    """Doce meses y último balance de cada miembro con cuentas de hace 200 días o menos. Índice: ticker de ese día."""
    m = d.miembros(fecha).set_index("id")["ticker"]
    m = m.where(m.notna(), m.index.to_series())
    filas = {}
    for i, g in _del_indice(fecha).groupby("id"):
        por = dict(tuple(g.groupby("concepto")))
        if "activo" not in por:
            continue
        fin = por["activo"]["fin"].max()
        if (pd.Timestamp(fecha) - fin).days > 200:
            continue
        fila = {"id": i, "fin": fin}
        for c in flujos:
            fila[c] = doce(por[c], fin) if c in por else None
        for c in saldos:
            y = por[c][por[c]["fin"] == fin] if c in por else []
            fila[c] = float(y["valor"].iloc[-1]) if len(y) else None
        if c := next((c for c in ("acciones", "acciones_diluidas") if c in por and por[c]["fin"].max() >= fin), None):
            y = por[c].sort_values("fin")           # sin recuento en portada (varias clases), la media diluida
            fila |= {"acciones": y["valor"].iloc[-1], "dia_acciones": y["fin"].iloc[-1]}
        if {"interes_neto", "otros_ingresos"} <= set(por) and "ventas" in flujos:       # banco: la etiqueta de ventas son comisiones
            partes = [doce(por[c], fin) for c in ("interes_neto", "otros_ingresos")]
            fila["ventas"] = sum(partes) if None not in partes else fila["ventas"]
        filas[m[i]] = fila
    return pd.DataFrame(filas).T.infer_objects()


def capitalizacion(x: pd.DataFrame, fecha: str) -> pd.Series:
    """Último cierre × acciones de la portada × splits posteriores al recuento. Solo razones enteras o 3:2: lo demás son escisiones."""
    precios, out = d.acciones_sp500(fecha), {}
    for t, r in x.iterrows():
        p = precios.get(t)
        if p is None or pd.isna(r.get("acciones")):
            continue
        s = p.loc[(p["sesion"] > r["dia_acciones"]) & (p["split"] > 0) & (p["split"] != 1), "split"]
        k = np.prod([v for v in s if 0.01 < v < 100 and abs(max(v, 1 / v) - round(max(v, 1 / v))) < 1e-3 or abs(v - 1.5) < 1e-5])
        out[t] = p["close"].iloc[-1] * r["acciones"] * k
    return pd.Series(out, dtype=float)


def deuda_ebitda(fecha: str) -> pd.Series:
    """Deuda (la mayor de las formas de contarla) entre beneficio operativo + amortización, de las que ganan dinero, sin bancos.
    Vale para saber quién debe poco, no para la cifra exacta."""
    saldos = ("deuda_total", "deuda_largo_y_vence", "deuda_largo", "deuda_largo_y_alquiler", "deuda_corto", "deuda_vence", "prestamos_corto")
    flujos = ("beneficio_neto", "beneficio_operativo", "impuestos", "intereses", "amortizacion", "depreciacion", "otros_ingresos")
    x = indice(fecha, flujos, saldos).astype({k: float for k in (*flujos, *saldos)})
    s = x[list(saldos)]
    corto = s[["deuda_corto", "deuda_vence"]].max(axis=1).fillna(0.0)
    deuda = pd.concat([s["deuda_total"], s["deuda_largo_y_vence"], s[["deuda_largo", "deuda_largo_y_alquiler"]].max(axis=1) + corto], axis=1).max(axis=1)
    operativo = x["beneficio_operativo"].fillna(x["beneficio_neto"] + x["impuestos"] + x["intereses"])
    ebitda = operativo + x[["amortizacion", "depreciacion"]].max(axis=1)
    return (deuda / ebitda)[(x["beneficio_neto"] > 0) & x["otros_ingresos"].isna() & (ebitda > 0)].dropna().sort_values()


# --- Calendario ---------------------------------------------------------------------------------
def calendario(evento: str, fecha: str) -> pd.DataFrame:
    """Lo que se sabía de un evento en ``fecha``: la última versión de cada ocurrencia."""
    c = pd.read_parquet(DATOS / "calendario" / "calendario.parquet")
    c = c[(c["evento"] == evento) & (pd.to_datetime(c["conocido_desde"]) <= pd.Timestamp(fecha))]
    return c.sort_values("version").drop_duplicates("ocurrencia", keep="last").sort_values("fecha_evento").reset_index(drop=True)


def proxima(evento: str, fecha: str) -> str:
    c = calendario(evento, fecha)
    return str(c.loc[(c["fecha_evento"] > pd.Timestamp(fecha)) & (c["estado"] == "programado"), "fecha_evento"].iloc[0].date())


def ultima(evento: str, fecha: str) -> tuple[str, str]:
    """``(día, periodo)`` de la última publicación que salió de verdad."""
    c = calendario(evento, fecha)
    r = c[(c["fecha_evento"] <= pd.Timestamp(fecha)) & (c["estado"] == "realizado")].iloc[-1]
    return str(r["fecha_evento"].date()), r["ocurrencia"]
