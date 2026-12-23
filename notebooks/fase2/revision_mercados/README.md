# Revisión externa del Tema 1 · PRUEBA, no es parte del pipeline

> **Esto es una prueba de revisión.** Ni `src/`, ni los tests, ni la CI, ni las tools de los agentes importan nada de
> esta carpeta, y esta carpeta **no escribe nunca** en el corpus (`INGESTA_CORPUS_DIR`) ni en `results/`. Se guarda
> para la memoria del TFM: es el examen de los datos numéricos del Tema 1 antes de darlos por cerrados y subirlos a AWS.

## Qué hay

| Fichero | Qué es |
|---|---|
| `01_boceto_10_variables.ipynb` | Boceto con **10 variables**, una sección por variable. Validó el diseño |
| `02_examen_completo.ipynb` | **El examen completo**: las 508 series (505 de la curada y 3 proyecciones del SEP) y los 1.494 tickers en agregado, en unos 60 minutos de lectura. Solo dibuja: lee `resultados/` y la caché |
| `resultados/` | Las tablas del examen, **sin valores** (recuentos, fechas, días, % y tamaños en desviaciones robustas); se versionan |
| `examen/` | Código de la revisión, solo lectura. El notebook lo importa con `sys.path`; no es un paquete instalable |

Código del examen completo (`examen/`):

| Fichero | Qué hace |
|---|---|
| `universo.py` | Las 508 series con su **familia** (1 FRED con ALFRED · 2 FRED con calendario · 3 zona euro con la RTD · 4 OCDE · 5 otras oficiales · 6 académicas · 7 derivadas · 8 precios), si su licencia es **publicable** y su importancia (las 58 series clave de los agentes y las del backtest primero) |
| `examen_serie.py` | Las medidas genéricas de `generico.py` a escala, con las dos ventanas (historia completa y 2007 → corte): cobertura, huecos, nulos, saltos y picos aislados, retraso, métodos, revisión de la variación (vectorizada) e invariantes del TimeGate con la tool real `get_serie` |
| `familias/fred*.py` | Familias 1, 2 y 7: ALFRED (formulario público), fecha oficial del H.15 y la H.10, revisiones, fuga de valor, cambios de base, derivadas recalculadas (amplía `muestra_eeuu.py`: `lag_fijo` y `cierre_mercado`) |
| `familias/oficiales*.py` | Familias 3, 4 y 5: RTD del BCE (con el relleno del paro de Eurostat), ediciones de la OCDE, Eurostat, BCE, BIS, Banco Mundial (archivo del WDI), bancos centrales y curvas; notas de prensa de `lags.yaml`, ALFRED como segunda referencia |
| `familias/academicas.py`, `familias/precios.py` | Familia 6 (Ken French con su archivo de ediciones, Shiller, Goyal-Welch, OFR) y familia 8 (tickers en agregado con las tablas de metadatos; amplía `precios.py`) |
| `familias/__init__.py` | La interfaz común de las familias (`descargar`, `cargar_muestra`, `referencia`) y las métricas estándar |
| `motivos.py`, `conocidos.py` | Los motivos del semáforo con código y la clase **«ámbar conocido»**: lo ya declarado en L1–L17, en el catálogo o en la lista curada |
| `ejecutar.py` | **El cálculo**: `python -m examen.ejecutar --muestra|--corpus` deja las tablas en `resultados/` |
| `informe.py`, `hallazgos.py`, `cuaderno.py` | La presentación (solo lee), los hallazgos E01…E12 con sus opciones y la plantilla que genera el notebook |

Del boceto siguen `contrato.py`, `datos.py`, `generico.py`, `alfred.py`, `no_eeuu.py`, `muestra_*.py`, `especificos.py`,
`ficha.py`, `graficos.py`, `vista.py`, `precios.py` y `variables.py` (el boceto se sigue ejecutando).

## Resultado de la pasada con la muestra pública (corte 2026-12-18)

**Primera pasada (2026-12-22):** 508 series; en 2007 → corte, 14 rojos, 111 ámbar nuevos, 178 ámbar conocido, 159
verdes y 46 pendientes. 12 hallazgos (E01…E12, `resultados/examen_hallazgos.csv`).

**Decisiones del usuario y arreglos (2026-12-23)** (columna `estado` de los hallazgos; nada de esto lo importa ningún
código del pipeline: los cambios están en `src/ingesta/mercados_series/`, con sus tests en
`tests/ingesta/mercados_series/test_t1_revision_externa.py`):

