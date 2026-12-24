# Revisión externa del Tema 1 · PRUEBA, no es parte del pipeline

> **Esto es una prueba de revisión.** Ni `src/`, ni los tests, ni la CI, ni las tools de los agentes importan nada de
> esta carpeta, y esta carpeta **no escribe nunca** en el corpus (`INGESTA_CORPUS_DIR`) ni en `results/`. Se guarda
> para la memoria del TFM: es el examen de los datos numéricos del Tema 1 antes de darlos por cerrados y subirlos a AWS.

## Qué hay

| Fichero | Qué es |
|---|---|
| `01_boceto_10_variables.ipynb` | Boceto con **10 variables**, una sección por variable. Validó el diseño |
| `02_examen_completo.ipynb` | **El examen completo**: las 413 series (410 de la curada y 3 proyecciones del SEP) y los 1.491 tickers en agregado, en unos 60 minutos de lectura. Solo dibuja: lee `resultados/` y la caché |
| `resultados/` | Las tablas del examen, **sin valores** (recuentos, fechas, días, % y tamaños en desviaciones robustas); se versionan |
| `examen/` | Código de la revisión, solo lectura. El notebook lo importa con `sys.path`; no es un paquete instalable |

Código del examen completo (`examen/`):

| Fichero | Qué hace |
|---|---|
| `universo.py` | Las series de la curada (413) con su **familia** (1 FRED con ALFRED · 2 FRED con calendario · 3 zona euro con la RTD · 4 OCDE · 5 otras oficiales · 6 académicas · 7 derivadas · 8 precios), si su licencia es **publicable** y su importancia (las 58 series clave de los agentes y las del backtest primero) |
| `examen_serie.py` | Las medidas genéricas de `generico.py` a escala, con las dos ventanas (historia completa y 2007 → corte): cobertura, huecos, nulos, saltos y picos aislados, retraso, métodos, revisión de la variación (vectorizada) e invariantes del TimeGate con la tool real `get_serie` |
| `familias/fred*.py` | Familias 1, 2 y 7: ALFRED (formulario público), fecha oficial del H.15 y la H.10, revisiones, fuga de valor, cambios de base, derivadas recalculadas (amplía `muestra_eeuu.py`: `lag_fijo` y `cierre_mercado`) |
| `familias/oficiales*.py` | Familias 3, 4 y 5: RTD del BCE (con el relleno del paro de Eurostat), ediciones de la OCDE, Eurostat, BCE, BIS, Banco Mundial (archivo del WDI), bancos centrales y curvas; notas de prensa de `lags.yaml`, ALFRED como segunda referencia |
| `familias/academicas.py`, `familias/precios.py` | Familia 6 (Ken French con su archivo de ediciones, Shiller, Goyal-Welch, OFR) y familia 8 (tickers en agregado con las tablas de metadatos; amplía `precios.py`) |
| `familias/__init__.py` | La interfaz común de las familias (`descargar`, `cargar_muestra`, `referencia`) y las métricas estándar |
| `motivos.py`, `conocidos.py` | Los motivos del semáforo con código y la clase **«ámbar conocido»**: lo ya declarado en L1–L17, en el catálogo o en la lista curada |
| `ejecutar.py` | **El cálculo**: `python -m examen.ejecutar --muestra|--corpus` deja las tablas en `resultados/` |
| `informe.py`, `hallazgos.py`, `cuaderno.py` | La presentación (solo lee), los hallazgos E01…E12 con sus opciones y la plantilla que genera el notebook |
| `picos_revisados.csv` (en `examen/`) | La revisión uno a uno de los 389 picos aislados (sin valores): real, error o indeterminado |
| `c2_visibles_tarde.py` | Las series que la curada deja ver tarde por C2 (`resultados/c2_visibles_tarde.csv`) |
| `informe_precios_A11.md` | La revisión uno a uno de los tickers de precios en ámbar y sus decisiones |

