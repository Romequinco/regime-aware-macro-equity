"""Calcula el examen completo y deja las tablas en ``resultados/`` (PRUEBA, solo lectura del corpus).

    python -m examen.ejecutar --muestra                 # sin corpus: muestra pública de la caché (REVISION_CACHE)
    python -m examen.ejecutar --corpus                  # en el PC: la base curada (INGESTA_CORPUS_DIR)
    python -m examen.ejecutar --muestra --descargar     # baja antes lo que falte (reanudable; horas la primera vez)
    python -m examen.ejecutar --muestra --familias 1,2 --series fred:PAYEMS,fred:DGS10   # una parte (se fusiona)
    python -m examen.ejecutar --solo-precios            # solo la familia 8 en agregado (tablas de metadatos)

Se ejecuta desde ``notebooks/fase2/revision_mercados``. Por cada serie de ``universo.series()``:

1. la tabla: la curada (``datos.leer_curada``) con ``--corpus``; si no, ``cargar_muestra`` de su familia. Si no se
   puede (licencia, Yahoo, fuente bloqueada), la serie queda **pendiente del corpus** con su motivo;
2. el examen genérico (``examen_serie.examinar``) y la referencia de su familia (``familias.<mod>.referencia``);
3. los motivos, clasificados como conocidos o nuevos (``conocidos``), y el semáforo (``motivos.color``).

Con ``--series`` o ``--familias`` se recalcula solo esa parte y se fusiona con lo que ya había en ``resultados/``.
Nunca escribe en el corpus ni en ``results/``: solo en ``resultados/`` (sin valores) y en la caché (con valores).
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any

import numpy as np
import pandas as pd

from . import caducidad, conocidos, contrato, datos, examen_serie, motivos, resultados, universo

MODULO = {1: "fred", 2: "fred", 7: "fred", 3: "oficiales", 4: "oficiales", 5: "oficiales", 6: "academicas",
          8: "precios"}
COLUMNAS_META = ["id", "corto", "nombre", "tipo", "familia", "familia_nombre", "tema", "subtema", "zona", "fuente",
                 "frecuencia", "unidad", "metodo", "revisable", "licencia", "publicable", "clave", "backtest",
                 "importancia", "agentes", "rol", "regla", "aviso_fecha", "avisos"]
#: series cuyos valores se guardan para los abanicos del notebook
ABANICOS = ("fred:PAYEMS", "fred:GDPC1", "deriv:PIB_EA_VINTAGES")


def modulo(familia: int):
    return importlib.import_module(f"examen.familias.{MODULO[int(familia)]}")


def _miniatura(vista: pd.DataFrame, n: int = 400) -> pd.DataFrame:
    v = vista.dropna(subset=["valor"])[["fecha_referencia", "valor"]]
    if len(v) > n:
        v = v.iloc[np.linspace(0, len(v) - 1, n).round().astype(int)]
    return v


def _alrededor(vista: pd.DataFrame, fechas: pd.Series, k: int = 12) -> pd.DataFrame:
    v = vista.reset_index(drop=True)
    partes = []
    for f in fechas:
        i = int(v["fecha_referencia"].searchsorted(f))
        trozo = v.iloc[max(0, i - k): i + k + 1][["fecha_referencia", "valor"]].assign(fecha_pico=f)
        partes.append(trozo)
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()


def examinar_una(id_: str, corpus: bool, corte: pd.Timestamp, n_fechas: int) -> dict[str, Any]:
    """Todo lo de una serie. Devuelve filas sin valores; los valores se escriben en la caché aquí mismo."""
    meta = universo.meta(id_)
    origen = "corpus_curada" if corpus else "muestra_publica"
    base = {k: meta.get(k) for k in COLUMNAS_META}
    out: dict[str, Any] = {"id": id_, "filas": [], "motivos": [], "tablas": {}, "detalle": {}, "segundos": 0.0}
    t0 = time.monotonic()
    mod = modulo(meta["familia"])
    from .familias import Pendiente
    try:
        tabla = datos.leer_curada(id_) if corpus else mod.cargar_muestra(id_, corte)
        if tabla is None or len(tabla) == 0:
            raise Pendiente("sin filas en la muestra")
        tabla = tabla[tabla["fecha_publicacion"] <= corte]
        tabla_ref = tabla   # la referencia mide la tabla de la fuente (sin las correcciones deliberadas de la curada)
        if corpus:       # la curada ya trae sus correcciones: se deshacen solo las declaradas
            tabla_ref = datos.valores_de_la_fuente(tabla, datos.leer_base(id_))
        if not corpus:   # como la curada: los errores de dato de un día corregidos (curada.ERRORES_DATO, E12)
            from ingesta.mercados_series import curada as _curada
            if id_ in _curada.ERRORES_DATO:
                tabla, _ = _curada.corregir_errores_dato(tabla.reset_index(drop=True))
            # como la curada: la historia previa empalmada delante (C4, empalme: true en lista_curada.yaml)
            lista = universo.lista_curada()["series"]
            for p, e in lista.items():
                if e.get("empalme") and e.get("decision") == "queda" and e.get("completa_a") == id_:
                    tp = modulo(universo.meta(p)["familia"]).cargar_muestra(p, corte)
                    tp = tp[tp["fecha_publicacion"] <= corte]
                    emp = _curada.empalmar_historia_previa(pd.concat([tabla, tp], ignore_index=True), {p: e})
                    if len(emp):
                        tabla = pd.concat([tabla, emp[tabla.columns]], ignore_index=True)
    except Pendiente as e:
        for v in ("completa", "backtest"):
            out["filas"].append(base | {"ventana": v, "estado": "pendiente_corpus", "motivo_pendiente": str(e),
                                        "origen": "pendiente_corpus", "semaforo": "pendiente"})
        return out
    except Exception as e:  # noqa: BLE001
        for v in ("completa", "backtest"):
            out["filas"].append(base | {"ventana": v, "estado": "error", "origen": origen, "semaforo": "pendiente",
                                        "motivo_pendiente": f"{type(e).__name__}: {e}"[:300]})
        out["traza"] = traceback.format_exc()[-2000:]
        return out

    ex = examen_serie.examinar(id_, tabla, meta, corte, n_fechas=n_fechas)
    t_gen = time.monotonic() - t0
    try:
        ref = mod.referencia(id_, tabla_ref, corte)
        ref_error = ""
    except Exception as e:  # noqa: BLE001
        from .familias import Referencia
        ref, ref_error = Referencia(), f"{type(e).__name__}: {e}"[:300]
        out["traza"] = traceback.format_exc()[-2000:]
    for v in ("completa", "backtest"):
        ms = conocidos.clasificar_todos(list(ex.motivos.get(v, [])) + list(ref.motivos.get(v, [])), meta,
                                        ref.metricas.get(v, {}))
        color = motivos.color(ms)
        fila = base | {"ventana": v, "estado": "examinada", "motivo_pendiente": "", "origen": origen}
        fila |= ex.metricas.get(v, {}) | {k: val for k, val in ref.metricas.get(v, {}).items()}
        fila |= {"ref_error": ref_error, "semaforo": color,
                 "motivos_nuevos": motivos.texto([m for m in ms if not m.conocido]),
                 "motivos_conocidos": motivos.texto([m for m in ms if m.conocido]),
                 "n_motivos_nuevos": sum(not m.conocido for m in ms),
                 "segundos_generico": round(t_gen, 1), "segundos_total": round(time.monotonic() - t0, 1)}
        out["filas"].append(fila)
        out["motivos"].extend(motivos.a_filas(id_, v, ms))
    for nombre, df in (("cobertura_anual", ex.cobertura_anual), ("huecos", ex.huecos), ("nulos", ex.nulos),
                       ("picos", ex.picos), ("revisiones", ex.revision)):
        if df is not None and len(df):
            out["tablas"][nombre] = df.assign(serie=id_)
    for clave, df in ref.detalle.items():
        if df is not None and len(df):
            out["detalle"][f"familia_{meta['familia']}_{clave}"] = df.assign(serie=id_) if "serie" not in df else df

    # valores: solo a la caché (fuera del repo)
    cv = resultados.carpeta_valores(origen)
    tabla.to_parquet(cv / "tablas" / f"{resultados.slug(id_)}.parquet", index=False)
    vista = examen_serie.generico.vista_asof(tabla, corte)
    out["miniatura"] = _miniatura(vista).assign(serie=id_)
    if ex.picos is not None and len(ex.picos):
        out["alrededor_picos"] = _alrededor(vista, ex.picos.loc[~ex.picos["covid"], "fecha_referencia"]).assign(serie=id_)
    ab = [v for k, v in ref.valores.items() if k.startswith("abanico") and v is not None and len(v)]
    if ab:
        out["abanico"] = pd.concat(ab, ignore_index=True).assign(serie=id_)
    out["segundos"] = round(time.monotonic() - t0, 1)
    return out


def _fusionar(nombre: str, nuevo: pd.DataFrame, ids: set[str], col: str = "serie") -> pd.DataFrame:
    viejo = resultados.leer(nombre)
    if len(viejo) and col in viejo:
        viejo = viejo[~viejo[col].isin(ids)]
        return pd.concat([viejo, nuevo], ignore_index=True)
    return nuevo


def _fusionar_parquet(f, nuevo: pd.DataFrame, ids: set[str]) -> None:
    if f.exists():
        viejo = pd.read_parquet(f)
        viejo = viejo[~viejo["serie"].isin(ids)]
        nuevo = pd.concat([viejo, nuevo], ignore_index=True)
    if len(nuevo):
        for c in nuevo.columns:   # columnas mezcladas (vintage fecha o texto según la familia): como fecha o texto
            if nuevo[c].dtype == object:
                conv = pd.to_datetime(nuevo[c], errors="coerce")
                nuevo[c] = conv if conv.notna().sum() == nuevo[c].notna().sum() else nuevo[c].astype(str)
        nuevo.to_parquet(f, index=False)


def ejecutar(corpus: bool, ids: list[str], *, procesos: int = 4, n_fechas: int = 12) -> pd.DataFrame:
    corte = datos.corte() if corpus else contrato.CORTE_MUESTRA
    origen = "corpus_curada" if corpus else "muestra_publica"
    t0 = time.monotonic()
    res: list[dict] = []
    if procesos > 1:
        with ProcessPoolExecutor(procesos) as pool:
            futuros = {pool.submit(examinar_una, i, corpus, corte, n_fechas): i for i in ids}
            for k, f in enumerate(as_completed(futuros), 1):
                i = futuros[f]
                try:
                    r = f.result()
                except Exception as e:  # noqa: BLE001
                    r = {"id": i, "filas": [{"id": i, "ventana": v, "estado": "error", "semaforo": "pendiente",
                                             "motivo_pendiente": f"{type(e).__name__}: {e}"[:300]}
                                            for v in ("completa", "backtest")], "motivos": [], "tablas": {},
                         "detalle": {}}
                res.append(r)
                print(f"[{k}/{len(ids)}] {i}: {r['filas'][0].get('estado')} · {r['filas'][-1].get('semaforo')} · "
                      f"{r.get('segundos', 0)} s", flush=True)
    else:
        for k, i in enumerate(ids, 1):
            r = examinar_una(i, corpus, corte, n_fechas)
            res.append(r)
            print(f"[{k}/{len(ids)}] {i}: {r['filas'][0].get('estado')} · {r['filas'][-1].get('semaforo')} · "
                  f"{r.get('segundos', 0)} s", flush=True)
            if "traza" in r:
                print(r["traza"], file=sys.stderr)

    hechos = {r["id"] for r in res}
    series = pd.DataFrame([f for r in res for f in r["filas"]]).rename(columns={"id": "serie"})
    series = _fusionar("examen_series.csv", series, hechos)
    orden = {s: k for k, s in enumerate(universo.series()["id"])}
    series = series.sort_values(["serie", "ventana"], key=lambda c: c.map(orden) if c.name == "serie" else c)
    resultados.escribir("examen_series.csv", series)
    resultados.escribir("examen_motivos.csv", _fusionar("examen_motivos.csv",
                                                        motivos.tabla([m for r in res for m in r["motivos"]]), hechos))
    cv0 = resultados.carpeta_valores(origen)
    partes = [r["tablas"]["revisiones"] for r in res if "revisiones" in r["tablas"]]
    if partes:   # periodo a periodo (sin valores, pero 50 MB): a la caché, no a resultados/
        _fusionar_parquet(cv0 / "revisiones.parquet", pd.concat(partes, ignore_index=True), hechos)
    for nombre in ("cobertura_anual", "huecos", "nulos", "picos"):
        partes = [r["tablas"][nombre] for r in res if nombre in r["tablas"]]
        nuevo = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=["serie"])
        resultados.escribir(f"examen_{nombre}.csv", _fusionar(f"examen_{nombre}.csv", nuevo, hechos))
    claves = {k for r in res for k in r["detalle"]}
    for k in sorted(claves):
        nuevo = pd.concat([r["detalle"][k] for r in res if k in r["detalle"]], ignore_index=True)
        resultados.escribir(f"{k}.csv", _fusionar(f"{k}.csv", nuevo, hechos))
    cv = resultados.carpeta_valores(origen)
    for clave, fichero in (("miniatura", "miniaturas.parquet"), ("alrededor_picos", "picos.parquet"),
                           ("abanico", "abanicos.parquet")):
        partes = [r[clave] for r in res if clave in r]
        _fusionar_parquet(cv / fichero, pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(
            columns=["serie"]), hechos)
    trazas = [f"## {r['id']}\n{r['traza']}" for r in res if "traza" in r]
    if trazas:
        (cv / "trazas.txt").write_text("\n\n".join(trazas), encoding="utf-8")
    return _resumen_ejecucion(series, corpus, corte, time.monotonic() - t0, len(ids), len(trazas))


def _resumen_ejecucion(series: pd.DataFrame, corpus: bool, corte, segundos: float, n: int, n_trazas: int):
    s = series[series["ventana"] == "backtest"]
    fila = {"origen": "corpus_curada" if corpus else "muestra_publica", "corte": str(pd.Timestamp(corte).date()),
            "ejecutado_utc": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M"),
            "series": int(s["serie"].nunique()), "examinadas": int((s["estado"] == "examinada").sum()),
            "pendientes": int((s["estado"] == "pendiente_corpus").sum()), "errores": int((s["estado"] == "error").sum()),
            "ultima_tanda_series": n, "ultima_tanda_segundos": round(segundos), "trazas": n_trazas,
            "modo_cache": contrato.carpeta_cache().name}
    resultados.escribir("examen_ejecucion.csv", pd.DataFrame([fila]))
    return pd.DataFrame([fila])


def descargar(familias: list[int], ids: list[str], corte: pd.Timestamp) -> pd.DataFrame:
    """Llama a ``descargar`` de cada módulo de familia (reanudable); junta los estados en ``examen_descargas.csv``.
    Baja lo que falta y renueva las referencias bajadas el día ``corte`` o antes (``caducidad``)."""
    caducidad.fijar(corte)
    partes = []
    for nombre in sorted({MODULO[f] for f in familias}):
        mod = importlib.import_module(f"examen.familias.{nombre}")
        mis = [i for i in ids if MODULO[universo.meta(i)["familia"]] == nombre]
        if not mis:
            continue
        print(f"descargando {len(mis)} series con familias.{nombre}…", flush=True)
        partes.append(mod.descargar(mis).assign(modulo=nombre))
    d = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=["serie"])
    if caducidad.FALLOS:
        print(f"AVISO: {len(caducidad.FALLOS)} referencias sin renovar (se usa la que había):")
        for que, por in caducidad.FALLOS.items():
            print(f"  {que}: {por}")
    caducidad.fijar(None)
    resultados.escribir("examen_descargas.csv", _fusionar("examen_descargas.csv", d, set(d.get("serie", []))))
    return d


def precios_agregados(corpus: bool) -> None:
    """Familia 8 en agregado: una fila por ticker y los agregados (solo metadatos; con corpus, también las velas)."""
    mod = importlib.import_module("examen.familias.precios")
    resultados.escribir("examen_precios.csv", mod.tabla_tickers(corpus=corpus))
    for k, df in mod.agregados().items():
        resultados.escribir(f"examen_precios_{k}.csv", df)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--muestra", action="store_true", help="muestra pública (por defecto si no hay corpus)")
    g.add_argument("--corpus", action="store_true", help="base curada del corpus (INGESTA_CORPUS_DIR)")
    ap.add_argument("--familias", help="p. ej. 1,2,7")
    ap.add_argument("--series", help="ids separados por comas")
    ap.add_argument("--descargar", action="store_true", help="bajar antes lo que falte y renovar las referencias viejas")
    ap.add_argument("--solo-precios", action="store_true")
    ap.add_argument("--sin-precios", action="store_true")
    ap.add_argument("--procesos", type=int, default=4)
    ap.add_argument("--n-fechas", type=int, default=12, help="fechas al azar del contraste con get_serie")
    a = ap.parse_args(argv)
    corpus = bool(a.corpus) or (not a.muestra and datos.hay_corpus())
    if a.corpus and not datos.hay_corpus():
        sys.exit("--corpus: no encuentro <INGESTA_CORPUS_DIR>/mercados_series/series/base_curada.parquet")
    s = universo.series()
    familias = [int(x) for x in a.familias.split(",")] if a.familias else sorted(universo.FAMILIAS)
    ids = a.series.split(",") if a.series else s.loc[s["familia"].isin(familias), "id"].tolist()
    if a.descargar:
        print(descargar(familias, ids, datos.corte() if corpus else contrato.CORTE_MUESTRA).groupby(["modulo", "estado"]).size())
    if not a.solo_precios:
        r = ejecutar(corpus, ids, procesos=a.procesos, n_fechas=a.n_fechas)
        print(r.T)
    if (a.solo_precios or (8 in familias and not a.series)) and not a.sin_precios:
        precios_agregados(corpus)
    try:
        from . import hallazgos
        resultados.escribir("examen_hallazgos.csv", hallazgos.tabla())
    except ImportError:
        pass


if __name__ == "__main__":
    main()
