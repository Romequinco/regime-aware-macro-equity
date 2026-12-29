"""Contraste de la ``foto`` con el documento que leyó el inversor: ¿sale cada cifra en el informe, y con qué rótulo?

    python -m ingesta.empresas.contraste_estados [--n 28] [--semilla 7]

Elige informes al azar (uno por empresa, mitad de empresas que ya no están en el índice, repartidos por años), baja el 10-K o
10-Q completo y busca en sus tablas una fila con la cifra. Es independiente de ``companyfacts``: lee el texto del informe.
Cada cifra acaba en ``ok`` (la cifra está y el rótulo cuadra), ``otro_rotulo`` (está, pero el rótulo no es el esperado: se
mira a mano) o ``no_encontrada``. Comprueba también la hora de aceptación con la cabecera oficial del envío.
Resultado: ``results/ingesta/empresas/contraste_estados.csv``.
"""
from __future__ import annotations

import argparse
import html
import re
from collections.abc import Sequence
from datetime import date

import pandas as pd

from ingesta.comun.http import get
from ingesta.comun.rutas import RESULTS_INGESTA
from ingesta.empresas import estados, fsds, sec_edgar

#: cifra de la foto -> rótulo que se espera en la fila. Las de doce meses solo se miran en los 10-K.
ROTULOS = {
    "ventas": r"revenue|sales|total net|operating revenues",
    "beneficio_neto": r"net (income|earnings|\(?loss)|income|earnings|attributable|profit",
    "beneficio_operativo": r"operating|from operations",
    "flujo_operativo": r"operating activities|operations",
    "activo": r"total assets|assets",
    "patrimonio": r"equity|shareholders|stockholders|shareowners|investment",
    "caja": r"cash",
    "acciones": r"shares|stock|outstanding",
}
FLUJOS = ("ventas", "beneficio_neto", "beneficio_operativo", "flujo_operativo")
ESCALAS = (1.0, 1e3, 1e6)
_NUMERO = re.compile(r"\(?-?\$?\s?\d[\d,]*(?:\.\d+)?\)?")


def filas(documento: str) -> list[tuple[str, list[float]]]:
    """``(rótulo, cifras)`` de cada fila de las tablas del informe."""
    out = []
    for fila in re.findall(r"<tr\b.*?</tr>", documento, flags=re.I | re.S):
        t = html.unescape(re.sub(r"<[^>]+>", " ", fila)).replace("\xa0", " ")
        t = re.sub(r"\s+", " ", t).strip()
        numeros = [float(re.sub(r"[^\d.]", "", x)) for x in _NUMERO.findall(t) if re.sub(r"[^\d]", "", x)]
        if numeros:
            out.append((re.split(r"[\d$(]", t, maxsplit=1)[0].strip().lower(), numeros))
    return out


def buscar(valor: float, tabla: list[tuple[str, list[float]]], rotulo: str) -> tuple[str, str | None]:
    """``(resultado, rótulo hallado)``. La cifra vale en unidades, miles o millones, redondeada como en el informe."""
    otro = None
    for escala in ESCALAS:
        v = abs(valor) / escala
        if v < 1:
            continue
        holgura = 1e-6 * v if v == round(v) else 0.051 if escala == 1e6 else 0.51
        for texto, numeros in tabla:
            if any(abs(x - v) <= holgura for x in numeros):
                if re.search(rotulo, texto):
                    return "ok", texto[:80]
                otro = otro or texto[:80]
    return ("no_encontrada", None) if otro is None else ("otro_rotulo", otro)


def elegir(fotos: pd.DataFrame, siguen: set[str], n: int, semilla: int) -> pd.DataFrame:
    f = fotos[fotos["form"].isin(["10-K", "10-Q"])].copy()
    f["sigue"] = f["id"].isin(siguen)
    f["tramo"] = pd.cut(f["fecha_publicacion"].dt.year, [2008, 2012, 2017, 2021, 2030], labels=False)
    grupos = [g for _, g in f.groupby(["sigue", "tramo"])]
    partes, usados = [], set()
    for i in range(n):
        g = grupos[i % len(grupos)]
        x = g[~g["id"].isin(usados) & (g["form"] == ("10-Q" if i % 4 == 3 else "10-K"))].sample(1, random_state=semilla + i)
        usados |= set(x["id"])
        partes.append(x)
    return pd.concat(partes)


