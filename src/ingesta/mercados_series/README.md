# Tema 1 · Mercados y series numéricas

**Extra:** `ingesta-mercados` · **Agentes:** Portfolio, Equity, Macro, Risk · **Tools:** `get_precios(tk, fecha)`, `get_serie(id, fecha)`
· **Destino:** base de series (no vectorial). Reglas comunes: [`docs/fase2/README.md`](../../../docs/fase2/README.md).

## Alcance

Todo dato **numérico** que consultan los agentes:
- precios del universo de activos;
- curvas de tipos y divisas;
- series macro, con su valor tal como se conocía en cada fecha (vintages);
- tipo libre de riesgo, carteras de referencia (baselines) y costes de transacción.

El tutor pidió **la mayor cantidad de activos básicos** a nivel mundial. Los fondos de inversión (y los fondos de fondos)
hay que evaluarlos y justificar si entran o no.

Notebooks del tema (`notebooks/fase2/mercados_series/`):
[`01_resumen_sonda.ipynb`](../../../notebooks/fase2/mercados_series/01_resumen_sonda.ipynb) resume la sonda
(bloques 1–9; los recorridos por bloque quedan en la etiqueta git `sonda-tema1`); los de la descarga completa son
`02_inventario`, `03_seleccion_eda`, `04_preprocesado` y `05_resultado`. La revisión externa está aparte, en
`notebooks/fase2/revision_mercados/`.
[`06_catalogo.ipynb`](../../../notebooks/fase2/mercados_series/06_catalogo.ipynb) explica el catálogo para los agentes
y las tools que lo usan (sin valores). Los `03` a `06` son una **foto del 2026-11-30** (506 series y 1.494 tickers),
anterior a la revisión externa: las cifras vigentes son las de este README.

## Cómo usarlo

