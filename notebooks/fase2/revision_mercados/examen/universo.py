"""El universo del examen completo: todas las series del Tema 1, su familia, su licencia y su importancia (PRUEBA).

Solo metadatos versionados (ningún valor): ``catalogo_agentes.csv`` (una fila por serie de la curada, proyección del
SEP y ticker), ``lista_curada.yaml`` (decisión, regla, avisos de fecha, notas), ``cobertura_series.csv`` (método de
fechado y si es revisable) y ``curada_resumen.csv``.

**Familias** (cada tratamiento se explica una vez por familia):

====  =====================================================================================================
1     FRED con ALFRED (``vintage_exacto``; también las 3 proyecciones del SEP)
2     FRED con calendario o regla (H.15, H.10, Moody's, NY Fed, cierres de mercado, ``lag_fijo``)
3     zona euro con la RTD del BCE
4     OCDE (ediciones)
5     otras oficiales (Eurostat, BCE, BIS, Banco Mundial, bancos centrales, curvas)
6     académicas (Ken French, Shiller, Goyal-Welch, OFR)
7     derivadas (cálculo propio con componentes)
8     precios, en agregado (los 1.488 tickers y las series de Yahoo de ``get_serie``)
====  =====================================================================================================
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[4]
TABLAS = REPO / "results" / "ingesta" / "mercados_series" / "tablas"
CONFIG = REPO / "src" / "ingesta" / "mercados_series" / "config"

FAMILIAS = {
    1: "FRED con ALFRED",
    2: "FRED con calendario",
    3: "Zona euro con la RTD",
    4: "OCDE (ediciones)",
    5: "Otras oficiales",
    6: "Académicas",
    7: "Derivadas",
    8: "Precios y Yahoo",
}

OTRAS_OFICIALES = {"bce", "bce_curvas", "bis", "worldbank", "eurostat", "mof_jgb", "boe_curvas", "boc", "boc_curva",
                   "rba", "boj", "bundesbank", "ust_curva", "imf", "philly"}
ACADEMICAS = {"ken_french", "goyal_welch", "shiller", "ofr_fsi", "jst"}

#: organismos cuyos VALORES se pueden enseñar en un notebook versionado (repo público). El resto, solo métricas.
_PUBLICABLE = re.compile(r"Gobierno de EE\. UU\.|Bancos de la Reserva Federal|^BCE|condiciones de uso del BCE|"
                         r"^Eurostat|^OCDE|^Banco Mundial|^BIS", re.I)
_NO_PUBLICABLE = re.compile(r"Cboe|ICE|Moody|S&P|FTSE|Wilshire|Yahoo|CRSP|EMMI|Shiller|Goyal|French", re.I)


def publicable(licencia: str, id_: str = "") -> bool:
    """¿Se pueden pintar sus valores en el notebook versionado? Lista blanca de organismos (ver README)."""
    if id_ == "ecb:ESTR":      # su historia hasta 2019-09 es EONIA (empalme de la curada), que no se redistribuye
        return False
    lic = str(licencia or "")
    if _NO_PUBLICABLE.search(lic.split(";")[0]) or "EONIA" in id_.upper() or "EON" in id_.split(":")[-1][:4].upper():
        return False
    return bool(_PUBLICABLE.search(lic.strip()))


def familia_de(fila: pd.Series) -> int:
    f, m, tipo = str(fila.get("fuente")), str(fila.get("metodo") or ""), str(fila.get("tipo"))
    if tipo == "precio" or f in ("yfinance", "yahoo", "coinbase"):
        return 8
    if f == "fred_alfred":
        return 1 if (m == "vintage_exacto" or tipo == "proyeccion") else 2
    if f == "bce_rtd" or str(fila["id"]).startswith(("ecbrtd:", "deriv:PIB_EA_VINTAGES")):
        return 3
    if f == "oecd":
        return 4
    if f in ACADEMICAS:
        return 6
    if f == "calculo_propio" or str(fila["id"]).startswith("deriv:"):
        return 7
    return 5


@lru_cache(maxsize=1)
def lista_curada() -> dict:
    return yaml.safe_load((CONFIG / "lista_curada.yaml").read_text(encoding="utf-8"))


def _clave_backtest() -> set[str]:
    """Series que se ven en el backtest: las que usa la cartera (bloque 8) y las de ``config`` de la cartera."""
    ids: set[str] = set()
    carpeta = REPO / "src" / "ingesta" / "mercados_series" / "cartera"
    for f in carpeta.glob("*.py"):
        ids |= set(re.findall(r"[\"']((?:fred|deriv|ecb|bce|ff|gw|shiller|yf):[A-Za-z0-9_.^=\-]+)[\"']", f.read_text(encoding="utf-8")))
    return ids


@lru_cache(maxsize=1)
def series() -> pd.DataFrame:
    """Una fila por serie que se examina (las de la curada y las 3 proyecciones del SEP), con su familia.

    Columnas añadidas: ``familia``, ``familia_nombre``, ``metodo``, ``revisable``, ``publicable``, ``clave`` (descripción
    a mano: las series clave), ``backtest`` (la usa la cartera), ``importancia`` (orden de las listas),
    ``regla``, ``aviso_fecha``, ``nota_curada``, ``completa_a``.
    """
    cat = pd.read_csv(TABLAS / "catalogo_agentes.csv")
    s = cat[cat["tipo"] != "precio"].copy()
    cob = pd.read_csv(TABLAS / "cobertura_series.csv")[["id", "metodo", "revisable", "n_vintages"]]
    s = s.merge(cob, on="id", how="left")
    s.loc[s["id"].str.startswith("ecbrtd:") | (s["id"] == "deriv:PIB_EA_VINTAGES"), "metodo"] = "vintage_exacto"
    try:   # el método y si es revisable, del catálogo vivo (cambian con los arreglos; la tabla es una foto)
        from ingesta.mercados_series import catalogo
        cat = catalogo.cargar_catalogo()
        s["metodo"] = [cat[i]["metodo"] if i in cat else m for i, m in zip(s["id"], s["metodo"])]
        s["revisable"] = [cat[i]["revisable"] if i in cat else r for i, r in zip(s["id"], s["revisable"])]
    except Exception:  # noqa: BLE001 — sin el paquete instalado, la foto de la tabla
        pass
    s.loc[s["id"].str.startswith("ecbrtd:") | (s["id"] == "deriv:PIB_EA_VINTAGES"), "revisable"] = True
    lc = lista_curada()["series"]
    for col, k in (("regla", "regla"), ("aviso_fecha", "aviso_fecha"), ("nota_curada", "nota"),
                   ("completa_a", "completa_a"), ("regla_conservadora", "regla_conservadora"),
                   ("tramo_conservador_antes_de", "tramo_conservador_antes_de")):
        s[col] = s["id"].map(lambda i: (lc.get(i) or {}).get(k))
    s["familia"] = s.apply(familia_de, axis=1)
    s["familia_nombre"] = s["familia"].map(FAMILIAS)
    s["publicable"] = [publicable(l, i) for l, i in zip(s["licencia"], s["id"])]
    s["clave"] = s["descripcion_manual"].fillna(False).astype(bool)
    bt = _clave_backtest()
    s["backtest"] = s["id"].isin(bt) | s["alias"].fillna("").map(lambda a: any(x in bt for x in a.split("|")))
    desde = pd.to_datetime(s["desde"], errors="coerce")
    s["importancia"] = (4 * s["clave"] + 3 * s["backtest"] + s["agentes"].fillna("").str.count(r"\|") + 1
                        + (desde <= "2007-01-01").astype(int) + s["agentes"].fillna("").str.contains("cio"))
    s["corto"] = s["id"].map(corto)
    return s.sort_values(["familia", "importancia", "id"], ascending=[True, False, True]).reset_index(drop=True)


def precios() -> pd.DataFrame:
    """Una fila por ticker curado (familia 8, en agregado)."""
    cat = pd.read_csv(TABLAS / "catalogo_agentes.csv")
    p = cat[cat["tipo"] == "precio"].copy()
    p["familia"] = 8
    p["publicable"] = False
    return p.reset_index(drop=True)


def corto(id_: str) -> str:
    """Nombre corto para tablas y gráficos (``fred:PAYEMS`` → ``PAYEMS``)."""
    alias = {"deriv:PIB_EA_VINTAGES": "PIB_EA", "ecbrtd:M.S0.N.P_C_OV.A": "HICP_EA",
             "ecbrtd:M.S0.S.L_UNETO.F": "PARO_EA", "ecbrtd:Q.S0.S.G_GDPM_TO_C.E": "PIB_EA_NIVEL"}
    if id_ in alias:
        return alias[id_]
    c = id_.split(":", 1)[-1]
    return c if len(c) <= 28 else c[:12] + "…" + c[-12:]


def de_familia(*familias: int) -> list[str]:
    s = series()
    return s.loc[s["familia"].isin(familias), "id"].tolist()


def meta(id_: str) -> dict:
    s = series()
    f = s[s["id"] == id_]
    if f.empty:
        raise KeyError(id_)
    return f.iloc[0].to_dict()


if __name__ == "__main__":
    s = series()
    print(len(s), "series")
    print(pd.crosstab(s["familia_nombre"], s["publicable"], margins=True))
    print("clave:", int(s["clave"].sum()), "· backtest:", int(s["backtest"].sum()))
