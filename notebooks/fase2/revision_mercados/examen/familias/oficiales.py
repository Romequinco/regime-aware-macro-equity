"""Familias 3, 4 y 5 del examen completo: zona euro con la RTD del BCE, OCDE con ediciones y otras oficiales (PRUEBA).

Interfaz de ``familias/__init__.py``: ``FAMILIAS``, ``DESCRIPCION``, ``descargar``, ``cargar_muestra`` y
``referencia``. La red y las tablas de cada fuente están en ``oficiales_fuentes`` y las medidas en ``oficiales_ref``.

CLI (desde ``notebooks/fase2/revision_mercados``)::

    python -m examen.familias.oficiales descargar [--familias 3,4,5] [--fuentes oecd,bis] [--referencias]
    python -m examen.familias.oficiales probar --series ecbrtd:M.S0.N.P_C_OV.A,oecd:LI_AA.DEU
"""
from __future__ import annotations

import argparse
import time

import pandas as pd

from .. import contrato, muestra_eeuu, universo
from .. import muestra_no_eeuu as mu
from . import Pendiente, Referencia
from . import oficiales_fuentes as of

FAMILIAS = (3, 4, 5)

DESCRIPCION: dict[int, str] = {
    3: ("**Zona euro con la RTD del BCE** (PIB, HICP general y paro). El pipeline (`fuentes.bce_rtd`) guarda cada "
        "versión de la Real-Time Database del BCE (`vintage_exacto`, día de `VALID_FROM` + un hábil TARGET de margen); "
        "el PIB interanual se calcula dentro de cada vintage; los huecos del paro en la RTD (más de 75 días sin vintages: "
        "2022, 2024-03 → 2025-07 y 2026) se rellenan con las vintages de Eurostat `ei_lm_m_vtg` fechadas por `revdate`. "
        "**Referencias:** las notas de prensa exactas de "
        "`lags.yaml` (paro y PIB), ALFRED como cota SUPERIOR de la publicación (FRED carga el día de la nota o después) "
        "y la cota INFERIOR de calendario de `bce_rtd_verificacion` (lo más pronto que publica Eurostat), y un parseo "
        "propio de los mismos CSV de la RTD para la fuga de valor. **Mide:** fechas antes de la publicación real (0 "
        "esperado), retraso y prudencia, revisiones dentro de la RTD (en desviaciones robustas de la variación), fuga "
        "de valor (0 esperado), el hueco más largo sin periodos nuevos y, en el paro, las vintages de relleno (fecha "
        "`revdate` frente a las notas de prensa y valor frente a la vintage de Eurostat)."),
    4: ("**OCDE con ediciones** (CLI, IPC y paro, `DF_STES_REVISIONS`). El pipeline (`fuentes.oecd`) guarda cada "
        "edición mensual como vintage `AAAA-MM`, visible a fin del mes de la edición (23:59 de París; la OCDE publica a "
        "mitad de mes). **Referencias:** las propias ediciones (crudo de la revisión, independiente de la tabla) y "
        "ALFRED para los CLI que FRED copia (día real de la edición). **Mide:** periodos visibles antes de su primera "
        "edición o de su día en ALFRED (`ref_n_antes`), cuántos días después de la publicación real los ve el agente, "
        "revisiones entre ediciones (primera frente a la del corte) y meses sin edición."),
    5: ("**Otras oficiales** (Eurostat, BCE, curvas del BCE, BIS, Banco Mundial, MoF, BoC, UST, RBA, BoJ, Bundesbank, "
        "BoE). El pipeline fecha por regla (`lag_fijo`) o por calendario del publicador, con solo-añadir desde la "
        "primera descarga (2026-10-13) y, en la curada, la regla conservadora de `preprocesado.yaml`; el Banco Mundial "
        "va con las ediciones del archivo del WDI. **Referencias con vintages** donde existen: ALFRED para las series "
        "que FRED copia (HICP y PIB de Eurostat por país, tipos de cambio efectivos del BIS, IPC del Banco Mundial) y "
        "el archivo del WDI; notas de prensa de `lags.yaml` para las fechas. **Mide:** fuga de valor (valor de hoy con "
        "fecha antigua), retraso real frente al de la regla, prudencia y metadatos del catálogo; lo que no tiene "
        "referencia queda como `REF_NO_MEDIBLE` (ya declarado en L9/L10)."),
}

