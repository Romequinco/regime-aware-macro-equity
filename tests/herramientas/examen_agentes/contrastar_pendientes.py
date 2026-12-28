"""Recalcula las soluciones de ``preguntas_pendientes.yaml`` y las compara con lo guardado y con las tools. No escribe nada.

    python tests/herramientas/examen_agentes/contrastar_pendientes.py

Sale con 1 si algo no cuadra. Una discrepancia con la tool es un posible fallo de los datos: no se ajusta la solución.
Si solo cambia lo guardado, porque han cambiado los datos, ``soluciones.py --preguntas <fichero> --escribir`` lo actualiza.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import ejecutor
import soluciones

from herramientas import invocar

#: Corregidas en la PR 21: ninguna solución debe depender de la cifra de una de ellas.
EN_REVISION = frozenset("""MA RSG LHX HRS TAP WMB EQT UHS HAS PEG BSX EVHC STT PNC COP XRX PCG AEP RRC CXO ETR CTRA EOG LUV EMR VFC IGT SCG CELG
PBI KFT MDLZ CSCO PHM AVB PM""".split())
EMPRESA = {"pf1": "AMZN", "pf2": "AAPL", "pf3": "LEH", "pf4": "XOM", "rf1": "AIG", "rf2": "JPM", "rf3": "SIVB", "rf4": "NVDA", "rf5": "BRK-B",
           "rc2": "TSLA"}
CALENDARIO = {"pk1": "US", "pk2": "US", "pk3": None, "pk4": "US", "rk1": "US", "rk2": "EA"}


def tool(nombre: str, fecha: str, **args) -> dict:
    r = invocar(nombre, args, fecha=date.fromisoformat(fecha))
    r = r if isinstance(r, dict) else r.model_dump(mode="json")
    if "error" in r:
        raise RuntimeError(f"{nombre}: {r['error']}")
    return r


def de_empresa(id_: str, fecha: str) -> dict:
    e = tool("get_fundamentales", fecha, tickers=[EMPRESA[id_]], trimestres=0)["empresas"][0]
    m, b, v, p = e["doce_meses_musd"], e["balance_musd"], e["veces"], e["porcentajes"]
    return {"beneficio_neto_musd": m.get("beneficio_neto"), "ventas_musd": m.get("ventas"), "per": v.get("per"), "margen_neto_pct": p.get("margen_neto"),
            "cierre_de_las_cuentas": e.get("cierre_cuentas"), "deuda_ebitda_veces": v.get("deuda_ebitda"), "activo_musd": b.get("activo"),
            "rentabilidad_patrimonio_pct": p.get("rentabilidad_patrimonio"), "patrimonio_musd": b.get("patrimonio"), "sin_per_fiable": v.get("per"),
            "sin_dato": e.get("cierre_cuentas")}


def _mediana(r: dict, medida: str) -> float:
    return next(x["mediana"] for x in r["reparto"] if x["medida"] == medida)


def del_indice(id_: str, fecha: str) -> dict:
    if id_ == "pc1":
        r = tool("comparar_fundamentales", fecha, ordenar_por="per", sentido="menor_a_mayor", n=1, incluir=["MSFT"])
        return {"mediana_per": _mediana(r, "per"), "puesto_msft": next(e["puesto"] for e in r["empresas"] if e["ticker"] == "MSFT")}
    if id_ == "rc1":
        r = tool("comparar_fundamentales", fecha, ordenar_por="rentabilidad_patrimonio", n=1, incluir=["WMT"])
        return {"mediana_pct": _mediana(r, "rentabilidad_patrimonio"),
                "walmart_pct": next(e["rentabilidad_patrimonio"] for e in r["empresas"] if e["ticker"] == "WMT")}
    if id_ == "pc2":
        r = tool("comparar_fundamentales", fecha, ordenar_por="deuda_ebitda", sentido="menor_a_mayor", solo_con_beneficio=True, n=20)
        return {"empresas_que_deben_poco": [e["ticker"] for e in r["empresas"]]}
    if id_ == "pc3":
        margen = {e["ticker"]: e["margen_neto"] for e in tool("comparar_fundamentales", fecha, ordenar_por="margen_neto", n=20)["empresas"]}
        t = [k for k in margen if not k.startswith("EMP")]
        mom = {}
        for i in range(0, len(t), 8):
            r = tool("comparar_acciones", fecha, ordenar_por="momentum_12_1", n=1, incluir=t[i:i + 8])
            mom |= {e["ticker"]: e["momentum_12_1"] for e in r["acciones"] if e["ticker"] in margen and e["momentum_12_1"] is not None}
        lider = max(mom, key=mom.get)
        return {"ticker": lider, "margen_neto_pct": margen[lider], "momentum_pct": mom[lider]}
    r = tool("comparar_fundamentales", fecha, ordenar_por="per")
    return {"sin_dato": r["empresas"] or None}


def del_calendario(id_: str, fecha: str) -> dict:
    zona = {"zonas": [CALENDARIO[id_]]} if CALENDARIO[id_] else {}
    if id_ in ("pk1", "rk1"):
        r = tool("get_calendario", fecha, tipo="publicacion", dias_atras=60, **zona)
        x = [e for e in r["recientes"] if e["evento"].startswith("Informe de empleo")]
        ultimo = max((e for e in x if e["estado"] == "realizado"), key=lambda e: e["fecha"])
        return {"fecha_publicacion": ultimo["fecha"], "mes_del_dato": ultimo["periodo"]} if id_ == "rk1" else \
            {"no_ha_salido": None if any(e["estado"] == "anulado" and e["fecha"] == fecha for e in x) else ultimo["fecha"]}
    if id_ == "pk3":
        r = tool("get_calendario", fecha)["proximos"]
        return {k: None if any(e["fecha"] == f and n in e["evento"] for e in r) else f"no está el {f}" for k, n, f in (
            ("ipc_eeuu", "IPC de EE. UU.", "2022-06-10"), ("fed", "Decisión", "2022-06-15"), ("bce", "Decisión", "2022-06-09"))}
    r = tool("get_calendario", fecha, tipo="reunion", dias_adelante=60, **zona)
    return {"proxima_reunion": min(e["fecha"] for e in r["proximos"] if e["estado"] == "programado")}


def iguales(regla: dict, mio, suyo) -> bool:
    if regla["tipo"] == "nombra":                       # las 20 que enseña la tool tienen que valer como respuesta
        return set(suyo) <= set(mio)
    if mio is None or suyo is None or not isinstance(mio, (int, float)):
        return mio == suyo
    return abs(mio - suyo) <= max(float(regla.get("tolerancia") or 0), 0.0006 * abs(mio))      # la tool da cuatro cifras


def main() -> int:
    ruta = Path(__file__).with_name("preguntas_pendientes.yaml")
    mal = 0
    for p in ejecutor.cargar_preguntas(ruta):
        i, f = p["id"], str(p["fecha"])
        nuevo = soluciones.calcular(i)
        suyo = de_empresa(i, f) if i in EMPRESA else del_calendario(i, f) if i in CALENDARIO else del_indice(i, f)
        notas = []
        for k, regla in p["campos"].items():
            if nuevo[k] != regla["esperado"]:
                notas.append(f"{k}: guardado {regla['esperado']}, ahora {nuevo[k]}")
            if k in suyo and not iguales(regla, nuevo[k], suyo[k]):
                falta = sorted(set(suyo[k]) - set(nuevo[k])) if regla["tipo"] == "nombra" else suyo[k]
                notas.append(f"{k}: solución {'sin' if regla['tipo'] == 'nombra' else nuevo[k]}, tool {falta}")
        if {EMPRESA.get(i), nuevo.get("ticker")} & EN_REVISION:
            notas.append("la solución es de una empresa en revisión")
        mal += bool(notas)
        print(i, "; ".join(notas) or "bien", flush=True)
    print(f"{mal} con algo que mirar" if mal else "todo coincide")
    return int(bool(mal))


if __name__ == "__main__":
    raise SystemExit(main())
