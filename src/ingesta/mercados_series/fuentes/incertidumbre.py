"""Incertidumbre: política económica (EPU) y riesgo geopolítico (GPR), con todas sus versiones.

Los dos índices cuentan noticias y se CORRIGEN después: el GPR diario cambia a menudo más de 50 puntos en las semanas
siguientes. Por eso se guardan las versiones que publicaron los autores, nunca la foto de hoy con fecha antigua.

- EPU (Baker, Bloom y Davis): versiones de ALFRED. Diario de EE. UU. desde 2014-03; mensual de EE. UU. y Europa desde
  2013-06; mundial desde 2019-10.
- GPR (Caldara e Iacoviello): archivo de versiones del autor en GitHub. Mensual desde 2021-10; diario desde 2022-02.

Cuándo se ve cada versión
-------------------------
- EPU: el día siguiente a su fecha en ALFRED (hora de carga desconocida, publicador ``fred_calculo``).
- GPR diario: el siguiente día hábil a la fecha del nombre del fichero (la web dice que sale los lunes).
- GPR mensual: el nombre solo da el mes y la web dice «a principios de mes»: día ``DIA_GPR_MENSUAL``, o el hábil siguiente.
  Si el fichero trae ya entero ese mes (enero de 2022), se publicó al acabar: cuenta el mes siguiente.
- Lo anterior a la primera versión se ve desde la primera versión (regla de la casa, C1/C2 del README del tema): antes
  no hay prueba de qué valores estaban publicados. Una consulta de 2010 no encuentra nada, y es lo correcto.

La tabla cumple el contrato de series del Tema 1, así que se podrá leer con ``get_serie`` cuando se integre en la base.

    python -m ingesta.mercados_series.fuentes.incertidumbre descargar|construir|resumen
"""
from __future__ import annotations

import argparse
import io
import re
import tarfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from ingesta.comun.http import get
from ingesta.mercados_series import almacen, contrato, corte, visibilidad
from ingesta.mercados_series.fuentes import alfred

UA = {"User-Agent": "TFM-MIAX-regimenes (investigacion academica)"}   # genérico: solo la SEC pide contacto
REPO_GPR = "https://raw.githubusercontent.com/iacoviel/iacoviel.github.io/master/gpr_archive_files"
API_GPR = "https://api.github.com/repos/iacoviel/iacoviel.github.io/contents/gpr_archive_files"
DIA_GPR_MENSUAL = 10
CAMBIO_MINIMO = 1e-3        # por debajo es redondeo del fichero, no una corrección
_FICHERO = re.compile(r"data_gpr_(daily_recent|export)_(\d{6,8})\.(dta|xls)$")

SERIES_EPU: dict[str, dict[str, Any]] = {
    sid: {"metodo": "vintage_exacto", "publicador": "fred_calculo", "fuente": "fred_alfred", "unidad": "índice",
          "divisa": None, "frecuencia": f, "nombre": n}
    for sid, f, n in (
        ("fred:USEPUINDXD", "diaria", "Incertidumbre de política económica de EE. UU. (EPU, diario)"),
        ("fred:USEPUINDXM", "mensual", "Incertidumbre de política económica de EE. UU. (EPU, mensual)"),
        ("fred:EUEPUINDXM", "mensual", "Incertidumbre de política económica de Europa (EPU, mensual)"),
        ("fred:GEPUCURRENT", "mensual", "Incertidumbre de política económica mundial (EPU, mensual)"))}
SERIES_GPR: dict[str, dict[str, str]] = {
    "gpr:GPRD": {"clase": "daily_recent", "columna": "GPRD", "nombre": "Riesgo geopolítico mundial (GPR, diario)"},
    "gpr:GPR": {"clase": "export", "columna": "GPR", "nombre": "Riesgo geopolítico mundial (GPR, mensual)"},
    "gpr:GPRT": {"clase": "export", "columna": "GPRT", "nombre": "Riesgo geopolítico: amenazas (mensual)"},
    "gpr:GPRA": {"clase": "export", "columna": "GPRA", "nombre": "Riesgo geopolítico: actos (mensual)"}}


def carpeta() -> Path:
    return almacen.corpus_dir() / "datos_agentes" / "incertidumbre"


def carpeta_cruda() -> Path:
    p = almacen.corpus_dir() / "datos_agentes" / "crudo" / "incertidumbre"
    p.mkdir(parents=True, exist_ok=True)
    return p


