"""Verificación de la Real-Time Database del BCE (``fuentes.bce_rtd``) con fuentes independientes (Tema 1).

Qué comprueba, en la ventana del backtest (periodos de 2007 en adelante) y con la tabla del cargador:

1. **Fugas de fecha** (``fechas``): ningún periodo visible (primera ``fecha_publicacion`` del RTD) antes de su
   publicación real. Referencias, de más a menos exacta:

   - ``muestra_lags``: notas de prensa de Eurostat anotadas en ``config/lags.yaml`` (``EUROSTAT_PIB`` y
     ``EUROSTAT_PARO``, ``tramos[].muestras``). Exactas: un ``n_antes > 0`` es una fuga.
   - ``alfred``: primer ``realtime_start`` de la copia de FRED (formulario público de ALFRED, sin clave):
     ``CP0000EZ19M086NEST`` (índice HICP EA19, desde 2015), ``CLVMNACSCAB1GQEA19`` (PIB EA19 en nivel, desde 2016)
     y ``LRHUTTTTEZM156S`` (paro EA19 de la OCDE, 2013-2023). Cota SUPERIOR de la publicación real (FRED carga el
     día de la nota o después; el HICP de FRED es el definitivo, no el flash): ``n_antes`` no es por sí solo una
     fuga; lo es si además cae antes de la cota inferior de calendario.
   - ``cota_inferior``: lo más pronto que Eurostat ha publicado nunca cada dato (``COTA_INFERIOR_DIAS``, desde el
     fin del periodo): PIB t+42 hasta 2015 (flash t+45: el más temprano anotado, 2009-02-13, t+44) y t+28 desde
     2016 (flash preliminar t+30: 2016-04-29, t+29); HICP −1 (flash el último hábil del mes o días después); paro
     t+27 (Eurostat publica hacia t+30). Visible antes de ella = fuga segura.
   - ``fuga_fecha``: el veredicto: periodos visibles antes de una referencia exacta o antes de la cota inferior.

2. **Frescura** (``frescura``): días desde el fin del periodo hasta que se ve por primera vez, antes (la canónica
   anterior en la curada: regla de ``lags.yaml`` + la conservadora de ``preprocesado.yaml``) y después (RTD).

2b. **Huecos** (``huecos``): el tramo más largo sin ningún periodo nuevo visible (días entre dos primeras
   publicaciones consecutivas de periodos nuevos). Medido: el paro no recibe meses nuevos entre las vintages del
   2024-03-06 y el 2025-07-23 (el RTD no tiene vintages del paro en ese tramo; el HICP y el PIB sí): sin el relleno de
   Eurostat (``bce_rtd.rellenar_huecos``), 504 días; con él, 71.

3. **Fuga de valor evitada** (``fuga_valor``): % de periodos cuyo valor de HOY (el que servía la canónica
   anterior, con la historia revisada; se aproxima con la última vintage del RTD) difiere del primero publicado
   (primera versión del RTD que no es la carga inicial de 2001), redondeando a un decimal (umbral 0,05).

Solo recuentos, fechas y % (el repositorio es público: ningún valor de las series). Salida:
``results/ingesta/mercados_series/tablas/bce_rtd_verificacion.csv``. Red solo para ALFRED (``robots.txt`` con
``Crawl-delay: 2``: aquí 2,5 s entre peticiones), con caché en ``<corpus>/mercados_series/crudo/bce_rtd/alfred/``.

CLI: ``python -m ingesta.mercados_series.fuentes.bce_rtd_verificacion [--sin-alfred]``.
"""
from __future__ import annotations

import argparse
import io
import re
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ingesta.comun.rutas import resultados_dir
from ingesta.mercados_series import catalogo, preprocesado
from ingesta.mercados_series.fuentes import bce_rtd as rtd

