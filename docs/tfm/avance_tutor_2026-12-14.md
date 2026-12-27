# Avance para el tutor · 14 de diciembre de 2026

Responde a lo que se pidió en la reunión: **desde cuándo empieza cada tipo de dato (sobre todo noticias)** y **qué
opciones hay para el detector de régimen**. Las cifras salen del repositorio; al final de cada bloque se indica dónde.
Las de series y precios están actualizadas al 27 de diciembre, tras cerrar la revisión de esos datos.

## Resumen

1. **Noticias: texto completo solo desde agosto de 2016** (CC-NEWS). Entre 2007 y 2016 solo hay titulares, tono y
   hechos diarios, y los datasets de texto de esa época (FNSPID, Bloomberg 2006-13) no están medidos. **La crisis de
   2008 no tiene texto de noticias medido.**
2. **El resto de datos empieza bastante antes:** series macro y de mercado desde 2000 o antes (con vintages de
   ALFRED; ver en §2 desde cuándo se pueden usar), acciones desde 1992–2000 (mediana), filings de la SEC desde 1994 (XBRL desde 2009) y bancos centrales desde
   1993–1996.
3. **Por eso la ventana del backtest de los agentes sigue abierta.** Proponemos una ventana escalonada dentro de
   2007–2026 (§3) y queremos contrastarla con el tutor.
4. **Detector de régimen:** hoy `get_regimen` usa D06 (GJR-GARCH-t) en la pista A y D05 (Markov-switching) en la B,
   de forma provisional. Quedan tres opciones para la decisión final (§4).

## 1. Noticias, por épocas

| Época | Qué hay | Tipo | Estado |
|---|---|---|---|
| **2016-08 → hoy** | **CC-NEWS** (Common Crawl): artículos completos, retraso de rastreo de 1,6 h de mediana, hasta ~800 GB/mes | Texto completo | Sonda hecha, apta para backtest. Para 2016 → 2024-06 existe la copia limpia `stanford-oval/ccnews` (893 M de artículos, 967 GB) |
| **2015-02 → hoy** | **GDELT GKG 2.1**: titulares (78 % de las filas), temas y tono, retraso de 2,3 h de mediana | Titular + tono | Sonda hecha. Sin cuerpo del artículo |
| **2017-01 → hoy** | **GDELT DOC 2.0**: serie diaria de tono por tema (se publica en D+5) | Serie de tono | `gdelt_tono:economy` apta para backtest |
| **2006-12 → hoy** | **Wikipedia, Portal:Current events**: ~86.000 hechos diarios resumidos (revisión de las 23:59 UTC, visible en D+1) | Hechos diarios | Apta para backtest |
| **2006-10 → 2013-11** | **Bloomberg 2006-2013** (Hugging Face): la única fuente con texto de 2008 | Texto completo | No medida; licencia dudosa |
| **1999 → 2023** | **FNSPID**: noticias financieras ligadas a acciones del S&P 500 | Sobre todo titular + URL; cuerpo solo en la parte reciente, poco texto antes de 2009 | Parcial; licencia no comercial |
| **1999 → hoy** | **NYT Archive** (titular + resumen) y **Guardian** (texto) | Titular / texto | No probadas: necesitan clave gratuita (pendiente) |
| **1979 → hoy** | **GDELT Events**: eventos codificados con tono | Evento, sin texto | Solo contexto: antes de 2013-04 la fecha es la del reprocesado, no la de publicación |
| **Solo en vivo** | RSS de 36 medios (desde 2025-12) y Bing News (desde 2025-03) | Titular | Sin historia: solo lo que se archive desde ahora |

**Lectura:**

- **Desde 2016:** texto completo, titulares y tono. Es la época con la que el agente de noticias puede trabajar bien.
- **2007–2016:** titulares y tono de GDELT (desde 2015), hechos diarios de Wikipedia y titulares de FNSPID. El texto
  completo dependería de Bloomberg 2006-13 o de las claves de NYT y Guardian, que no hemos medido.
- **Descarga histórica:** el script `src/ingesta/noticias_alt/historico_s3.py` (7 de diciembre) baja **titulares** de
  FNSPID de 2007 a 2009 y una muestra de CC-NEWS desde 2016. Falta documentar qué se ha descargado y dónde.