# --- GPR ----------------------------------------------------------------------------------------
def visible_desde(clase: str, sello: str) -> pd.Timestamp:
    """Primer día en que se puede usar una versión del GPR, por el nombre de su fichero (ver el módulo)."""
    if clase == "daily_recent":
        dia = pd.Timestamp(sello) + pd.Timedelta(days=1)
    else:
        dia = pd.Timestamp(f"{sello}{DIA_GPR_MENSUAL:02d}")
    while not visibilidad.es_habil(dia, "us_federal"):
        dia += pd.Timedelta(days=1)
    return dia


def visible_mensual(sello: str, ultimo_mes: pd.Timestamp) -> pd.Timestamp:
    """Como ``visible_desde``, pero nunca antes del mes siguiente al último que trae el fichero."""
    return max(visible_desde("export", sello), visible_desde("export", f"{ultimo_mes + pd.DateOffset(months=1):%Y%m}"))


def leer_version(nombre: str, contenido: bytes) -> pd.DataFrame:
    """Fichero del autor -> tabla con ``fecha_referencia`` como índice."""
    lector = pd.read_stata if nombre.endswith(".dta") else pd.read_excel
    d = lector(io.BytesIO(contenido))
    if "date" in d.columns or "month" in d.columns:
        ref = pd.to_datetime(d["date" if "date" in d.columns else "month"], errors="coerce")
    else:                                   # las primeras versiones diarias traen la fecha como número (AAAAMMDD)
        ref = pd.to_datetime(d["DAY"].astype("Int64").astype(str), format="%Y%m%d", errors="coerce")
    return d.set_index(pd.DatetimeIndex(ref, name="fecha_referencia"))[ref.notna().to_numpy()]


def unir_versiones(versiones: Iterable[tuple[pd.Timestamp, pd.Series]]) -> pd.DataFrame:
    """``(visible desde, valores)`` en orden -> filas ``fecha_referencia, fecha_publicacion, valor`` solo con lo nuevo o corregido."""
    vigente = pd.Series(dtype="float64")
    versiones = list({visible: (visible, s) for visible, s in versiones}.values())      # dos el mismo día: vale la última
    filas = []
    for visible, s in versiones:
        s = s.dropna().astype("float64")
        s = s[~s.index.duplicated(keep="last")]
        s = s[s.index < visible]
        previo = vigente.reindex(s.index)
        nuevo = s[previo.isna() | ((s - previo).abs() > CAMBIO_MINIMO)]
        if len(nuevo):
            filas.append(pd.DataFrame({"fecha_referencia": nuevo.index, "fecha_publicacion": visible,
                                       "valor": nuevo.to_numpy()}))
            vigente = nuevo.combine_first(vigente)
    return pd.concat(filas, ignore_index=True)


def ficheros_gpr(origen: Path) -> dict[tuple[str, str], tuple[str, bytes]]:
    """``(clase, sello) -> (nombre, contenido)`` de todas las versiones: paquetes por año y ficheros sueltos."""
    out: dict[tuple[str, str], tuple[str, bytes]] = {}

    def anadir(nombre: str, leer) -> None:
        m = _FICHERO.search(nombre)
        if m and (m.group(3) == "dta" or (m.group(1), m.group(2)) not in out):
            out[m.group(1), m.group(2)] = (nombre, leer())

    for t in sorted(origen.glob("gpr_vintages_*.tar.xz")):
        with tarfile.open(t) as z:
            for x in z:
                if x.isfile():
                    anadir(x.name, lambda x=x: z.extractfile(x).read())
    for f in sorted(origen.glob("data_gpr_*")):
        anadir(f.name, f.read_bytes)
    return dict(sorted(out.items()))


def tabla_gpr(origen: Path) -> pd.DataFrame:
    fs = ficheros_gpr(origen)
    leidos = {k: leer_version(*v) for k, v in fs.items()}
    partes = []
    for sid, e in SERIES_GPR.items():
        d = unir_versiones((visible_mensual(s, t["GPR"].dropna().index.max()) if c == "export" else visible_desde(c, s),
                            t[e["columna"]]) for (c, s), t in leidos.items() if c == e["clase"])
        partes.append(d.assign(serie=sid, disponible_utc=pd.NaT, vintage=d["fecha_publicacion"].dt.strftime("%Y-%m-%d"),
                               unidad="índice", divisa=None, fuente="gpr", metodo_publicacion="fichero", nota=None))
    return pd.concat(partes, ignore_index=True)