TEMA = "mercados_series"
INICIO = pd.Timestamp("2007-01-01")
UMBRAL = 0.05
HOST_ALFRED = "https://alfred.stlouisfed.org"
PAUSA_ALFRED = 2.5
SERIES = {
    rtd.ID_PIB_INTERANUAL: {"corto": "PIB_EA", "frecuencia": "trimestral", "alfred": "CLVMNACSCAB1GQEA19",
                            "lags": "EUROSTAT_PIB", "anterior": "eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EA",
                            "regla_anterior": "EUROSTAT_PIB", "curada_anterior": "EUROSTAT_PIB"},
    "ecbrtd:M.S0.N.P_C_OV.A": {"corto": "HICP_EA", "frecuencia": "mensual", "alfred": "CP0000EZ19M086NEST",
                               "lags": None, "anterior": "eurostat:HICP_EMP.EA", "regla_anterior": "CPIAUCSL",
                               "curada_anterior": "EUROSTAT_HICP"},
    "ecbrtd:M.S0.S.L_UNETO.F": {"corto": "PARO_EA", "frecuencia": "mensual", "alfred": "LRHUTTTTEZM156S",
                                "lags": "EUROSTAT_PARO", "anterior": "ecb:LFSI.M.U2.S.UNEHRT.TOTAL0.15_74.T",
                                "regla_anterior": "EUROSTAT_PARO", "curada_anterior": "EUROSTAT_PARO"},
}
# Cota inferior de calendario: días desde el fin del periodo (por fecha de referencia: ``[(hasta, dias), ...]``).
COTA_INFERIOR_DIAS = {
    "PIB_EA": [("2002-12-31", 59), ("2015-12-31", 42), ("2100-01-01", 28)],
    "HICP_EA": [("2100-01-01", -1)],
    "PARO_EA": [("2100-01-01", 27)],
}

__all__ = ["SERIES", "fechas", "frescura", "huecos", "fuga_valor", "verificar", "fechas_alfred", "main"]


# --- ALFRED (formulario público) ---------------------------------------------------------------------
_ultima = [0.0]


def _peticion(url: str, datos: list[tuple[str, str]] | None = None) -> bytes:
    import requests

    for k in range(4):
        falta = _ultima[0] + PAUSA_ALFRED - time.monotonic()
        if falta > 0:
            time.sleep(falta)
        try:
            cab = {"User-Agent": rtd.USER_AGENT}
            r = (requests.post(url, data=datos, headers=cab, timeout=300) if datos is not None
                 else requests.get(url, headers=cab, timeout=300))
            _ultima[0] = time.monotonic()
            r.raise_for_status()
            return r.content
        except Exception:  # noqa: BLE001 — red: reintento con espera
            _ultima[0] = time.monotonic()
            time.sleep(5 * (k + 1))
    raise RuntimeError(f"ALFRED no responde ({url[:100]})")


def fechas_alfred(alfred_id: str, carpeta: Path | None = None) -> pd.Series:
    """Primer ``realtime_start`` de cada periodo en ALFRED (sin los de la primera vintage, que trae la historia
    entera). Formulario de descarga «Observations by Real-Time Period», en tandas si ALFRED limita las vintages."""
    c = Path(carpeta) if carpeta is not None else rtd.carpeta_crudo() / "alfred" / alfred_id
    c.mkdir(parents=True, exist_ok=True)
    pag = c / "downloaddata.html"
    if not pag.exists():
        pag.write_bytes(_peticion(f"{HOST_ALFRED}/series/downloaddata?seid={alfred_id}"))
    html = pag.read_text(encoding="utf-8", errors="replace")
    i = html.find('id="form_selected_vintage_dates"')
    vint = re.findall(r'<option[^>]*value="([^"]*)"', html[i:html.find("</select>", i)])
    ini = re.search(r'id="form_obs_start_date"[^>]*value="([^"]+)"', html)
    fin = re.search(r'id="form_obs_end_date"[^>]*value="([^"]+)"', html)
    zips = sorted(c.glob("tiempo_real_*.zip"))
    if not zips:
        tam = len(vint)
        while True:
            tandas = [vint[j:j + tam] for j in range(0, len(vint), tam)]
            bs = []
            for vs in tandas:
                # las fechas de observación, las de la página (con otras ALFRED no devuelve el zip)
                datos = [("form[units]", "lin"), ("form[obs_start_date]", ini.group(1) if ini else "1776-07-04"),
                         ("form[obs_end_date]", fin.group(1) if fin else "9999-12-31")]
                datos += [("form[selected_vintage_dates][]", v) for v in vs]
                datos += [("form[entered_vintage_dates]", ""), ("form[file_type]", "1"), ("form[file_format]", "csv"),
                          ("form[download_data]", "")]
                b = _peticion(f"{HOST_ALFRED}/series/downloaddata?seid={alfred_id}", datos)
                if not b.startswith(b"PK"):
                    m = re.search(rb"You may only download (\d+) vintages", b)
                    if not m:
                        raise RuntimeError(f"{alfred_id}: ALFRED no devolvió un zip")
                    tam = int(m.group(1))
                    break
                bs.append(b)
            else:
                for k, b in enumerate(bs):
                    (c / f"tiempo_real_{k:03d}.zip").write_bytes(b)
                break
        zips = sorted(c.glob("tiempo_real_*.zip"))
    partes = []
    for z in zips:
        with zipfile.ZipFile(io.BytesIO(z.read_bytes())) as f:
            nombre = next(n for n in f.namelist() if n.lower().endswith(".csv"))
            partes.append(pd.read_csv(f.open(nombre), dtype=str, keep_default_na=False))
    d = pd.concat(partes, ignore_index=True).drop_duplicates()
    col_valor = next(x for x in d.columns if x not in ("period_start_date", "realtime_start_date", "realtime_end_date",
                                                        "observation_date"))
    d = d[~d[col_valor].isin([".", ""])]
    ref = pd.to_datetime(d.iloc[:, 0])
    ini = pd.to_datetime(d["realtime_start_date"])
    primera = ini.groupby(ref).min()
    return primera[primera > ini.min()]