#: cargadores de la familia 5 y 4 (para ``descargar``) y su orden (las rápidas primero)
ORDEN = ["bce_curvas", "bce", "eurostat", "bis", "worldbank", "mof_jgb", "boc_curva", "ust_curva", "bancos",
         "boe_curvas", "oecd"]


def _fuente(id_: str) -> str:
    return str(universo.meta(id_)["fuente"])


# --------------------------------------------------------------------------- #
# descargar
# --------------------------------------------------------------------------- #

def _estado_rtd() -> tuple[str, str]:
    from ingesta.mercados_series.fuentes import bce_rtd
    for raiz in mu._carpetas_crudo_rtd():
        try:
            c = bce_rtd.leer_descarga(raiz)
        except FileNotFoundError:
            continue
        if bce_rtd.CLAVE_RELLENO not in c:      # el relleno de Eurostat (ei_lm_m_vtg) también hace falta
            return "pendiente_corpus", f"RTD completa en {raiz} pero sin el relleno del paro (ei_lm_m_vtg)"
        return "ok", f"descarga completa (con el relleno del paro) en {raiz}"
    return "pendiente_corpus", ("RTD sin descarga completa: python -m examen.familias.oficiales descargar --familias 3 "
                                "(~50 min, reanudable; baja también el relleno ei_lm_m_vtg)")


