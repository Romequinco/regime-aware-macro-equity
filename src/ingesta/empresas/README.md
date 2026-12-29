# Tema 3 · Empresas: filings, fundamentales y sentimiento

**Extra:** ninguno (biblioteca estándar y núcleo) · **Responsable:** Daniel · **Agentes:** Equity y Risk · **Tools:**
`buscar_filings(tk, q, fecha)`, `get_fundamentales(tk, fecha)`, `composite_score(bucket, fecha)` · **Destino:** RAG
base + cajón (texto), base de series (fundamentales). Reglas comunes: [`docs/fase2/README.md`](../../../docs/fase2/README.md).

## Estado: sonda pequeña (10 empresas)

Acordado en el grupo (12-oct-2026): antes de la descarga grande, cada tema prueba sus fuentes con poco volumen y
mide qué hay, desde cuándo, con qué retraso y cuánto ocupa. Universo, ventana y almacenamiento se deciden después.

Muestra: AAPL, MSFT, JPM, XOM, JNJ, WMT, KO, GE (S&P 500 actual, sectores distintos, historia larga) + **Lehman** y
**Enron** (desaparecidas: comprueban que el corpus no tiene sesgo de supervivencia). Ver `universo.MUESTRA_SONDA`.

Se ejecuta con el notebook [`notebooks/fase2/empresas/01_sonda.ipynb`](../../../notebooks/fase2/empresas/01_sonda.ipynb).

## Módulos

| Módulo | Qué hace |
|---|---|
| `universo.py` | ticker ↔ CIK (`company_tickers.json` de la SEC) y la muestra de la sonda. El identificador interno es el **CIK**: los tickers cambian y se reutilizan |
| `sec_edgar.py` | todos los filings de una empresa (incluidas las páginas antiguas), **TimeGate**, descarga comprimida del documento principal y del anexo 99.1 de los 8-K de resultados |
| `secciones.py` | HTML/SGML → texto; secciones de 10-K (Items) y 10-Q (Parte-Item); filas jsonl con los metadatos de `Documento` + `texto` |
| `xbrl.py` | fundamentales `companyfacts` en tabla larga **point-in-time**; `vista_a_fecha` y `reexpresiones` |
| `sentimiento.py` | Loughran-McDonald (proporciones por categoría y tono) y `risk_delta` del Item 1A entre años |
| `fsds.py` | índice trimestral de informes de la SEC (solo `sub.txt`, por trozos): hora oficial de aceptación, nombre y SIC de cada informe |
| `identidad_sp500.py` | empresa del S&P 500 histórico (`EMP…`) ↔ CIK, con fechas (`config/sp500_cik.csv`) |
| `estados.py` | cuentas de los miembros del S&P 500 tal como se conocían cada día: `hechos` y `foto` |
| `recuento.py` | acciones de un informe puestas en los splits de una fecha, sin contar dos veces ni confundir una escisión con un split |
| `contraste_estados.py` | compara la `foto` con el texto de los informes originales |
| `sonda.py` | la prueba de punta a punta: mediciones, tablas y fichas |

Sin dependencias nuevas: solo librería estándar + `pandas`, `pyarrow` y `requests` del paquete.

## Decisiones tomadas en el código

- **TimeGate.** `fecha_publicacion` = la mayor entre `filingDate` y el día de aceptación; si se aceptó ese día a las 16:00
  (Nueva York) o después, el siguiente día hábil de la NYSE. La hora se lee de la cabecera oficial de cada filing (`.hdr.sgml`, `verificar_aceptacion`,
  cacheada): la de `acceptanceDateTime` de la API **no es fiable** (prueba real, 10-K de Apple del 31-oct-2025:
  cabecera 06:01:26, API 14:01:26Z). Mientras un filing no se verifica, lleva la fecha prudente (día hábil siguiente).
  `contrastar_timegate` mide el desfase de la API.
- **Secciones.** Para cada Item se toma el tramo más largo entre su encabezado y el siguiente (el índice da tramos
  cortos). Las secciones que solo dicen *incorporated by reference* (MD&A antiguo remitido al anexo 13) se cuentan pero
  no generan documento.
