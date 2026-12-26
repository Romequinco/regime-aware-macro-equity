"""Genera ``02_examen_completo.ipynb`` (sin ejecutar) a partir de esta plantilla (PRUEBA).

    python -m examen.cuaderno            # desde notebooks/fase2/revision_mercados
    jupyter nbconvert --to notebook --execute --inplace 02_examen_completo.ipynb

Las celdas solo llaman a ``examen.informe`` (que lee ``resultados/`` y la caché) y a los textos de ``examen.hallazgos``
y de las familias. El notebook no calcula nada: se ejecuta en menos de 3 minutos.
"""
from __future__ import annotations

from pathlib import Path

import nbformat as nbf

DESTINO = Path(__file__).resolve().parents[1] / "02_examen_completo.ipynb"


def md(t: str):
    return nbf.v4.new_markdown_cell(t.strip("\n"))


def code(t: str):
    return nbf.v4.new_code_cell(t.strip("\n"))


CELDAS = [
    md("""
# Revisión externa del Tema 1 · Examen completo de las series numéricas

> ⚠️ **PRUEBA EXTERNA, NO ES PARTE DEL PIPELINE.** Todo lo de `notebooks/fase2/revision_mercados/` es externo: las
> tools de los agentes no usan nada de aquí (solo la orden `pasada-definitiva` y un test), y aquí no se escribe nada en el
> corpus ni en `results/`. Se guarda para la memoria del TFM.

**Qué es.** El examen de **todas** las series numéricas del Tema 1: las 410 de la base curada y las 3 proyecciones del
SEP (413) y los 1.488 tickers en agregado (tras la revisión externa del 2026-12-23 la curada pasa de 505 a 410 series y
de 1.494 a 1.488 tickers: salen las que no tenían arreglo). Ninguna falta: cada una tiene su fila en el anexo A y su miniatura en el
anexo B. **Solo se cuenta en detalle lo que falla.** Se lee en unos 60 minutos: el veredicto (§1) va primero.

**Cómo leerlo.**

| | |
|---|---|
| **Semáforo** | 🔴 **rojo**: look-ahead (de fecha, o de valor no declarado) · 🟠 **ámbar**: un problema NUEVO, se puede usar con cuidado · 🟡 **ámbar conocido**: la limitación ya está declarada (L1–L17 del README del tema o la lista curada); se ve, pero no es hallazgo · 🟢 **verde** · ⚪ **pendiente** del corpus |
| **Dos ventanas** | Cada medida se calcula con la **historia completa** y con **2007 → corte** (la del backtest). Las listas y el semáforo que manda son los de 2007 →; la completa va como columna |
| **Look-ahead de fecha** | El dato se ve antes de publicarse. Solo se detecta contra una **referencia externa** (ALFRED, la RTD del BCE, el calendario oficial, las notas de prensa) |
| **Look-ahead de valor** | El dato se ve a tiempo, pero con el valor revisado de hoy |
| **Familias** | 1 FRED con ALFRED · 2 FRED con calendario · 3 zona euro con la RTD · 4 OCDE · 5 otras oficiales · 6 académicas · 7 derivadas · 8 precios. Cada tratamiento se explica una vez por familia |

**Lecciones del boceto previo (10 variables) que se aplican aquí:** las comprobaciones genéricas dan 0
fallos y los problemas solo aparecen con una referencia externa; y **la referencia también puede fallar** (DGS10
parecía una fuga y era ALFRED el que cargaba un día tarde, como prueba la publicación oficial del H.15). Por eso toda
fuga se contrasta con una segunda referencia antes de contarla.
"""),
    code("""
import sys, warnings
from pathlib import Path
warnings.simplefilter("ignore")
sys.path.insert(0, str(Path.cwd()))          # el notebook se ejecuta desde su carpeta
import pandas as pd, matplotlib.pyplot as plt
from IPython.display import Markdown, display
from examen import informe as inf, hallazgos, universo
from examen.familias import fred, oficiales, academicas, precios as fprecios
pd.set_option("display.max_columns", 80); pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 90)
pd.set_option("display.max_rows", 120)
R = inf.cargar()
DESC = {**fred.DESCRIPCION, **oficiales.DESCRIPCION, **academicas.DESCRIPCION, **fprecios.DESCRIPCION}
inf.portada(R)
"""),
    md("## 1. Veredicto y decisiones"),
    code("""
display(Markdown(hallazgos.veredicto(R)))
display(Markdown("Decisiones del 2026-12-23 y su estado: columna `estado` de la tabla de hallazgos. Informe de los "
                 "precios en ámbar, ticker a ticker: `informe_precios_A11.md`."))
display(inf.recuento(R))
"""),
    md("""
**Hallazgos** (E01…En: los rojos y ámbar nuevos agrupados por causa; gravedad, qué pasa, opciones y recomendación,
como en `docs/fase2/mercados_series/registro_saneado.md`). El detalle de cada uno está en la sección que se cita.
"""),
    code("""
inf.hallazgos(R)
"""),
    md("## 2. El dataset de un vistazo"),
    code("""
plt.show(inf.fig_dataset(R))
"""),
    code("""
plt.show(inf.fig_mapa_cobertura(R))
"""),
    md("## 3. Semáforo"),
    code("""
display(Markdown("**Semáforo por familia (2007 → corte).**"))
display(inf.semaforo_familia(R))
display(Markdown("**Motivos, por código** (cuántas series lo tienen, nuevos frente a ya declarados):"))
display(inf.motivos_por_codigo(R))
"""),
    md("""
**Rojos y ámbar NUEVOS** (como mucho 40), por importancia: primero las series clave de los agentes (descripción a
mano) y las que usa el backtest. El ámbar conocido no sale aquí (está en el anexo A).
"""),
    code("""
inf.excepciones(R, n=40)
"""),
    md("## 4. Look-ahead de fecha"),
    md("""
**Invariantes del TimeGate**, para todas las series examinadas: `get_serie` (la tool real del Tema 1, con la tabla
como base en memoria) en 12 fechas al azar más Lehman, la COVID y el corte, frente a un cálculo propio de la vista
as-of; nada publicado después de la fecha ni del corte; la serie solo crece; `disponible_utc` coherente.
"""),
    code("""
inf.invariantes(R)
"""),
    md("**Contraste con la referencia de cada familia.** Cómo se trata cada familia y contra qué se mide:"),
    code("""
for f in (1, 2, 3, 4, 5, 6, 7):
    display(Markdown(f"**{f} · {universo.FAMILIAS[f]}.** " + DESC.get(f, "")))
display(inf.referencias(R))
"""),
    code("""
fig = inf.fig_retraso(R)
if fig: plt.show(fig)
"""),
    md("**Lista de fugas de fecha** (visibles antes que la referencia; la columna de la referencia que va tarde descuenta los casos en que la publicación oficial demuestra que la referencia carga tarde):"),
    code("""
inf.fugas_fecha(R)
"""),
    code("""
hallazgos.figuras_fecha(R)
"""),
    md("## 5. Look-ahead de valor"),
    code("""
plt.show(inf.fig_revisiones(R))
"""),
    md("**Fuga de valor medida donde la serie no tiene vintages propias** (con la RTD, ALFRED, el archivo del WDI o la Wayback Machine como segunda referencia):"),
    code("""
fig = inf.fig_fuga(R)
if fig: plt.show(fig)
inf.fuga_medida(R).head(30)
"""),
    md("**Abanicos de vintages**: cómo cambió la variación de un periodo en cada publicación (PAYEMS y GDPC1 en 2008, PIB de la zona euro en 2008 y 2020)."),
    code("""
fig = inf.fig_abanicos(R)
if fig: plt.show(fig)
"""),
    md("## 6. Nulos, huecos y outliers"),
    code("""
plt.show(inf.fig_calidad(R))
h = R.get("examen_huecos", pd.DataFrame())
display(Markdown("**Los 12 huecos más largos** (historia completa; el del paro de la zona euro en la RTD está declarado):"))
display(h.sort_values("periodos", ascending=False).head(12) if len(h) else h)
"""),
    code("""
fig = inf.fig_picos(R, n=20)
if fig: plt.show(fig)
"""),
    md("## 7. Precios y supervivencia"),
    code("""
display(Markdown(DESC.get(8, "")))
display(Markdown("**Semáforo de los 1.488 tickers, por clase:**"))
display(inf.precios_semaforo(R))
hallazgos.seccion_precios(R)
"""),
    md("## 8. Fichas de las excepciones"),
    md("""
Ficha de 4 paneles (valor al corte frente a la primera publicación, retraso de cada periodo, cómo se fechó y revisión
de la variación) **solo para los 10 rojos o ámbar nuevos más importantes**. En modo público, las series de licencia no
publicable salen sin los paneles de valores.
"""),
    code("""
for sid in inf.para_fichas(R, n=10):
    inf.ficha(R, sid, hallazgos.LECTURAS.get(sid, ""))
"""),
    md("## Anexo A · Tabla completa (para consultar)"),
    md("Todas las series (una fila por serie, ventana 2007 →, con las cifras de la completa al lado) y después los tickers."),
    code("""
inf.tabla_completa(R)
"""),
    code("""
R.get("examen_precios", pd.DataFrame())
"""),
    md("## Anexo B · Miniaturas de las 413 series"),
    md("Por tema, con el borde del color de su semáforo (2007 →). En modo público solo se pintan las de licencia publicable; el resto, en gris con «solo métricas»."),
    code("""
inf.miniaturas(R)
"""),
]


def generar(destino: Path = DESTINO) -> Path:
    nb = nbf.v4.new_notebook()
    nb["cells"] = CELDAS
    nb["metadata"] = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                      "language_info": {"name": "python"}}
    nbf.write(nb, destino)
    return destino


if __name__ == "__main__":
    print(generar())