def contrastar(f: pd.Series, aceptado: pd.Timestamp | None) -> list[dict]:
    acc = f["accession"]
    base = f"https://www.sec.gov/Archives/edgar/data/{int(f['cik'])}/{acc.replace('-', '')}"
    lista = sec_edgar.tabla_filings(int(f["cik"])).set_index("accession")
    fila = lista.loc[acc].copy()
    fila["accession"] = acc
    documento = sec_edgar.descargar_documento(fila)[0].decode("utf-8", errors="replace")
    tabla = filas(documento)
    flujos = f["form"] == "10-K" and pd.notna(f["beneficio_neto"])
    anexo = flujos and buscar(float(f["beneficio_neto"]), tabla, ROTULOS["beneficio_neto"])[0] == "no_encontrada"
    if anexo:                                   # algunas llevan las cuentas en el anexo 13 (informe a los accionistas)
        indice = get(f"{base}/{acc}-index.htm", por_segundo=sec_edgar.POR_SEGUNDO).text
        for nombre, tipo in sec_edgar.documentos_del_indice(indice):
            if tipo.upper().startswith("EX-13"):
                tabla += filas(sec_edgar.descargar_documento(fila, f"{base}/{nombre}")[0].decode("utf-8", errors="replace"))
    cab = get(f"{base}/{acc}.hdr.sgml", por_segundo=sec_edgar.POR_SEGUNDO).text
    oficial = sec_edgar.aceptacion_desde_hdr(cab)
    comun = {"id": f["id"], "cik": int(f["cik"]), "form": f["form"], "accession": acc, "fin_periodo": f["fin_periodo"].date(),
             "anexo_13": anexo, "sigue": bool(f["sigue"]), "hora_ok": None if oficial is None or aceptado is None else
             abs((pd.Timestamp(oficial) - aceptado).total_seconds()) < 60}
    plano = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", documento))
    out = []
    for c, rotulo in ROTULOS.items():
        if (c in FLUJOS and f["form"] != "10-K") or pd.isna(f[c]) or f[c] == 0:
            continue
        v = float(f[c])
        # Las acciones de la portada no suelen ir en una tabla.
        if c == "acciones" and any(x in plano for x in (f"{v:,.0f}", f"{v / 1e6:,.1f} million", f"{v / 1e6:,.0f} million")):
            r, hallado = "ok", "portada"
        else:
            r, hallado = buscar(v, tabla, rotulo)
        out.append({**comun, "cifra": c, "valor": f[c], "resultado": r, "rotulo": hallado})
    return out


def main(argv: Sequence[str] | None = None) -> None:
    from ingesta.mercados_series import sp500_master
    from ingesta.mercados_series.corte import corte_vigente

    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--n", type=int, default=28)
    p.add_argument("--semilla", type=int, default=7)
    a = p.parse_args(argv)
    t = sp500_master.tramos_en(corte_vigente())
    muestra = elegir(estados.leer("foto"), set(t.loc[t["hasta"].isna(), "id"]), a.n, a.semilla)
    ultimo = f"{date.today().year}q{(date.today().month - 1) // 3 + 1}"
    indice = fsds.cargar(min(ultimo, "2026q3")).set_index("adsh")["accepted"]
    todo = []
    for _, f in muestra.iterrows():
        try:
            todo += contrastar(f, indice.get(f["accession"]))
        except (OSError, KeyError) as e:
            print(f"{f['id']} {f['accession']}: {e!r}"[:200], flush=True)
    d = pd.DataFrame(todo)
    d.to_csv(RESULTS_INGESTA / "empresas" / "contraste_estados.csv", index=False)
    print(d.groupby(["cifra", "resultado"]).size().unstack(fill_value=0).to_string())
    print("empresas:", d["id"].nunique(), "| hora oficial correcta:", d.drop_duplicates("id")["hora_ok"].value_counts(dropna=False).to_dict())
    print(d[d["resultado"] != "ok"].to_string(index=False))


if __name__ == "__main__":
    main()