- **Base y cajón.** Van a la base los 10-K (Items 1, 1A, 1C, 7, 7A, 8) y los 10-Q (Parte I Items 2 y 3, Parte II
  Item 1A), sin enmiendas. El resto, al cajón. Los 8-K de resultados, al cajón.
- **Fundamentales.** Cada cifra se guarda una vez por filing en que aparece, con su `fecha_publicacion`: las
  correcciones posteriores no se filtran al pasado.
- **Texto en el jsonl.** `Documento` no tiene campo de texto; de momento va en la clave `texto` de la misma línea.
  Pendiente de acordar en `comun`.

## Dónde queda cada cosa

```
<INGESTA_CORPUS_DIR>/empresas/            (fuera del repo)
├── sec/submissions/      listas de filings (json.gz)
├── sec/crudo/<cik>/<año>/ documentos originales (gzip)
├── sec/companyfacts/     XBRL (json.gz)
├── documentos/<cik>.jsonl secciones y notas de resultados (una por línea)
├── fundamentales/<cik>.parquet
└── lm/                   diccionario Loughran-McDonald (descarga manual)
results/ingesta/empresas/                 (versionado: solo mediciones)
├── fichas/*.json
└── cobertura.csv · registro_descargas.csv · extraccion_secciones.csv · timegate.csv · volumen.csv · ...
```

## Cuentas de los miembros del S&P 500

Las leen `get_fundamentales` y `comparar_fundamentales` ([`src/herramientas/empresas.py`](../../herramientas/empresas.py)).

```bash
python -m ingesta.comun.datos_agentes_nube bajar        # lo normal: las tablas ya hechas, de S3
python -m ingesta.empresas.fsds --hasta 2026q3          # rehacerlas: índice de informes (126 MB)
python -m ingesta.empresas.identidad_sp500              # empresa -> CIK (solo si cambian los miembros)
python -m ingesta.empresas.estados construir            # baja lo que falte de companyfacts (186 MB) y calcula; unos 5 min
python -m ingesta.empresas.estados cobertura
python -m ingesta.empresas.contraste_estados
```

| Tabla (`<corpus>/datos_agentes/empresas/`) | Qué es |
|---|---|
| `hechos.parquet` | Una fila cada vez que se publica una cifra nueva. Una corrección es otra fila con su fecha; una repetición no se guarda |
| `foto.parquet` | Una fila por informe: doce meses, balance, deuda y acciones que se podían calcular ese día |

- **Fecha.** Manda la presentación, con la regla del TimeGate de arriba y la hora oficial de `fsds`. Un informe aceptado antes de las
  16:00 de Nueva York se ve ese mismo día, y desde las 16:00, el siguiente día hábil. La nota de resultados (8-K) suele salir antes que
  el informe: las cifras se ven algo tarde, nunca antes.
- **Cobertura** (`results/ingesta/empresas/cobertura_estados.csv`, miembros reales de cada fecha, también los que ya no
  están): 47 % en 2009, 86 % en 2010 y más del 99 % desde 2011. Doce meses desde 2012: beneficio neto, 96-99 %; ventas, 90-98 %. Las que salieron del
  índice están igual de cubiertas que las que siguen.
- **Antes de 2009 no hay nada** y no se rellena. En 2009 y 2010 solo están las grandes, y los doce meses faltan casi siempre
  hasta el primer informe anual con XBRL.
- **Sin cuentas** (16 empresas): salieron antes de tener que presentar XBRL o informan a un supervisor bancario (Signature,
  First Republic).
- **Contraste** (`contraste_estados.csv`): 28 informes al azar, la mitad de empresas que ya no están. Todas las cifras
  aparecen en el informe original (una, escrita como «165.8 million», la busca mal el programa y se ha visto a mano), y la hora de
  aceptación coincide con la oficial en los 28.

Límites que hay que conocer:
- **Beneficio operativo** en tres de cada cuatro empresas: bancos, aseguradoras y otras no lo dan. **Deuda** en el 82-90 %; si
  no consta la parte a corto plazo, `deuda_tipo` dice `parcial`. Algunas empresas usan la etiqueta del total para una sola
  partida: manda la suma del balance si es mayor, y `LongTermDebt` si el balance solo trae una parte. En las inmobiliarias se
  suman los bonos y las hipotecas. Si aun así los intereses pasan del 15 % de la deuda, o la deuda del pasivo, queda vacía con
  `no_cuadra`. Si baja a menos del 60 % de la de un informe reciente y el pasivo no baja con ella, la tool avisa de que puede
  faltar una parte (Coca-Cola, 2013: sus 10-Q no llevan los pagarés).
