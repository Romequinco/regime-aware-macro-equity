"""Empresas que entran en el S&P 500: se apuntan solas en la lista curada para que tengan precio en la misma pasada.

La lista curada está congelada (G6): un refresco no la cambia. La única excepción son las altas del índice posteriores al
fichero del máster (``sp500_master.FIN_ORIGEN``): sin su precio de Yahoo, las tablas del S&P 500 se quedarían cojas.

    python -m ingesta.mercados_series.altas_sp500 anotar --fichero CSV      # tras bajar la composición
    python -m ingesta.mercados_series.altas_sp500 completar --etiqueta E    # tras bajar los precios

- ``anotar``: añade a ``config/lista_curada.yaml`` los miembros que faltan (``queda``, regla ``alta_sp500``) y escribe el
  CSV de tickers que descarga ``precios-yahoo``. Un miembro que la lista tiene como «fuera» no se toca: se avisa.
- ``completar``: con el precio ya bajado, añade su fila a ``inventario_precios.csv`` (mercado, divisa, desde cuándo cotiza),
  pone sus marcas en la lista y rehace las tablas ``seleccion_*.csv``.

Repetir cualquiera de las dos no cambia nada.
"""
from __future__ import annotations

import argparse
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from ingesta.comun.rutas import resultados_dir
from ingesta.mercados_series import almacen, curada_precios, inventario, refrescar, seleccion, supervivencia
from ingesta.mercados_series import corte as corte_mod
from ingesta.mercados_series.sp500_master import CAMBIOS_TRAS_EMPALME, FIN_ORIGEN

TEMA = "mercados_series"
MOTIVO = "queda: entra en el S&P 500 el {fecha} (apuntada por la pasada de actualización)"
_CABECERA = re.compile(r"^(# Precios: )(\d+) \(([^)]*)\)", re.MULTILINE)


def altas(tramos: pd.DataFrame, lista: Mapping[str, Mapping[str, Any]],
          corte: pd.Timestamp | None = None) -> tuple[dict[str, pd.Timestamp], list[str]]:
    """``({ticker de Yahoo: fecha de alta} por apuntar, [miembros que la lista tiene fuera])``, con las altas hasta
    ``corte`` (por defecto, el vigente): la fuente puede traer ya las siguientes."""
    corte = corte or corte_mod.corte_vigente()
    nuevas: dict[str, pd.Timestamp] = {}
    fuera = []
    for r in tramos[(tramos["alta"] > FIN_ORIGEN) & (tramos["alta"] <= corte)].sort_values(["alta", "ticker"]).itertuples():
        tk = supervivencia.ticker_yahoo(r.ticker)
        tk = CAMBIOS_TRAS_EMPALME.get(tk, tk)
        if tk not in lista:
            nuevas.setdefault(tk, r.alta)
        elif lista[tk].get("decision") != "queda" and pd.isna(r.baja):
            fuera.append(tk)
    return nuevas, fuera


def _escribir(ruta: Path, texto: str) -> None:
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8", newline="\n")
    os.replace(tmp, ruta)


def _cambiar_lineas(ruta: Path, entradas: Mapping[str, Mapping[str, Any]]) -> None:
    """Pone cada entrada en su línea de la sección ``precios`` (ordenada) y rehace el recuento de la cabecera.

    Toca solo esas líneas: el resto de la lista (comentarios incluidos) queda igual."""
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    ini = lineas.index("precios:")
    precios = {clave_de(ln): ln for ln in lineas[ini + 1:] if ln.strip()}
    for tk, campos in entradas.items():
        precios[tk] = "  " + seleccion.linea_yaml(tk, campos)
    texto = "\n".join([*lineas[:ini + 1], *(precios[k] for k in sorted(precios))]) + "\n"
    n: dict[str, int] = {}
    for ln in precios.values():
        d = re.search(r"decision: (\w+)", ln)
        if d is None:
            raise ValueError(f"línea de la lista sin decisión: {ln[:80]}")
        n[d.group(1)] = n.get(d.group(1), 0) + 1
    detalle = ", ".join(f"{k} {v}" for k, v in sorted(n.items()))
    texto, cambios = _CABECERA.subn(lambda m: f"{m.group(1)}{len(precios)} ({detalle})", texto, count=1)
    if cambios != 1:
        raise ValueError("la lista curada no tiene la línea «# Precios: N (...)»")
    _escribir(ruta, texto)


def clave_de(linea: str) -> str:
    import yaml

    return str(next(iter(yaml.safe_load(linea))))