| Hallazgo | Qué se ha hecho |
|---|---|
| E01, E02 (H.15 y H.10) | La fecha es la primera publicación oficial >= la regla (`visibilidad.ajustar_fecha_oficial`, `config/fechas_oficiales_fed.csv`, que regeneran `excepciones-alfred` y `fechas-oficiales-fed`). DED3, fuera. La capa `h15_diario` de la curada (+7 días) llega ahora al 2006-03-02 |
| E03, E04 | Fuera de la curada: DTWEXBGS, DTWEXAFEGS, TWEXAFEGSMTH, DCPF3M, deriv:DCPF3M-DFF y su alias CPFF. AAA, por vintage de ALFRED |
| E05 | Cota t+27 en el paro de la RTD |
| E07 | El catálogo de los agentes ya dice que el Banco Mundial va por ediciones del WDI |
| E08 | CPIAUCSL con `unidad_por_vintage` (las otras 6 ya las homogeneiza la curada) |
| E10 | Fuera: la corona islandesa, el tipo oficial de Japón del BIS, DGS20 (el 20 años pasa a `ust:PAR.20Y`) y DTB1YR; nota en `oecd:CP.CHN` |
| E11 | NGAS.L e ITPS.L, fuera; las 33 en ámbar, revisadas una a una en `informe_precios_A11.md` |
| E12 | `curada.ERRORES_DATO`: los 6 errores de un día toman el valor del día anterior |
| A8 | USRECD (y su alias USREC), fuera |
| E09 | El Bundesbank vuelve a responder (probado con el código del pipeline); sin cambios hasta decidir |

**Segunda pasada (2026-12-23):** 498 series (495 de la curada y 3 del SEP), 452 examinadas y 46 pendientes. En
2007 → corte: **0 rojos**, 82 ámbar nuevos, 201 ámbar conocido y 169 verdes. En la historia completa quedan 31 rojos,
todos de nulos de años antiguos con la nota de la fuente (pendiente de decisión). Pendientes de decidir: E06 (HICP
subyacente del BCE), las correcciones puntuales de las diarias de FRED, los nulos de la historia completa y los precios
del informe A11. Los cambios del pipeline se aplican en el PC con la pasada definitiva (abajo).

**Tercera pasada (2026-12-23):** 497 series (494 de la curada y 3 del SEP), 452 examinadas y 45 pendientes. **Ningún
rojo en ninguna ventana.** En 2007 → corte: 52 ámbar, 213 ámbar conocido y 187 verdes; sin FUGA_VALOR ni CAMBIO_BASE.
Quedan en ámbar LA_REF_ANTES (31) y PICO_AISLADO (29). Cambios:

| Decisión | Arreglo |
|---|---|
| A3 (b) | Las 55 series de FRED con regla toman de ALFRED la primera versión y las correcciones como filas nuevas (`fuentes.alfred.aplicar_revisiones`); derivadas por versión (`base.diferencia_por_versiones`); la curada no deja una corrección antes del dato |
| A4 | El examen separa el cambio de base (la misma razón en toda la historia) de la revisión integral y lee las escalas de la curada; RRSFS, RSAFS y GDP con `unidad_por_vintage` |
| A9 (C + A) | El HICP subyacente del BCE, fuera (494); `fuentes.bce` avisa si `includeHistory` vuelve sin `VALID_FROM` |
| R8 | Los nulos que la fuente marca con su nota (`'.'`, retiradas, ediciones) no cuentan como motivo |

**Cuarta pasada (2026-12-23, C1 a C4):** 417 series (414 de la curada y 3 del SEP), 379 examinadas y 39 pendientes
(Yahoo y el BoE). **Ningún rojo y ninguna fuga de valor en ninguna ventana.** En 2007 → corte: 291 verdes, 49 ámbar
(LA_REF_ANTES 30: el retraso de carga de ALFRED de 2007-2014 en el H.15, aceptado en A2; PICO_AISLADO 27) y 39 ámbar
conocido (17 series paradas, 17 encuestas y proyecciones que se publican antes de acabar su periodo, 5 tipos oficiales
del BIS sin vintages con que medir la fecha, LONGRATE de Shiller y 2 con huecos).

| Decisión | Arreglo |
|---|---|
| C1 (b) | Fuera 79 revisables sin vintages (BIS, Eurostat, Goyal-Welch, French diario, OFR, Shiller) y 15 alias; `ff:F3M.Mkt-RF` con el archivo oficial de French (21 ediciones): fuga 0 medida |
| C2 (b) | Lo anterior al primer vintage de ALFRED o a la primera edición, visible desde ese vintage (capa 4 de la curada) |
| C3 | El Banco Mundial con la fecha de cada edición del WDI (sin la regla de t+19 meses); un año entra al terminar |
| C4 | EONIA → €STR y DFF → EFFR empalmadas tal cual (sin ajuste de nivel), visibles desde la primera publicación de la serie; LONGRATE fuera (interpolada con el año siguiente antes de 1953) |