- **Ventas** es la mayor de las etiquetas de ingresos del informe, sin impuestos especiales si las da así (Philip Morris). En un
  banco, intereses netos más otros ingresos. En 28 empresas la mayor no es la línea de ventas: va antes de
  descuentos (Mastercard), de ventas internas (Republic Services), de incobrables (UHS) o de pérdidas de derivados (EQT). Para ellas,
  `config/ventas_etiqueta.csv` dice qué etiqueta no vale y cuál sí, con un informe de la SEC que lo prueba. La lista usa a veces
  informes posteriores, pero solo para saber qué etiqueta es la buena. La cifra sale siempre del mismo informe; si ahí no está la buena,
  queda vacía. No hay regla general: en General Mills o Aon la etiqueta menor es una partida.
  Tres casos sí tienen regla: un 10-K que fecha el año como si fuera un trimestre (L3Harris, 2026), un 10-Q con las ventas de una
  empresa comprada (Emerson, 2023) y el año anterior rehecho tras una escisión (Murphy, 2013).
- **Doce meses.** Son el año anterior, más lo que va de este, menos lo mismo del año anterior. Las tres cifras tienen que ir con
  la misma etiqueta. Si no, se busca otra etiqueta que esté en las tres; `hechos` guarda las que no se eligen como
  `ventas:<etiqueta>`. Se aceptan dos etiquetas si dieron la misma cifra para un mismo periodo; en ventas, si las dos son el
  total (3M, 2018); y, si no, cuando el resto de aquel año va al mismo ritmo o, en beneficio y flujo de caja, cuando nada
  reciente lo desmiente. Este último grupo son unas 1.300 cifras de toda la tabla; donde se puede medir, el error típico es
  menor del 1 %. En lo demás, vacío: Entergy, 2014, daba el año solo con la electricidad. También queda vacío si el trimestre
  del año anterior se rehízo y el año no (MetLife y Prudential, 2023; Jacobs, 2019). Con dos inicios separados cinco días o
  menos y el mismo final, vale lo último publicado (Regions, 2012).
- **Trimestres.** Los cuatro tienen que sumar los doce meses, con un 5 % de margen. Si uno trae la cifra del año entero (Oracle, Aon,
  NiSource), se saca por resta; en los demás casos esa cifra sale vacía y se avisa: el 1,1 % de las fotos, casi todas con el año ya
  corregido por una venta o un cambio contable.
  Sin doce meses con que comparar, no se dan los trimestres sacados por resta ni ventas negativas (ConocoPhillips, 2012).
- **Inversión.** Es la mayor etiqueta de pagos por inmovilizado del informe, con las de petróleo y gas y las de obra en curso
  (`PaymentsForConstructionInProcess`). «Activos productivos» y «otro inmovilizado» solo ganan si la de inmovilizado es mínima: a
  veces incluyen compras de negocios (Ventas, SBA). La cifra más amplia queda en `inversion_amplia`, y la tool avisa si es el doble o más.
  En las petroleras, comprar yacimientos (`PaymentsToAcquireOilAndGasProperty`) no cuenta si el informe da lo que se gasta en perforar
  (Diamondback, 2025), si da activos productivos de al menos la mitad de la compra (Murphy, 2019) o si la compra va sumada al
  inmovilizado (Southwestern, 2014).
- **Control de coherencia** (`estados.revisar` y `empresas.cifras_dudosas`), el mismo para todas las empresas. La foto deja vacías las cifras
  de doce meses que mezclarían etiquetas y las que no pueden ser: amortización negativa, inversión negativa o por debajo del 12 % de la
  depreciación, ventas del año anterior que no casan con lo publicado entonces, margen mayor que las ventas o patrimonio mayor que
  el activo. Todo lo vaciado se anota en `no_cuadra`: el 12 % de las fotos lleva algo, casi siempre una sola cifra. La tool avisa, sin
  vaciar, si la inversión es baja para toda la amortización, si los intereses son mínimos para la deuda, si una de las dos cambia más
  del triple desde el informe anterior, si la inversión ha subido más de un 50 % entre dos informes del último año (Con Edison, 2019),
  si la deuda no llega al 1 % del pasivo (CarMax, 2011), si las ventas de hace un año se han rehecho o no se pueden contrastar (DXC,
  2018), si el valor en bolsa es menor que el 15 % del patrimonio y si una inmobiliaria gana más del 60 % de sus ventas.