def descargar(ids: list[str] | None = None, *, referencias: bool = True, rtd: bool = True,
              registro=print) -> pd.DataFrame:
    """Baja (o lee de la caché) lo que necesitan ``ids`` (por defecto, las familias 3, 4 y 5) y sus referencias.
    Una fila por id: ``serie, estado, motivo, peticiones, segundos``. Reanudable e idempotente."""
    from . import oficiales_ref as orf
    ids = ids if ids is not None else universo.de_familia(*FAMILIAS)
    filas = []
    por_cargador: dict[str, list[str]] = {}
    for i in ids:
        por_cargador.setdefault(of.CARGADOR.get(_fuente(i), "?"), []).append(i)
    if "bce_rtd" in por_cargador and rtd:
        t0, r0 = time.monotonic(), of.REGISTRO["red"]
        estado, motivo = _estado_rtd()
        if estado != "ok":
            from ingesta.mercados_series.fuentes import bce_rtd
            try:
                bce_rtd.descargar(raiz=mu.carpeta() / "bce_rtd", registro=registro)
                estado, motivo = _estado_rtd()
            except Exception as e:  # noqa: BLE001
                estado, motivo = "error", repr(e)[:200]
        for i in por_cargador["bce_rtd"]:
            filas.append({"serie": i, "estado": estado, "motivo": motivo, "peticiones": of.REGISTRO["red"] - r0,
                          "segundos": round(time.monotonic() - t0, 1)})
    for c in [c for c in ORDEN if c in por_cargador] + [c for c in por_cargador if c not in ORDEN + ["bce_rtd"]]:
        mis = por_cargador[c]
        t0, r0 = time.monotonic(), of.REGISTRO["red"]
        registro(f"[{pd.Timestamp.now():%H:%M:%S}] {c}: {len(mis)} series")
        for i in mis:
            estado, motivo = "ok", ""
            try:
                if c == "oecd":
                    for url, params, sub in of.peticiones("oecd", [i]):
                        of._get(url, params, sub=sub)
                elif c == "worldbank":
                    for url, params, sub in of.peticiones("worldbank", []):
                        of._get(url, params, sub=sub)
                    if i == mis[0]:
                        registro(f"  archivo del WDI: {of.descargar_wdi(registro=registro)}")
                elif c == "bancos":
                    for url, params, sub in of.peticiones("bancos", [i]):
                        of._get(url, params, sub=sub)
                else:
                    reqs = of.peticiones(c, [i]) if c == "bis" else (of.peticiones(c, []) if c in (
                        "bce_curvas", "mof_jgb", "boc_curva", "ust_curva", "boe_curvas") else [])
                    for url, params, sub in reqs:
                        try:
                            of._get(url, params, sub=sub)
                        except of.SinDatos:
                            if c != "ust_curva":
                                raise
                t = of.tabla_fuente(i, _fuente(i), solo_cache=False)
                if t.empty:
                    if i.startswith("ecb:HICP."):
                        estado, motivo = "pendiente_corpus", ("el Data Portal del BCE ya no devuelve VALID_FROM con "
                                                              "includeHistory=true: solo el corpus tiene sus versiones")
                    elif i.startswith("eurostat:") and i.endswith(".UK"):
                        estado, motivo = "pendiente_corpus", ("Eurostat ya no publica el Reino Unido: el pipeline lo "
                                                              "toma de la última descarga archivada (corpus)")
                    else:
                        estado, motivo = "error", "la fuente no trae la serie"
            except of.Bloqueada as e:
                estado, motivo = "bloqueada", str(e)[:200]
            except Pendiente as e:
                estado, motivo = "pendiente_corpus", str(e)[:200]
            except of.SinDatos as e:
                estado, motivo = "sin_api", str(e)[:200]
            except Exception as e:  # noqa: BLE001 — se anota y se sigue (reanudable)
                estado, motivo = "error", repr(e)[:200]
            filas.append({"serie": i, "estado": estado, "motivo": motivo, "peticiones": of.REGISTRO["red"] - r0,
                          "segundos": round(time.monotonic() - t0, 1)})
            t0, r0 = time.monotonic(), of.REGISTRO["red"]
    if referencias:
        for i in ids:
            for aid in orf.equivalentes_alfred(i):
                try:
                    if aviso := muestra_eeuu.renovar(aid):
                        registro(f"  ALFRED {aid} ({i}): {aviso}")
                    orf.alfred_versiones(aid)
                except Exception as e:  # noqa: BLE001 — referencia opcional: se informa
                    registro(f"  ALFRED {aid} ({i}): {e!r}"[:200])
    return pd.DataFrame(filas, columns=["serie", "estado", "motivo", "peticiones", "segundos"])


# --------------------------------------------------------------------------- #
# cargar_muestra
# --------------------------------------------------------------------------- #

def _rtd(id_: str) -> pd.DataFrame:
    """Las 4 de la RTD con el cargador del pipeline (``fuentes.bce_rtd``), solo de una descarga completa."""
    from ingesta.mercados_series.fuentes import bce_rtd
    estado, motivo = _estado_rtd()
    if estado != "ok":
        raise Pendiente(motivo)
    if id_ in (mu.ID_PIB_RTD, mu.ID_HICP_RTD):
        return mu._rtd_pipeline(id_).copy()
    crudos = mu.crudo_rtd_pipeline()
    sel = {id_: crudos[id_]}
    if id_ == bce_rtd.ID_PARO and bce_rtd.CLAVE_RELLENO in crudos:   # huecos del RTD con ei_lm_m_vtg (2026-12-22)
        sel[bce_rtd.CLAVE_RELLENO] = crudos[bce_rtd.CLAVE_RELLENO]
    return bce_rtd.tabla_rtd(sel)


