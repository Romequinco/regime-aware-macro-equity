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

## Resultado de la pasada con la muestra pública (2026-12-22, corte 2026-12-18)

**462 de 508 series examinadas con datos y 46 pendientes del corpus**: las 26 series de Yahoo y una derivada de Yahoo
(no se descargan precios de Yahoo), las 12 curvas del BoE (403, también en `robots.txt`), las 5 de la OFR (403 al
User-Agent del pipeline: declarado en L12, y no se esquiva con otro), el HICP subyacente (E06) y el PIB del Reino
Unido de Eurostat (solo en una descarga archivada del corpus). Semáforo, ventana 2007 → corte:

| Familia | 🔴 rojo | 🟠 ámbar | 🟡 ámbar conocido | 🟢 verde | ⚪ pendiente | total |
|---|---|---|---|---|---|---|
| 1 · FRED con ALFRED | 0 | 17 | 87 | 56 | 0 | 160 |
| 2 · FRED con calendario | 9 | 49 | 2 | 4 | 0 | 64 |
| 3 · Zona euro con la RTD | 0 | 0 | 1 | 3 | 0 | 4 |
| 4 · OCDE (ediciones) | 0 | 1 | 4 | 19 | 0 | 24 |
| 5 · Otras oficiales | 2 | 40 | 54 | 77 | 14 | 187 |
| 6 · Académicas | 0 | 1 | 30 | 0 | 5 | 36 |
| 7 · Derivadas | 3 | 3 | 0 | 0 | 1 | 7 |
| 8 · Precios y Yahoo (series) | 0 | 0 | 0 | 0 | 26 | 26 |
| **total** | **14** | **111** | **178** | **159** | **46** | **508** |

En la historia completa: 61 rojos, 114 ámbar, 193 ámbar conocido, 94 verdes. Tickers: 1.246 verdes, 213 ámbar
conocido, 33 ámbar y 2 rojos.

**12 hallazgos** (E01…E12, en §1 del notebook y en `resultados/examen_hallazgos.csv`). Los más importantes: el H.15 y
la H.10 dan por publicados 9 y 28 días en que la Fed no publicó (cierres de Washington; E01 y E02: usar sus fechas
oficiales, ya descargadas); el dólar amplio de la Fed se sirve con el valor revisado de hoy (E03: ALFRED desde 2019);
y el Data Portal del BCE ya no da `VALID_FROM` y `fuentes.bce` devuelve una tabla vacía sin avisar (E06). Ningún
invariante del TimeGate falla en ninguna serie. Dos verificaciones adversariales recalcularon las cifras clave con
código propio (coinciden salvo 1-4 periodos de definición) y revisaron cada hallazgo contra una segunda referencia.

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
