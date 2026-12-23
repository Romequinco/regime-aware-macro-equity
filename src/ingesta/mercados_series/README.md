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

## Fuentes a investigar

- [x] Precios: yfinance as-traded (núcleo de 92 tickers; nivel ampliado: descarga completa, 1.388 de 1.842 tickers con
      datos, con posproceso)
      (`proveedores.yahoo`, ficha `yahoo`); Tiingo como alternativa opcional (sin probar: exige cuenta)
- [x] Constituyentes históricos (S&P 500 point-in-time; composición actual de 10 índices más) y sesgo de
      supervivencia declarado y medido (`fuentes.constituyentes`, `supervivencia`; WRDS pendiente)
- [x] Curvas soberanas oficiales: US Treasury, BCE, BoE (ficheros), MoF Japón, BoC y Bundesbank (`fuentes.curvas`,
      `fuentes.bancos_centrales`)
- [x] Divisas y tipos del euro (BCE: EXR, €STR, EONIA, tipos oficiales; `fuentes.bce`)
- [x] Cripto: Coinbase (USD) principal y Binance Vision de control (`fuentes.cripto`)
- [x] Fondos de inversión: fuera de la optimización (solo VBMFX como proxy de AGG antes de 2003-09)
- [x] Reutilizar las series de la Fase 1 (`data/raw`, `configs/catalog.yaml`, `regimenes.features.lags`) como **niveles**
      legibles: hecho en el bloque 2 (`fuentes.fase1`, ficha `fase1_raw`); las ETF ajustadas quedan para `get_precios`
- [x] FRED / ALFRED: FRED como fuente viva de todas sus series del catálogo (`fuentes.fred`, fichas `fred_alfred` e
      `ice_bofa_oas`) y vintages exactos de ALFRED de las 161 revisables (bloque 3: `fuentes.alfred`, ficha `alfred_vintages`)
- [x] Académicas: Ken French, Shiller, Goyal-Welch y OFR FSI en la base; JST R6 como tabla de validación
      (`fuentes.academicos`, fichas `ken_french`, `shiller`, `goyal_welch`, `ofr_fsi`, `jst_macrohistory`)
- [x] Macro internacional: OCDE (ediciones), BCE, Eurostat, FMI (WEO, parcial), Banco Mundial, BIS, Philly RTDSM y
      bancos centrales (bloque 4); DBnomics vetado por `robots.txt`
- [x] Tipo libre de riesgo, baselines (buy & hold, 60/40, 1/N, RSP, momentum sectorial) y costes de transacción
      (bloque 8: `cartera`)

## Entregables

1. Un extractor por fuente con su ficha y sus tests (ver «cuándo está hecha una fuente» en `docs/fase2`).
2. **Hecho (bloque 1)**: contrato de `get_precios` y `get_serie`: qué devuelven, con qué fecha de publicación, cómo se
   ajusta el precio a fecha (ver «Contrato (bloque 1)»).
3. **Hecho (bloque 2)**: base de series con fase1 + FRED + académicas (ver «Base de series (bloque 2)»).
4. **Hecho (bloque 3)**: vintages exactos de ALFRED, FRED como fuente viva y ediciones académicas con vintage propio
   (ver «Vintages (bloque 3)»).
5. Limpieza y EDA de las series (huecos, rupturas, series retiradas): pendiente, en la descarga completa
   (`02_inventario` y `03_seleccion_eda`; ver [`registro_descarga.md`](../../../docs/fase2/mercados_series/registro_descarga.md)).
6. **Hecho (bloques 4–8)**: macro internacional, universo, precios as-traded, supervivencia y libre de riesgo,
   baselines y costes. Ver las secciones de cada bloque.
7. **Hecho (bloque 9, cierre)**: calidad global, tabla de fichas, las dos tools en 2008-09-15 y 2020-03-16 y truncado
   real de `get_serie` y `get_precios` (`test_t1_cierre.py`, `@pytest.mark.datos`).

Notebooks del tema (`notebooks/fase2/mercados_series/`):
[`01_resumen_sonda.ipynb`](../../../notebooks/fase2/mercados_series/01_resumen_sonda.ipynb) resume la sonda
(bloques 1–9; los recorridos por bloque quedan en la etiqueta git `sonda-tema1`). La descarga completa añadirá
`02_inventario`, `03_seleccion_eda`, `04_preprocesado` y `05_resultado`.
[`06_catalogo.ipynb`](../../../notebooks/fase2/mercados_series/06_catalogo.ipynb) explica el catálogo para los agentes
y las tools que lo usan (sin valores).

## Cómo usarlo