# --- Medidas ---------------------------------------------------------------------------------------
def _fin(ref: pd.Series | pd.Index, frecuencia: str) -> pd.Series:
    ref = pd.Series(pd.to_datetime(ref))
    return ref + (pd.offsets.QuarterEnd(0) if frecuencia == "trimestral" else pd.offsets.MonthEnd(0))


def _primera_visible(tabla: pd.DataFrame, sid: str) -> pd.DataFrame:
    """Primera fecha visible y su vintage por periodo, sin los de la carga inicial (primera vintage del RTD)."""
    t = tabla[(tabla["serie"] == sid) & tabla["valor"].notna()]
    v0 = t["vintage"].min()
    p = t.sort_values(["fecha_referencia", "fecha_publicacion"]).drop_duplicates("fecha_referencia")
    return p[p["vintage"] != v0][["fecha_referencia", "fecha_publicacion", "vintage", "valor"]].reset_index(drop=True)


def _cota_inferior(corto: str, ref: pd.Series, frecuencia: str) -> pd.Series:
    fin = _fin(ref, frecuencia).reset_index(drop=True)
    dias = pd.Series(np.nan, index=fin.index)
    for hasta, d in reversed(COTA_INFERIOR_DIAS[corto]):
        dias[pd.Series(pd.to_datetime(ref)).reset_index(drop=True) <= pd.Timestamp(hasta)] = d
    return fin + pd.to_timedelta(dias, unit="D")


def _muestras(clave: str | None) -> pd.Series:
    if not clave:
        return pd.Series(dtype="datetime64[ns]")
    filas = {pd.Timestamp(str(m["periodo"])): pd.Timestamp(str(m["publicado"]))
             for t in catalogo.cargar_lags()[clave].get("tramos") or [] for m in t.get("muestras") or []}
    return pd.Series(filas, dtype="datetime64[ns]")


def _fila(sid: str, medida: str, metodo: str, dias: pd.Series, **extra: Any) -> dict[str, Any]:
    dias = pd.Series(dias).dropna()
    return {"serie": sid, "corto": SERIES[sid]["corto"], "medida": medida, "metodo": metodo, "ventana": "2007→",
            "n_periodos": int(len(dias)), "n_antes": int((dias < 0).sum()) if medida == "fecha" else None,
            "mediana_dias": float(dias.median()) if len(dias) else None,
            "min_dias": float(dias.min()) if len(dias) else None, "max_dias": float(dias.max()) if len(dias) else None,
            **extra}