# --- EPU ----------------------------------------------------------------------------------------
def tabla_epu(cliente: Any) -> pd.DataFrame:
    partes = []
    for sid, entrada in SERIES_EPU.items():
        obs = alfred.observaciones_alfred(cliente, sid.split(":")[1])
        if obs is None:
            raise FileNotFoundError(f"falta {sid}: lanza antes «descargar»")
        partes.append(alfred.tabla_serie_alfred(sid, obs, entrada)[0])
    return pd.concat(partes, ignore_index=True)


# --- Órdenes ------------------------------------------------------------------------------------
def _cliente() -> Any:
    return alfred.cliente_alfred(carpeta=carpeta_cruda() / "alfred",
                                 transporte=lambda url, p: get(url, params=p, headers=UA, timeout=120).json())


def descargar() -> None:
    c = _cliente()
    for sid in SERIES_EPU:
        origen = sid.split(":")[1]
        if alfred.archivo_completo(c, origen) is None:
            alfred._observaciones(c, origen)
        print(sid, "lista", flush=True)
    lista = get(API_GPR, headers=UA).json()
    sueltos = [x for x in lista if x["name"].endswith(".xls") or x["name"].endswith(".tar.xz")]
    for x in sueltos:
        ruta = carpeta_cruda() / x["name"]
        if not ruta.is_file() or ruta.stat().st_size != x["size"]:
            ruta.write_bytes(get(f"{REPO_GPR}/{x['name']}", headers=UA, timeout=120).content)
        print(x["name"], "listo", flush=True)


def construir() -> pd.DataFrame:
    t = pd.concat([tabla_epu(_cliente()), tabla_gpr(carpeta_cruda())], ignore_index=True)
    t["disponible_utc"] = pd.to_datetime(t["disponible_utc"], utc=True)
    t = t[t["fecha_publicacion"] <= corte.corte_vigente()]          # el mismo corte que la base curada
    t = contrato.validar_series(t[list(contrato.COLUMNAS_SERIES)])
    carpeta().mkdir(parents=True, exist_ok=True)
    tmp = carpeta() / "series.parquet.tmp"
    t.to_parquet(tmp, index=False, compression="zstd")
    tmp.replace(carpeta() / "series.parquet")
    return t


def resumen(t: pd.DataFrame) -> pd.DataFrame:
    """Por serie: cobertura, primera fecha visible, retraso y tamaño de las correcciones."""
    t = t[t["valor"].notna()].sort_values(["serie", "fecha_referencia", "fecha_publicacion"])
    filas = []
    for sid, g in t.groupby("serie"):
        ref = g.groupby("fecha_referencia")
        p = ref.agg(pub=("fecha_publicacion", "first"), primero=("valor", "first"), ultimo=("valor", "last"),
                    n=("valor", "size"))
        vivo = p[p["pub"] > g["fecha_publicacion"].min()]
        mensual = sid not in ("fred:USEPUINDXD", "gpr:GPRD")
        fin = vivo.index + pd.offsets.MonthEnd(0) if mensual else vivo.index
        filas.append({"serie": sid, "desde": p.index.min().date(), "hasta": p.index.max().date(), "filas": len(g),
                      "visible_desde": g["fecha_publicacion"].min().date(),
                      "retraso_mediano_dias": float((vivo["pub"] - fin).dt.days.median()),
                      "pct_corregidos": round(100 * float((vivo["n"] > 1).mean()), 1),
                      "correccion_mediana_pct": round(100 * float((vivo["ultimo"] / vivo["primero"] - 1).abs().median()), 2),
                      "correccion_p95_pct": round(100 * float((vivo["ultimo"] / vivo["primero"] - 1).abs().quantile(.95)), 1)})
    return pd.DataFrame(filas)


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("descargar", "construir", "resumen"))
    a = p.parse_args(argv)
    if a.accion == "descargar":
        descargar()
        return
    t = construir() if a.accion == "construir" else pd.read_parquet(carpeta() / "series.parquet")
    print(resumen(t).to_string(index=False))


if __name__ == "__main__":
    main()