Datos solo en `<corpus>/mercados_series/` (por defecto `D:/tfm_corpus/mercados_series`); con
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
python -m ingesta.mercados_series refrescar --corte 2026-12-11 --plan        # enseña los 24 pasos sin hacer nada
python -m ingesta.mercados_series refrescar --corte 2026-12-11               # descargas + base + curado
python -m ingesta.mercados_series refrescar --corte 2026-12-11 --desde curar # reanudar desde un paso
python -m ingesta.mercados_series curar --corte 2026-11-20                   # solo una pieza, con otro corte
```

Cuando el refresco se da por bueno, se cambia la fecha en `config/corte.yaml` y se hace commit.

Las tablas `seleccion_series.csv`, `seleccion_precios.csv` y `seleccion_resumen.csv` se rehacen desde la lista curada
vigente, **sin reescribirla**, con `python -m ingesta.mercados_series.seleccion --solo-tablas`
(`test_seleccion_tablas.py` falla si se desfasan). Sin `--solo-tablas`, `seleccion` reescribe `lista_curada.yaml` desde
cero y borra las decisiones del saneado: solo dentro de `refrescar --reseleccionar`.

**Mantenimiento mensual (saneado P14): recordatorio, a mano, el primer día hábil de cada mes.** Lo que no se
recupera si nadie lo descarga a tiempo: la ventana de 3 años de las OAS de ICE en FRED, las ediciones mensuales de
Ken French, Shiller, Goyal-Welch y OFR (cada fuente reescribe su fichero) y el FRED vivo.

```bash
python -m ingesta.mercados_series refrescar --mensual   # = descargar-fred-vivo + archivar-oas + académicas --archivar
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
  fecha. Es el caso de las acciones no estadounidenses, que llegan a octubre hasta el 3b-2, o de un ticker que dejó de
  cotizar. `get_serie` avisa igual en las series diarias y semanales, con un umbral que es el mayor entre 10 días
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

Foto del 2026-11-30 con el corte 2026-11-13: 506 series en la curada, 3 proyecciones del SEP y 1.494 tickers
curados (2.003 fichas en el catálogo). Es la tabla que cita la memoria del TFM; el detalle de cada una está en la
sección que se enlaza, en [`registro_descarga.md`](../../../docs/fase2/mercados_series/registro_descarga.md) y en
[`registro_saneado.md`](../../../docs/fase2/mercados_series/registro_saneado.md). Ninguna tiene arreglo gratis y
legal hoy; las que dependen de una decisión posterior lo dicen.