Revisión adversarial aplicada (4 defectos: previas de ALFRED con el vintage propio de cada periodo, LONGRATE fuera, el empalme no revela la serie antes de existir, sin fines de semana de DFF). **Coste de C2 para el backtest**: 115 series con datos anteriores a 2006 no se ven hasta después de 2007-03 (VIX desde 2010-11, EUR/USD de FRED desde 2014, subsidios de paro desde 2009...); la lista, en `resultados/examen_c2_visibles_tarde.csv`.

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

Con `INGESTA_CORPUS_DIR=D:/tfm_corpus` y el entorno instalado, desde la raíz del repo:

```bash
# 1. Refresco al corte 2026-12-18. Los pasos 2 y 3 de `refrescar` bajan ALFRED y REGENERAN excepciones-alfred
#    ANTES de construir la base y curar (pasos 17 y 19); el paso 7 baja la RTD del BCE (con el relleno de Eurostat).
python -m ingesta.mercados_series refrescar --corte 2026-12-18 --plan     # revisar los 25 pasos
python -m ingesta.mercados_series refrescar --corte 2026-12-18            # horas; reanudable con --desde <paso>
#    (si algo falla: python -m ingesta.mercados_series refrescar --corte 2026-12-18 --desde <paso>)

# 2. Los pasos del RTD que no van en refrescar (README del tema, «Qué hacer en el PC con el corpus»)
python -m ingesta.mercados_series.seleccion --solo-tablas                 # NUNCA sin --solo-tablas
python -m ingesta.mercados_series catalogo-agentes                        # ya lo hace el paso 25; repetirlo no daña
python -m ingesta.mercados_series.fuentes.bce_rtd_verificacion            # opcional
#    y, cuando se dé por bueno, el corte 2026-12-18 en config/corte.yaml (commit)

# 3. El examen sobre la base curada (reutiliza la caché de referencias si se copia REVISION_CACHE)
cd notebooks/fase2/revision_mercados
set REVISION_CACHE=D:/tfm_corpus/revision_mercados                          # o export en bash
python -m examen.ejecutar --corpus --descargar                            # referencias que falten + examen

# 4. El notebook: público (se sube) y completo (solo local)
python -m examen.cuaderno
jupyter nbconvert --to notebook --execute --inplace 02_examen_completo.ipynb
set REVISION_MODO=completo
jupyter nbconvert --to notebook --execute --output D:/tfm_corpus/revision_mercados/02_examen_completo_LOCAL.ipynb 02_examen_completo.ipynb
```

**Tiempo estimado:** el refresco, 4-6 horas casi desatendidas (ALFRED ~1 h, RTD ~1 h, precios de Yahoo 1-2 h, base y
curado ~1 h); los pasos del RTD, ~15 min; el examen, 1-2 h la primera vez (las referencias que no estén en la caché:
ALFRED y la RTD son lo largo) y ~10 min después; el notebook, 1-2 min.

**Qué cambia del notebook al pasar de la muestra al corpus:**

- Portada y §1: origen `corpus_curada`; los recuentos del semáforo y la frase del veredicto se recalculan solos; los
  **hallazgos** (`hallazgos.py`) están redactados con la muestra: E03, E05, E07 y E11 hay que confirmarlos con la
  curada y retocar el texto si cambian.
- Las 46 pendientes pasan a examinarse (Yahoo, BoE, OFR, HICP subyacente, PIB del Reino Unido): crecen §2, §3 y los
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


**Quinta pasada (2026-12-23, lo que quedaba):** 413 series (410 de la curada y 3 del SEP), 374 examinadas y 39
pendientes (Yahoo y el BoE). Ningún rojo y ninguna fuga de valor. En 2007 → corte: 322 verdes, 51 ámbar conocido y 1
ámbar: un pico de la curva del BCE a 3 meses (2012-05-22) sin causa documentada (indeterminado: no se toca). Picos revisados uno a uno en `examen/picos_revisados.csv` (sin valores). Cierres de mercado
con la fecha de la regla antes de ALFRED (C2-B, 22 series), días del H.15 sin prueba oficial vistos desde ALFRED (644),
precios del A11 aplicados en el curado de precios y el Bund de vuelta como serie propia.