Fuentes: `src/ingesta/noticias_alt/README.md` (cifras principales), `results/ingesta/noticias_alt/cobertura.csv`,
`docs/fase2/plan_datos.md`.

## 2. El resto de datos

| Tipo | Fuente | Desde | Estado | Ojo con |
|---|---|---|---|---|
| **Series macro y de mercado** | FRED/ALFRED, BCE, Eurostat, OCDE, Banco Mundial, BIS, Ken French… | El 82 % de las series tiene datos de 2000 o antes, pero solo el 41 % se puede usar ya a finales de 2000, el 55 % a finales de 2006 y el 73 % a finales de 2012 | **Descargado, curado y revisado:** 410 series y 3 proyecciones de la Fed (corte del 13-11-2026) | Un dato solo se muestra desde que consta su publicación, así que parte de la macro de EE. UU. aparece después de 2007. El agente ve el dato como se publicó, no el revisado |
| **Precios** | Yahoo (acciones, ETF e índices) | 1927 (S&P 500); inicio mediano de las acciones: 1992 en dólares y 2000 en el resto | **Descargado, curado y revisado:** 1.488 tickers | Sesgo de supervivencia medido y sin corregir: la cartera principal usa índices y ETF |
| **Composición del S&P 500** | Pertenencia punto en el tiempo | 1996-01 → 2026-08 | Descargado | Con precio, el 68 % de los días-miembro (78 % desde 2007, 88 % desde 2016) |
| **ETF UCITS** | Equivalentes europeos de los ETF de EE. UU. | Como pronto 2008 (mediana 2013) | 48 mapeados, empalmados con el ETF de EE. UU. | El 60/40 UCITS puro empieza en 2017-11 |
| **Filings de la SEC** | EDGAR: 10-K, 10-Q y 8-K de resultados | 10-K y 10-Q desde 1994; 8-K de resultados desde 2003; **XBRL desde 2009** | Sonda con 10 empresas (incluidas Lehman y Enron); universo por decidir | Item 1A (riesgos) desde finales de 2005. Antes de 2009 no hay cifras XBRL |
| **Bancos centrales** | Fed, BCE, BoE, BoJ, BIS, FSR… | Comunicados y actas desde 1993–1996; FSR del BCE desde 2004 y de la Fed desde 2018 | Sonda y piloto en S3 (73 documentos); falta la descarga histórica | Actas del FOMC visibles unas 3 semanas después de la reunión |
| **Datos alternativos** | Polymarket, Kalshi, jets privados (EWS), operaciones del Congreso, GPR/EPU… | Polymarket desde 2020 (útil desde 2024); jets desde 2025-10; Congreso desde 2014 | En exploración | La mayoría solo sirve en vivo, no en backtest |
| **Régimen (Fase 1)** | Series de mercado y macro | **Pista A:** 1962 (41 series). **Pista B:** 2007 (106 series) | Hecho | Fuera de muestra: A desde 1970 (17 crisis) y B desde 2010 (9 crisis) |

Fuentes: `src/ingesta/mercados_series/README.md`, `docs/fase2/mercados_series/`, `src/ingesta/empresas/README.md`,
`docs/fase2/bancos_riesgo/revision_cartera_s3.md`, `src/ingesta/noticias_alt/README.md`, ADR-002.

## 3. Qué implica para la ventana del backtest

Los límites que la acotan: **texto de noticias desde 2016**, XBRL desde 2009, Yahoo fuera de EE. UU. desde 2000 y
bancos centrales y EDGAR desde 1993–1994.

| Opción | A favor | En contra |
|---|---|---|
| (a) **2007–2026** | Alineada con la pista B del régimen; incluye 2008, 2011, 2015, 2018, COVID y 2022 | Noticias pobres antes de 2016 (solo titulares y tono) y poco más de la mitad de las series utilizables al empezar |
| (b) **2016–2026** | Todas las fuentes completas | Solo dos crisis grandes (COVID y 2022) para contrastar la hipótesis |
| (c) **Escalonada por fuente** | Aprovecha todo y declara qué ve el agente en cada época | Las épocas no son comparables entre sí |