| # | Limitación | Qué supone | Medida | Dónde lo ve el agente |
|---|---|---|---|---|
| L1 | **Precios solo de Yahoo** (F3; sin EODHD, Tiingo ni WRDS) | Términos de uso personal y `robots.txt` restrictivo: los datos se quedan en local. As-traded reconstruido (se deshace el ajuste por split de yfinance) | 1.492 de 1.494 tickers (2 de Coinbase) | `licencia` del catálogo |
| L2 | **Sesgo de supervivencia del S&P 500** (sin WRDS/CRSP) | Faltan precios de muchas empresas que salieron del índice: una cartera de acciones rinde de más | Cobertura media del 67,6 % de los días-miembro (38 % en 1996); la equiponderada de supervivientes rinde 5,6 p. p./año más que la de miembros con precio (`tablas/sp500_sesgo_supervivencia.csv`, P05). Es una cota inferior | Regla: la cartera principal usa índices y ETF; las acciones, solo en una prueba aparte (`supervivencia.miembros_con_precio`) |
| L3 | **S&P 500 sin cambios tras el 2026-08-18** (P27) | KVUE, WBD y PSKY siguen como miembros abiertos | 5 cambios listados en `estado_3b.CAMBIOS_SP500_POSTERIORES` | — |
| L4 | **Fuera de EE. UU., solo la composición de hoy** de 10 índices (sin Nikkei 225 ni Ibovespa) | Sesgo de supervivencia total en las acciones no estadounidenses | 633 acciones; la pertenencia solo cuenta desde la foto (2026-10-13) | `buscar_series` no las da por «componente del …» antes de esa fecha |
| L5 | **UCITS con la historia recortada** | Las réplicas europeas empiezan tarde | 48 tickers; como pronto en 2008 (mediana 2013) | `avisos` («historia recortada») |
| L6 | **USD antes de 1999** | Sin fixing del BCE: los precios en otra divisa no se convierten | Esas sesiones salen `NaN` con aviso; el índice amplio del dólar empieza en 2006 | Aviso de `get_precios` |
| L7 | **Sin OAS de crédito de ICE BofA** | FRED solo sirve 3 años (desde 2023-10-10): las 8 series salieron de la curada el 2026-11-30 por incompletas | Crédito: `deriv:DBAA-DGS10`, `deriv:DBAA-DAAA` (grado de inversión, desde 1986) y los ETF `HYG` y `JNK` (high yield, desde 2007) y `LQD` (grado de inversión, desde 2002) | — |
| L8 | **Sin HICP subyacente de la zona euro** (fuera de la curada desde el 2026-12-23) | Solo existía desde 2026, sin historia previa, y el Data Portal del BCE ya no devuelve `VALID_FROM` con `includeHistory` (dejaría de actualizarse sin avisar). El RTD del BCE no la tiene: su `P_C_XEFUN` excluye energía y alimentos NO elaborados, otro concepto | Inflación de fondo de EE. UU. (CPILFESL, PCEPILFE...) sí; de la zona euro, solo la general (`ecbrtd:M.S0.N.P_C_OV.A`) | — |
| L9 | **Revisiones sin vintages** (French, Shiller, Goyal-Welch, OFR, Eurostat, BIS, Banco Mundial y lo anterior a ALFRED) | El valor de hoy puede no ser el que se veía entonces. **Desde el 2026-12-22, PIB, HICP y paro de la zona euro ya no**: van por vintage del RTD del BCE ([sección](#real-time-database-del-bce-zona-euro-por-vintage)); el resto de Eurostat sigue igual | 505.242 filas (4,95 %) en 238 series con nota «posible fuga de revisiones» (foto del 2026-11-30, antes del RTD: la regeneración de la curada lo baja) | Aviso de `get_serie` |
| L10 | **Fechas por regla, no medidas** | La fecha de publicación es conservadora (casi siempre retrasa) | `lag_fijo` 2,28 % de las filas, «fecha no medible» 11,59 %, tramo conservador 5,49 %; `disponible_utc` vacío (solo se sabe el día) en el 15,2 % | Avisos de `get_serie`; `retraso_tipico_dias` del catálogo es un valor fijo, orientativo |
| L11 | **Horas de hoy aplicadas hacia atrás** | Una publicación antigua pudo salir a otra hora | 30 mercados con `verificado: false`; H.15 diario antes de 2005 y Ken French, severidad media (ver «Deudas pendientes») | — |
| L12 | **Fuentes bloqueadas** | Bundesbank (reto anti-robots: desde 2026-10-13 sigue `ecb:YC.AAA.10Y`), www.imf.org (403: 34 ediciones del WEO), BoE IADB (`robots.txt`) y OFR (403: se usa `data/raw`) | — | `avisos` de las series afectadas |
| L13 | **Cobertura fuera de EE. UU.** | Volatilidad, valoración, factores, condiciones financieras y vivienda solo de EE. UU.; sin VSTOXX, sin el CISS del BCE y sin actividad «dura» de China (solo el CLI de la OCDE); emergentes, 3 series anuales. La macro de la zona euro con vintages reales se limita a PIB, HICP general y paro (RTD del BCE, desde 2001); el PIB por vintage llega unos 25 días más tarde que la regla de Eurostat | 289 de 506 series son de EE. UU. (505 desde el 2026-12-22: 4 del RTD entran y 5 de Eurostat y el BCE pasan a alias) | — |
| L14 | **Volumen provisional** de la última sesión descargada | El volumen puede cambiar al día siguiente | 408 velas descargadas el mismo día | — |
| L15 | **Metadatos con la foto de hoy** | Nombres de empresa de la SEC (el de hoy, no el de cada fecha) y avisos calculados con toda la historia («historia recortada», «serie sospechosa», «huecos largos») | 644 de 1.278 acciones con nombre de la SEC | `nombre` y `avisos` de `buscar_series` |
| L16 | **Búsqueda solo por palabras** | Sin semántica: los sinónimos se mantienen a mano en el YAML | — | Los embeddings llegarán con el RAG |
| L17 | **D10 abierta** (elegibilidad punto en el tiempo) | Ningún ticker sale por fecha de inicio ni volumen | Se fija en la Fase 4 | — |

## Catálogo para los agentes

Para que un agente sepa **qué hay** antes de pedir un dato: [`catalogo_agentes`](catalogo_agentes.py) deja una
fila por serie que queda en la base curada (506, `tipo='serie'`), por proyección del SEP (3, `tipo='proyeccion'`,
se piden con `get_proyeccion`) y por ticker de `precios_curados` (1.494, `tipo='precio'`, con `get_precios`).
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
repasadas a mano de 57 series clave y 5 precios (VIX, DGS10, DGS2, pendientes de la curva, FEDFUNDS, IPC y PCE,
paro, NFCI, S&P 500, EURUSD del BCE, HICP, tipos del BCE, Ken French, CAPE...). El resto lleva una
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

buscar_series("inflación eurozona", "2026-11-20")          # ecb:HICP...ANR, ecb:HICP...XEF000, wb:EMU.FP.CPI...
buscar_series("bono 10 años", "2024-06-28", limite=3)       # fred:DGS10 primero
buscar_series(None, "2024-06-28", agente="risk", tema="volatilidad")   # sin texto: filtra y ordena por id
```

`buscar_series(texto, fecha, *, tema, zona, agente, tipo, limite)` lee el CSV del repo (cacheado): **no necesita el
corpus ni la red**. Es determinista: normaliza (minúsculas, sin acentos, singular simple), expande los sinónimos
del YAML y pondera id o alias exacto > nombre > palabras clave > descripción > tema; ordena por `puntuacion` y
luego por `id`; `limite` entre 1 y 50. La `fecha` es obligatoria (`timegate.fecha_decision`) y hace de
**TimeGate**: no salen las filas cuya `primera_publicacion` es posterior, para no revelar que una serie existirá.
Por eso, antes de 2026 «inflación eurozona» devuelve `eurostat:HICP_EMP.EA` (la historia previa) y no el HICP
canónico del BCE, que la curada solo fecha desde 2026-01. El TimeGate alcanza también a los metadatos: los
`avisos` con etiqueta solo salen (sin ella) desde su fecha y `desde` es `desde_inicial` mientras la historia ampliada
no se había publicado. Lo mismo con la pertenencia a un índice: «componente del S&P 500» solo puntúa si el ticker
era miembro, y se sabía, en `fecha` (antes del 2026-11-30 iba en `palabras_clave` para todo el que lo había sido
alguna vez, y en 2001 el top-50 traía 18 futuros miembros). Huecos que el catálogo no puede tapar: no hay HICP
subyacente de la zona euro antes de 2026-01-28 (sin historia previa) ni OAS de ICE BofA (fuera de la curada: ver
L7; para el crédito, `HYG`, `JNK` o `deriv:DBAA-DGS10`).

Nombres de las acciones: los de EE. UU. salen de la lista pública de la SEC (`company_tickers.json`, guardada en
`crudo/sec/` del corpus; es la foto de hoy, así que el nombre es el actual), los de otros índices de la foto de su
índice (`constituyentes/`) y unos pocos de `nombres_a_mano` del YAML; la que no está en ninguna se llama por su ticker
(«Acción X», hoy 1). La búsqueda
es por palabras, sin semántica, y los sinónimos hay que mantenerlos en el YAML.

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

Términos de FRED: los datos se guardan solo en local, sin redistribuir. *This product uses the FRED® API but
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
| [`fuentes.alfred`](fuentes/alfred.py) | vintages exactos de ALFRED de las 161 series `vintage_exacto` (empleo, precios, PIB, crédito, encuestas, índices de estrés y de recesión...) | hecho (bloque 3); ficha `alfred_vintages` |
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

**Licencias.** Los datos se quedan en local (D:/tfm_corpus). Al repositorio solo van código, fichas,
tablas de metadatos sin valores y fixtures sintéticas. FRED: solo local, sin redistribuir. ICE, S&P, Moody's,
Cboe, FTSE Russell, Nasdaq, Bloomberg y Wilshire conservan el copyright de sus series; Ken French y Shiller,
uso académico con cita; JST, CC BY-NC-SA 4.0 (campo `licencia` del catálogo).
*This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.*

## Vintages (bloque 3)

**Qué hay.** Las 161 series de `tablas/alfred_lista_propuesta.csv` (aprobada) se cargan con TODAS sus vintages de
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
- **Proyecciones del SEP** (`proyecciones: conservar`): visibles desde su fecha de referencia si siguen vigentes (el
  contrato no admite previsiones); si ya las sustituyó otra edición, se descartan.
- **Proyecciones de la CBO** (GDPPOT, NROU; `proyecciones: recortar`): fuera las observaciones posteriores al vintage;
  de cada periodo solo queda lo que traen los vintages publicados desde su fecha de referencia
  (`alfred._recortar_proyecciones`), así que la serie nunca va más allá del último vintage (en la base, las dos acaban en el periodo 2026-01-01).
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

### Qué hacer en el PC con el corpus (en este orden)

Con `INGESTA_CORPUS_DIR` apuntando al corpus (`D:/tfm_corpus`) y el entorno instalado
(`python -m pip install -e ".[dev,ingesta-mercados]" -c constraints.txt`):

```bash
python -m ingesta.mercados_series descargar-bce-rtd          # ~50 min (medido: 48 min, 31 peticiones); reanudable
python -m ingesta.mercados_series construir-base --sin-red   # añade las 4 series del RTD; si se queja de pérdidas: --reemplazar
python -m ingesta.mercados_series curar                      # curada con PIB_EA, HICP_EA y PARO_EA por vintage
python -m ingesta.mercados_series.seleccion --solo-tablas    # NUNCA sin --solo-tablas (reescribiría la lista curada)
python -m ingesta.mercados_series catalogo-agentes           # el catálogo de los agentes, ahora desde la curada real
python -m ingesta.mercados_series.fuentes.bce_rtd_verificacion   # opcional: repite la verificación con el corpus
cd notebooks/fase2/revision_mercados && jupyter nbconvert --to notebook --execute --inplace 01_boceto_10_variables.ipynb
```

Tiempo estimado: **unas 2-3 horas**, casi todo desatendido (la descarga ~50 min, la base y la curada en torno a una
hora, el examen 15-30 min). `catalogo_agentes.csv` de este commit se regeneró en parte en una sesión sin corpus (las
4 series nuevas con sus fechas reales del RTD y el resto con las del CSV anterior; lo no afectado sale idéntico):
`catalogo-agentes` lo rehace entero desde la curada.

## Revisión externa: arreglos del 2026-12-23

La revisión externa del Tema 1 (`notebooks/fase2/revision_mercados/`, 498 series y 1.492 tickers contra referencias
externas) dejó 12 hallazgos; el usuario decidió el 2026-12-23 y se aplicó:

- **Calendario del H.15 y la H.10 (E01, E02).** Los publicadores `fed_h15` (desde 2014-03-31, cuando el H.15 oficial
  pasa a diario) y `fed_h10` llevan `fechas_oficiales` en `config/publicaciones.yaml`: la fecha es la primera
  publicación oficial >= la regla (`visibilidad.ajustar_fecha_oficial`, `config/fechas_oficiales_fed.csv`, solo
  fechas). Corrige 9 días del H.15 (cierres de Washington por nieve y dos tomas de posesión) y 28 de la H.10. El fichero
  lo reescriben `excepciones-alfred` (paso 3 de `refrescar`) y `fechas-oficiales-fed` (`fred.descargar_fechas_oficiales`).
- **H.15 diario de 2005-06 a 2006-02.** La capa `h15_diario` de `preprocesado.yaml` (+7 días) llega al 2006-03-02:
  ALFRED cargaba una vez por semana y nada respalda el hábil siguiente.
- **AAA por vintage de ALFRED** (`vintage_exacto`, publicador `moodys_alfred`, regla previa `MOODYS_AAA`): Moody's corrige
  medias ya publicadas.
- **Paro de la zona euro**: cota inferior t+27 (`bce_rtd.SERIES_RTD[...]["cota_inferior_dias"]`) que descarta el 2006-12
  cargado el 2007-01-10.
- **CPIAUCSL** con `unidad_por_vintage` (base 1967 → 1982-84 en la vintage del 1988-02-26).
- **Errores de dato de un día** (`curada.ERRORES_DATO`: lev búlgaro, dírham, dólar taiwanés, yuan, VXEEM y VXD): el valor
  del día anterior, con nota.
- **Catálogo de los agentes**: el Banco Mundial avisa «vintages por edición del archivo del WDI».
- **Fuera de la curada** (regla `revision_externa_2026_12` de `lista_curada.yaml`): DED3, DTWEXBGS, DTWEXAFEGS,
  TWEXAFEGSMTH, DCPF3M, `deriv:DCPF3M-DFF` (y su alias CPFF), la corona islandesa del BCE, el tipo oficial de Japón del
  BIS, DGS20 (el 20 años pasa a `ust:PAR.20Y`), DTB1YR y USRECD (y su alias USREC); y los precios NGAS.L e ITPS.L. La
  curada pasó a 495 series y 1.492 tickers.

`catalogo_agentes.csv` y su resumen se ajustaron a mano en esta sesión (sin corpus); en el PC los regenera el paso
`catalogo-agentes` de `refrescar`.

### Segunda tanda (2026-12-23)

- **Correcciones de ALFRED en las series de FRED fechadas por regla (A3)**: 55 series con `metodo` `calendario`,
  `cierre_mercado` o `lag_fijo` (H.15, H.10, Moody's, volatilidad de Cboe, SOFR/EFFR/OBFR, IORB, TED, breakevens...)
  servían el valor de hoy con la fecha de la regla: una corrección posterior de FRED se veía con fecha antigua. Llevan
  ahora `revisiones_alfred: true` en el catálogo y `fuentes.alfred.aplicar_revisiones` (en `construir_base`, tras las
  excepciones y antes de las derivadas): la primera publicación conserva su fecha (regla, excepciones y fechas
  oficiales) con el valor de la PRIMERA versión de ALFRED, y cada corrección es una fila nueva (`vintage_exacto`, fecha
  = día de su vintage a la hora del publicador, nunca antes que la primera). Las derivadas A − B con componentes por
  versión se calculan por evento (`base.diferencia_por_versiones`: lo que se veía cada día). La curada mantiene el
  orden de las versiones (`preprocesado.fechas_curadas`: una corrección nunca antes que el dato que corrige, aunque la
  curada retrase la primera publicación) y verifica las derivadas por versión. Tras una revisión adversarial: las
  correcciones se ven a las 23:59 de Nueva York de su vintage (ALFRED solo da el día); si la primera versión de ALFRED
  de un periodo es `'.'`, la fila de la regla queda nula y el valor entra en su vintage (p. ej. DGS30 2002-2006); los
  periodos más nuevos que la descarga de ALFRED esperan a la siguiente; los anteriores a la primera vintage llevan
  `NOTA_PREVIA_ALFRED`; y **sin ALFRED (sin clave ni archivo) la serie no se sirve** (se quita y se avisa).
- **Cambios de base (A4)**: RRSFS, RSAFS y GDP con `unidad_por_vintage` (la vintage del 2025-04-25 del Census y la
  revisión integral del 2013-07-31 reescalan toda la historia).
- **Fuera**: el HICP subyacente del BCE (`ecb:HICP.M.U2.N.XEF000.4D0.ANR`): solo desde 2026 y el Data Portal ya no da
  `VALID_FROM` con `includeHistory`. La curada pasó a 494 series.

### Tercera tanda: C1 a C4 (2026-12-23)

- **C1, fuga por revisiones: arreglar o quitar.** Fuera 79 series revisables que se servían con el valor de hoy y sin
  vintages: las 25 del BIS (brecha de crédito, servicio de la deuda y tipo de cambio real), las 20 de Eurostat (HICP,
  ESI, PIB trimestral y paro por país), las 12 de Goyal-Welch, las 12 diarias de Ken French (factores, momentum e
  industrias), las 5 de la OFR y 5 de Shiller (CAPE, CPI, D, E y P), más 15 alias suyos. La curada pasa a **415
  series** (414 con LONGRATE, abajo). El IPC de Francia e Italia pasa a la OCDE por ediciones (`oecd:CP.FRA`, `oecd:CP.ITA`, canónicos) y el PIB
  de Alemania, Francia, Italia y Reino Unido, al Banco Mundial anual (ediciones del WDI). Arreglada, no quitada:
  `ff:F3M.Mkt-RF`, con las ediciones anuales del archivo oficial de French (`academicos.descargar_archivo_french`,
  de 2005 a 2025; cada edición «MM AAAA Update» se ve desde el día 1 del mes siguiente). Los meses nuevos se ven con
  la edición siguiente: hasta un año de retraso, nunca antes.
- **C2, lo anterior a ALFRED.** En la curada (`preprocesado.fechas_curadas`, capa 4), los periodos anteriores al
  primer vintage de ALFRED (o a la primera edición archivada) se ven desde ese vintage, con su valor, no desde la
  regla: llegan todos juntos ese día. `get_serie` lo avisa; la nota de «posible fuga» desaparece.
- **C3, fechas demasiado prudentes.** Las filas del archivo del WDI llevan `vintage_exacto` (fecha de cada edición):
  la regla conservadora de t+19 meses ya no les toca (de 320-456 días de más a la fecha de la edición). Un año solo
  entra cuando ha terminado (el paro de la OIT traía el año en curso).
- **C4, empalmes.** `curada.empalmar_historia_previa` pone delante de `ecb:ESTR` y `fred:EFFR` la historia de
  `ecb:EONIA` y `fred:DFF` (`empalme: true` en la lista), tal cual: sin ajustar el nivel (el ajuste usaría datos
  posteriores), solo los periodos anteriores al primero de la serie, sin los fines de semana si la serie no los tiene
  y visibles desde la primera publicación propia de la serie (no la revela antes de existir). La previa sigue también
  como serie propia. `shiller:LONGRATE` sale: una sola edición (2026) e interpolada con el año siguiente antes de 1953.
- **Coste de C2**: 115 series con datos anteriores a 2006 no se ven hasta después de 2007-03 (VIX desde 2010-11,
  EUR/USD de FRED desde 2014...): `notebooks/fase2/revision_mercados/resultados/examen_c2_visibles_tarde.csv`. Las 21 del Banco Mundial (anuales) no se empalman con series mensuales o trimestrales.

**En el PC** (cambian valores y vintages de filas guardadas):

```bash
python -m ingesta.mercados_series descargar-alfred          # baja también las 55 series nuevas (diarias: tarda)
python -c "from ingesta.mercados_series.fuentes import academicos as a; a.descargar_archivo_french()"   # C1
python -m ingesta.mercados_series construir-base --sin-red --reemplazar
python -m ingesta.mercados_series curar                       # curada (y luego catalogo-agentes y tablas)
```

### Cuarta tanda: lo que quedaba (2026-12-23)

- **C2-B, cierres de mercado.** 22 series diarias de FRED que casi no se corrigen (≤ 1 % de los periodos tras ALFRED:
  VIX y familia, tipos de cambio del H.10, Moody's diario, diferenciales del Treasury, inflación implícita, EFFR,
  LIBOR, TED y TB3SMFFM) llevan `previa_por_regla: true`: lo anterior a ALFRED conserva la fecha de la regla (con el
  valor del primer vintage y `NOTA_PREVIA_POR_REGLA`), en vez de verse desde el primer vintage. BAAFFM (2,7 %) y el WTI
  (11,5 %) no entran.
- **Días sin prueba oficial.** `config/excepciones_no_probadas.csv` (644 días, casi todos del H.15 de 2007-2014): la
  fecha de la regla iba antes que la primera versión de ALFRED y ninguna publicación oficial lo probaba; se ven desde
  ALFRED. `catalogo.cargar_excepciones` lo suma a `excepciones_publicacion.csv` (la más tardía manda).
- **Picos revisados uno a uno** (389): 293 reales, 9 errores y 89 indeterminados (solo uno en el backtest, la curva
  del BCE a 3 meses del 2012-05-22). Errores nuevos en `curada.ERRORES_DATO`: DEXCHUS 2008-09-12, OVX 2011-11-25,
  DEXTAUS 2000-01-06 y VXEEM 2021-06-23, 2021-08-10 y 2022-03-28 (el mismo último tick anómalo de Cboe). Se retira la
  de DEXCHUS 1998-05-01 (era la paridad real).
- **Fuera**: las divisas que el BCE dejó en 2020 (peso argentino, dinar argelino, dírham y dólar taiwanés) y PARA.
- **El Bund** vuelve a ser serie propia (`rol: unica`): el Bundesbank responde otra vez. La curva AAA del BCE, aparte.
- La curada queda en **410 series** y **1.491 tickers**.

### Precios: decisiones del informe A11 (2026-12-23)

Reglas nuevas en `curada_precios` (paso 4), sobre la referencia de P21 y antes del corte; los crudos (`precios/`) no
cambian. Informe: `notebooks/fase2/revision_mercados/informe_precios_A11.md` §3.

- **Dividendos** (`CORRECCIONES_DIVIDENDO`): `SREN.SW` ÷20 antes del 2001-08-17 (split 20:1); `MB.MI`, `REC.MI`,
  `SPM.MI` y `UNI.MI` ÷1936,27 antes del 2002-01-01 (liras); `MRO.L` (2006-2011) y `002030.KS` (2001-2004) a 0 los
  que superan el 20 % del cierre de la víspera (`D/C_previo > 0,2`). En las anulaciones, la verificación exige el
  número del informe (8 y 5): si no cuadra, no se publica nada. Avisos `dividendo_corregido` y `dividendo_anulado`.
- **Recortes** (`RECORTES_HISTORIA`): fuera lo anterior al 2013-01-02 en `IBTM.L`, al 2019-07-01 en `ETHE` y al
  1998-09-08 en `BATS.L`. Aviso `historia_recortada` y columna `recortadas` del resumen.
- **DECK, 1998-10-13 y 10-14** (`COMPROBAR_CORPUS`): no se cambian. Aviso `comprobar_corpus`: **pendiente de mirar el
  OHLC y el volumen en el corpus**; si la vela está rota, anular la del 13.
- Verificaciones nuevas: `correcciones_dividendo_validas` y `recortes_validos`; `resto_intacto` y
  `quitadas_solo_relleno` solo admiten esos cambios. El resumen suma `dividendos_corregidos` y `dividendos_anulados`.

**En el PC**: `python -m ingesta.mercados_series curar-precios` (aquí no hay corpus de precios: sin probar con datos
reales).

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
  columna (OHLC, split, mercado, divisa o publicación) sigue siendo `ErrorContrato`. Los 5 tickers de la tabla se
  pondrán al día en el próximo refresco. `... proveedores.yahoo posproceso` escribe la cobertura por índice y mercado, los fallidos y las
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
entran 144 salidos y 496 actuales. Sesgo supervivientes − PIT con precio: **7,3 p. p. anuales** (IC 95 % 5,7–8,8;
1996-02 a 2026-06), frente a 6,9 (3,7–10,2) con la muestra antigua de 122 tramos, que queda como respaldo (`descargar
--via muestra`). Es una cota inferior: los salidos sin precio en Yahoo siguen fuera
(`tablas/supervivencia_cobertura.csv`, ficha `supervivencia`). Corrección completa: CRSP vía WRDS (pendiente de la
licencia de MIAX); alternativa: Tiingo (exige cuenta propia; sin probar). Comando: `python -m
ingesta.mercados_series.supervivencia medir`. Es una medición: no añade series, publicadores ni mercados ni escribe en
el almacén.

**Regla fija (saneado P05, 2026-11-21):** en cada fecha solo entran los miembros point-in-time con precio curado
visible, con un aviso con los que faltan (`supervivencia.miembros_con_precio`); la cartera principal se hace con
índices y ETF y las acciones solo como prueba aparte, con el sesgo medido con los precios curados por año
(`python -m ingesta.mercados_series.supervivencia sesgo-curada` → `tablas/sp500_sesgo_supervivencia.csv`: cobertura
por año y cartera equiponderada de los miembros con precio frente al ^GSPC y al SPY, solo % y recuentos).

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

Estado de cada ficha de `results/ingesta/mercados_series/fichas/` (2026-10-13): **ok** si se ha descargado y validado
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

Solo lo que queda (2026-10-13, tras la auditoría de cierre). Las de *timegate* llevan severidad: **media** = puede
adelantar una fecha de decisión en una época concreta; **baja** = solo afecta a `disponible_utc` o a una regla ya
conservadora.

Auditoría de cierre (sin fallos): 300 `get_serie` al azar (22 prefijos de fuente, 1990-2026, una de cada cinco en
USD) y 100 `get_precios` (núcleo y ampliado ya descargado) sin `fecha_publicacion` posterior a la fecha ni
`disponible_utc` posterior a las 16:30 NY; truncado real en 15 series × 4 fechas y 10 tickers × 4 fechas × 2 ajustes;
coherencia `fecha_publicacion` ≥ primera decisión de `disponible_utc` en las 9,86 M filas con hora; splits futuros
(AAPL 2020-08-28, NVDA 2024-06-07) sin efecto en el ajuste; cripto visible en D+1; HICP empalmado, WEO (dato y
proyecciones) y DST; baselines con precios truncados idénticos. Corregido: la JGB del viernes anterior a un festivo
japonés (2026-10-09) se veía en el festivo (15 filas; test de regresión) y el resumen de `construir-base` fallaba con
el empalme del PIB de EE. UU. después de escribir la base (test de regresión).

Precios y universo:
- **Volumen provisional de la última sesión**: resueltos los rechazos del almacén de precios (bloque 6: las
  revisiones de volumen o dividendo ya no paran el ticker; se conserva la vela guardada y se apuntan en
  `logs/revisiones_precios_yahoo.csv`). Queda abierto si conviene no guardar la última sesión hasta D+1, cuando el
  volumen ya es definitivo, en vez de conservar el provisional. ITX.MC, MC.PA, VOD.L, MSFT y NVDA siguen en su última
  sesión guardada hasta el próximo refresco.
- **Supervivencia**: WRDS/CRSP pendiente de la licencia de MIAX (Tiingo, alternativa sin probar). Ya se leen los
  parquet as-traded del ampliado (todos los tramos con precio): 459 de 759 salidos siguen sin precio en Yahoo y 134
  más solo lo tienen fuera de su tramo, así que la PIT cubre de media el 66 % de los miembros de cada mes (37 % en
  1996) y el sesgo medido (7,3 p. p./año, IC 95 % 5,7–8,8) es una cota inferior. Las sospechas de ticker reutilizado
  son heurísticas (fechas, nivel de precio y efectivo, nota del tramo) y sin CIK/PERMNO no se verifican; el IC no
  corrige autocorrelación.
- S&P 500: 28 tramos con el ticker posterior de quiebra (sufijo Q/QQ); el mapeo exige CIK/PERMNO (WRDS).
- VSTOXX (`^V2TX`) no está en Yahoo; constituyentes de Nikkei 225 e Ibovespa sin fuente. ISIN sin verificar: NGAS.L
  y CPER, BITO, VIXY y VBMFX (señal, no se invierten). AIGA.L: Yahoo solo da una vela (otra línea o inactivo).
- Baselines: el 60/40 europeo arranca en 2017-11 (EUNA.DE); alargarlo exige un agregado UCITS más antiguo o el
  empalme con BNDX.

Horas y calendarios (se miden hoy y se aplican hacia atrás; solo adelantan una fecha si en el pasado se publicaba
después de las 16:30 NY o en otro día):
- Verificadas con ediciones archivadas de 2-3 años: BLS (Employment Situation 2010 y 2017, IPC 2017: 8:30), G.17
  (1998: 9:15) y H.8 (2001 y 2008: 16:15). Ver las notas de `publicaciones.yaml`.
- **H.15 diario antes de 2005-06-28 (media)**: el archivo de la Fed solo guarda la edición semanal; si la web no
  publicaba el dato diario, DGS*, DTB*, DFF y demás H.15 diarios se ven hasta una semana antes (son cotizaciones de
  mercado públicas el mismo día, pero no la publicación oficial). Contrastar con un archivo de la página
  `h15/update` o fechar con la edición semanal antes de esa fecha. La curada ya lo hace (capa `h15_diario` de `preprocesado.yaml`: + 7
  días) y desde el 2026-12-22 hasta el 2006-03-02: de 2005-06-28 a 2006-02-28 ALFRED cargaba una vez por semana y
  nada respalda el hábil siguiente (revisión externa, `notebooks/fase2/revision_mercados`).
- **H.15 y H.10 con sus fechas oficiales (revisión externa E01/E02, 2026-12-22)**: el calendario de hábiles no prevé
  los cierres de Washington (nieve, tomas de posesión) ni las ediciones que salen en martes. Desde el 2026-12-22 la
  fecha de `fed_h15` (desde 2014-03-31, cuando el H.15 oficial pasa a diario) y de `fed_h10` es la primera
  publicación oficial >= la regla (`config/fechas_oficiales_fed.csv`, `visibilidad.ajustar_fecha_oficial`; la
  regenera `excepciones-alfred` o `fechas-oficiales-fed`). Corrige 9 días del H.15 y 28 de la H.10; solo retrasa.
- **Ken French antes de las ediciones archivadas (media)**: la regla «+45 días» supone ediciones mensuales desde 1926;
  la biblioteca de datos es de finales de los noventa y se actualizaba con menos frecuencia. Ídem, reglas de
  Goyal-Welch, NBER y OFR sin verificar.
- H.4.1 (baja): el archivo de 1999 dice «the exact time of each release will be announced»; con el margen de 5 min
  ya es decisión del día siguiente. Tesoro 18:00 (baja): ya es día siguiente; sin fuente de la hora histórica.
- BEA, Census y Fed regionales (Chicago, Philadelphia, Kansas City, Dallas, Atlanta, Cleveland) (baja): hora de hoy
  (mañana o mediodía) sin archivo; la fecha la da ALFRED y solo `disponible_utc` puede adelantar unas horas (p. ej.
  la encuesta de Philadelphia salía antes al mediodía).
- **Horizontes del SEP**: solo se ven desde su fecha de referencia; falta decidir si van a una tabla de proyecciones.
- EONIA se fecha con el publicador de €STR (hábil siguiente a las 08:00): conservador.

Macro internacional:
- FMI WEO: ediciones 2008-04 a 2024-10 (3b-2, G3): la API del FMI solo sirve 2025-04 a 2026-10, el `robots.txt`
  de www.imf.org responde 403 (todo prohibido) y DBnomics no se usa. El WEO no cumple D1 (primera publicación visible:
  2025-04-22). Fechas de edición contrastadas con el fichero solo de 2025-04 a 2026-10.
- BCE, Eurostat, BIS y Banco Mundial sin historia de revisiones (valores de hoy con regla y nota de revisable).
- Historia larga (3b-2): el RBA ya llega a 1990 (objetivo) y 1995 (bono a 10 años) con sus ficheros históricos
  oficiales (`xls-hist/f01dhist.xls` y `f02dhist.xls`, misma serie con nota de tramo). BoC: el objetivo a fin de mes
  desde 1996 es `boc:STATIC_ATABLE_V39079`; el diario antes de 2009-04 y el bono a 10 años antes de 2001 no están en
  Valet (limitación; el bono, en la tabla 10-10-0122-01 de Statistics Canada). BoE IADB vetado por `robots.txt`.
- Eurostat sin verificar (conservadoras): paro antes de 2012 (fin de M+2), PIB antes de 2003 (t+71) y PIB por país
  (`EUROSTAT_PIB_PAISES`; no aprovecha los t+30 nacionales). `CREACION_GEO` de EA20 y EA21 sin el registro de cambios
  de Eurostat. Zona euro cambiante (`EA`) del ESI y del paro: Eurostat no la publica (solo EA20/EA21; la clave `EA`
  da 400, medido 2026-11-20; `eurostat.SIN_EA`); el paro cambiante sale del BCE (`PARO_EA`).
- Sin filas por limitación de la fuente (3b-2, medido 2026-11-20): `oecd:LI_AA.EA20` (la OCDE no publica el CLI de
  ninguna zona euro; sustituto `oecd:LI_AA.G4E`) y `oecd:UNEMP.CHN` (no publica el paro de China; sustituto anual
  `wb:CHN.SL.UEM.TOTL.ZS`), en `oecd.SIN_DATOS`. Sin filas por diseño: `philly:EMPLOY`, `philly:PCPI` y `philly:RUC`
  (todos sus vintages son posteriores al primero de ALFRED, que ve los mismos periodos o más).

Mantenimiento y pruebas:
- **OAS de ICE**: fuera de la curada desde el 2026-11-30 (L7). El módulo `archivo_oas` y la orden
  `archivar-oas` se conservan, pero ya no van en `refrescar` (ni en `--mensual`); las capturas hechas siguen en
  `<corpus>/mercados_series/archivo/ice_oas/`. Ediciones académicas: con `refrescar --mensual`.
- **package-data** de los YAML de config en `pyproject.toml` (PR común; hoy basta `pip install -e`).
- Comisiones de DEGIRO e IBKR sin verificar; 1/N con la lista estática del núcleo.
- Sin prueba `live` propia: `bce_curvas` (histórico entero, lento), `boe_curvas`, `jst_macrohistory`,
  `indices_constituyentes`; OCDE y Philadelphia solo comprueban `robots.txt` y la página (`test_t1_c_live_fuentes.py`).

## Decididas

- Divisa base: USD (se guarda la original y se convierte al leer).
- Hora de decisión: 16:30 America/New_York de cada día natural (tras el cierre de Nueva York).
- Supervivencia: se declara y se mide (bloque 7); la corrección con WRDS/CRSP depende de la licencia de MIAX.
- Cripto: Coinbase (USD) principal y Binance Vision de control. Futuros, solo contexto. Fondos, fuera de la optimización.
- Yahoo: el mercado declarado en `universo.yaml` manda sobre `exchangeName`; el respaldo por huso solo avisa para los
  tickers fuera del universo.

## Preguntas abiertas

- ¿Fuente de precios para la versión final (Yahoo, Tiingo o WRDS/CRSP si llega la licencia)?
- ¿Proyecciones (SEP, WEO) en una tabla aparte o fuera del tema?