Del boceto siguen `contrato.py`, `datos.py`, `generico.py`, `alfred.py`, `no_eeuu.py`, `muestra_*.py`, `especificos.py`,
`ficha.py`, `graficos.py`, `vista.py`, `precios.py` y `variables.py` (el boceto se sigue ejecutando).

## Resultado vigente (2026-12-24, corpus, corte 2026-11-13)

Las 413 series se examinan con la base curada real: **ningún rojo, ningún ámbar nuevo, 154 ámbar conocido y 259 verdes**
en 2007 → corte. En 24 series de la OCDE falta el contraste externo, porque su web responde 403.

### Resultado anterior (2026-12-23, muestra pública, corte 2026-12-18)

413 series (410 de la curada y 3 del SEP): 374 examinadas y 39 pendientes del corpus (26 de Yahoo, la volatilidad
realizada del S&P 500 y 12 curvas del BoE, que da 403). **Ningún rojo y fuga de valor 0 en ninguna ventana.** En
2007 → corte: **322 verdes, 51 ámbar conocido y 1 ámbar** (un pico de la curva del BCE a 3 meses del 2012-05-22, sin
causa documentada: no se toca). Los ámbar conocidos son series paradas (13), encuestas y proyecciones que se publican
antes de acabar su periodo (17), fechas por regla sin referencia con que medirlas (23: las 22 de C2-B y los tipos
oficiales del BIS) y 2 con huecos. Precios: 1.246 verdes, 32 ámbar y 213 ámbar conocido (con el corpus se aplican las
reglas del A11). Además, cinco auditorías independientes (look-ahead de las series y de precios y catálogo, pruebas,
limpieza y ensayo de la pasada del PC) no encontraron ninguna fuga de valor en las series; sus defectos (fechas,
saneado de precios y metadatos del catálogo) están arreglados.

### Historial de pasadas

| Pasada | Series | Examinadas | Rojo | Ámbar | Ámbar conocido | Verde | Qué se decidió antes |
|---|---|---|---|---|---|---|---|
| 1.ª (2026-12-22) | 508 | 462 | 14 | 111 | 178 | 159 | — (primer examen) |
| 2.ª (2026-12-23) | 498 | 452 | 0 | 82 | 201 | 169 | R1-R9, A1-A10: los rojos |
| 3.ª (2026-12-23) | 497 | 452 | 0 | 52 | 213 | 187 | A3, A4, A9, R8 |
| 4.ª (2026-12-23) | 417 | 379 | 0 | 49 | 38 | 291 | C1-C4 |
| 5.ª (2026-12-23) | 413 | 374 | 0 | 1 | 51 | 322 | C2-B, días sin prueba, picos, paradas, A11, Bund |
| 6.ª (2026-12-24, **corpus**) | 413 | 410 | 0 | 7 | 147 | 256 | Primera con la base curada real; el examen descuenta lo que la curada cambia y declara |
| 7.ª (2026-12-24, **corpus**) | 413 | 413 | 0 | 0 | 154 | 259 | Auditoría variable a variable: 143 hallazgos corregidos o avisados |

(Ventana 2007 → corte.)

La 6.ª no es comparable con las anteriores, que examinaban la muestra pública: la curada marca «fecha no medible» en 84
series que en la muestra salían verdes (ahora, ámbar conocido). La primera vuelta con el corpus dio 6 rojos y 12 ámbar
falsos; el examen compara ahora con el valor de la fuente donde la curada lo cambia a propósito (unidad entre vintages y
errores de dato declarados, `datos.valores_de_la_fuente`) y admite el redondeo a 7 decimales de la web de ALFRED. Una fuga
metida a propósito se sigue detectando. En 24 series de la OCDE falta el contraste externo (su web responde 403).