def fechas(tabla: pd.DataFrame, *, con_alfred: bool = True) -> tuple[list[dict[str, Any]], pd.DataFrame]:
    """Filas de la verificación de fechas y el detalle por periodo (sin valores)."""
    filas, detalle = [], []
    for sid, e in SERIES.items():
        p = _primera_visible(tabla, sid)
        p = p[p["fecha_referencia"] >= INICIO].reset_index(drop=True)
        p["cota_inferior"] = _cota_inferior(e["corto"], p["fecha_referencia"], e["frecuencia"]).to_numpy()
        p["exacta"] = p["fecha_referencia"].map(_muestras(e["lags"]))
        p["alfred"] = pd.NaT
        if con_alfred and e["alfred"]:
            try:
                fa = fechas_alfred(e["alfred"])
                p["alfred"] = p["fecha_referencia"].map(fa)
            except Exception as err:  # noqa: BLE001 — ALFRED es una referencia opcional: se informa
                filas.append({"serie": sid, "corto": e["corto"], "medida": "fecha", "metodo": "alfred",
                              "ventana": "2007→", "n_periodos": 0, "notas": f"ALFRED no disponible: {err!r}"[:200]})
        dias_ex = (p["fecha_publicacion"] - p["exacta"]).dt.days
        dias_al = (p["fecha_publicacion"] - p["alfred"]).dt.days
        dias_ci = (p["fecha_publicacion"] - p["cota_inferior"]).dt.days
        filas.append(_fila(sid, "fecha", "muestra_lags", dias_ex,
                           notas="notas de prensa de Eurostat en lags.yaml (exactas)" if e["lags"] else
                           "lags.yaml no tiene notas de prensa del HICP"))
        if p["alfred"].notna().any():
            antes_al = dias_al < 0
            dudosos = antes_al & (dias_ci < 0)
            filas.append(_fila(sid, "fecha", "alfred", dias_al, referencia=e["alfred"],
                               desde=str(p.loc[p["alfred"].notna(), "fecha_referencia"].min().date()),
                               n_antes_y_antes_de_cota_inferior=int(dudosos.sum()),
                               notas="cota superior de la publicación real (FRED carga el día de la nota o después)"))
        filas.append(_fila(sid, "fecha", "cota_inferior", dias_ci,
                           notas="lo más pronto que Eurostat publica: " + ", ".join(
                               f"hasta {h} t+{d}" for h, d in COTA_INFERIOR_DIAS[e["corto"]])))
        fuga = (dias_ex < 0).fillna(False) | (dias_ci < 0)
        filas.append({"serie": sid, "corto": e["corto"], "medida": "fecha", "metodo": "fuga_fecha", "ventana": "2007→",
                      "n_periodos": int(len(p)), "n_antes": int(fuga.sum()),
                      "notas": "visibles antes de una nota de prensa exacta o de la cota inferior de calendario"})
        detalle.append(p.drop(columns="valor").assign(serie=sid, dias_exacta=dias_ex, dias_alfred=dias_al,
                                                      dias_cota=dias_ci))
    return filas, pd.concat(detalle, ignore_index=True)


def _fecha_anterior(sid: str, refs: pd.Series) -> pd.Series:
    """Fecha de la canónica ANTERIOR en la curada: regla de lags.yaml + regla conservadora de preprocesado.yaml."""
    e = SERIES[sid]
    plan = preprocesado.cargar_plan()
    regla = plan["reglas_conservadoras"]["macro_eurostat_bce_bis"]["reglas"][e["curada_anterior"]]["conservadora"]
    base = catalogo.fecha_publicacion_clave(refs, e["regla_anterior"])
    return preprocesado.fecha_conservadora(refs, base, regla)


def frescura(tabla: pd.DataFrame) -> list[dict[str, Any]]:
    filas = []
    for sid, e in SERIES.items():
        p = _primera_visible(tabla, sid)
        p = p[p["fecha_referencia"] >= INICIO].reset_index(drop=True)
        fin = _fin(p["fecha_referencia"], e["frecuencia"]).reset_index(drop=True)
        despues = (p["fecha_publicacion"] - fin).dt.days
        antes = (pd.Series(_fecha_anterior(sid, p["fecha_referencia"])).reset_index(drop=True) - fin).dt.days
        filas.append(_fila(sid, "frescura", f"antes ({e['anterior']}, curada)", antes,
                           notas="días tras el fin del periodo; regla de lags.yaml + conservadora de preprocesado.yaml"))
        filas.append(_fila(sid, "frescura", "despues (RTD del BCE)", despues,
                           notas="días tras el fin del periodo; hábil TARGET siguiente al VALID_FROM"))
    return filas


