"""Qué números de la SEC (CIK) corresponden a cada empresa del S&P 500 histórico (``sp500_master``).

El ``id`` (``EMP…``) sigue a la empresa cotizada; el CIK, a quien presenta los informes. Al cambiar de matriz (Google ->
Alphabet, Disney, Medtronic...) el CIK cambia: por eso una empresa puede tener varias filas, con las fechas de
presentación en que vale cada una. La tabla está en ``config/sp500_cik.csv`` y se rehace con::

    python -m ingesta.empresas.identidad_sp500

Cómo se casan: entre los informes con XBRL (``fsds``) presentados mientras la empresa estaba en el índice se busca su
ticker (prefijo del fichero XBRL, o el de hoy en ``company_tickers.json``) y su nombre. Se acepta con el ticker y un
nombre parecido. Los demás casos y las matrices sucesivas están en ``A_MANO``, comprobados con los nombres y las fechas de
los informes. La tabla es interna: habla del futuro (quién acabó siendo quién) y ninguna tool la enseña.
"""
from __future__ import annotations

import collections
import difflib
import json
import re
from pathlib import Path

import pandas as pd

from ingesta.comun.rutas import corpus_dir
from ingesta.empresas import fsds

RUTA = Path(__file__).resolve().parent / "config" / "sp500_cik.csv"
INICIO_XBRL = pd.Timestamp("2009-06-01")
SIN_FIN = pd.Timestamp("2100-01-01")
COLUMNAS = ["id", "simbolo", "cik", "desde", "hasta", "via"]
#: Símbolo del proveedor -> [(cik, desde, hasta)], por fecha de presentación. Lista vacía: no presenta XBRL en la SEC.
A_MANO: dict[str, list[tuple[int, str | None, str | None]]] = {
    # Matrices sucesivas
    "GOOGL": [(1288776, None, "2015-10-01"), (1652044, "2015-10-01", None)],
    "GOOG": [(1288776, None, "2015-10-01"), (1652044, "2015-10-01", None)],
    "APA": [(6769, None, "2021-03-01"), (1841666, "2021-03-01", None)],
    "BG": [(1144519, None, "2023-10-31"), (1996862, "2023-10-31", None)],
    "WBA-202508": [(104207, None, "2014-12-30"), (1618921, "2014-12-30", None)],
    "BKR": [(808362, None, "2017-07-03"), (1701605, "2017-07-03", None)],
    "MRK": [(64978, None, "2009-11-04"), (310158, "2009-11-04", None)],
    "BLK": [(1364742, None, "2024-10-01"), (2012383, "2024-10-01", None)],
    "CCEP": [(804055, None, "2010-10-02"), (1491675, "2010-10-02", None)],
    "PSKY": [(813828, None, "2025-08-07"), (2041610, "2025-08-07", None)],
    "AVGO": [(1441634, None, "2016-02-01"), (1649338, "2016-02-01", "2018-04-04"), (1730168, "2018-04-04", None)],
    "STE": [(1624899, None, "2019-03-28"), (1757898, "2019-03-28", None)],
    "ENDPQ-202405": [(1100962, None, "2014-03-05"), (1593034, "2014-03-05", None)],
    "AGN-202005": [(884629, None, "2013-10-01"), (1578845, "2013-10-01", None)],
    "ICE": [(1174746, None, "2013-11-13"), (1571949, "2013-11-13", None)],
    "PRGO": [(820096, None, "2013-12-18"), (1585364, "2013-12-18", None)],
    "VTRS": [(69499, None, "2015-02-27"), (1623613, "2015-02-27", "2020-11-16"), (1792044, "2020-11-16", None)],
    "DXC": [(23082, None, "2017-04-01"), (1688568, "2017-04-01", None)],
    "LLL-201906": [(1056239, None, "2016-12-31"), (1039101, "2016-12-31", None)],
    # Nace al fusionarse AmSurg (de quien es la serie de precios) y la Envision de antes: hasta su primer informe, sin cuentas
    "EVHC-201810": [(1678531, "2017-03-01", None)],
    # Dos empresas con el mismo ticker o nombre, o que cambió de nombre
    "CB-201601": [(20171, None, None)], "CB": [(896159, None, None)], "AGN-201503": [(850693, None, None)],
    "PLD": [(1045609, None, None)], "PLD-201106": [(899881, None, None)], "SUN-201210": [(95304, None, None)],
    "JCI": [(833444, None, None)], "JCI-201609": [(53669, None, None)], "DD-201708": [(30554, None, None)],
    "DD": [(1666700, None, None)], "NEBLQ-202102": [(1458891, None, None)], "BBBYQ-202309": [(886158, None, None)],
    "CZR": [(1590895, None, None)], "IR": [(1699150, None, None)], "LDOS": [(1336920, None, None)],
    "BEAM-201404": [(789073, None, None)], "AABA-201910": [(1011006, None, None)],
    "CPPRQ-202102": [(1166126, None, None)], "HNZ-201306": [(46640, None, None)], "XL-201809": [(875159, None, None)],
    "CMCSK-201512": [(1166691, None, None)], "TFCFA-201903": [(1308161, None, None)],
    "TFCF-201903": [(1308161, None, None)], "DISCK-202204": [(1437107, None, None)], "DINO": [(48039, None, None)],
    "NWSA": [(1564708, None, None)], "NWS": [(1564708, None, None)], "GM": [(1467858, None, None)],
    "P": [(1474432, None, None)], "COHR": [(820318, None, None)], "SATS": [(1415404, None, None)],
    # Alta sin nombre en la tabla del índice: comprobada con el ticker y los informes de la SEC (escisión de Corteva, 01-10-2026)
    "VYLR": [(2128626, None, None)],
    # Presentan sus cuentas a otro supervisor (bancos sin matriz), no a la SEC
    "FRCB": [], "SBNY": [],
}
_RUIDO = set("INC CORP CORPORATION CO COS COMPANY COMPANIES PLC LTD LIMITED LLC LP NV SA AG THE COMMON CLASS A B C SERIES "
             "HOLDINGS HOLDING GROUP NEW DE MD NY VA PA OH IN MN WI INCORPORATED TRUST REIT AND OF".split())