La 7.ª examina también las 3 previsiones de la Fed (con la fecha de cada reunión), usa las sesiones reales de la bolsa en
las series de Yahoo y señala las ediciones que no se parecen a la anterior y que la siguiente deshace (`EDICION_RARA`).
Qué se corrigió: `src/ingesta/mercados_series/README.md`, «Auditoría variable a variable».

### Hallazgos y decisiones

| Hallazgo | Decisión | Arreglo en `src/` |
|---|---|---|
| E01, E02 · calendario del H.15 y la H.10 | fechas oficiales | `visibilidad.ajustar_fecha_oficial`, `config/fechas_oficiales_fed.csv` |
| E03, E04, E10 · series de fecha rota (dólar amplio, papel comercial, corona islandesa, DGS20…) | fuera | `lista_curada.yaml` |
| E05 · paro de la zona euro | cota t+27 | `bce_rtd.SERIES_RTD` |
| E06 / A9 · HICP subyacente | fuera; aviso si falta `VALID_FROM` | `lista_curada.yaml`, `fuentes.bce` |
| E07 / C3 · Banco Mundial | fecha de cada edición del WDI | `fuentes.wdi_archivo` (`vintage_exacto`) |
| E08 / A4 · cambios de base | `unidad_por_vintage` | `catalogo_series.yaml` |
| E09 · Bund | serie propia otra vez | `lista_curada.yaml` |
| E11 / A11 · precios | fuera PARA; dividendos y recortes | `curada_precios.aplicar_reglas_a11` |
| E12 · errores de dato y 389 picos | día anterior en los 11 errores | `curada.ERRORES_DATO`, `examen/picos_revisados.csv` |
| A3 · correcciones de ALFRED en las series con regla | versiones de ALFRED | `fuentes.alfred.aplicar_revisiones` |
| R8 · nulos de la fuente | no cuentan | examen |
| C1 · fuga por revisiones sin vintages | arreglar (F3M con el archivo oficial) o quitar (79 + 15 alias + LONGRATE) | `fuentes.academicos`, `lista_curada.yaml` |
| C2 · lo anterior a ALFRED | se ve desde el primer vintage (91 series tarde) | `preprocesado.fechas_curadas` (capa 4) |
| C2-B · cierres de mercado | fecha de la regla si se corrigen ≤ 1 % (22 series) | `previa_por_regla` |
| Días del H.15 sin prueba | desde ALFRED (644) | `config/excepciones_no_probadas.csv` |
| C4 · historias previas | EONIA → €STR y DFF → EFFR, tal cual | `curada.empalmar_historia_previa` |
| Auditoría de precios | saltos y rellenos sin look-ahead | `saneado_precios` |

## De dónde salen los datos

1. **En el PC con el corpus** (`INGESTA_CORPUS_DIR` apunta a `D:/tfm_corpus`): `--corpus` examina la **base curada**
   (lo que ven los agentes) y la contrasta con las referencias públicas (ALFRED, RTD, OCDE, WDI...).
2. **Sin el corpus** (esta pasada): `--muestra` usa la **muestra pública**: las mismas series bajadas de las APIs
   abiertas y fechadas con el código del repo. Mide las referencias y el diseño, pero **no es la base curada**
   (no replica el solo-añadir, las historias previas ni la homogeneización de unidades).

Caché de las descargas y de los valores para dibujar: `REVISION_CACHE` (por defecto `<corpus>/revision_mercados/` o
`~/.cache/revision_mercados/`), siempre fuera del repo. Red: robots.txt respetado, 1,5–2,5 s por host, User-Agent
genérico; un 403 se declara.

## Licencias y modos de dibujo

El repo es público. `REVISION_MODO=publico` (por defecto) solo pinta valores de series con licencia publicable
(Gobierno de EE. UU., BCE, Eurostat, OCDE, Banco Mundial, BIS: `universo.publicable`); las demás (Cboe, ICE, Moody's,
S&P, FTSE, Wilshire, Yahoo, CRSP, Shiller, BoE, BoC, MoF...) salen en gris con «solo métricas». Las tablas de
`resultados/` no llevan valores. `REVISION_MODO=completo` lo pinta todo: **ese notebook no se sube** (ejecútalo con
`--output` a otro fichero fuera del repo).