**Nuestra propuesta:** (c) dentro de 2007–2026. El backtest principal cubre 2007–2026, el agente de noticias usa en
cada época lo que había (titulares y hechos antes de 2016, texto completo después) y se reporta aparte el tramo
2016–2026 con todas las fuentes. Así se contrasta la hipótesis con más crisis sin esconder el hueco de texto.

## 4. Detector de régimen: opciones para la decisión final

Cómo se ha medido: validación *walk-forward* fuera de muestra, score de detección (F1 entre crisis detectadas y
precisión diaria) y MCS de Hansen, Lunde y Nason con pérdida diaria 1 − J de Youden. Resultados en el tramo fuera de
muestra:

| | Score A | Crisis A | Falsas alarmas A | Score B | Crisis B | Falsas alarmas B | MCS (pérdida A · B) |
|---|---|---|---|---|---|---|---|
| **D06 · GJR-GARCH-t** (en uso en A) | 0,54 | **17/17** | 63 % | 0,60 | 8/9 | 55 % | **0,550** (1.º) · 0,621 (2.º) |
| **D05 · Markov-switching** (en uso en B) | 0,55 | **17/17** | 62 % | **0,65** | **9/9** | **52 %** | 0,565 (2.º) · **0,610** (1.º) |
| **D10 · Turbulencia** | 0,61 | 16/17 | 54 % | 0,46 | 9/9 | 70 % | 0,652 · 0,653 |
| **Fusión online** | **0,66** | 15/17 | **48 %** | 0,58 | 7/9 | 54 % | entra en el MCS de A (0,577) |

Las tres opciones:

1. **Un detector individual por pista (lo que hay hoy): D06 en A y D05 en B.** Son los primeros del MCS en cada
   pista y usan una sola serie (el retorno del S&P 500), así que son simples y explicables. Es la opción por defecto.
2. **Un único detector para las dos pistas: D05.** Es el primero en B y el segundo en A (dentro del MCS, p = 0,65),
   detecta todas las crisis en las dos y simplifica la tool y la explicación al cliente. Lo mismo valdría para D06
   (dentro del MCS en las dos).
3. **La fusión online en la pista A.** Es la única combinación que supera al mejor detector solo (0,655 frente a
   0,614) y la que menos falsas alarmas da, pero **no funciona en B** (0,581 frente a 0,647) y sus pesos no aprenden
   (en la segunda mitad la media simple rinde igual). Veredicto pre-registrado: indicio.

**Lo que ya está descartado:** fusiones fijas (423 en A y 547 en B), termómetros PCA, el pool de variantes,
supervisados (logit L1 y random forest) y datos sintéticos (10 generadores). Ninguno mejora al mejor detector solo:
con 17 crisis, la complejidad no se paga.

**Un dato a tener en cuenta:** el MCS es ancho. En A entran 13 modelos, entre ellos la regla simple «volatilidad por
encima de su percentil 90» (VOL_P90). Los datos no permiten separar con seguridad a los mejores detectores de una
regla sencilla, y eso refuerza elegir algo simple y explicable.

**Pendiente para cerrar la Fase 1:** la decisión final (notebook 21, ADR-006), la validación con datos no usados
(notebook 22), la explicabilidad (XAI) del detector elegido y si se añade un tercer estado, «alerta».

Fuentes: ADR-010 §9, ADR-011 §9, `results/detectores/pool/mcs_NUPR_{A,B}.csv`, `results/fusion/online/evaluacion_{A,B}.csv`,
`configs/regimen.yaml`.

## 5. Preguntas para el tutor

1. **Ventana del backtest:** ¿le parece bien la opción (c) dentro de 2007–2026, o prefiere 2016–2026 con todas las
   fuentes?
2. **Noticias antes de 2016:** ¿merece la pena pedir las claves de NYT y Guardian, o usar Bloomberg 2006-13 pese a su
   licencia dudosa, para tener texto de 2008?
3. **Detector:** ¿uno por pista (D06 y D05), uno común (D05) o probar la fusión online en A en la decisión final?