- **Límites que quedan.** Puede haber extremos falsos sin aviso: los barridos miran unas fechas, no todas. Dow no da su
  inversión con una etiqueta estándar en los trimestres de 2022 a 2024: vacía. Con Edison dio para 2018 una inversión que
  incluye una compra: con aviso. Philip Morris, abril de 2018 a febrero de 2019: el año va con impuestos especiales y los
  trimestres sin ellos; no hay ventas. PulteGroup solo da su deuda total en algunos informes; en los demás queda vacía.
  AvalonBay y Regency suman en su resultado operativo ventas de inmuebles: margen del 68-69 %, con aviso. AIG, noviembre de
  2010: precio sobre valor en libros de 0,07 con aviso, porque el recuento es anterior al canje con el Tesoro. Harley-Davidson y
  CarMax dan aparte los intereses de su financiera: cobertura muy alta, con aviso. En United Rentals la inversión no incluye los
  equipos de alquiler, con aviso.
- **Cifras que sabemos que están mal y no se corrigen.** Chesapeake: la inversión incluye compra de terrenos en mayo de 2011
  (9.095 M; son unos 7.392) y mezcla dos etiquetas en 2016 y 2017 (en mayo de 2016, 2.511 M; son unos 2.149). Entergy, mayo de
  2016: la inversión, 3.449 M, incluye 948 M que la empresa apunta de golpe en el primer trimestre; el revisor calcula 2.604.
  Constellation Brands, enero de 2019: las ventas, 8.827 M, llevan el año con impuestos especiales y los trimestres sin ellos; son
  unos 8.085. KeyCorp, informe del 31-10-2013: las ventas de hace un año salen 84 M y son unos 4.100; las del año están vacías, así
  que no llega a ninguna medida.
- **Matriz aún vacía.** Antes de cerrar una fusión, la matriz nueva presenta a veces un balance casi a cero (Smurfit Westrock, 2024).
  Con menos de 50 millones de activo se vacían activo, pasivo, patrimonio y caja, y se anota en `no_cuadra`: 16 informes de 12
  empresas. Actavis presentó el 31-10-2013 dos informes, el de la empresa y el de la matriz vacía. No se usa el bueno: su portada
  da 100 acciones, porque ya era filial, y cambiaría también la foto de noviembre de 2014. Ese balance queda vacío hasta febrero.
- **Un 8-K puede rehacer solo una parte de la empresa.** El de Ford del 02-08-2010 da el año 2009 del negocio del automóvil: hasta el
  informe anual siguiente, sus doce meses mezclan las dos cosas.
- **Escisiones.** Hasta el siguiente informe anual, los trimestres salen sin el negocio vendido y el año anterior con él. Los
  doce meses quedan vacíos en vez de mezclarlos. Esta regla vacía en torno al 2 % de las fotos.
- **Splits.** La tabla de precios mezcla splits y escisiones. Es split si la razón es un entero (o su inverso) con un margen del
  0,1 %, o 3:2 y 5:4 casi exactos. Se compara con el informe anterior por si la portada ya lo trae. Si no cuadra, o hubo
  contrasplit y escisión el mismo día (Motorola, DuPont, Willis), o se repartió una clase nueva (Under Armour, 2016), no hay
  capitalización hasta el siguiente recuento.
- **Tras una escisión que resta un 20 % o más al precio** no hay ratios con precio hasta el siguiente informe: las cuentas aún
  incluyen el negocio separado. Kraft (2012) cae aquí: su razón, 1,49998, parece un 3:2 y no lo es.