def anotar(tramos: pd.DataFrame, ruta_lista: Path | None = None) -> dict[str, pd.Timestamp]:
    ruta = Path(ruta_lista or curada_precios.RUTA_LISTA)
    nuevas, fuera = altas(tramos, curada_precios.cargar_lista_precios(ruta))
    if fuera:
        print(f"AVISO: miembros del S&P 500 que la lista curada deja fuera (no se tocan): {fuera}")
    if nuevas:
        _cambiar_lineas(ruta, {tk: {"decision": "queda", "regla": refrescar.REGLA_ALTA,
                                    "motivo": MOTIVO.format(fecha=f"{f:%Y-%m-%d}"), "frontera": "tema3", "clase": "accion"}
                               for tk, f in nuevas.items()})
    print(f"altas del S&P 500 apuntadas: {len(nuevas)}" + "".join(f"\n  {tk}: {f:%Y-%m-%d}" for tk, f in nuevas.items()))
    return nuevas


def completar(etiqueta: str, *, ruta_lista: Path | None = None, tablas: Path | None = None,
              precios: Path | None = None) -> list[str]:
    """Fila de inventario, marcas de la lista y tablas de selección de las altas que aún no las tienen."""
    ruta = Path(ruta_lista or curada_precios.RUTA_LISTA)
    tablas = tablas or resultados_dir(TEMA) / "tablas"
    precios = precios or almacen.corpus_dir(TEMA) / "precios"
    lista = curada_precios.cargar_lista_precios(ruta)
    inv = pd.read_csv(tablas / "inventario_precios.csv", dtype=str, keep_default_na=False)
    pendientes = sorted(tk for tk, e in lista.items() if e.get("regla") == refrescar.REGLA_ALTA
                        and tk not in set(inv["ticker"]))
    if not pendientes:
        print("altas del S&P 500: nada que completar")
        return []
    ficheros, _ = curada_precios.ficheros_origen(precios)
    if sin := [tk for tk in pendientes if tk not in ficheros]:
        raise RuntimeError(f"empresas nuevas del S&P 500 sin precio en Yahoo: {sin}. Repite la descarga (--desde precios-yahoo)")
    medidas = pd.DataFrame([{"ticker": tk, "proveedor": ficheros[tk][0],
                             **inventario.medidas_precios(pd.read_parquet(ficheros[tk][1]))} for tk in pendientes])
    meta = tablas / f"yahoo_{etiqueta}.csv"
    tipos = pd.read_csv(meta, dtype=str).set_index("ticker")["clase"].dropna().to_dict() if meta.is_file() else {}
    filas = inventario.tabla_inventario_precios(medidas, tipos={tk: tipos.get(tk, "EQUITY") for tk in pendientes})
    raras = filas.loc[filas["tipo_yahoo"] != "EQUITY", "ticker"].tolist()
    if raras:
        raise RuntimeError(f"altas del S&P 500 que en Yahoo no son acciones (¿ticker de otro?): {raras}")
    texto = filas.to_csv(index=False, lineterminator="\n")
    filas = pd.read_csv(pd.io.common.StringIO(texto), dtype=str, keep_default_na=False)
    out = pd.concat([inv, filas[inv.columns]], ignore_index=True).sort_values(["proveedor", "ticker"], kind="mergesort")
    _escribir(tablas / "inventario_precios.csv", out.to_csv(index=False, lineterminator="\n"))
    _cambiar_lineas(ruta, {r.ticker: {**lista[r.ticker], **seleccion.marcas_inicio(r.desde),
                                      "con_volumen": float(r.volumen_mediano or 0) > 0} for r in filas.itertuples()})
    seleccion.tablas_desde_lista(tablas, ruta)
    print("completadas:", ", ".join(f"{r.ticker} (desde {r.desde}, {r.mercado})" for r in filas.itertuples()))
    return pendientes


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series.altas_sp500", description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("anotar", "completar"))
    p.add_argument("--fichero", type=Path, help="anotar: CSV de tickers de Yahoo que se reescribe")
    p.add_argument("--etiqueta", default="", help="completar: etiqueta del lote de Yahoo")
    a = p.parse_args(argv)
    if a.accion == "completar":
        completar(a.etiqueta)
        return 0
    anotar(supervivencia.cargar_tramos())
    if a.fichero:
        a.fichero.parent.mkdir(parents=True, exist_ok=True)
        tks = refrescar.tickers_yahoo()
        pd.DataFrame({"ticker": tks}).to_csv(a.fichero, index=False)
        print(f"tickers de Yahoo por descargar: {len(tks)} -> {a.fichero}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