_BAJA = re.compile(r"-\d{6}$")


def palabras(nombre: str | None) -> list[str]:
    n = re.sub(r"/[A-Z]{2,3}/?", " ", (nombre or "").upper()).replace("'", "").replace(".", "")
    todas = re.sub(r"[^A-Z0-9]+", " ", n).split()
    return [t for t in todas if t not in _RUIDO] or todas


def parecido(a: str | None, b: str | None) -> float:
    x, y = "".join(palabras(a)), "".join(palabras(b))
    return difflib.SequenceMatcher(None, x, y).ratio() if x and y else 0.0      # dos vacíos no son el mismo nombre (Cheniere, 2026)


def _emisores(indice: pd.DataFrame) -> pd.DataFrame:
    d = indice[indice["form"].str.match(r"10-[KQ]|20-F|40-F")]

    def unicos(x: pd.Series) -> set[str]:
        return set(x.dropna())
    return d.groupby("cik").agg(ini=("filed", "min"), fin=("filed", "max"), nombres=("name", unicos),
                                antes=("former", unicos), tickers=("ticker_instancia", unicos))


def proponer(empresas: pd.DataFrame, miembros: pd.DataFrame, indice: pd.DataFrame, actuales: dict[str, set[int]],
             nombres_hoy: dict[int, str]) -> pd.DataFrame:
    """Una fila por empresa y CIK. Las que nadie casa salen con ``cik`` nulo y ``via='sin_xbrl'``."""
    g = _emisores(indice)
    por_ticker: dict[str, set[int]] = collections.defaultdict(set)
    for c, tks in g["tickers"].items():
        for t in tks:
            por_ticker[t].add(c)
    m = miembros.assign(baja=miembros["baja"].fillna(SIN_FIN))
    m = m[m["baja"] > INICIO_XBRL].groupby("id").agg(alta=("alta", "min"), baja=("baja", "max"),
                                                     tks=("ticker", lambda x: set(x.dropna())))
    filas: list[tuple] = []
    for r in empresas[empresas["id"].isin(m.index)].sort_values("simbolo").itertuples():
        if r.simbolo in A_MANO:
            filas += [(r.id, r.simbolo, c, a, b, "a_mano") for c, a, b in A_MANO[r.simbolo]] or [
                (r.id, r.simbolo, None, None, None, "sin_xbrl")]
            continue
        base = _BAJA.sub("", r.simbolo).replace(".", "-")
        viva, yahoo = not _BAJA.search(r.simbolo), r.yahoo if isinstance(r.yahoo, str) else base
        hoy = actuales.get(base, set()) | actuales.get(yahoo, set()) if viva else set()
        tks = {t.replace("-", "") for t in m.at[r.id, "tks"] | {base, yahoo}}
        notas = []
        for c in set().union(hoy, *(por_ticker.get(t, set()) for t in tks)) & set(g.index):
            x = g.loc[c]
            if x["fin"] < m.at[r.id, "alta"] - pd.Timedelta(days=400) or x["ini"] > m.at[r.id, "baja"] + pd.Timedelta(days=200):
                continue
            s = max((parecido(r.nombre_final, n) for n in {*x["nombres"], *x["antes"], nombres_hoy.get(c, "")}), default=0.0)
            notas.append((s + 0.5 * bool(tks & x["tickers"]) + 0.5 * (c in hoy), s, c))
        notas.sort(reverse=True)
        if not notas or notas[0][0] < (0.95 if r.nombre_final else 0.5):
            filas.append((r.id, r.simbolo, None, None, None, "sin_xbrl"))
            continue
        c = notas[0][2]
        # Matriz anterior: mismo ticker, casi el mismo nombre y deja de presentar cuando empieza la nueva.
        antes = [p for t, s, p in notas[1:] if s >= 0.95 and t >= 1.45
                 and abs(g.at[p, "fin"] - g.at[c, "ini"]) <= pd.Timedelta(days=200)]
        corte = g.at[c, "ini"].strftime("%Y-%m-%d") if antes else None
        filas += [(r.id, r.simbolo, p, None, corte, "matriz_anterior") for p in antes[:1]]
        filas.append((r.id, r.simbolo, c, corte, None, "ticker_y_nombre" if notas[0][1] >= 0.8 else "ticker"))
    out = pd.DataFrame(filas, columns=COLUMNAS)
    out["cik"] = out["cik"].astype("Int64")
    return out


def leer() -> pd.DataFrame:
    d = pd.read_csv(RUTA, dtype={"cik": "Int64"}, parse_dates=["desde", "hasta"])
    return d


def main() -> None:
    raiz = corpus_dir()
    sec = json.loads((raiz / "mercados_series" / "crudo" / "sec" / "company_tickers.json").read_text(encoding="utf-8"))
    actuales: dict[str, set[int]] = collections.defaultdict(set)
    for v in sec.values():
        actuales[v["ticker"]].add(int(v["cik_str"]))
    t = proponer(pd.read_parquet(raiz / "sp500_master" / "empresas.parquet"),
                 pd.read_parquet(raiz / "sp500_master" / "miembros.parquet"), fsds.cargar("2026q3"), actuales,
                 {int(v["cik_str"]): v["title"] for v in sec.values()})
    RUTA.parent.mkdir(exist_ok=True)
    t.to_csv(RUTA, index=False, lineterminator="\n")
    print(t["via"].value_counts().to_string())


if __name__ == "__main__":
    main()