## Cómo se ejecuta aquí (sin corpus)

```bash
python -m pip install -e ".[dev,ingesta-mercados]" -c constraints.txt
cd notebooks/fase2/revision_mercados
export REVISION_CACHE=~/.cache/revision_mercados
python -m examen.ejecutar --muestra --descargar   # la primera vez: ~2,5 h de descargas (ALFRED 1 h, RTD 1 h)
python -m examen.ejecutar --muestra               # con la caché llena: ~5 min (4 procesos)
python -m examen.cuaderno                         # regenera el notebook desde la plantilla
jupyter nbconvert --to notebook --execute --inplace 02_examen_completo.ipynb   # < 1 min
```

## Pasada definitiva en el PC, con el corpus

Una sola orden, desde la raíz del repo, con `INGESTA_CORPUS_DIR=D:/tfm_corpus` y `FRED_API_KEY` en `.env`
(detalle en el [README del tema](../../../src/ingesta/mercados_series/README.md#pasada-definitiva-en-el-pc)):

```bash
python -m ingesta.mercados_series pasada-definitiva --plan     # los 30 pasos
python -m ingesta.mercados_series pasada-definitiva            # descargas, base, curado, precios, examen y pruebas
```

Incluye el examen con el corpus (`examen.ejecutar --corpus --descargar`), el notebook público (aquí) y el completo
(`<corpus>/revision_mercados/02_examen_completo_LOCAL.ipynb`, nunca en el repo). **Tiempo estimado:** 3-5 horas casi
desatendidas (ALFRED y la RTD, en torno a una hora cada una; la base y el curado, otra).

**Qué cambia del notebook al pasar de la muestra al corpus:**

- Portada y §1: origen `corpus_curada`; los recuentos del semáforo y la frase del veredicto se recalculan solos; los
  **hallazgos** (`hallazgos.py`) están redactados con la muestra: E03, E05, E07 y E11 hay que confirmarlos con la
  curada y retocar el texto si cambian.
- Las 39 pendientes pasan a examinarse (Yahoo y el BoE): crecen §2, §3 y los
  anexos, y en modo público siguen sin valores (licencia).
- §4-§6: lo que la muestra no replica (solo-añadir, historias previas, homogeneización de unidades, reglas de la
  curada) aparecerá en las genéricas y en `NOTA_FUGA`/`NOTA_NO_MEDIBLE`.
- §7: con el corpus, `familias.precios` añade las medidas sobre las velas curadas (huecos, saltos, ajuste a fecha);
  ese camino está escrito pero **sin probar** (no había corpus).
- §8: las 10 fichas (`hallazgos.FICHAS`) se mantienen; si el corpus cambia el semáforo, conviene revisar la lista.

## Cómo se hizo

Paso 1, código: tres agentes en paralelo con sus ficheros (A: FRED y ALFRED; B: fuera de EE. UU.; C: académicas y
precios); el coordinador hizo el universo, el examen genérico a escala, el semáforo con «ámbar conocido», `ejecutar.py`,
el contrato de las tablas y el notebook. Paso 2, ejecución: los mismos tres agentes bajaron sus referencias a una caché
única (ALFRED de las 228 series de FRED, RTD, OCDE, Eurostat, BCE, BIS, WDI, bancos centrales, French, Shiller,
Goyal-Welch). Después, dos verificadores adversariales: uno recalculó con código propio las cifras clave de cada
familia y otro revisó cada hallazgo contra una segunda referencia (¿es la referencia la que falla, como DGS10 en el
boceto?). Con esa revisión se descartaron como falsos positivos 15 «cambios de base», los picos de fin de mes de los
tipos a un día, las encuestas y previsiones que se publican durante su periodo y las series escalonadas.