def huecos(tabla: pd.DataFrame) -> list[dict[str, Any]]:
    """Tramo más largo (2007→) sin ningún periodo nuevo visible, por serie: ``max_dias``, ``desde`` y ``hasta``."""
    filas = []
    for sid, e in SERIES.items():
        p = _primera_visible(tabla, sid)
        p = p[p["fecha_referencia"] >= INICIO]
        llegadas = pd.Series(sorted(p["fecha_publicacion"].unique()))
        salto = llegadas.diff().dt.days
        k = int(salto.idxmax()) if len(salto.dropna()) else None
        filas.append({"serie": sid, "corto": e["corto"], "medida": "hueco", "metodo": "sin periodos nuevos",
                      "ventana": "2007→", "n_periodos": int(len(p)), "max_dias": float(salto.max()) if k is not None else None,
                      "desde": str(llegadas[k - 1].date()) if k else None, "hasta": str(llegadas[k].date()) if k else None,
                      "n_saltos_mas_de_100_dias": int((salto > 100).sum()),
                      "notas": "días entre dos llegadas consecutivas de periodos nuevos (fecha_publicacion de la primera "
                               "versión); get_serie avisa «datos atrasados» en esos tramos"})
    return filas


def fuga_valor(tabla: pd.DataFrame) -> list[dict[str, Any]]:
    filas = []
    r1 = lambda s: np.round(s.astype(float) + 1e-9, 1)  # noqa: E731 — redondeo a un decimal
    for sid, e in SERIES.items():
        t = tabla[(tabla["serie"] == sid) & tabla["valor"].notna()]
        p = _primera_visible(tabla, sid).set_index("fecha_referencia")["valor"]
        hoy = t.sort_values(["fecha_referencia", "fecha_publicacion"]).drop_duplicates("fecha_referencia", keep="last")
        hoy = hoy.set_index("fecha_referencia")["valor"]
        comun = p.index[(p.index >= INICIO) & p.index.isin(hoy.index)]
        dif = r1(hoy[comun]) - r1(p[comun])
        distinto = dif.abs() >= UMBRAL
        signo = (np.sign(r1(hoy[comun])) * np.sign(r1(p[comun])) < 0)
        filas.append({"serie": sid, "corto": e["corto"], "medida": "fuga_valor", "metodo": "hoy frente a primera publicación",
                      "ventana": "2007→", "n_periodos": int(len(comun)), "n_distintos": int(distinto.sum()),
                      "pct_distintos": round(100 * float(distinto.mean()), 1) if len(comun) else None,
                      "n_cambios_signo": int(signo.sum()),
                      "notas": f"valor que servía {e['anterior']} (historia revisada; aproximado con la última vintage "
                               "del RTD) frente a la primera publicación del RTD; distinto = |dif| >= 0,05 tras "
                               "redondear a un decimal. Con el RTD la fuga es 0: cada periodo se ve con su primer valor"})
    return filas


def verificar(tabla: pd.DataFrame | None = None, *, con_alfred: bool = True,
              escribir: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Tabla de verificación (sin valores) y detalle de fechas por periodo. ``tabla``: la del cargador más el PIB
    interanual (por defecto, la última descarga completa del corpus)."""
    if tabla is None:
        t = rtd.tabla_rtd()
        tabla = pd.concat([t, rtd.interanual_por_vintage(t[t["serie"] == rtd.ID_PIB_NIVEL])], ignore_index=True)
    f, detalle = fechas(tabla, con_alfred=con_alfred)
    filas = f + frescura(tabla) + huecos(tabla) + fuga_valor(tabla)
    v = tabla.groupby("serie").agg(n_vintages=("vintage", "nunique"), primera_vintage=("vintage", "min"),
                                   ultima_vintage=("vintage", "max"))
    for sid, x in v.iterrows():
        if sid in SERIES:
            filas.append({"serie": sid, "corto": SERIES[sid]["corto"], "medida": "vintages", "metodo": "RTD del BCE",
                          "ventana": "completa", "n_periodos": int(tabla.loc[tabla["serie"] == sid,
                                                                             "fecha_referencia"].nunique()),
                          "n_vintages": int(x["n_vintages"]), "desde": x["primera_vintage"], "hasta": x["ultima_vintage"]})
    out = pd.DataFrame(filas)
    if escribir:
        ruta = resultados_dir(TEMA) / "tablas" / "bce_rtd_verificacion.csv"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(ruta, index=False, encoding="utf-8", lineterminator="\n")
    return out, detalle


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verificación del RTD del BCE con fuentes independientes")
    ap.add_argument("--sin-alfred", action="store_true", help="sin la referencia de ALFRED (sin red)")
    ap.add_argument("--sin-escribir", action="store_true")
    a = ap.parse_args(argv)
    out, _ = verificar(con_alfred=not a.sin_alfred, escribir=not a.sin_escribir)
    with pd.option_context("display.width", 220, "display.max_columns", 20, "display.max_colwidth", 50):
        print(out.drop(columns=["notas"], errors="ignore").to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