def cargar_muestra(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Tabla de ``id_`` en el contrato de la revisión, fechada con el código del repo (fuente + vintage de la primera
    descarga + fechas de la curada), ``origen='muestra_publica'``, solo lo publicado hasta ``corte``."""
    fuente = _fuente(id_)
    if fuente == "bce_rtd":
        df = _rtd(id_)                      # vintage_exacto: la curada no la toca
    else:
        try:
            df = of.tabla_fuente(id_, fuente, solo_cache=True)
        except of.Bloqueada as e:
            raise Pendiente(f"fuente bloqueada: {e}") from e
        except of.SinDatos as e:
            raise Pendiente(f"sin API abierta o sin datos: {e}") from e
        if df.empty:
            if id_.startswith("ecb:HICP."):
                raise Pendiente("el Data Portal del BCE ya no devuelve ACTION/VALID_FROM con includeHistory=true "
                                "(medido el 2026-12-22, con y sin detail=dataonly): fuentes.bce.tabla_versiones da una "
                                "tabla vacía; solo el corpus tiene sus versiones guardadas")
            if id_.startswith("eurostat:") and id_.endswith(".UK"):
                raise Pendiente("Eurostat ya no publica el Reino Unido en este conjunto: el pipeline lo saca de la "
                                "última descarga archivada que lo traía (eurostat.zonas_retiradas, solo en el corpus)")
            raise Pendiente("la fuente no trae la serie")
        df = of.capa_curada(of.vintage_primera_descarga(df))
    df = df[df["fecha_publicacion"] <= pd.Timestamp(corte)].copy()
    if df.empty:
        raise Pendiente("sin filas publicadas hasta el corte")
    df["origen"] = mu.ORIGEN
    return contrato.validar(df)


# --------------------------------------------------------------------------- #
# referencia
# --------------------------------------------------------------------------- #

def referencia(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> Referencia:
    from . import oficiales_ref as orf
    fam = int(universo.meta(id_)["familia"])
    if fam == 3:
        return orf.referencia_rtd(id_, tabla, corte)
    if fam == 4:
        return orf.referencia_oecd(id_, tabla, corte)
    return orf.referencia_otras(id_, tabla, corte)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m examen.familias.oficiales")
    ap.add_argument("accion", choices=["descargar", "probar"])
    ap.add_argument("--familias", default="3,4,5")
    ap.add_argument("--fuentes", help="solo estas fuentes del universo (p. ej. oecd,bis)")
    ap.add_argument("--series")
    ap.add_argument("--sin-referencias", action="store_true")
    ap.add_argument("--sin-rtd", action="store_true")
    a = ap.parse_args(argv)
    pd.set_option("display.width", 220, "display.max_columns", 40, "display.max_colwidth", 90)
    if a.series:
        ids = a.series.split(",")
    else:
        ids = universo.de_familia(*[int(x) for x in a.familias.split(",")])
        if a.fuentes:
            ids = [i for i in ids if _fuente(i) in a.fuentes.split(",")]
    if a.accion == "descargar":
        t = descargar(ids, referencias=not a.sin_referencias, rtd=not a.sin_rtd)
        print(t.groupby(["estado"]).size())
        print(t[t["estado"] != "ok"].to_string(index=False))
        print("peticiones:", of.REGISTRO)
        return 0
    for i in ids:
        t0 = time.monotonic()
        try:
            tab = cargar_muestra(i)
        except Pendiente as e:
            print(f"== {i}: pendiente ({e})")
            continue
        t1 = time.monotonic()
        r = referencia(i, tab, contrato.CORTE_MUESTRA)
        t2 = time.monotonic()
        print(f"\n== {i}: {len(tab)} filas, {tab['fecha_referencia'].min().date()} → "
              f"{tab['fecha_referencia'].max().date()}; muestra {t1 - t0:.1f} s, referencia {t2 - t1:.1f} s")
        for v in ("completa", "backtest"):
            print(f"  [{v}]", {k: x for k, x in r.metricas[v].items()})
            for m in r.motivos[v]:
                print(f"    {m.gravedad} {m.codigo}: {m.texto}" + (f" [{m.limitacion}]" if m.conocido else ""))
        for k, d in r.detalle.items():
            print(f"  detalle {k}: {d.shape} {list(d.columns)[:10]}")
        for k, d in r.valores.items():
            print(f"  valores {k}: {d.shape}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