- **Recuentos dudosos.** Una portada con una errata (Corpay en 2018, Martin Marietta en 2015, Exelon en 2013, Kroger en 2015) y una
  fusión pagada con acciones se ven igual hasta el informe siguiente. La tool avisa si el recuento se aparta más de un 16 % de la
  media diluida y del informe anterior y el balance no lo respalda, o si se multiplica como en un split que aún no se ve en el precio
  (Eaton, 25-02-2011). Son 119 de 34.504 informes. Si pasa de cinco veces la media y nada lo respalda (AIG, febrero de 2011), no hay
  capitalización.
- **Expedia, del 21-12-2011 al 09-02-2012**, tiene la capitalización doblada y solo el aviso de que es aproximada: la tabla de precios
  no trae su contrasplit, que coincidió con la salida de TripAdvisor, y nada de lo publicado esos días lo dice en nuestros datos.
- **Envision, del 05-12-2016 al 28-02-2017, no tiene cuentas.** Nació al fusionarse AmSurg con la Envision anterior; la serie de precios
  es la de AmSurg y las cuentas de la otra no le corresponden.
- **Fusiones pagadas con acciones.** La capitalización usa el último recuento publicado y se queda corta hasta el siguiente (Newell
  en 2016, Raytheon en 2020). La tool lo avisa y da la fecha del recuento.
- **Informes que faltan.** `companyfacts` no trae todos: Legg Mason 2012-2015, Mid-America 2016-2019, Citigroup en 2026 y varias
  eléctricas en el verano de 2026. La tool dice que son las últimas cuentas «que tenemos», no las últimas publicadas.
- **Amortización.** Si se suma la depreciación y los intangibles, y estos no cuadran y pesan más de un 5 %, queda vacía (Elevance, 2014).
- **Beneficio.** Es el de los accionistas, aunque un informe repita luego el año con los minoritarios (Erie, 2012). Sin
  `NetIncomeLoss` se usa el de los accionistas comunes. Si no casa con el BPA por las acciones y el total sí, el total (PNC,
  2020).
- **Correcciones.** Solo cuentan las de la misma etiqueta contable: con otra, la empresa informa de otra magnitud.
- **Acciones.** Con varias clases se usa la media diluida. Sin valor en bolsa ni PER: Berkshire, Visa, Constellation, Hershey y
  alguna más, que solo dan las acciones por clase.
- **Erratas de los informes** (cifras en miles o millones): se reconocen por el informe anterior y se corrigen o se descartan.

## Fuentes

- [x] SEC EDGAR submissions API (lista completa de filings, también los anteriores a los ~1.000 recientes)
- [x] Extracción de secciones de 10-K / 10-Q (HTML moderno y texto de los 90)
- [x] Fundamentales XBRL (`companyfacts`)
- [x] 8-K de resultados (Item 2.02) con su nota de prensa (anexo 99.1)
- [x] Sentimiento Loughran-McDonald + `risk_delta`
- [x] Empresas deslistadas (Lehman, Enron)
- [x] Financial Statement Data Sets: solo el índice de informes
- [ ] EDGAR-CORPUS (Hugging Face), frames, búsqueda de texto completo
- [ ] Transcripciones de calls (Alpha Vantage con clave), FinBERT
- [ ] Fuera de EE. UU.: ESEF (UE), CNMV, Companies House, EDINET, DART…

> **Acceso legal.** Las sondas del plan ya descartaron **SEDAR+** (redirección anti-bot) y **BSE/NSE y HKEX**
> (anti-bot o términos que lo prohíben): no se descargan de forma automática. Tampoco se usan **Motley Fool** ni
> **Seeking Alpha** (sus términos lo prohíben); para los resultados trimestrales, la fuente legal es el 8-K Item 2.02
> con su anexo 99.1. Lista completa y motivos:
> [plan de datos §3.4](../../../docs/fase2/plan_datos.md#34-acceso-legal-fuentes-excluidas); puntos abiertos del
> tema: [anexo B](../../../docs/fase2/plan_datos.md#anexo-b-puntos-abiertos-por-tema).

## Preguntas abiertas

- ¿Universo de empresas (S&P 500 histórico con constituyentes por fecha, STOXX 600, emergentes)?
- ¿Ventana del backtest? Determina cuántos años de filings se bajan.
- ¿Fuente de fundamentales anteriores a XBRL (2009): acceso universitario a WRDS/Compustat?
- ¿Campo de texto en `Documento` (`comun`)?