Datos en `<corpus>/mercados_series/`, con [copia privada en S3](#copia-en-s3) (`INGESTA_CORPUS_DIR`, en el PC `D:/tfm_corpus`; sin la variable, `<repo>/corpus`, ignorado por git); con
`python -m pip install -e ".[dev,ingesta-mercados]" -c constraints.txt` (ver el [README raíz](../../../README.md#instalación)):

```bash
# 1. Descargas (reanudables; cada fuente con robots.txt y ritmo por host)
python -m ingesta.mercados_series descargar-alfred            # vintages de ALFRED (tandas de 8 min)
python -m ingesta.mercados_series descargar-fred-vivo
python -m ingesta.mercados_series descargar-bce     # ídem: eurostat, bis, imf, worldbank, oecd, philly, bancos, curvas, cripto
python -m ingesta.mercados_series descargar-bce-rtd # Real-Time Database del BCE (PIB, HICP y paro de la zona euro por vintage; reanudable)
python -m ingesta.mercados_series.fuentes.academicos --descargar   # French, Shiller, Goyal-Welch, OFR, JST
python -m ingesta.mercados_series descargar-precios --nivel nucleo         # 92 tickers del universo
python -m ingesta.mercados_series descargar-precios --nivel ampliado   # lista: <corpus>/mercados_series/logs/tickers_ampliado.csv (fuera del repo; otra con --fichero)
python -m ingesta.mercados_series.proveedores.yahoo posproceso              # cobertura y calidad del ampliado
# 2. Base de series (une todas las fuentes; --desde-cero si cambian reglas de fechas, con respaldo)
python -m ingesta.mercados_series construir-base --sin-red [--desde-cero --respaldo respaldo_X.parquet]
python -m ingesta.mercados_series resumen
```

**Refresco con una sola orden (saneado P07, 2026-11-21).** El corte vive en `config/corte.yaml` (`corte.py`; la
variable `T1_CORTE` lo sobrescribe). `refrescar` encadena descargas, base, curado y derivados (cartera, sesgo de supervivencia y catálogo para los
agentes) con el corte pedido, deja un log
por paso en `<corpus>/mercados_series/logs/refrescar/` y una fila por paso en `logs/refrescar_estado.csv`. La lista
curada queda **congelada** salvo con `--reseleccionar`, y entonces la orden se para si la lista cambia (G6). Es larga
(horas): mejor lanzarla en segundo plano y sin cambiar de rama mientras corre.

```bash
python -m ingesta.mercados_series refrescar --corte 2026-12-11 --plan        # enseña los 28 pasos sin hacer nada
python -m ingesta.mercados_series refrescar --corte 2026-12-11               # descargas + base + curado
python -m ingesta.mercados_series refrescar --corte 2026-12-11 --desde curar # reanudar desde un paso
python -m ingesta.mercados_series curar --corte 2026-11-20                   # solo una pieza, con otro corte
```

Para la actualización de cada mes se usa la orden completa, que incluye esto y cambia sola `config/corte.yaml`:
[Actualización mensual](#actualización-mensual). `refrescar` sirve para rehacer una parte.

Las tablas `seleccion_series.csv`, `seleccion_precios.csv` y `seleccion_resumen.csv` se rehacen desde la lista curada
vigente, **sin reescribirla**, con `python -m ingesta.mercados_series.seleccion --solo-tablas`
(`test_seleccion_tablas.py` falla si se desfasan). Sin `--solo-tablas`, `seleccion` reescribe `lista_curada.yaml` desde
cero y borra las decisiones del saneado: solo dentro de `refrescar --reseleccionar`.

**Lo que se pierde si nadie lo descarga cada mes (saneado P14):** las ediciones mensuales de Ken French, Shiller,
Goyal-Welch y OFR (cada fuente reescribe su fichero) y el FRED vivo. La [actualización mensual](#actualización-mensual) ya
lo baja; si un mes no se hace, basta con esto:

```bash
python -m ingesta.mercados_series refrescar --mensual   # = descargar-fred-vivo + académicas --archivar
```

```python
from ingesta.mercados_series.tools import get_precios, get_proyeccion, get_serie

r = get_serie("DGS10", "2020-03-16")                 # alias o id canónico ('fred:DGS10')
r.datos      # fecha_referencia, valor, fecha_publicacion, vintage, metodo_publicacion, nota
r.avisos     # huecos, fechas por regla, re-estimadas...
p = get_precios(["SPY", "SAP.DE"], "2020-03-16", ajuste="total", divisa="USD")
p.datos      # sesiones visibles a las 16:30 NY, ajuste reconstruido con lo conocido en la fecha y FX del BCE visible
```

Las dos tools devuelven solo lo visible a las 16:30 America/New_York del día pedido: nada con `fecha_publicacion`
posterior, ni sesiones sin cerrar (cierre local + 30 min), ni splits o dividendos futuros en el ajuste.

**Base de trabajo y base curada (paso 4).** `get_serie`, `get_precios` y `resolver_id` llevan `base=`; **desde el
saneado (P01, 2026-11-21) el defecto es la curada** (`tools.BASE_DEFECTO`). Las dos bases usan el
mismo TimeGate y el mismo truncado; solo cambia de dónde se lee (`almacen.ruta_series(curada=...)`,
`ruta_precios(..., curada=...)`):

| `base` | Lee | Cuándo usarla |
|---|---|---|
| `'curada'` (por defecto, o `None`) | `series/base_curada.parquet`, `precios_curados/<proveedor>/` | **Los agentes y el backtest** |
| `'trabajo'` (hay que pedirla) | `series/base_series.parquet`, `precios/<proveedor>/` | Auditar, depurar y construir: no lleva las fechas prudentes del curado ni el corte |
| una tabla en memoria | la tabla tal cual | Tests y recortes (como antes) |

En la base curada:
- **Alias:** un id que es alias en `series/alias.parquet` (también después de resolver el alias de la Fase 1) sirve
  su canónico con el aviso «alias de X: se sirve el canónico».
- **Proyecciones** (las 3 del SEP; el WEO salió de la curada en el saneado, P16): no salen por `get_serie`, que lanza `KeyError` y remite a
  `get_proyeccion(id, fecha)`. Esa tool lee `series/proyecciones.parquet` con el mismo TimeGate (la última edición
  visible por año proyectado, con `horizonte` y `edicion`). En la base de trabajo, las proyecciones siguen saliendo
  por `get_serie` como hasta ahora.
- **Avisos de la curación:** las notas con «fecha no medible», «tramo conservador» o «escala corregida»
  (`tools.NOTAS_CURADA`) pasan a `avisos`, uno por tipo. En precios, las aperturas de relleno que la curación deja
  a nulo también se avisan.
- **Datos atrasados:** `get_precios` avisa «última sesión AAAA-MM-DD: datos atrasados (refresco pendiente o sin
  cotización)» si la última sesión visible queda más de `tools.MAX_DIAS_HABILES_ATRASO` (10) días hábiles antes de la
  fecha (p. ej., un ticker que dejó de cotizar). `get_serie` avisa igual en las series diarias y semanales, con un umbral que es el mayor entre 10 días
  hábiles y 3 veces su ritmo de publicación (una diaria que se publica una vez al mes, como los factores diarios de
  Ken French, no avisa por eso). Desde el saneado (P10, 2026-11-21) también las mensuales, trimestrales y anuales:
  avisan si desde su última fecha de referencia ha pasado más que su retraso mediano + 2 periodos + 10 días (salvo
  las que se retrasan por diseño, `tools.SIN_AVISO_ATRASO`), y una serie con estado `retirada` lo dice siempre.
- **Otros avisos del saneado (solo en la curada):** el % de periodos vacíos de la ventana pedida si pasa del 1 %
  (P19); «historia previa de X» o «su historia anterior está en Y» (`completa_a` de la lista curada: P09, P22, P24);
  la zona euro con composición fija retropolada (EA20, EA21, XM, EMU, I10...: P20); la `nota` de la lista curada
  (P21, P22); y los meses no publicados rellenados (octubre de 2025, P29).
- **FX:** el de `divisa='USD'` sale de la base curada.

**Cripto (Coinbase).** Los tickers llevan el prefijo `cb:` (`cb:BTC-USD`, `cb:ETH-USD`) y se piden con
`proveedor='coinbase'`: `get_precios("cb:BTC-USD", fecha, proveedor="coinbase")`. Vela diaria UTC, visible en D+1
(mercado `CRYPTO`), en USD. Con el proveedor por defecto (`yahoo`) no hay filas y el aviso lo recuerda.

```python
r = get_serie("fred:DGS10", "2020-03-16")                    # curada (defecto)
p = get_precios("SPY", "2020-03-16")
t = get_serie("fred:DGS10", "2020-03-16", base="trabajo")    # la de trabajo, solo para auditar
w = get_proyeccion("fred:UNRATEMD", "2020-03-16")             # SEP; solo de la base curada
```

## Limitaciones del dataset (todas en un sitio)

Foto del 2026-12-26 (tras la [revisión externa](#revisión-externa-2026-12-23)) con el corte 2026-11-13: 410 series
en la curada, 3 proyecciones del SEP y 1.488 tickers curados (1.901 fichas en el catálogo). Es la tabla que cita la memoria del TFM; el detalle de cada una está en la
sección que se enlaza, en [`registro_descarga.md`](../../../docs/fase2/mercados_series/registro_descarga.md) y en
[`registro_saneado.md`](../../../docs/fase2/mercados_series/registro_saneado.md). Ninguna tiene arreglo gratis y
legal hoy; las que dependen de una decisión posterior lo dicen.

| # | Limitación | Qué supone | Medida | Dónde lo ve el agente |
|---|---|---|---|---|
| L1 | **Precios solo de Yahoo** (F3; sin EODHD, Tiingo ni WRDS) | Términos de uso personal y `robots.txt` restrictivo: los datos solo están en el PC y en el bucket privado del equipo. As-traded reconstruido (se deshace el ajuste por split de yfinance) | Todos los tickers menos los 2 de Coinbase | `licencia` del catálogo |
| L2 | **Sesgo de supervivencia del S&P 500**: resuelto dentro del índice desde el 2026-12-27 con el [S&P 500 histórico](#sp-500-histórico) | Hay precio de casi todos los miembros de cada fecha. Fuera del S&P 500 sigue el sesgo, y elegir acciones sabiendo cómo acabaron también lo crea | Cobertura del 99,98 % de los días-miembro (con Yahoo, 67,4 %); usar los miembros de hoy infla la rentabilidad 7,3 p. p./año (`tablas/sp500_sesgo_supervivencia.csv`, P05; la medida anterior, 5,6, en `…_yahoo.csv`) | Aviso «FUENTE DE RESERVA» si faltan las tablas |
| L3 | **La composición del S&P 500 une dos ficheros de fja05680** | El autor retiró el antiguo en diciembre de 2026 y rehízo la historia con otros tickers. Hasta el 2026-08-18 vale el antiguo (commit fijo, sha256 comprobado): lo publicado no cambia. Después, el nuevo, que se baja en cada pasada | Si los dos no coinciden en el empalme, o la fuente retrocede, la descarga falla y no cambia nada | — |
| L4 | **Fuera de EE. UU., solo la composición de hoy** de 10 índices (sin Nikkei 225 ni Ibovespa) | Sesgo de supervivencia total en las acciones no estadounidenses | 633 acciones; la pertenencia solo cuenta desde la foto (2026-10-13) | `buscar_series` no las da por «componente del …» antes de esa fecha |
| L5 | **UCITS con la historia recortada** | Las réplicas europeas empiezan tarde | 45 UCITS: empiezan entre 2008 y 2019 (mediana, 2014); a 16 les falta historia desde su lanzamiento | `avisos` («historia recortada») |
| L6 | **USD antes de 1999** | Sin fixing del BCE: los precios en otra divisa no se convierten | Esas sesiones salen `NaN` con aviso; el índice amplio del dólar empieza en 2006 | Aviso de `get_precios` |
| L7 | **Sin OAS de crédito de ICE BofA** | FRED solo sirve 3 años (desde 2023-10-10): las 8 series salieron de la curada el 2026-11-30 por incompletas | Crédito: `deriv:DBAA-DGS10`, `deriv:DBAA-DAAA` (grado de inversión, desde 1986) y los ETF `HYG` y `JNK` (high yield, desde 2007) y `LQD` (grado de inversión, desde 2002) | — |
| L8 | **Sin HICP subyacente de la zona euro** (fuera de la curada desde el 2026-12-23) | Solo existía desde 2026, sin historia previa, y el Data Portal del BCE ya no devuelve `VALID_FROM` con `includeHistory` (dejaría de actualizarse sin avisar). El RTD del BCE no la tiene: su `P_C_XEFUN` excluye energía y alimentos NO elaborados, otro concepto | Inflación de fondo de EE. UU. (CPILFESL, PCEPILFE...) sí; de la zona euro, solo la general (`ecbrtd:M.S0.N.P_C_OV.A`) | — |
| L9 | **Lo anterior a ALFRED o a la primera edición se ve tarde** | Desde la revisión externa (C1, C2) no queda ninguna serie revisable servida con el valor de hoy: las que no tenían versiones salieron (French diario, Shiller, Goyal-Welch, OFR, Eurostat y BIS) y lo anterior al primer vintage se ve desde ese vintage. Excepción declarada: 22 cierres de mercado que casi no se corrigen (C2-B) conservan la fecha de la regla con el valor del primer vintage | 91 series con datos antes de 2006 no se ven hasta después de 2007-03 (`c2_visibles_tarde.csv` de la revisión) | Aviso de `get_serie` |
| L10 | **Fechas por regla, no medidas** | La fecha de publicación es conservadora (casi siempre retrasa) | `lag_fijo` 0,89 % de las filas, «fecha no medible» 7,66 %, tramo conservador 3,13 %; `disponible_utc` vacío (solo se sabe el día) en el 11,13 % | Avisos de `get_serie`; `retraso_tipico_dias` del catálogo es un valor fijo, orientativo |
| L11 | **Horas de hoy aplicadas hacia atrás** | Una publicación antigua pudo salir a otra hora | 30 mercados con `verificado: false` (ver «Deudas pendientes») | — |
| L12 | **Fuentes bloqueadas** | www.imf.org (403: 34 ediciones del WEO) y BoE IADB (`robots.txt`; las curvas del BoE dan 403 desde la sesión de la revisión). El Bund ya no es una de ellas: sale de la API oficial del Bundesbank con su cabecera `Accept` (con `?format=csv` pide un control antirrobots, que no se salta); el Banco de Australia da 403 desde el 2026-12-28: su tipo oficial sigue con el fichero completo del BIS (`data.bis.org`, que también cubre los tipos oficiales si la API del BIS cae) y su bono diario queda congelado, con la media mensual `fred:IRLTLT01AUM156N` como serie aparte; el `robots.txt` del Banco de Canadá también da 403, pero su API pública Valet se usa como única excepción autorizada (`comun.http.API_CON_ROBOTS_403`); sdmx.oecd.org da 403 a las referencias del examen y la OFR salió de la curada; el BCE ya no da la fecha de cada versión en sus 4 series con historial (HICP, paro y PIB): sigue el último historial archivado y lo nuevo se ve desde su descarga | — | `avisos` de las series afectadas |
| L13 | **Cobertura fuera de EE. UU.** | Volatilidad, valoración, factores, condiciones financieras y vivienda solo de EE. UU.; sin VSTOXX, sin el CISS del BCE y sin actividad «dura» de China (solo el CLI de la OCDE); emergentes, 3 series anuales. La macro de la zona euro con vintages reales se limita a PIB, HICP general y paro (RTD del BCE, desde 2001); de Alemania, Francia, Italia y Reino Unido, el PIB anual del Banco Mundial, el paro y el IPC de la OCDE (el IPC de Francia e Italia acaba en diciembre de 2025 y el de Japón, en abril de 2022) | La mayoría de las 410 series son de EE. UU. | — |
| L14 | **Volumen provisional** de la última sesión descargada | El volumen puede cambiar al día siguiente | 408 velas descargadas el mismo día | — |
| L15 | **Metadatos con la foto de hoy** | Nombres de hoy, no los de cada fecha, en empresas (SEC), índices y ETF («Invesco QQQ» en 2005), y avisos calculados con toda la historia («historia recortada», «serie sospechosa», «huecos largos», «correlación baja» de los UCITS) | 641 de 1.274 acciones con nombre de la SEC | `nombre` y `avisos` de `buscar_series` |
| L16 | **Búsqueda solo por palabras** | Sin semántica: los sinónimos se mantienen a mano en el YAML | — | Los embeddings llegarán con el RAG |
| L17 | **D10 abierta** (elegibilidad punto en el tiempo) | Ningún ticker sale por fecha de inicio ni volumen | Se fija en la Fase 4 | — |

## Catálogo para los agentes

Para que un agente sepa **qué hay** antes de pedir un dato: [`catalogo_agentes`](catalogo_agentes.py) deja una
fila por serie que queda en la base curada (`tipo='serie'`), por proyección del SEP (`tipo='proyeccion'`,
se piden con `get_proyeccion`) y por ticker de `precios_curados` (`tipo='precio'`, con `get_precios`).
**Solo metadatos y fechas**, ningún valor:

- `id`, `tipo`, `alias` (ids que resuelven a este: tabla de alias de la curada y alias de la Fase 1), `tambien_como`
  (el mismo instrumento con la otra tool: `yf:^GSPC` en `get_serie` ↔ `^GSPC` en `get_precios`; la búsqueda solo
  devuelve el mejor colocado de los dos, con el otro anotado), `nombre` y
  `descripcion` (1–2 frases en castellano sencillo: qué mide, unidad y para qué sirve);
- `tema` (vocabulario cerrado: `catalogo_agentes.temas()`) y `subtema`, `zona` (US, EA, EU, GB, JP, CN, DE, WLD,
  EM...), `frecuencia`, `unidad`, `divisa`, `fuente`, `clase` (solo precios: accion, etf, indice, futuro...);
- `desde` (primera referencia o sesión), `desde_inicial` y `desde_completo_en` (si la historia se amplió hacia
  atrás después de la primera publicación: la primera referencia que ya se veía entonces y cuándo se publicó
  `desde`), `primera_publicacion` (mínima `fecha_publicacion`: la usa el TimeGate de la búsqueda) y
  `retraso_tipico_dias` (series: mediana del retraso de un dato nuevo, publicado en vivo, en los 5 años antes del
  corte; precios: 0 o 1 según el mercado; es un metadato fijo y orientativo, no se recalcula a la fecha);
- `agentes` (`|`), `avisos` (limitaciones de la lista curada, del catálogo y del curado de precios; los que solo se
  saben desde una fecha llevan « [visible desde AAAA-MM-DD]»: la retirada de una serie, la serie o el ticker que
  nombran si aún no existía, una nota con una fecha posterior), `licencia`, `palabras_clave`, `rol`,
  `descripcion_manual` e `indices` (tramos `<índice>@<desde>@<hasta>` en que el ticker era componente de un índice,
  tal como se sabía: S&P 500 punto en el tiempo; los otros 10 índices, solo desde su foto del 2026-10-13).

Todo sale de la curada, del manifiesto, de los YAML del tema y de sus tablas. Lo único escrito a mano está en
[`config/catalogo_agentes.yaml`](config/catalogo_agentes.yaml): reglas que asignan tema, zona y agentes (por
grupo, fuente, patrón de id, bucket o mercado; revisables), sinónimos de la búsqueda y las descripciones
repasadas a mano de las series clave y de 5 precios (VIX, DGS10, DGS2, pendientes de la curva, FEDFUNDS, IPC y PCE,
paro, NFCI, S&P 500, EURUSD del BCE, HICP, tipos del BCE...). El resto lleva una
plantilla. Agentes: macro (tipos, inflación, actividad, empleo, monetario, sector exterior...), risk (volatilidad,
crédito, condiciones financieras, curva), equity (renta variable, factores, valoración y acciones), portfolio
(ETF, índices, divisas, tipos cortos, renta fija) y cio (estrés, recesión, pendiente de la curva, proyecciones de
la Fed y las series clave).

```bash
python -m ingesta.mercados_series catalogo-agentes   # lee el corpus (solo lectura); escribe los dos CSV
```

Escribe, de forma atómica, `results/ingesta/mercados_series/tablas/catalogo_agentes.csv` y
`catalogo_agentes_resumen.csv` (recuentos por tipo, tema, agente y zona). Hay que regenerarlo tras cambiar la
curada, la lista curada o el YAML; `test_catalogo_agentes.py` falla si el CSV no está al día (con el corpus).

```python
from ingesta.mercados_series.catalogo_agentes import buscar_series

buscar_series("inflación eurozona", "2026-11-13")          # ecbrtd:M.S0.N.P_C_OV.A primero, wb:EMU.FP.CPI...
buscar_series("bono 10 años", "2024-06-28", limite=3)       # fred:DGS10 primero
buscar_series(None, "2024-06-28", agente="risk", tema="volatilidad")   # sin texto: filtra y ordena por id
```

`buscar_series(texto, fecha, *, tema, zona, agente, tipo, limite)` lee el CSV del repo (cacheado): **no necesita el
corpus ni la red**. Es determinista: normaliza (minúsculas, sin acentos, singular simple), expande los sinónimos
del YAML y pondera id o alias exacto > nombre > palabras clave > descripción > tema; ordena por `puntuacion` y
luego por `id`; `limite` entre 1 y 50. La `fecha` es obligatoria (`timegate.fecha_decision`) y hace de
**TimeGate**: no salen las filas cuya `primera_publicacion` es posterior, para no revelar que una serie existirá.
El TimeGate alcanza también a los metadatos: los
`avisos` con etiqueta solo salen (sin ella) desde su fecha y `desde` es `desde_inicial` mientras la historia ampliada
no se había publicado. Lo mismo con la pertenencia a un índice: «componente del S&P 500» solo puntúa si el ticker
era miembro, y se sabía, en `fecha` (antes del 2026-11-30 iba en `palabras_clave` para todo el que lo había sido
alguna vez, y en 2001 el top-50 traía 18 futuros miembros). Huecos que el catálogo no puede tapar: no hay HICP
subyacente de la zona euro (L8) ni OAS de ICE BofA (L7; para el crédito, `HYG`, `JNK` o `deriv:DBAA-DGS10`).

Nombres de las acciones: los de EE. UU. salen de la lista pública de la SEC (`company_tickers.json`, guardada en
`crudo/sec/` del corpus; es la foto de hoy, así que el nombre es el actual), los de otros índices de la foto de su
índice (`constituyentes/`) y unos pocos de `nombres_a_mano` del YAML; la que no está en ninguna se llama por su ticker
(«Acción X»). La búsqueda es por palabras, sin semántica, y los sinónimos hay que mantenerlos en el YAML.

## Contrato (bloque 1)

**Hora de decisión:** 16:30 America/New_York (con cambio de hora) de cada día natural. Un cierre de
mercado es visible a su hora local de cierre + 30 min ([`config/mercados.yaml`](config/mercados.yaml));
una publicación, a su hora declarada ([`config/publicaciones.yaml`](config/publicaciones.yaml)).

**Regla del TimeGate:** `fecha_publicacion` = primera fecha de decisión cuyo momento (16:30 NY) es
posterior o igual al instante en que el dato es público (`disponible_utc`, se guarda para auditar). Las
tools solo devuelven filas con `fecha_publicacion <= fecha`. La base solo crece: lo que se sabía en una
fecha no cambia al añadir datos publicados después (truncado). En el almacén, ni una serie ni una vela ya
guardadas se pueden cambiar (una corrección tardía heredaría la fecha antigua y se vería hacia atrás),
salvo con `permitir_perdidas` / `permitir_correcciones` para errores propios. El truncado alcanza también
a los mensajes: sin nada publicado hasta `fecha`, las tools responden igual que si el id no existiera
(sin revelar si existirá ni cuándo). La `fecha` es un día natural: `date`, `Timestamp` a medianoche o
texto ISO `AAAA-MM-DD` (se rechazan `02/01/2024`, `today`, enteros y horas distintas de 00:00).

**Series** (tabla larga; una fila = un valor tal como se publicó; clave `(serie, fecha_referencia, vintage)`):

| columna | tipo | significado |
|---|---|---|
| `serie` | str | id canónico con prefijo de fuente (`fred:DGS10`, `ecb:EXR.D.USD.EUR`); alias opcionales |
| `fecha_referencia` | fecha | periodo: día 1 del mes o trimestre, o la sesión |
| `fecha_publicacion` | fecha | primera fecha de decisión en que es visible |
| `disponible_utc` | instante UTC | cuándo se hizo público (nulo si solo se conoce el día) |
| `vintage` | str | `AAAA-MM-DD` (ALFRED), `AAAA-MM` (edición) o `unico` |
| `valor` | float | nulo solo con `nota` (hueco permanente) |
| `unidad`, `divisa`, `fuente` | str | divisa ISO o nula si no es monetaria |
| `metodo_publicacion` | str | `vintage_exacto`, `calendario`, `lag_fijo`, `cierre_mercado`, `derivada`, `fichero` |
| `nota` | str | incidencias (hueco, retraso) |

Consulta as-of: por cada `fecha_referencia`, la fila con mayor `fecha_publicacion <= fecha` (empate:
mayor `vintage`). Nada se publica antes de su periodo (`fecha_publicacion >= fecha_referencia`; el contrato
no admite previsiones). Una serie derivada lleva la mayor `fecha_publicacion` de sus componentes
(`contrato.fecha_publicacion_derivada`; los extractores la usarán). Regla para los extractores: una serie
revisable (`revisable: true` en `config/publicaciones.yaml`) se carga con sus vintages (ALFRED), nunca con el
histórico de hoy y vintage `unico`, que pondría el valor revisado con la fecha de la primera publicación.
Desde el bloque 3 las revisables de FRED van con sus vintages exactos de ALFRED y las académicas (French, Shiller,
Goyal-Welch) con un vintage por edición (`AAAA-MM`); solo quedan con vintage `unico` y la nota obligatoria
(`catalogo.NOTAS_REVISABLE`, lo comprueba `catalogo.validar_contra_catalogo`) la OFR FSI y JST, que no tienen
historia de ediciones.

**Precios** (as-traded, sin ajustar; clave `(ticker, sesion)`):

| columna | tipo | significado |
|---|---|---|
| `ticker`, `sesion`, `mercado` | str, fecha, str | `mercado` = clave de `config/mercados.yaml` |
| `open`, `high`, `low`, `close`, `volume` | float | OHLCV crudo |
| `dividendo` | float | por acción, en divisa de cotización, en la fecha ex (0 sin evento) |
| `split` | float | ratio nuevo/antiguo (1.0 sin evento) |
| `divisa` | str | de cotización; subunidades `GBp`, `ZAc`, `ILA` |
| `fecha_publicacion`, `disponible_utc` | fecha, instante UTC | cierre local + 30 min |
| `fuente`, `descargado` | str, instante UTC | velas incompletas descartadas |

Nunca se guardan columnas con «adj». El ajuste (splits y dividendos, método multiplicativo de Yahoo)
se reconstruye a la fecha de decisión con solo los eventos visibles en ella. Yahoo no da precios
as-traded ni con `auto_adjust=False`: OHLC y dividendos vienen divididos por los splits posteriores conocidos
al descargar (y el volumen multiplicado). El extractor los pasa a as-traded con `timegate.des_ajustar_yahoo`
(ida y vuelta probada contra `sinteticos.vista_yahoo_hoy`, con contrasplit, split 3:2 y split + dividendo el
mismo día), descarta las velas incompletas (`contrato.descartar_velas_incompletas`) y valida: la vela debe
ser visible después del cierre de su mercado + 30 min. La divisa original se guarda; la conversión a USD se
hace al leer con el FX de referencia del BCE visible en la fecha (en series mensuales o trimestrales, el del
fin del periodo). Cobertura del BCE: desde 1999-01-04 y unas 30 divisas (el TWD solo hasta el 2020-10-30). Saneado
P03 (2026-11-21): donde el BCE no publica, el FX secundario de la Fed H.10 en FRED (`fred:DEXTAUS` para el TWD y
`fred:DEXCHUS` para el CNY, en unidades por USD y con su `fecha_publicacion`), y un tope de antigüedad (5 días
hábiles el BCE, 10 la Fed, que publica cada semana): con un fixing más viejo la conversión sale `NaN` con aviso,
nunca con un fixing caducado. Fuera de esa cobertura, `NaN` y un aviso. Subunidades: `GBp`/`GBX`, `ZAc`, `ILA` y
`USX` (centavos de dólar de los futuros agrícolas, P04).

Calendario `us_federal`: festivos federales más los cierres extraordinarios de `publicaciones.yaml`
(lutos nacionales, Nochebuenas por orden ejecutiva, huracanes); conservador. Las fichas de fuente que cita
`publicaciones.yaml` (`fred_alfred`, `ecb_exr`) se escribirán con los extractores.

Módulos: [`contrato`](contrato.py) (columnas, validadores), [`visibilidad`](visibilidad.py) (cierres y
publicaciones), [`timegate`](timegate.py) (`as_of_series`, `ajustar_a_fecha`), [`divisas`](divisas.py),
[`almacen`](almacen.py) (parquet), [`tools`](tools.py) (`get_serie`, `get_precios`),
[`saneado_precios`](saneado_precios.py) (reglas del saneado de los precios curados) y
[`sinteticos`](sinteticos.py) (datos sin red).

**Saneado de los precios (2026-11-21, agente A).** Lo aplica `curar-precios` (`curada_precios`, con las reglas y el
TimeGate en el docstring de `saneado_precios`): fuera de la curada los 112 tickers reutilizados del S&P 500 (P02) y
los que tienen algún hueco de calendario de más de 5 sesiones (P28; salvo ^SKEW, BZ=F, ZC=F, ZN=F y ZW=F, que se
quedan por decisión del usuario con aviso `hueco_largo`: `saneado_precios.EXCEPCIONES_HUECO`); los huecos de hasta 5
sesiones se rellenan con
la última vela (aviso `relleno_ffill`); los saltos de más del 50 % sin split se clasifican en pico aislado
(corregido con el cierre anterior), cambio de nivel con razón de split limpio (factor en `split`) o movimiento real
(se mantiene; los 4 casos revisados a mano por el usuario como reales están en `saneado_precios.SALTOS_REALES`), con
registro sin valores en `tablas/precios_curados_saltos.csv` (P11); ^W5000 pasa al cierre y el
calendario de la NYSE (P21). El almacén tolera revisiones OHLC aisladas de Yahoo (hasta 3 sesiones por ticker: se
conserva lo guardado y se apunta, P06). La lista curada se marca con `python -m
ingesta.mercados_series.saneado_precios marcar-lista` (solo las entradas de precios que cambian).

**Splits que Yahoo da y no aplica.** A veces Yahoo apunta un split o una escisión y no ajusta sus precios anteriores; al
deshacer un ajuste que no existe, cambiaría toda la historia y el almacén rechaza el valor. `sin_ajuste_fantasma`
([`proveedores/yahoo.py`](proveedores/yahoo.py)) lo corrige solo si, al quitar ese evento, todo lo guardado coincide. Si
la sesión ya estaba guardada sin split, el evento se ignora (`IB01.L`, 2021-07-26). Si es posterior a lo guardado, tiene
que estar confirmado con su fuente en [`config/eventos_confirmados.yaml`](config/eventos_confirmados.yaml) (`IP`,
escisión de DS Smith, 2026-12-07); si no, el valor no avanza y sale en el informe de la pasada. También quita el redondeo
que deja un factor con decimales (`000120.KS`, 1,057157 el 2026-12-17: diferencias de 0,3 millonésimas).

## Catálogo de series (bloque 2)

[`config/catalogo_series.yaml`](config/catalogo_series.yaml) es la única fuente de verdad de las series del
tema: una entrada por serie (id canónico con prefijo de fuente, alias de la Fase 1, unidad y divisa exactas,
método de publicación, licencia, estado, duplicados y sucesores). [`catalogo`](catalogo.py) la valida y
`visibilidad.cargar_publicaciones` fusiona su parte de publicación con
[`config/publicaciones.yaml`](config/publicaciones.yaml) con las mismas reglas (un id o alias en los dos
ficheros es un error). Los retrasos de `lag_fijo` y `fichero` salen de [`config/lags.yaml`](config/lags.yaml):
copia congelada de `LAG_PUBLICACION` (ADR-003) convertida a «desde el fin del periodo» más las series no
diarias que la Fase 1 no cubría. Estados: `activa`, `retirada`, `capada` (OAS de ICE BofA: FRED y ALFRED solo
conservan desde 2023-10-10), `excluida_ajustada` (ETF de yfinance con `auto_adjust=True`: a `get_precios`),
`pendiente_alfred` y `duplicada`. Las series revisables cargadas con el último vintage llevan una nota
obligatoria y `get_serie` avisa de la posible fuga de revisiones: las de FRED, `catalogo.NOTA_REVISABLE`
(«ALFRED en el bloque 3»); las académicas y la OFR, que no están en ALFRED, `catalogo.NOTA_REVISABLE_EDICION`
(archivo propio de ediciones desde el 2026-10-12). Los tipos de cambio (DEX*) llevan `divisa: null`: son
cotizaciones, no importes convertibles. Por el mismo motivo, `get_serie(divisa='USD')` tampoco convierte las
cotizaciones del BCE (`ecb:EXR.D.<X>.EUR`, que sí llevan divisa X): las devuelve tal cual y con aviso. `publicado_desde` marca los índices construidos hacia atrás (NFCI y
subíndices, STLFSI4, regla de Sahm): sus filas anteriores llevan `catalogo.NOTA_RECONSTRUIDA` y `get_serie`
avisa.

Horas de publicación medidas ([`sonda_horas`](sonda_horas.py), solo fechas en
`results/ingesta/mercados_series/tablas/sondas_horas_bloque2.csv`): H.15 publica el dato de D el hábil siguiente
a las 16:15 NY; H.10, el lunes siguiente (martes si es festivo) a las 16:15; Moody's (DBAA, DAAA), el hábil
siguiente hacia las 11:30; los diferenciales que FRED calcula con la curva del Tesoro (T10Y2Y, T10YIE...), el
mismo día a las 17:03 (decisión de D+1), y los que dependen de un dato de D+1 (BAA10Y, T10YFF, CPFF), en D+1 a
las 17:03 (decisión de D+2). Metadatos de FRED: `results/ingesta/mercados_series/tablas/metadatos_fred_bloque2.csv`.

Términos de FRED: los datos no se redistribuyen (PC y bucket privado del equipo). *This product uses the FRED® API but
is not endorsed or certified by the Federal Reserve Bank of St. Louis.* ICE, S&P, Moody's y Cboe conservan el
copyright de sus series (campo `licencia` del catálogo).

## Base de series (bloque 2)

**Cómo se construye.** `python -m ingesta.mercados_series construir-base [--sin-red] [--desde-cero] [--reemplazar]
[--purgar] [--sin-escribir]` llama a
[`base.construir_base`](base.py): carga los cuatro cargadores (bloque 3: `alfred`, `fred` vivo, `academicos` y
`fase1`), une, valida y escribe
`<corpus>/mercados_series/series/base_series.parquet` (D:/tfm_corpus en esta máquina; fuera del repositorio)
con `almacen.escribir_series`, y deja la cobertura por serie (solo metadatos) en
`results/ingesta/mercados_series/tablas/cobertura_series.csv`. `--sin-red` usa solo los crudos ya archivados
y `data/raw` (unos 7 minutos con las 161 series de ALFRED); una fuente oficial sin crudos en el corpus (`bce`,
`eurostat`, `curvas`, los parquet del bloque 4 o un banco central) se omite con aviso y no para la construcción; sin él, FRED baja lo que no tenga hoy en caché, ALFRED
las series sin descarga completa y los académicos la edición del día. `--desde-cero` copia antes la base guardada a
`series/respaldo_bloque2.parquet` (si ya existe, se conserva) y la sustituye entera: es lo que hace falta cuando
cambian las reglas o las fuentes. Base que solo crece: las revisiones de valores de las revisables con vintage `unico`
(ediciones académicas nuevas) se admiten solas (`almacen.escribir_series(revisables=...)`: fechas, método y
nota quedan fijos); `--reemplazar` deja cambiar cualquier fila (correcciones propias); una serie guardada que
ya no se construye es un error salvo `--purgar`; `--sin-escribir` no escribe nada. Antes de derivar se aplican
las excepciones de publicación medidas (abajo) y después se anotan en la `nota`, sin tocar valores, los índices
reconstruidos y las anomalías de la fuente (picos aislados que se revierten, cierres en fin de semana, rachas
planas: `tablas/anomalias_series.csv`). `python -m ingesta.mercados_series resumen [--csv]` resume la base
guardada.

**Saneado del 2026-11-21 (series).**
- **Vintage con fecha (P13):** Eurostat, BIS y RBA ya no llevan vintage `unico`: lo guardado lleva la fecha de su
  primera descarga (`base.VINTAGE_PRIMERA_DESCARGA`) y cada valor nuevo o corregido, la de su observación
  (`base.fechar_vintages`); el solo-añadir conserva la versión anterior, como en el BCE.
- **Banco Mundial (P23):** las series de la lista curada (`fuentes.wdi_archivo.PAISES`) se cargan con las 142
  ediciones del archivo del WDI (API v2, fuente 57; `python -m ingesta.mercados_series.fuentes.wdi_archivo`), estilo
  ALFRED: vintage = primer día del mes siguiente a la edición. Esas series salen del solo-añadir.
- **Ediciones académicas antiguas (P15): descartado** por el usuario (2026-11-21). Fechar las capturas de la Wayback
  Machine por su fecha de captura retrasaba demasiado los datos (Ken French diario de 83 a 219 días de mediana). Las
  capturas que se bajaron siguen en el crudo (`meta.origen = wayback`), pero `fuentes.academicos.ediciones` las
  ignora; la OFR sigue con vintage `unico`.
- **ALFRED (P17):** `fuentes.alfred._compactar` ya no da por retirado un periodo vigente con el mismo valor en dos
  vintages seguidos (MEDCPI y TRMMEANCPI de 2026-08 y 2026-09).
- **Festivos (P30):** fuera las filas vacías de las curvas en días que su calendario da cerrados
  (`base.quitar_vacios_cerrados`). **GC=F y ^W5000 (P21):** rehechas desde el almacén de precios
  (`fuentes.fase1.REHACER_DESDE_ALMACEN`). **H.10 (P03):** `fred:DEXTAUS` y `fred:DEXCHUS`.
- La primera construcción con este código cambia claves guardadas (vintages de ALFRED, académicas, Banco Mundial):
  `construir-base --sin-red --reemplazar` una vez; el solo-añadir se aplica igual.

**Solo-añadir en las oficiales sin historia de revisiones (paso 3b).** BCE (también sus revisables: `includeHistory`
da una versión por observación), Eurostat, BIS, FMI (la API solo sirve las ediciones del WEO desde 2025-04; una edición más antigua que llega
después conserva su fecha propia), Banco
Mundial, bancos centrales y curvas
(`base.CARGADORES_SOLO_ANADIR`) traen solo los valores de hoy: lo guardado es lo único que queda de lo que se
sabía antes. `base.conservar_revisiones` compara con la base guardada antes de escribir: la fila guardada que ya no
viene se conserva tal cual con la nota «valor anterior a una revisión observada el AAAA-MM-DD»; la fila nueva que
revisa un periodo guardado se fecha `max(regla, primera decisión tras la construcción)` con `disponible_utc` nulo y
su nota, salvo una fecha propia posterior de la fuente (el HICP definitivo con su `VALID_FROM`); una clave que vuelve
con otro valor (vintage `unico`: revisión en el sitio) conserva la guardada; los periodos nuevos siguen su regla.
La vista as-of es la de cada fecha (la versión antigua antes de la revisión, la nueva después) y no hace falta
`--reemplazar`. OCDE (todas las ediciones de `DF_STES_REVISIONS`) y RTDSM (todos los vintages) traen su historia y
no entran. Ni `--desde-cero` ni `--reemplazar`
la aplican. Recuentos en `solo_anadir` del resumen de la orden.

**Fuentes y estado** (una serie, una fuente; si dos cargadores traen el mismo id gana `alfred` > `academicos` >
`fred` > `fase1`, el orden de `catalogo.PRIORIDAD_ORIGENES`; las derivadas se recalculan después):

| cargador | qué aporta | estado |
|---|---|---|
| [`fuentes.alfred`](fuentes/alfred.py) | vintages exactos de ALFRED de las 163 series `vintage_exacto`: las 161 del bloque 3, `fred:AAA` y `fred:IRLTLT01AUM156N` (empleo, precios, PIB, crédito, encuestas, índices de estrés y de recesión...) | hecho (bloque 3); ficha `alfred_vintages` |
| [`fuentes.fred`](fuentes/fred.py) | FRED como fuente viva: las 80 series de FRED que no van por ALFRED (H.15, H.10, Moody's, NY Fed, Cboe en FRED, OAS de ICE BofA...), con su regla y las excepciones medidas; descarga incremental | hecho (bloque 3); fichas `fred_alfred`, `ice_bofa_oas` |
| [`fuentes.academicos`](fuentes/academicos.py) | Ken French, Shiller (CAPE, tipo largo, P, D, E, CPI) y Goyal-Welch con vintage por edición (`AAAA-MM`); OFR FSI con la última edición | hecho; fichas `ken_french`, `shiller`, `goyal_welch`, `ofr_fsi`, `jst_macrohistory` |
| [`fuentes.fase1`](fuentes/fase1.py) | `data/raw` de la Fase 1: solo lo que no está en FRED (índices de yfinance, datahub) y respaldo de FRED si no trae filas | hecho; ficha `fase1_raw` |
| derivadas propias | `deriv:A-B` recalculadas con sus componentes de la base (DBAA−DAAA, DED3−DTB3, SOFR−EFFR y, desde el bloque 3, BAA10Y = DBAA−DGS10, T10YFF = DGS10−DFF, T5YFF = DGS5−DFF, CPFF = DCPF3M−DFF); la vol. realizada del S&P 500 la fecha `fase1` | hecho |
| bloque 4 | macro internacional: BCE, Eurostat, BIS, FMI, Banco Mundial, OCDE, Philly RTDSM y bancos centrales (`base.CARGADORES_OFICIALES`) | hecho; ver «Macro internacional (bloque 4)» |
| bloque 6 | curvas soberanas oficiales (`fuentes.curvas`) en la base; precios as-traded en el almacén de precios (`get_precios`), incluidas las ETF de la Fase 1 | hecho; ver «Precios (bloque 6)» |

**Reglas de fecha por método** (`metodo_publicacion`):

- `cierre_mercado`: cierre del mercado + 30 min. NYSE/Nasdaq (índices S&P, Dow, Russell) → la decisión del
  mismo día; Cboe (VIX y familia, 16:15), CME y el DXY de ICE → la del día siguiente.
- `calendario`: hora del publicador de `publicaciones.yaml`: H.15 el hábil siguiente a las 16:15; H.10 el
  lunes siguiente; Moody's D+1 a las 12:00; ICE en FRED D+1 a las 09:15; SOFR 08:00 y EFFR 09:00; diferenciales
  calculados por FRED a las 17:05 (D+1 o D+2).
- `lag_fijo`: fin del periodo + `lag` de `config/lags.yaml` (macro mensual y semanal de FRED, OFR FSI);
  `disponible_utc` nulo. Con `habiles` la fecha pasa al primer hábil (medias mensuales de H.15, Chauvet-Piger)
  y con `n_habiles` nunca antes del n-ésimo hábil (NFCI y subíndices: tercer hábil tras el viernes).
- `fichero`: salida del fichero académico: Ken French fin de mes + 45 días, Goyal-Welch 1 de agosto del año
  siguiente, Shiller día 1 de M+2 (D y E, día 1 del cuarto mes tras el FIN DEL TRIMESTRE: sus dos primeros
  meses son interpolaciones hacia el dato trimestral), y nunca antes de una edición archivada que aún no
  tenía el periodo.
- `derivada`: la máxima `fecha_publicacion` de sus componentes (`contrato.fecha_publicacion_derivada`).
- `vintage_exacto`: la fecha de cada vintage de ALFRED a la hora de su release (ver «Vintages (bloque 3)»).

**Excepciones medidas.** Las reglas fallan cuando la publicación se retrasa (cierres del Gobierno de 1995-96,
2013, 2018-19 y 2025-26; Moody's fuera de FRED de octubre de 2016 a marzo de 2017; medias de H.15 de 1997-2016
publicadas con la edición semanal; series de FRED calculadas con LIBOR, con una semana de retraso).
`python -m ingesta.mercados_series excepciones-alfred` compara la regla de cada serie de FRED `lag_fijo` y de
los publicadores de `fuentes.fred.PUBLICADORES_ALFRED` con la primera vintage de ALFRED (`output_type=4`) de
cada observación posterior a la primera vintage de la serie, y escribe `config/excepciones_publicacion.csv`
(solo fechas) y `tablas/publicacion_alfred_medida.csv`. La base usa `fecha_publicacion = max(regla,
ALFRED)` (`catalogo.aplicar_excepciones`, antes de las derivadas). Hay que regenerarla cuando cambian las
reglas o llegan periodos nuevos (reanudable: la caché del día no repite peticiones). Antes de la primera
vintage de cada serie no hay medición.

**Exclusiones.** Las 24 ETF de yfinance de la Fase 1 (SPY, RSP, XL*, IWM, IWD, IWF, GLD, HYG, IEF, LQD, TLT,
SPHB, SPLV, MTUM) se bajaron con `auto_adjust=True`: sus niveles se reajustaron a posteriori y no entran
(`excluida_ajustada`); `get_serie` lanza `KeyError` y remite a `get_precios`. La barra intradía del día de
descarga de yfinance se descarta. `SHILLER_LONGRATE` de `data/raw` está corrupto (octubres leídos como
enero): la serie sale de `ie_data.xls`. JST R6 no entra en la base (tabla de validación `tabla_jst`).

**`get_serie`.** Resuelve los alias de la Fase 1 desde el catálogo (`tools.alias_por_defecto`: catálogo más
`publicaciones.yaml`); un id sin alias se resuelve sin distinguir mayúsculas si es único (`gw:M.TBL`). Avisa,
como mucho una vez por tipo: huecos (agrupados con su recuento), fechas por regla (`lag_fijo`: la regla no es
la fecha real; corregida con ALFRED donde se midió), fechas retrasadas a ALFRED, índices reconstruidos y
revisables cargadas con el último vintage o edición.

**Limitaciones.**

- Revisiones: resueltas con ALFRED para las 161 revisables de FRED (bloque 3). French, Shiller y Goyal-Welch no
  están en ALFRED: su historia de ediciones empieza en la copia de `data/raw` (julio de 2026) y el archivo propio;
  los valores de la primera edición llevan `catalogo.NOTA_PRIMERA_EDICION` (posible fuga de revisiones anteriores).
  La OFR sigue con la última edición y la nota de revisable.
- Fechas antes de la primera vintage de ALFRED de cada serie: valor del primer vintage y fecha de la regla previa
  (puede adelantar la publicación real en periodos anómalos; aviso «anterior a ALFRED»). H.15 diario histórico y
  Ken French (+45 días) sin medición histórica.
- OAS de ICE BofA: FRED solo da desde 2023-10-10 (ventana móvil de 3 años). Siguen en la base de trabajo, pero
  salieron de la curada el 2026-11-30 por incompletas (L7); `archivar-oas` ya no va en `refrescar`.
- `data/raw` acaba el 2026-07-17 en las diarias (descarga del 2026-07-20); desde el bloque 3 solo sirve los
  índices de yfinance y datahub: todo lo de FRED sale de la fuente viva o de ALFRED y llega a octubre de 2026.
- Retrasos por regla sin calendario oficial (Goyal-Welch, NBER, Hamilton, OFR...): `verificado: false` en
  `lags.yaml`; los de FRED, contrastados con ALFRED donde hay vintages.
- `data/raw`: el instante de descarga está declarado en `config/descargas_fase1.yaml` (si el mtime cambia por
  una copia, se avisa y manda lo declarado).

**Licencias.** Los datos están en local (D:/tfm_corpus) y en el bucket privado del equipo, sin enlaces públicos (decisión
del 2026-12-27). Al repositorio solo van código, fichas,
tablas de metadatos sin valores y fixtures sintéticas. FRED: sin redistribuir. ICE, S&P, Moody's,
Cboe, FTSE Russell, Nasdaq, Bloomberg y Wilshire conservan el copyright de sus series; Ken French y Shiller,
uso académico con cita; JST, CC BY-NC-SA 4.0 (campo `licencia` del catálogo).
*This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.*

## Vintages (bloque 3)

**Qué hay.** Las 163 series de `tablas/alfred_lista_propuesta.csv` (aprobada) se cargan con TODAS sus vintages de
ALFRED ([`fuentes.alfred`](fuentes/alfred.py)): `series/observations` con `output_type=1` y tiempo real completo,
paginado (cada fila de ALFRED es un periodo de validez: solo valores nuevos o revisados). En la base: 7,19 millones
de filas de 161 series, unas 135 000 vintages; de ellas, 74 621 filas anteriores a ALFRED, 19 101 `'.'` (huecos
de la fuente, con nota) y 116 observaciones retiradas. Crudo: 764 MB de JSON en `<corpus>/crudo/alfred/`.

**Método `vintage_exacto`.** `vintage` = `realtime_start` (`AAAA-MM-DD`); `disponible_utc` = hora del release de su
`publicador` ese día (BLS, BEA y Census 08:30; G.17 09:15; JOLTS y Michigan 10:00; H.8 16:15 + 30 min y H.4.1
16:30 + 5 min, que pasan a la decisión del día siguiente; publicadores sin hora conocida, 23:59, conservador);
`fecha_publicacion` = primera decisión de las 16:30 NY a partir de ahí. Casos especiales:

- **Anterior a ALFRED** (vintage de arranque: el primer vintage trae toda la historia de golpe): esas observaciones
  llevan el valor del primer vintage, `lag_fijo` con la regla previa del catálogo (`regla_previa_alfred`), vintage =
  la fecha de la regla y la nota «anterior a ALFRED: valor del primer vintage (AAAA-MM-DD)». Sin regla previa
  (WEI, GDPNow, SEP), solo se ven desde el primer vintage.
- **Relleno de historia**: periodos antiguos que ALFRED añadió más tarde (USREC 1854-1920 el 2011-11-01, PPI o Z.1
  antiguos) se ven desde el vintage que los añadió (conservador); las medidas de retraso los excluyen.
- **Índices re-estimados enteros** (NFCI y subíndices, STLFSI4, CFSI, KCFSI, RECPROUSM156N, BBK, USPHCI): mismo
  método, cada vintage cambia toda la historia; nota y aviso «re-estimado entero». El CLI de la OCDE no lo es (medido:
  cada edición revisa de mediana el 44-48 % de los periodos comunes): nota propia, sin la marca.
- **Unidad por vintage** (dólares encadenados, años base: GDPC1, PCEC96, INDPRO...): `unidad` es la del vintage
  vigente; los niveles de vintages distintos no son comparables (nota y aviso).
- **Proyecciones del SEP** (`proyecciones: conservar`): en la base de trabajo, visibles desde su fecha de referencia si
  siguen vigentes (el contrato no admite previsiones). La tabla de proyecciones de la curada lleva todas las ediciones
  con la fecha en que se publicaron, también para años futuros (`alfred.previsiones`, auditoría 2026-12-24).
- **Proyecciones de la CBO** (GDPPOT, NROU; `proyecciones: recortar`): cada trimestre se ve desde que empieza, con el
  último informe publicado (`alfred._recortar_proyecciones`); los que están a más de 400 días del último informe no se
  cargan.
- **Derivadas de FRED** (CFNAIMA3, A191RL1Q225SBEA, SAHMCURRENT): coherentes con su origen dentro de cada vintage
  (`alfred.coherencia_derivada`; tolerancias medidas: 0,0101, 0,1 y 0,0051).

**FRED como fuente viva.** Todas las series de FRED del catálogo salen de la API: las 161 revisables por ALFRED y
las 80 restantes por la fuente viva (`fuentes.fred.tabla_fred_vivo`, descarga completa la primera vez e incremental
después, con las excepciones de publicación medidas). BAA10Y, T10YFF, T5YFF y CPFF son ahora derivadas propias
(D+1, máxima fecha de sus componentes); la serie de FRED queda como `duplicada` (reproducida salvo una diferencia de
0,02 el 1991-01-29: `tablas/derivadas_fred_medida.csv`). Los alias de la Fase 1 (`BAA10Y`, `T10YFF`, `T5YFF`) apuntan
a la derivada. `data/raw` coincide con la fuente viva en todas las fechas comunes de las 64 series que comparten (0
valores distintos, 0 fechas solo en `data/raw`; FRED añade 2721 fechas recientes: `tablas/fred_vivo_contraste_fase1.csv`).

**Ediciones académicas.** French, Shiller y Goyal-Welch llevan un vintage por edición (`AAAA-MM`): la copia de
`data/raw` es la edición previa y cada descarga archivada (`crudo/<fuente>/ediciones/`) una nueva; los valores
revisados entran como filas nuevas (`tablas/academicos_ediciones.csv`: French revisó el 54 % de los valores
comunes del momentum diario; Shiller y Goyal-Welch, ninguno).

**Cómo se descarga y se construye** (tandas de menos de 10 minutos, reanudables, 1 petición/s; cada tanda deja una
fila en `<corpus>/mercados_series/logs/descargas.csv`):

```
python -m ingesta.mercados_series descargar-alfred          # repetir mientras salga con código 2
python -m ingesta.mercados_series descargar-fred-vivo       # ídem
python -m ingesta.mercados_series construir-base --sin-red [--desde-cero]
python -m ingesta.mercados_series informe-alfred            # tablas de revisiones y de la regla previa
python -m ingesta.mercados_series.fuentes.alfred --ficha    # ficha alfred_vintages
python -m ingesta.mercados_series.fuentes.fred --vivo --sin-red --fichas
```

Medido el 2026-10-13: ALFRED, 213 peticiones en dos tandas (424 s y 44 s), 0 errores; FRED vivo, 77 peticiones en
83 s, 0 errores; construcción desde cero 442 s; base de 8 636 447 filas y 322 series en 78 MB (row groups de 65 536
filas ordenados por serie). `get_serie` lee solo la serie pedida y lo publicado hasta la fecha, y resuelve la última
fila por periodo en Arrow (`almacen.leer_ultimas`): 0,04-0,4 s por consulta, también en los índices de un millón de
filas.

**`get_serie`** no avisa en las filas `vintage_exacto`; sí en las anteriores a ALFRED, los índices re-estimados,
la unidad por vintage, las ediciones académicas (con las de la primera edición archivada) y los huecos `'.'` (IPC
de octubre de 2025). Ejemplos verificados en la base real (tests `@datos` de `test_t1_base.py`): PAYEMS de noviembre
de 2008 el 2008-12-10 es la primera estimación del 2008-12-05, distinta de la revisada; UNRATE de abril de 2020 se
ve el 2020-05-08 y no el 07; el empleo de septiembre de 2013 se ve el 2013-10-22 (cierre del gobierno).

**Cuánto filtraba el bloque 2** (`tablas/alfred_vs_lag.csv`, `tablas/alfred_revisiones_resumen.csv`, sin niveles):
la regla fija adelantaba la fecha del 2,8 % de los 48 161 periodos medidos (128 de 156 series, hasta 144 días) y
todos los valores eran los revisados de hoy (el 99 % de los periodos se revisa en la serie mediana).

## Macro internacional (bloque 4)

Países del alcance: EE. UU., zona euro (composición cambiante `U2`/`EA`; la zona euro pasa a 21 en 2026), G7 (DE, FR,
IT, UK, JP, CA) y China; el resto del mundo, anual (Banco Mundial). Prefijos: `ecb:`, `eurostat:`, `bis:`, `imf:`,
`wb:`, `oecd:`, `philly:`, `boc:`, `boj:`, `bbk:`, `rba:`.

- **BCE** ([`fuentes.bce`](fuentes/bce.py)): 44 divisas de referencia (vigentes y retiradas; TWD no está), €STR (hábil
  TARGET siguiente a las 08:00 de Berlín), EONIA como predecesor (1999-2021), tipos oficiales DFR y MRO en su fecha de
  efecto, HICP (dataflow con proveedor 4D0, ECOICOP v2), paro y PIB. `includeHistory` solo devuelve la versión vigente:
  las revisables quedan casi todas con la regla previa y nota (posible fuga de revisiones).
- **Eurostat** ([`fuentes.eurostat`](fuentes/eurostat.py)): HICP en `prc_hicp_minr` (ECOICOP v2) y `prc_hicp_manr`
  (v1, retirada en 2025-12; ruptura medida: en EA, 24 de 348 meses distintos, máximo 0,1 puntos), paro, ESI y PIB a
  las 11:00 de Luxemburgo. `une_rt_m` y ESI no traen `EA` de composición cambiante (solo EA20/EA21). Serie
  empalmada `eurostat:HICP_EMP.<geo>` (v1 en los periodos publicados con v1, v2 después; nota y tramo por fila). Los
  alias de la zona euro cambiante (`HICP_EA`, `PIB_EA`, `PARO_EA`) eran `eurostat:HICP_EMP.EA`, `namq_10_gdp` `EA` y
  BCE `LFSI` `U2`; **desde el 2026-12-22 son las series por vintage del RTD del BCE** (siguiente punto) y estas quedan
  en la base de trabajo, como alias en la curada.
  Paro y PIB con **tramos por época** en `lags.yaml` (`tramos`, con muestras de notas de prensa y test de no fuga).
- **RTD del BCE** ([`fuentes.bce_rtd`](fuentes/bce_rtd.py), 2026-12-22): PIB, HICP general y paro de la zona euro
  **por vintage** desde 2001 (`ecbrtd:`; PIB interanual `deriv:PIB_EA_VINTAGES`). Canónicos de `PIB_EA`, `HICP_EA` y
  `PARO_EA`. Detalle en [su sección](#real-time-database-del-bce-zona-euro-por-vintage).
- **BIS** ([`fuentes.bis`](fuentes/bis.py)): tipos oficiales, brecha de crédito, servicio de la deuda y tipos de cambio
  efectivos; lag fijo conservador. **Banco Mundial** ([`fuentes.worldbank`](fuentes/worldbank.py)): PIB, IPC y paro de
  217 países y de los agregados de D3 (`WLD` mundo, `LMY` renta baja y media, `EMU` zona euro; 3b-2), anual, fin de
  t+1; rango de años explícito en la petición (`date=1960:<año>`). **FMI WEO** ([`fuentes.imf`](fuentes/imf.py)): las ediciones 2025-04, 2025-10,
  2026-04 y 2026-10 de la API SDMX del FMI, de G7, China y los agregados `001` (mundo), `163` (zona euro) y `200`
  (emergentes). Cada edición, fechada en su publicación (`PUBLICATION_DATE` del fichero, o su `UPDATE_DATE` si el FMI
  la corrigió después). Las series `imf:WEO.<área>.<concepto>` solo traen años anteriores al de la edición; la
  estimación del año en curso y las proyecciones a 1-5 años van a `...PROY.H<h>` (fecha de referencia = año de la
  edición, nota «proyección, no dato»). Las ediciones 2008-04 a 2024-10 son limitación declarada (3b-2, G3): el
  `robots.txt` de www.imf.org responde 403 y DBnomics no se usa.
- **OCDE** ([`fuentes.oecd`](fuentes/oecd.py)): `DF_STES_REVISIONS` da ediciones reales (`vintage` = `AAAA-MM`, fecha
  conservadora a fin de mes): CLI desde 2001, IPC y paro desde 1999. La OCDE ya no publica el CLI de la zona euro
  (EA19/EA20: 404 en `DF_STES_REVISIONS` y `DF_CLI`); `oecd:LI_AA.G4E` son los cuatro grandes europeos (DE, FR, IT,
  UK), con nota. Sin paro de China. Refresco (3b-2, `--refrescar`): solo las ediciones nuevas, una petición por
  edición y en ficheros aparte (`revisions_<área>_<medida>__ed<AAAAMM>.csv`).
- **Philly RTDSM** ([`fuentes.philly_rtdsm`](fuentes/philly_rtdsm.py)): solo los vintages anteriores al primero de
  ALFRED (ROUTPUT 1965-1991, PNB real); PCPI, EMPLOY y RUC no aportan filas. Empalme por vintage con `fred:GDPC1`:
  `deriv:PIB_REAL_USA_VINTAGES` (alias `PIB_REAL_USA`; `base.empalmar_pib_real_usa`, tramo PNB/PIB en la nota). Un
  solo concepto por vintage: desde el primer vintage de ALFRED (1991-12-04) todo es PIB (las filas «anterior a ALFRED»
  se refechan a esa publicación) y los periodos que solo existían como PNB (1947-1958) se retiran con una fila nula
  hasta que un vintage posterior los publica como PIB.
- **Bancos centrales** ([`fuentes.bancos_centrales`](fuentes/bancos_centrales.py)): BoC (Valet, desde 2001; objetivo
  a fin de mes desde 1996), BoJ (desde 1998), Bundesbank (Svensson a 10 años, desde 1997) y RBA (desde 1990 con los
  históricos oficiales; 3b-2). BoE (IADB) vetado por `robots.txt`; sus curvas
  salen de los ficheros publicados (bloque 6).

## Real-Time Database del BCE: zona euro por vintage

**Por qué (2026-12-22).** Eurostat y el Data Portal del BCE solo dan el valor de hoy: la base guardaba PIB, HICP y paro
de la zona euro con solo-añadir desde la primera descarga (2026-10-13), y todo lo anterior llevaba el valor revisado
(«posible fuga de revisiones»). La revisión externa (`notebooks/fase2/revision_mercados/`) lo midió: en el PIB de la
zona euro de Eurostat (`PIB_EA`), el **88,5 %** de los trimestres de 2007→ tenía hoy un valor distinto del primero
publicado (0,43 puntos de media, máximo 1,6, sesgo +0,27). Es look-ahead de valor. El saneado (P23,
`registro_saneado.md`) había decidido no hacer nada; esto lo revisa. La fuente es la **Real-Time Database (RTD)** del
BCE: las instantáneas que el BCE tomó de cada serie desde 2001, en la misma API que `fuentes.bce` (gratuita, sin clave).

**Series** ([`fuentes.bce_rtd`](fuentes/bce_rtd.py); canónicas de la curada desde el 2026-12-22):

| id | alias | qué es | vintages |
|---|---|---|---|
| `deriv:PIB_EA_VINTAGES` | `PIB_EA` | PIB real, tasa interanual calculada DENTRO de cada vintage (nivel(t)/nivel(t−4) de la misma instantánea: el cambio de año base no afecta). La construye `base.derivar_pib_ea_vintages`, como el empalme del PIB de EE. UU. | 209 |
| `ecbrtd:Q.S0.S.G_GDPM_TO_C.E` | — | El nivel (volumen encadenado, año base de cada vintage), del que sale la anterior; en la curada como validación | 209 |
| `ecbrtd:M.S0.N.P_C_OV.A` | `HICP_EA` | HICP general, tasa anual | 260 |
| `ecbrtd:M.S0.S.L_UNETO.F` | `PARO_EA` | Paro estandarizado, % de la población activa; los huecos del RTD, con las vintages de Eurostat (`ei_lm_m_vtg`) | 238 del RTD + 22 de Eurostat |

`S0` es la zona euro de composición cambiante. Las de antes (`eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EA`,
`eurostat:HICP_EMP.EA`, `ecb:HICP.M.U2.N.000000.4D0.ANR`, `ecb:LFSI.M.U2.S.UNEHRT.TOTAL0.15_74.T`, `ecb:MNA...GY` y sus
versiones EA20/EA21) siguen en la base de trabajo para auditar y son **alias** en la curada (regla `saneado_rtd_bce`):
no se sirve su historia revisada. El HICP subyacente NO tiene equivalente en el RTD (su `P_C_XEFUN` excluye energía y
alimentos no elaborados; el de la curada, energía, alimentos, alcohol y tabaco): no se sustituye (L8).

**Cómo se fecha.** `vintage_exacto`, una fila por valor nuevo o revisado:

- `vintage` = día de `VALID_FROM` en Fráncfort. `VALID_FROM` es la hora de CARGA del BCE, casi siempre posterior a la
  nota de prensa de Eurostat, pero no siempre: PIB 2020T1 y HICP 2020-04 y 2026-04 se cargaron el día 29, con la nota
  el 30. Por eso hay **un hábil de margen**: publicador `ecb_rtd` (`config/publicaciones.yaml`, 00:00 de Fráncfort del
  hábil TARGET siguiente al día de `VALID_FROM`) → `disponible_utc`, y `fecha_publicacion` = la decisión de ese día
  (16:30 NY). `disponible_utc` es ese instante y no `VALID_FROM` porque el contrato exige que la fecha salga de él.
- Una versión cargada más de 3 días antes del fin de su periodo se descarta (medido: una, HICP 2007-01 con
  `VALID_FROM` 2007-01-10). Un `Delete` repuesto en menos de un día es una recarga y se ignora; un borrado sin
  reposición o un valor vacío deja una fila nula con nota (PIB de 1991-1994 en 2005-2006; HICP de 1991-1996).
- Lo de la PRIMERA vintage (2001-01-03, toda la historia de golpe) se ve desde ella con la nota «anterior al RTD»: en
  2001 ya estaba publicado, así que no hay fuga.
- Es la única fuente oficial de la zona euro con su propia historia de vintages: no va en el solo-añadir.

**Verificación** (`fuentes/bce_rtd_verificacion.py` → [`tablas/bce_rtd_verificacion.csv`](../../../results/ingesta/mercados_series/tablas/bce_rtd_verificacion.csv),
solo recuentos, fechas y %; descarga real del 2026-12-22, periodos de 2007→):

| | PIB_EA | HICP_EA | PARO_EA |
|---|---|---|---|
| Notas de prensa exactas de `lags.yaml`: visibles antes | 0 de 5 (de 20 a 37 días después) | — (no hay) | 0 de 8 (de 1 a 41 días después) |
| ALFRED (cota superior: FRED carga el día de la nota o después) | 4 de 42 antes, todas después del flash | 60 de 140 antes, todas después del flash (FRED solo carga el definitivo) | 67 de 118 antes (la copia de la OCDE llega tarde) |
| Cota inferior de calendario (lo más pronto que publica Eurostat) | 0 de 78 antes | 0 de 237 antes | 0 de 236 antes |
| **Periodos visibles antes de su publicación real** | **0** | **0** | **0** |
| Frescura, mediana de días tras el fin del periodo: antes (curada) → RTD | 42 → 67 | 39 → 10 | 48 → 39 |
| Fuga de valor evitada: % de periodos con el valor de hoy distinto del primero publicado | 91,0 % (71 de 78) | 23,6 % (56 de 237) | 76,3 % (180 de 236) |
| Hueco más largo sin periodos nuevos | 168 días (2022-02 → 2022-07) | 98 días (2022-04 → 2022-07) | 71 días (2025-07 → 2025-09), con el relleno de Eurostat (sin él: 504 días, 2024-03 → 2025-07) |

Cómo leerla: las fechas de ALFRED son cotas superiores (el HICP de FRED es el definitivo, no el flash; el paro de FRED
es la copia de la OCDE), así que «antes que ALFRED» no es fuga si cae después del flash; los casos se revisaron uno a
uno (todos caen después del flash; p. ej., PIB 2020T1: cargado el 2020-04-29, flash preliminar el 2020-04-30, visible
el 2020-04-30). La cota inferior (PIB t+42 hasta 2015 y t+28 desde 2016;
HICP fin de mes − 1; paro t+27) es lo más pronto que Eurostat ha publicado nunca: nada cae antes.

**Lo que no cuadra y queda declarado:**

- **Paro: huecos del RTD, rellenados con las vintages de Eurostat.** El RTD no tiene ninguna vintage del paro (ni de
  ninguna serie de paro de la zona euro: total, por sexo y juvenil) entre el 2024-03-06 y el 2025-07-23, ni del
  2022-04-13 al 2022-07-20 ni del 2026-06-10 al 2026-09-09; el HICP y el PIB sí tienen vintages en esos tramos. La serie
  de origen es la misma antes y después (`LFSI.M.I10...`): el BCE dejó de tomar instantáneas de ese bloque. El motivo no
  está documentado (la nota metodológica del RTD, en `sdw.ecb.europa.eu`, ya no se sirve, y la página del RTD en el
  Data Portal respondía 503). En esos tramos (más de `HUECO_DIAS` = 75 días entre vintages; la cadencia normal es de 3 a
  9 semanas) entran las vintages de la **base de vintages de Eurostat** (`ei_lm_m_vtg`, zona euro `EA`, desde 2021):
  cada una con su fecha de publicación (`revdate`), visible a las 11:00 de Luxemburgo de ese día (publicador
  `eurostat`). Evidencia: `revdate` coincide con las notas de prensa de `lags.yaml` (2023-11-03, 2026-03-04) o es
  posterior (2024-01-18 frente a la nota del 2024-01-09: lado seguro), y fuera de los huecos nunca es posterior a la
  carga del RTD (mediana: 27 días antes). La vintage del RTD que cierra cada hueco vuelve a mandar. `ecb:LFSI` no
  sirve de relleno: el Data Portal solo guarda la versión vigente de cada dato, no sus vintages.
- **PIB más tarde.** El RTD guarda niveles y su primera vintage de cada trimestre es la estimación t+65, no el flash
  de la tasa (t+30 desde 2016): la mediana pasa de 42 a 67 días. Se acepta a cambio de valores correctos.
- En 2022 el RTD no cargó nada de abril a julio (PIB y HICP).

**Órdenes.** `python -m ingesta.mercados_series descargar-bce-rtd` (reanudable; también es un paso de `refrescar`,
antes de `construir-base`) y `construir-base`, que lee la última descarga completa. Ritmo: tramos de 4 años de
periodos (sin `startPeriod`/`endPeriod` la API da HTTP 500 tras más de 2 minutos; un 500/504 parte el tramo), al
menos 1,5 s entre peticiones, User-Agent genérico y `robots.txt` respetado. Medido aquí: 31 peticiones, 48 minutos,
más una petición a Eurostat (`ei_lm_m_vtg`, unos 2 MB) para el relleno del paro.

### Qué hacer en el PC con el corpus

Va en la [actualización mensual](#actualización-mensual) (paso `descargar-bce-rtd`).
`python -m ingesta.mercados_series.fuentes.bce_rtd_verificacion` repite la verificación con el corpus (opcional).

## Auditoría variable a variable (2026-12-24)

Se revisaron una a una las 413 series: 143 hallazgos (7 altos, 40 medios, 96 bajos), ninguno con valores futuros. Lo
corregible se corrige al construir la curada; lo que la fuente no tiene se declara en su nota o en el aviso del catálogo.

- **`config/correcciones_auditoria.yaml`** (`correcciones.py`, dentro de `curar`): ediciones defectuosas que se saltan
  (p. ej. `fred:BBKMGDP` 2023-05-30), años que el Banco Mundial quita y repone, filas de días sin mercado, fechas en
  festivos largos de Japón y Australia, sesiones de `yf:^SKEW` y `yf:^VVIX` que Yahoo no trae y Cboe sí, y notas en
  días dudosos. En `yf:^SKEW` manda además el valor de Cboe donde difiere del de Yahoo (decisión del 2026-12-26). Los
  ficheros de Cboe van en `crudo/cboe/`.
- **`curada.ERRORES_DATO`**: 22 cierres erróneos más (33 días en 13 series en total), con el valor del día anterior; los
  ficheros de Cboe de VXD, VXEEM y VXEWZ con que se contrastaron se consultaron en línea. El relleno de octubre de 2025 sigue
  las revisiones de septiembre.
- **Fuentes**: `ecb:MRO` lleva el tipo mínimo de puja de 2000 a 2008; la OCDE deja de mostrar los periodos que la edición
  vigente ya no trae; el Banco Mundial no enseña un año antes de que acabe; `fred:LIOR3M` es un tipo británico.
- **Índices reconstruidos**: no se ven antes de que se publicaran por primera vez. `yf:^SKEW`, 2011-02-23; las curvas
  `ecb:YC.*`, 2007-07-10; `yf:^VIX3M`, 2007-12-11; `yf:^VVIX`, 2012-03-14; `fred:VXTYN`, 2013-05-23; `yf:^VIX9D`,
  2013-10-01; `yf:^VIX6M`, 2013-11-27. El precio de los cinco de Yahoo empieza ese mismo día. De `fred:VXDCLS` y
  `fred:RVXCLS` no se ha podido comprobar la fecha de lanzamiento, y `fred:VIXCLS` usa desde 1990 su fórmula actual.
- **Avisos** del catálogo de agentes: cambios de instrumento, de definición y tramos poco fiables (`avisos_reglas`).

## Revisión externa (2026-12-23)

La revisión externa del Tema 1 (`notebooks/fase2/revision_mercados/`: examen de todas las series contra referencias
externas, varias pasadas y cinco auditorías) se cerró el 2026-12-23 con una regla del usuario: **ninguna fuga**. Un
dato puede verse tarde, nunca antes de existir (ni su valor ni su fecha); lo que no tiene arreglo sale de la curada.
El detalle de cada hallazgo y cada pasada está en el
[README de la revisión](../../../notebooks/fase2/revision_mercados/README.md). **Resultado:** la curada pasa de 505 a
**410 series** (más 3 proyecciones del SEP) y de 1.494 a **1.488 tickers**; en el examen, ningún rojo y fuga de valor 0.

### a) Fechas

- **H.15 y H.10 (E01, E02).** `fed_h15` (desde 2014-03-31) y `fed_h10` llevan `fechas_oficiales`
  (`config/fechas_oficiales_fed.csv`, `visibilidad.ajustar_fecha_oficial`): la fecha es la primera publicación oficial
  igual o posterior a la regla. La capa `h15_diario` (+7 días) llega al 2006-03-02.
- **Días sin prueba oficial.** `config/excepciones_no_probadas.csv` (644 días, casi todos del H.15 de 2007-2014): la
  regla iba antes que la primera versión de ALFRED y nada lo probaba; se ven desde ALFRED (`catalogo.cargar_excepciones`
  lo suma a `excepciones_publicacion.csv`; manda la fecha más tardía). Los días con prueba (publicación oficial de la
  Fed, cierre del mercado) no cambian aunque FRED los cargue más tarde.
- **Lo anterior a ALFRED o a la primera edición (C2).** En la curada (`preprocesado.fechas_curadas`, capa 4) se ve
  desde ese vintage o edición, cada periodo con el suyo (ALFRED alarga a veces la historia en un vintage posterior).
  Coste: 91 series con datos anteriores a 2006 no se ven hasta después de 2007-03
  (`notebooks/fase2/revision_mercados/resultados/c2_visibles_tarde.csv`). **Excepción (C2-B):** 22 cierres de mercado
  de FRED que casi no se corrigen (≤ 1 % de los periodos tras ALFRED: VIX y familia, tipos de cambio del H.10, Moody's
  diario, diferenciales del Treasury, inflación implícita, EFFR, LIBOR, TED y TB3SMFFM) llevan `previa_por_regla: true`
  y conservan la fecha de la regla. BAAFFM (2,7 %) y el WTI (11,5 %) no entran.
- **Paro de la zona euro**: cota t+27 en el RTD (`bce_rtd.SERIES_RTD[...]["cota_inferior_dias"]`).
- **Banco Mundial (C3).** Las filas del archivo del WDI llevan `vintage_exacto` (fecha de cada edición): la regla
  conservadora de t+19 meses ya no les toca. Un año entra cuando ha terminado (el paro de la OIT traía el año en curso).

### b) Revisiones y vintages

- **Correcciones de ALFRED en las series fechadas por regla (A3).** 55 series de FRED (`revisiones_alfred: true`):
  la primera publicación conserva su fecha con el valor de la PRIMERA versión de ALFRED, y cada corrección es una fila
  nueva (`vintage_exacto`, 23:59 de Nueva York de su vintage). Si la primera versión es `'.'`, el valor entra en su
  vintage. Sin ALFRED (sin clave ni archivo) la serie no se sirve. Derivadas A − B por versión
  (`base.diferencia_por_versiones`); la curada mantiene el orden de las versiones.
- **AAA por vintage** (`moodys_alfred`, regla previa `MOODYS_AAA`).
- **Fuga por revisiones sin arreglo (C1): fuera** 79 series revisables sin vintages (BIS: brecha de crédito, servicio
  de la deuda y tipo de cambio real; todo Eurostat; Goyal-Welch; Ken French diario; OFR; Shiller) y 15 alias suyos,
  más `shiller:LONGRATE` (interpolada con el año siguiente antes de 1953). Siguen en la **base de trabajo**
  (`base='trabajo'`): la cartera usa `ff:F3D.RF` para la evaluación ex post. **Arreglada:** `ff:F3M.Mkt-RF`, con las 21
  ediciones anuales del archivo oficial de French (`academicos.descargar_archivo_french`, lector TXT de 2005-2014; cada
  «MM AAAA Update» se ve desde el día 1 del mes siguiente). El IPC de Francia e Italia pasa a la OCDE por ediciones
  (`oecd:CP.FRA`, `oecd:CP.ITA`, que acaban en diciembre de 2025) y el PIB de Alemania, Francia, Italia y Reino Unido queda en el
  Banco Mundial anual.

### c) Unidades

- CPIAUCSL, RRSFS, RSAFS y GDP con `unidad_por_vintage` (cambios de base que reescalan toda la historia, A4).

### d) Errores de dato

- `curada.ERRORES_DATO`: el valor del día anterior, con nota. Tras revisar uno a uno 400 picos aislados (302
  reales, 9 errores, 89 indeterminados; `notebooks/fase2/revision_mercados/examen/picos_revisados.csv`): lev búlgaro
  (2005, dos), dólar taiwanés (2000, dos), yuan (2008-09-12), OVX (2011-11-25), VXD (2025-10-16) y VXEEM (2021-04-22,
  2021-06-23, 2021-08-10 y 2022-03-28: último tick anómalo de Cboe). Los demás los añadió la auditoría del 2026-12-24.

### e) Empalmes (C4)

- `curada.empalmar_historia_previa` pone delante de `ecb:ESTR` y `fred:EFFR` la historia de `ecb:EONIA` y `fred:DFF`
  (`empalme: true` en la lista), tal cual (sin ajustar el nivel: el ajuste usaría datos posteriores), solo los periodos
  anteriores al primero de la serie, sin los fines de semana si la serie no los tiene y visibles desde la primera
  publicación propia de la serie. La previa sigue como serie propia.

### f) Altas y bajas

| Qué | Series |
|---|---|
| Fuera por fecha o fuente rota | DED3, DTWEXBGS, DTWEXAFEGS, TWEXAFEGSMTH, DCPF3M, `deriv:DCPF3M-DFF` (y CPFF), corona islandesa del BCE, tipo de Japón del BIS, DGS20 (sustituida por `ust:PAR.20Y`), DTB1YR, USRECD (y USREC), HICP subyacente del BCE |
| Fuera por fuga sin arreglo (C1) | 79 revisables sin vintages, 15 alias suyos y `shiller:LONGRATE` |
| Fuera por parada y sin interés | peso argentino, dinar argelino, dírham marroquí y dólar taiwanés del BCE (2020) |
| De vuelta | el Bund del Bundesbank (`rol: unica`), por su API oficial |
| Precios fuera | NGAS.L, ITPS.L, PARA, CPWR y EP (ticker reutilizado) y MCIC (fichero inservible) |

### g) Precios

- **A11** (`curada_precios`, sobre la referencia de P21 y antes del corte; los crudos no cambian): dividendos
  corregidos (`SREN.SW` ÷20 antes del 2001-08-17; `MB.MI`, `REC.MI`, `SPM.MI` y `UNI.MI` ÷1936,27 antes de 2002) o
  anulados (`MRO.L` antes de 2016-01-28, más del 8 % del cierre de la víspera: 20; `002030.KS` 2001-2004, más del 20 %: 5;
  si Yahoo los cambia, ese ticker queda con todos los de la ventana a 0 y el aviso `dividendo_descuadre`), historia recortada (los cinco índices de Cboe, hasta su lanzamiento;
  `IBTM.L` antes de 2013-01-02, `ETHE` antes de 2019-07-01, `BATS.L` antes de
  1998-09-08). `DECK` 1998-10-13 se comprobó con el corpus: la vela es coherente y se queda.
- **Look-ahead del saneado** (`saneado_precios`): el volumen que decide un split se mira solo hasta la sesión que lo
  confirma; todo salto de más del 50 % en acciones, ETF, ETP y fondos se publica en la tercera sesión del calendario
  (ver o no la vela el mismo día revelaría su clase); el relleno de un hueco se publica con la primera vela real
  posterior (antes no se sabe que el valor vuelve).

### h) Catálogo de los agentes

- Avisos de C2, C2-B, A3, C3 y C4; una sucesora solo si sigue en la curada; el aviso del tramo conservador con su
  fecha; la resta de «secundaria» de una historia previa solo cuando ya existe su serie; búsqueda por id exacto aunque
  sea una palabra vacía («O», «ON», «EL»).

## Actualización mensual

Una sola orden, sin nada a mano, con comprobaciones entre pasos, parada en el primer fallo y reanudación con
`--desde <paso>` ([`pasada_definitiva`](pasada_definitiva.py)). El corte es el último día con todos los mercados cerrados:

```bash
python -m ingesta.mercados_series pasada-definitiva --corte 2026-12-24 --refrescar --plan    # enseña los pasos
python -m ingesta.mercados_series pasada-definitiva --corte 2026-12-24 --refrescar           # todo (varias horas)
python -m ingesta.mercados_series pasada-definitiva --corte 2026-12-24 --refrescar --desde curar    # reanudar
```

| Fase | Qué hace |
|---|---|
| Previas | Prueba la clave de FRED, la API del Bund y la sesión de AWS (`--sin-nube` la quita), el disco libre y que el corpus sea el pedido. Guarda una foto de lo que había, para comparar |
| Descargas | Todas las fuentes, la composición del S&P 500 y los precios. Una empresa que entra en el S&P 500 se apunta sola en `lista_curada.yaml` ([`altas_sp500`](altas_sp500.py)); es la única excepción a la lista congelada |
| Datos | Base, curado, precios, tablas del S&P 500 hasta el mismo corte, cartera, sesgo y catálogo |
| Control | Examen, notebooks, `config/corte.yaml` con el corte nuevo y pruebas (tema y herramientas) |
| S3 | Simulacro. Con `--publicar`, sube de verdad |

**Informe.** Al acabar, o al pararse, escribe una página en `results/ingesta/mercados_series/pasadas/<corte>.md`
([`informe_pasada`](informe_pasada.py)): datos nuevos, datos ya publicados que han cambiado, series paradas, cambios de
semáforo, fallos y duración. El detalle queda en `<corpus>/mercados_series/logs/refrescar/<corte>_detalle.csv`.

**Publicar.** `vigente.json` apunta el commit de `main` que va con los datos, así que primero se lleva a `main` lo que la
pasada cambia en el repo (tablas, lista, catálogo y corte). Después:

```bash
python -m ingesta.mercados_series pasada-definitiva --corte 2026-12-24 --refrescar --desde comprobar-verde --publicar
```

Con `--publicar` siempre se comprueba el verde justo antes de subir, aunque se use `--desde` o `--solo`. No deja publicar si
algún paso falta, falló, se quedó viejo porque uno anterior se repitió, o si el código, la configuración, los tests o el
examen no son los que pasaron las `pruebas` (se compara el contenido, no el commit: fusionar con «squash» no lo cambia). Si
han cambiado, basta con `--desde pruebas`. Los pasos que cuentan son los de la primera orden: otra más corta para el mismo
corte se rechaza, salvo con `--plan-nuevo`. Si la versión `_r1` ya existe y los datos son otros, hace falta `--revision 2`; si
la subida se cortó antes de cambiar `vigente.json`, la orden lo dice y se arregla con `--hacer-vigente`.

**Paradas que piden una decisión.** Si más del 5 % de los precios pedidos falla, no enlaza con lo guardado o no se llegó a
pedir, la pasada para. También si la fuente del S&P 500 cambia un alta o una baja ya guardada: se apunta, con su motivo, en
[`sp500_correcciones_aceptadas.yaml`](config/sp500_correcciones_aceptadas.yaml) solo si se ha comprobado que es buena.

**En una copia.** Lo normal es hacer la pasada en una copia y cambiarla por la de siempre al final. Con `D:/tfm_corpus` como
corpus y `D:/tfm_corpus_pasada` como copia (PowerShell):

```powershell
foreach ($c in "mercados_series","sp500_master","revision_mercados","datos_agentes") { robocopy "D:\tfm_corpus\$c" "D:\tfm_corpus_pasada\$c" /E /DCOPY:T /NFL /NDL }
$env:INGESTA_CORPUS_DIR = "D:/tfm_corpus_pasada"      # y aquí, la pasada
Remove-Item Env:INGESTA_CORPUS_DIR
python -m ingesta.mercados_series cambiar-corpus --actual D:/tfm_corpus --nuevo D:/tfm_corpus_pasada               # simulacro
python -m ingesta.mercados_series cambiar-corpus --actual D:/tfm_corpus --nuevo D:/tfm_corpus_pasada --ejecutar
```

[`cambiar_corpus`](cambiar_corpus.py) solo cambia `mercados_series`, `sp500_master` y `revision_mercados`; `datos_agentes` y
los demás temas se quedan como están. Va después de fusionar en `main` lo de la pasada, y con las tools y los notebooks
cerrados. La versión anterior queda en `D:/tfm_corpus_anterior_<corte>`. Son cambios de nombre: si se corta, la misma orden
lo termina y `--deshacer --ejecutar` vuelve a lo de antes. Para si la pasada no está en verde o si en el corpus de siempre
hay algo que la copia no tiene.

Sin `--refrescar` solo rehace lo de siempre con el corte vigente (así se hizo la pasada definitiva de diciembre de 2026).
En orden: comprobar el entorno; descargas (ALFRED hasta completar, RTD
del BCE, bancos centrales con el Bund, archivo oficial de French, archivo del WDI) con sus comprobaciones;
`construir-base --sin-red --reemplazar` (A3, C1 y C3 cambian filas guardadas); `informe-alfred`; `preprocesado`
(la simulación con la base nueva); `curar`; `curar-precios` (avisa si las anulaciones del A11 no cuadran);
tablas del S&P 500, cartera, sesgo de supervivencia y `catalogo-agentes`; el examen con corpus y el notebook (el público en el repo, el
completo en `<corpus>/revision_mercados/`); los tests con `T1_EXIGIR_CORPUS=1`; `git status` para revisar y subir; y el
simulacro de S3.
`refrescar` lleva ahora los mismos pasos nuevos (archivos de French y del WDI, `preprocesado` antes de `curar` y
`--reemplazar`).

## Copia en S3

Bucket **privado** `tfm-rag-multiagent-327438741574` (París), carpeta `mercados_series/`. No debe hacerse público nunca,
por las licencias de Yahoo y FRED. Hace falta AWS CLI y una sesión: `aws login --profile tfm`.

| Carpeta | Contenido |
|---|---|
| `limpios/<versión>/` | Lo que leen los agentes: series, proyecciones, precios curados y catálogo. Una versión no se modifica; `manifiesto.json` lleva el sha256 de cada fichero |
| `limpios/vigente.json` | Qué versión usar y con qué commit de `main` va. Se escribe al final; volver atrás es reescribirlo |
| `originales/` | Una sola copia de las descargas y las tablas de trabajo, que solo crece. `por_version/` guarda las que se rehacen en cada corte |

```bash
python -m ingesta.mercados_series nube subir limpios      # simula; con --ejecutar, sube, comprueba y publica
python -m ingesta.mercados_series nube subir originales   # igual, sin versión
python -m ingesta.mercados_series nube bajar              # en otro PC: baja, verifica e instala la versión vigente
```

`nube bajar` se niega a escribir donde esté `series/base_series.parquet` (el PC con los originales). La primera descarga
son 640 MB; repetirla solo comprueba. Con `--comprobar` verifica lo instalado sin red. Las tools leen siempre esa copia
local, nunca S3; si falta, dan un error claro en vez de «serie desconocida».

En cada actualización lo hace la [orden mensual](#actualización-mensual). La versión es la del corte de los datos del corpus.
Se compara el contenido de cada fichero con S3, no solo el tamaño, y nunca se borra nada. No se suben respaldos, cachés
ni registros de ejecución. El corpus del PC sigue siendo el original.

## Calendario e incertidumbre

Datos añadidos en `<corpus>/datos_agentes/`, aparte de la base curada (no la modifican). Copia en S3 propia:
`python -m ingesta.comun.datos_agentes_nube bajar`.

**Calendario** (`fuentes/calendario.py`, tool `get_calendario`): publicaciones macro de EE. UU. y la zona euro y reuniones de la Fed,
el BCE, el Banco de Inglaterra y el de Japón. Cada fila es una versión de un evento con `conocido_desde`, que sale de una
prueba: el calendario anual de la OMB, el comunicado de la Fed o una captura de archivo de la web oficial. Sin prueba, la
fecha se conoce el mismo día del evento (`mismo_dia_sin_prueba`).

| Eventos | Desde | Con aviso previo probado |
|---|---|---|
| IPC, empleo, PIB, PCE, ventas, producción, precios de producción y viviendas de EE. UU. | 1998 | 98 % |
| JOLTS | 2008 | 74 % |
| Fed | 1996 | 83 % |
| BCE | 1999 | desde junio de 2004, todas menos los agostos de 2005, 2006 y 2007 (*); antes, ninguna |
| IPCA, PIB y paro de la zona euro | sep. 2010 | 73-79 % |
| Banco de Japón | 2010 | casi todas desde 2011 |
| Banco de Inglaterra | 2021 | casi todas |

(*) El calendario anunciaba una reunión sin decir que fuera de decisión. Solo cuenta como decisión lo que el calendario decía entonces.

- **Hueco en la zona euro:** no hay publicaciones de 2024 (Eurostat ya no da ese año y el archivo no lo guardó) ni de los primeros meses de 2012; las de 2025 y 2026 solo se ven el mismo día.
- **`programado` con fecha ya pasada:** no hay una captura posterior que confirme el resultado (sobre todo, la zona euro en 2023 y el Banco
  de Inglaterra).
- **Retrasos y anulaciones:** si no hay prueba de cuándo se avisó, la fecha vieja se anula el día en que falla y la nueva se ve
  al llegar (cierres del Gobierno de 2013 y 2025). El BCE rehízo su calendario de 2015: las fechas viejas se anulan con el primer
  calendario que ya no las trae.
- **`extraordinario` de la Fed** incluye comunicados que no son de tipos (mayo de 2010, octubre de 2019).

**Incertidumbre** (`fuentes/incertidumbre.py`): política económica (EPU) y riesgo geopolítico (GPR) con todas las versiones
publicadas. Se corrigen mucho: el EPU diario cambia un 19 % de mediana y el GPR diario, un 10 %. Cumple el contrato de series,
así que se leerá con `get_serie` cuando se una a la base curada; hoy ninguna tool la lee.

| Serie | Visible desde | Retraso mediano (días) |
|---|---|---|
| `fred:USEPUINDXD` (EE. UU., diario) | 2014-03-28 | 2 |
| `fred:USEPUINDXM`, `fred:EUEPUINDXM` (EE. UU. y Europa, mensual) | 2013-06-04 | 3 y 5 |
| `fred:GEPUCURRENT` (mundial, mensual) | 2019-10-10 | 39 |
| `gpr:GPR`, `gpr:GPRT`, `gpr:GPRA` (mensual) | 2021-10-12 | 10 |
| `gpr:GPRD` (diario) | 2022-02-25 | 4 |

El GPR de enero de 2022 trae ya enero completo: se ve desde el 10 de febrero, no desde el 10 de enero.
Antes de su primera versión no se ven: no hay prueba de qué valores estaban publicados (regla C1/C2).

## Universo (bloque 5)

[`config/universo.yaml`](config/universo.yaml) y [`universo`](universo.py): 202 instrumentos (137 ETF, 8 ETP, 22
índices, 6 de volatilidad, 8 divisas, 18 futuros, 2 cripto y VBMFX), por capa (116 tácticos, 54 de contexto, 27
estratégicos y 5 baselines); 52 invertibles por un minorista de la UE con su UCITS equivalente mapeado y empalme con el
proxy de EE. UU. (mediana de 4,5 años antes de cada UCITS). ISIN comprobados con el dígito de control; fechas de
lanzamiento de justETF; divisas medidas en Yahoo (`GBp`, `GBP`, `CHF`, `USX`). Constituyentes
([`fuentes.constituyentes`](fuentes/constituyentes.py)): S&P 500 point-in-time 1996-2026 (fecha efectiva del cambio) y
composición actual de 10 índices (Wikipedia; sin Nikkei 225 ni Ibovespa). El universo ampliado (1.842 tickers, lista en
`<corpus>/mercados_series/logs/tickers_ampliado.csv`) se define con los constituyentes. Futuros: solo contexto.
Fondos: fuera de la optimización.

## Precios (bloque 6)

**Contrato de precios.** [`proveedores.yahoo`](proveedores/yahoo.py) baja con `auto_adjust=False`, `actions=True` y
`period='max'` (verificado contra `firstTradeDate`), a 0,5 tickers/s como máximo. Yahoo devuelve OHLC, volumen y
dividendos ajustados por los splits posteriores: el adaptador los deshace (`timegate.des_ajustar_yahoo`), descarta la
vela incompleta del día y nunca guarda `Adj Close`. Cada ticker va a `<corpus>/mercados_series/precios/yahoo/<ticker>.parquet`
con `fecha_publicacion` = cierre local + 30 min (Cboe, CME, FX de Yahoo y NAV de fondos, en D+1). `get_precios`
reconstruye el ajuste a fecha (`ajuste='ninguno' | 'splits' | 'total'`) solo con los eventos visibles y convierte a USD
con el FX del BCE visible (subunidades `GBp`, `ZAc`, `ILA`, `USX` normalizadas). Comprobado contra el `Adj Close` de
Yahoo de hoy: error relativo mediano < 1e-4 desde 2000. Calidad: [`calidad`](calidad.py) (saltos sin split, volumen
cero, cierres repetidos, dividendos altos).

- **Núcleo**: 92 de 92 tickers (ETF de la propuesta, AGG, RSP, VBMFX, IBIT, ETHA, 16 índices, 4 divisas, 5 futuros y
  20 acciones grandes): 657.499 sesiones, unos 6 minutos (`python -m ingesta.mercados_series.proveedores.yahoo nucleo`,
  reanudable con registro en `logs/yahoo_nucleo.jsonl`).
- **Nivel ampliado** (1.842 tickers: S&P 500 histórico y constituyentes actuales de 10 índices): descarga
  completada el 2026-10-14 (`... proveedores.yahoo ampliado --fichero <csv con columna ticker>`, reanudable):
  **1.388 tickers con datos y 454 fallidos: 449 deslistados que Yahoo ya no sirve y 5 rechazos del almacén**. Los 5
  rechazos de esa descarga (`ErrorContrato` en `logs/ampliado_stderr.log` y `logs/reintento_stderr.log`, y columna
  `error` de `tablas/yahoo_ampliado.csv`) son tickers vivos que ya tenían parquet y cuya descarga nueva cambiaba filas
  guardadas; entonces el almacén rechazaba el ticker entero y conservaba lo guardado:

  | Ticker | Qué revisó Yahoo | Última sesión guardada |
  |---|---|---|
  | ITX.MC | 5 dividendos de 2002-09-25 a 2008-09-25 | 2026-10-09 |
  | MC.PA | el dividendo del 2008-11-05 | 2026-10-09 |
  | VOD.L | el dividendo del 2026-06-04 | 2026-10-09 |
  | MSFT | el volumen de la sesión 2026-10-12 | 2026-10-12 |
  | NVDA | el volumen de la sesión 2026-10-12 | 2026-10-12 |

  MSFT y NVDA guardaron la sesión del 2026-10-12 en la descarga del núcleo del 2026-10-13 con un volumen todavía
  provisional, y Yahoo lo corrigió después; por eso se quedaron en esa sesión mientras que META, descargado el
  2026-10-14, ya tiene la del 2026-10-13. Desde entonces el adaptador tolera esas revisiones
  (`yahoo.REVISIONES_TOLERADAS = ('volume', 'dividendo')`, que pasa a `almacen.escribir_precios(revisiones_toleradas=...)`):
  si una sesión guardada solo cambia en volumen o dividendo, se conserva la vela guardada tal cual (sin fuga hacia
  atrás), se añaden las sesiones nuevas y cada discrepancia (ticker, sesión, columna, valor guardado y nuevo, fecha de
  detección) se apunta en `<corpus>/mercados_series/logs/revisiones_precios_yahoo.csv`. Un cambio en cualquier otra
  columna (OHLC, split, mercado, divisa o publicación) sigue siendo `ErrorContrato`. Los 5 tickers de la tabla ya
  están al día. `... proveedores.yahoo posproceso` escribe la cobertura por índice y mercado, los fallidos y las
  incidencias de `calidad` en `tablas/yahoo_ampliado_cobertura.csv` y en la ficha `yahoo`; `tablas/yahoo_ampliado.csv`
  es el registro por ticker (metadatos, sin precios).
- **Cripto** ([`fuentes.cripto`](fuentes/cripto.py)): Coinbase BTC-USD y ETH-USD (vela UTC, visible en D+1) como fuente
  principal y Binance Vision (BTCUSDT, ETHUSDT) como control (`tablas/cripto_comparacion_binance_coinbase.csv`).
- **Curvas** ([`fuentes.curvas`](fuentes/curvas.py)): US Treasury (par, desde 1990), BCE (Svensson, desde 2004), BoE
  (gilt nominal, desde 1979), MoF Japón (JGB, desde 1974) y BoC (desde 2001), en la base de series con prefijos `ust:`,
  `ecb:`, `boe:`, `mof:` y `boc:`. Hora de publicación de cada una en su ficha; la del Tesoro (18:00 NY) sin verificar.

## Supervivencia (bloque 7)

[`supervivencia`](supervivencia.py): el sesgo se **declara y se mide** con TODOS los tramos del S&P 500 que tienen
parquet as-traded en el almacén de precios (descarga ampliada, solo lectura; rentabilidad total de `close_aj_total`
de `timegate.ajustar_a_fecha` a la última fecha). La cobertura se mide dentro de cada tramo `[alta, baja)` frente a las
sesiones de NYSE: de 759 tramos salidos, 300 tienen fichero pero solo 166 tienen precio dentro del tramo (150
completos) y 134 solo fuera (ticker reutilizado); la fracción media de sesiones cubiertas va de 0,07 (salidas de
1996-1999) a 0,45 (2020-2026). Los tramos con sospecha de otra empresa con el mismo ticker (precio que empieza más de
31 días tras el alta, mediana del cierre < 1 USD o del efectivo diario < 1 M USD, sufijo Q) salen de la estimación:
entran 144 salidos y 496 actuales. **La cifra vigente del sesgo es 7,3 p. p. al año** (L2), medida con el
[S&P 500 histórico](#sp-500-histórico); con los precios curados de Yahoo daba 5,6. La primera medición, con los precios sin curar, dio 7,3 (IC 95 % 5,7–8,8; 1996-02 a 2026-06) y queda
en la ficha `supervivencia`. Las dos medidas con Yahoo son cotas inferiores: los salidos sin precio siguen fuera
(`tablas/supervivencia_cobertura.csv`). Comando: `python -m
ingesta.mercados_series.supervivencia medir`. Es una medición: no añade series, publicadores ni mercados ni escribe en
el almacén.

**Regla fija (saneado P05, 2026-11-21):** en cada fecha solo entran los miembros point-in-time con precio
visible, con un aviso con los que faltan (`supervivencia.miembros_con_precio`); la cartera principal se hace con
índices y ETF y las acciones solo como prueba aparte, con el sesgo medido por año
(`python -m ingesta.mercados_series.supervivencia sesgo-curada` → `tablas/sp500_sesgo_supervivencia.csv`: cobertura
por año y cartera equiponderada de los miembros con precio frente al ^GSPC y al SPY, solo % y recuentos).

## S&P 500 histórico

**La fuente principal de las acciones del S&P 500.** Composición diaria (1990-01-02 a 2026-01-30) y precios de todos los
miembros, también de los que quebraron o fueron comprados. El fichero viene de un profesor del máster.
Desde el 2026-01-30 siguen fja05680 y Yahoo.
Índices, ETF, macro y acciones de fuera del índice salen de donde siempre.

| Dónde | Qué |
|---|---|
| [`data/sp500/`](../../../data/sp500/) | El fichero original, partido por años sin perder nada (118 MB) |
| `s3://<bucket>/sp500_historico/` | Las tablas ya hechas (`<versión>/`, `vigente.json`) y el fichero `original/` |
| `<corpus>/sp500_master/` | Las tablas que leen las tools |

```bash
python -m ingesta.mercados_series.sp500_nube bajar         # lo normal: baja, verifica e instala las tablas (300 MB)
python -m ingesta.mercados_series.sp500_master construir   # o rehacerlas desde data/sp500: un minuto
python -m ingesta.mercados_series.supervivencia sesgo-curada   # la medida de P05, con esta fuente y con la anterior
```

`construir` necesita además los precios curados de Yahoo (`nube bajar`); sin ellos, las tablas se quedan sin precios desde
febrero de 2026. Por eso lo recomendado es `bajar`: así todos tienen las mismas.

La usan `get_constituyentes`, `get_amplitud`, `comparar_acciones`, `get_precios` y las demás tools con precios
([`sp500_master.py`](sp500_master.py)). **Si faltan las tablas**, las tools siguen con fja05680 y Yahoo y lo dicen
(«FUENTE DE RESERVA»). `SP500_FUENTE=fja` obliga a usar la de reserva.

**Sin fugas.** El símbolo del fichero es el último de la empresa y puede llevar la fecha de su baja (`XXXQ-201203`): no se
enseña. Un miembro sale con su ticker si se sabe que ya lo usaba y, si no, con un **código de empresa** (`EMP` y siete
cifras), que vale como un ticker en las tools. Hasta el 1996-01-02 van todos con código: el ticker sale de una
lista que empieza ese día y tenerlo antes diría quién seguiría en el índice. Después van con código unos 110 en 1996, 80 en 2005 y 6 o
menos desde mayo de 2007. Antes de esa fecha no hay listas públicas y puede quedar algún ticker posterior: lo dice un aviso.
El `assetid` del proveedor tampoco se enseña: hay rangos enteros de empresas ya retiradas.

Efecto en la cartera equiponderada diaria de miembros, 1996-01-02 a 2026-11-13, en % anual con dividendos:

| | Yahoo + fja05680 | S&P 500 histórico |
|---|---|---|
| Días-miembro con precio (1996) | 67,4 % (38,0 %) | 99,98 % (100 %) |
| Miembros de cada fecha | 13,24 | 11,65 |
| Miembros de hoy, hacia atrás | 18,84 | 18,97 |
| Sesgo de usar los de hoy | 5,60 | 7,32 |

La cartera hecha con Yahoo rendía 1,6 puntos al año de más. Contraste externo: desde 2003-05, el ETF equiponderado RSP rinde
11,31, la nueva 12,23 y la de Yahoo 13,17 (RSP cobra comisión y rebalancea cada trimestre).

## Cartera: libre de riesgo, baselines y costes (bloque 8)

[`cartera`](cartera/): todo punto en el tiempo (cada valor usa solo lo visible en su fecha).

- **Libre de riesgo** ([`cartera.libre_riesgo`](cartera/libre_riesgo.py)): DTB3 para los agentes; French RF para
  evaluar ex post; en EUR, EONIA hasta 2019 y €STR después (`fred:DTB3`, `ff:F3D.RF`, `ecb:EONIA`, `ecb:ESTR`; sin
  series, publicadores ni mercados propios; Euribor 3M no está catalogado).
- **Baselines** ([`cartera.baselines`](cartera/baselines.py)): buy & hold SPY, 60/40 SPY/AGG (VBMFX antes de 2003-09),
  1/N sobre los ETF invertibles vivos en cada fecha, RSP, momentum sectorial 12-1 top 3 (SPDR) y 60/40 europeo (anexo:
  CSPX.L/EUNA.DE desde el 2017-11-30, sin empalme). Ejecución (saneado P08): se decide tras el cierre de la fecha de
  control y se opera a la apertura de la sesión siguiente de cada instrumento (sin apertura, a su cierre, con aviso;
  nunca al cierre de `t`; `baselines.precio_ejecucion`); el cierre de `t + 1` como sensibilidad. La convención
  antigua (al cierre de `t` con señal `sesion < t`, `ejecucion="cierre_t"`) queda solo para comparar.
- **Costes** ([`cartera.costes`](cartera/costes.py)): DEGIRO con 10.000 € (IBKR como sensibilidad); coste = comisión +
  0,25 % de FX + spread base por clase × multiplicador de crisis (CHL normalizado, entre 1 y 10)
  (`tablas/costes_modelo.csv`). Comisiones de la tarifa pública sin verificar.

Informe: `python -m ingesta.mercados_series.cartera.informe`; ficha `cartera_baselines_costes`. Desde el saneado
P18 los precios son los curados hasta el corte G2 (`almacen.leer_precios(curada=True)`) y el FX y el USD por EUR,
los de la base curada de series.

## Fuentes y estado (cierre, bloque 9)

Foto de la base de trabajo al cerrar la sonda; lo que sale de la curada está en la
[revisión externa](#revisión-externa-2026-12-23). Estado de cada ficha de `results/ingesta/mercados_series/fichas/` (2026-10-13): **ok** si se ha descargado y validado
entera, **parcial** si falta una parte documentada en la ficha y **bloqueada** si no se puede descargar.

| ficha | estado | cobertura medida | nota |
|---|---|---|---|
| `fred_alfred`, `alfred_vintages` | ok | 1854 – 2026-10 | vintages exactos de las 161 revisables; 80 series vivas |
| `ice_bofa_oas` | parcial | 2023-10-10 – 2026-10 | ventana móvil de 3 años en FRED |
| `fase1_raw` | ok | 1854 – 2026-08 | solo lo que no está en FRED |
| `ken_french`, `shiller`, `goyal_welch`, `ofr_fsi`, `jst_macrohistory` | ok | 1870 – 2026-08 | ediciones archivadas desde 2026; JST solo validación |
| `bce`, `eurostat`, `bis`, `worldbank` | ok | 1945 – 2026-10 | sin vintages salvo la versión vigente |
| `bce_rtd` (Real-Time Database del BCE) | ok | 1991 – 2026-10 (vintages 2001-01-03 – 2026-10-28) | PIB, HICP y paro de la zona euro por vintage (2026-12-22); ficha pendiente: la verificación está en `tablas/bce_rtd_verificacion.csv` |
| `oecd` | parcial | 1949 – 2026-09 | sin CLI de la zona euro ni paro de China |
| `imf_weo` | parcial | 1980 – 2026 | ediciones 2025-04 a 2026-10 (API del FMI); 2008-2024, limitación (G3) |
| `philly_rtdsm` | ok | 1939 – 2026-08 | solo aporta ROUTPUT anterior a ALFRED |
| `boc`, `boj`, `bundesbank`, `rba` | ok | 1997 – 2026-10 | RBA desde 1990 (históricos, 3b-2); BoC desde 2001 (mensual desde 1996) |
| `boe` (IADB) | bloqueada | – | `robots.txt` prohíbe la ruta CSV |
| `ust_curva`, `bce_curvas`, `boe_curvas`, `mof_jgb`, `boc_curva` | ok | 1974 – 2026-10 | curvas oficiales |
| `yahoo` | ok | 1927 – 2026-10 | núcleo de 92 tickers; ampliado completo (2026-10-14): 1.388 de 1.842 con datos (449 deslistados, 5 rechazos del almacén, ya tolerados) |
| `coinbase`, `binance_vision` | ok | 2015 – 2026-10 | Binance de control |
| `universo` | ok | – | 202 instrumentos |
| `sp500_constituyentes` | ok | 1996 – 2026-08 | fecha efectiva del cambio |
| `indices_constituyentes` | parcial | foto de 2026-10-13 | sin Nikkei 225 ni Ibovespa |
| `supervivencia` | ok | 1996 – 2026-08 | medición; corrección WRDS pendiente |
| `cartera_baselines_costes` | ok | 1993 – 2026-10 | comisiones sin verificar; 1/N con lista estática; 60/40 UCITS desde 2017-11 |

Calidad global y cobertura por fuente, en resumen:
[`01_resumen_sonda.ipynb`](../../../notebooks/fase2/mercados_series/01_resumen_sonda.ipynb). Truncado real (5 series, 5 tickers, 3 fechas): `tests/ingesta/mercados_series/test_t1_cierre.py`.

## Deudas pendientes

Lo que queda abierto y no está ya en la tabla de [limitaciones](#limitaciones-del-dataset-todas-en-un-sitio). Ninguna es
una fuga conocida en la curada.

Precios y universo:
- **Volumen provisional (L14)**: sin decidir si conviene no guardar la última sesión hasta D+1, cuando el volumen ya es
  definitivo. Hoy se conserva el provisional y la corrección se apunta en `logs/revisiones_precios_yahoo.csv`.
- **Supervivencia (L2)**: WRDS/CRSP, pendiente de la licencia de MIAX. 459 de 759 salidos no tienen precio en Yahoo y 134
  más solo lo tienen fuera de su tramo. Las sospechas de ticker reutilizado son heurísticas y, como los 28 tramos con el
  ticker posterior de quiebra (sufijo Q/QQ), no se verifican sin CIK/PERMNO; el IC no corrige autocorrelación.
- **Splits de escala dudosa** (deforman el precio ajustado ese día; no son fuga): `BKT.MC` 2013-04-04, `457190.KS`
  2024-05-02 y `SSP` 2025-12-08, y cuatro anteriores a 2007 (`DB1.DE`, `ULVR.L`, `BA.L`, `FCIT.L`). Exigen otra fuente.
- **Dividendos anulados de `MRO.L`**: rendían un 9-47 % por pago sin que el precio cayera en la fecha ex, y un 1 %
  desde la agrupación 48:7 del 2016-01-28. Reescalarlos exige los precios originales, así que la rentabilidad total de
  2006-2015 queda sin dividendos. `002030.KS` 2005-2012 (3-9 %) muestra un salto parecido en 2013, sin contrastar.
- **`EP`, `CPWR` y `PARA`**: la empresa que estuvo en el S&P 500 no tiene precio en Yahoo; harían falta CRSP o similar.
- **2008-09-19**: Yahoo da velas incompletas en al menos 11 acciones de EE. UU.; la apertura de ese día no es fiable.
- French diario (`ff:F3D.*`) no está en la curada, pero `cartera.informe` lo usa: no dejar de descargarlo.
- VSTOXX (`^V2TX`) no está en Yahoo; constituyentes de Nikkei 225 e Ibovespa sin fuente. ISIN sin verificar: CPER, BITO,
  VIXY y VBMFX (señal, no se invierten). AIGA.L: Yahoo solo da una vela.
- Baselines: el 60/40 europeo arranca en 2017-11 (EUNA.DE); alargarlo exige un agregado UCITS más antiguo o el empalme
  con BNDX. Comisiones de DEGIRO e IBKR sin verificar; 1/N con la lista estática del núcleo.

Horas y calendarios (se miden hoy y se aplican hacia atrás, L11):
- Verificadas con ediciones archivadas de 2-3 años: BLS (Employment Situation 2010 y 2017, IPC 2017: 8:30), G.17
  (1998: 9:15) y H.8 (2001 y 2008: 16:15). Ver las notas de `publicaciones.yaml`.
- H.15 diario: hasta el 2006-03-02 la curada lo retrasa 7 días (capa `h15_diario` de `preprocesado.yaml`), porque el
  archivo de la Fed solo guarda la edición semanal y ALFRED cargaba una vez por semana. Lo posterior, en la
  [revisión externa](#a-fechas).
- Sin fuente de la hora histórica (solo afecta a `disponible_utc` o a una regla ya conservadora): H.4.1, Tesoro (18:00),
  BEA, Census y Fed regionales. Reglas de NBER, Goyal-Welch y OFR sin verificar (las dos últimas, solo en la base de
  trabajo).
- EONIA se fecha con el publicador de €STR (hábil siguiente a las 08:00): conservador.

Macro internacional:
- FMI WEO (solo en la base de trabajo): la API sirve las ediciones 2025-04 a 2026-10; las de 2008-04 a 2024-10 no se
  pueden bajar (www.imf.org responde 403 y DBnomics no se usa).
- BoC: el objetivo a fin de mes desde 1996 es `boc:STATIC_ATABLE_V39079`; el diario antes de 2009-04 y el bono a 10 años
  antes de 2001 no están en Valet (el bono, en la tabla 10-10-0122-01 de Statistics Canada).
- Sin filas por limitación de la fuente: `oecd:LI_AA.EA20` (sustituto `oecd:LI_AA.G4E`) y `oecd:UNEMP.CHN` (sustituto
  anual `wb:CHN.SL.UEM.TOTL.ZS`), en `oecd.SIN_DATOS`. Sin filas por diseño: `philly:EMPLOY`, `philly:PCPI` y
  `philly:RUC` (ALFRED ve los mismos periodos o más).

Mantenimiento y pruebas:
- **OAS de ICE** (L7): el módulo `archivo_oas` y la orden `archivar-oas` se conservan, pero ya no van en `refrescar` (ni en
  `--mensual`); las capturas hechas siguen en `<corpus>/mercados_series/archivo/ice_oas/`.
- **package-data** de los YAML de config en `pyproject.toml` (PR común; hoy basta `pip install -e`).
- Sin prueba `live` propia: `bce_curvas` (histórico entero, lento), `boe_curvas`, `jst_macrohistory`,
  `indices_constituyentes`; OCDE y Philadelphia solo comprueban `robots.txt` y la página (`test_t1_c_live_fuentes.py`).

## Decididas

- Divisa base: USD (se guarda la original y se convierte al leer).
- Hora de decisión: 16:30 America/New_York de cada día natural (tras el cierre de Nueva York).
- Supervivencia: se declara y se mide (bloque 7); la corrección con WRDS/CRSP depende de la licencia de MIAX.
- Cripto: Coinbase (USD) principal y Binance Vision de control. Futuros, solo contexto. Fondos, fuera de la optimización.
- Yahoo: el mercado declarado en `universo.yaml` manda sobre `exchangeName`; el respaldo por huso solo avisa para los
  tickers fuera del universo.
- Fuente de precios: solo Yahoo (F3); los deslistados quedan como limitación declarada (L1, L2).
- Proyecciones: las 3 del SEP, en tabla aparte (`proyecciones.parquet`, `get_proyeccion`); el WEO, fuera de la curada.
