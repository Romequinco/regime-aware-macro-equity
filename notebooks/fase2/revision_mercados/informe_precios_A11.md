# Informe A11 · revisión uno a uno de los 33 tickers de precios en ámbar (Tema 1)

Fecha: 2026-12-23 (foto de ese día: hoy no queda ningún ticker en ámbar). Alcance: los 33 tickers en ámbar de `resultados/examen_precios_excepciones.csv` (NGAS.L e ITPS.L, en
rojo, ya salen de la lista y no se revisan aquí). Este informe **no contiene precios ni valores de cotización**:
solo fechas, las razones del cierre (`razón` = cierre / cierre previo) y los `abs_dlog` que ya están en las tablas del
repo, y hechos públicos con su fuente.

**Material usado (sin velas: no hay corpus en esta máquina y los precios de Yahoo no se descargan):**
`results/ingesta/mercados_series/tablas/precios_curados_saltos.csv`, `precios_curados_avisos.csv`,
`eda_precios_incidencias.csv`, `config/lista_curada.yaml`, `saneado_precios.py`, `calidad.py`, `timegate.py` y el
README de `mercados_series`, más búsquedas web de los eventos corporativos.

## 0. Dos cosas que conviene saber antes de leer la tabla

1. **Qué quiere decir «no persiste».** En `saneado_precios.clasificar_saltos`, un salto de más del 50 % es `real (no
   persiste)` cuando las 3 sesiones siguientes (`VENTANA_CONFIRMACION`) **no** se quedan a menos de la mitad del salto
   del nivel nuevo, es decir, cuando la cotización **sigue moviéndose mucho**. No quiere decir que vuelva al nivel
   previo: si volviera en 1-3 sesiones sería un `pico` y ya se habría corregido. En una crisis (septiembre de 2008, los
   rescates, el *short squeeze* de 2021) lo normal es justo esto: un salto enorme seguido de más saltos. Por eso la
   mayoría de los PICO_AISLADO de acciones de EE. UU. son **movimientos reales**.
2. **Qué hace un «dividendo alto» en el ajuste total.** `timegate.ajustar_a_fecha` multiplica la historia anterior a
   cada fecha ex por `1 − D/C_previo`. **Si `D ≥ C_previo`, ese dividendo no se aplica** (solo aviso). En
   `eda_precios_incidencias.csv`, `abs_dlog = −log(1 − D/C)` y vale 13,816 cuando `D/C ≥ 0,999999` (tope). De ahí salen
   dos casos muy distintos:
   - `abs_dlog = 13,816` (MB.MI, REC.MI, SPM.MI, UNI.MI, BATS.L): dividendo mayor que el precio → **no se aplica**; el
     retorno total solo pierde los dividendos de verdad de esos años (sesgo pequeño, a la baja).
   - `abs_dlog` entre 0,24 y 0,93 (002030.KS, MRO.L, SREN.SW): **sí se aplica** y **infla el retorno total**. La suma de
     los `abs_dlog` es el log del factor extra: **002030.KS ≈ ×16** (suma 2,79), **MRO.L ≈ ×20** (suma 3,01) y
     **SREN.SW ≈ ×10** (suma 2,31) en el retorno total acumulado de antes de esas fechas. Estos tres son los más
     graves del informe.

Veredictos: **(a)** movimiento real · **(b)** evento corporativo que el curado debería tratar como split/consolidación ·
**(c)** error de dato de Yahoo (unidad, divisa, vela rota, ticker de otra empresa) · **(d)** indeterminable sin velas.

## 1. Tabla resumen

| Ticker | Nombre | Motivo del examen | Ver. | Evidencia (1 línea) | Acción recomendada |
|---|---|---|---|---|---|
| IBTM.L | iShares $ Treasury 7-10yr UCITS | 1 salto ×1,9 en un ETF (2008-02-19) | c | Bajada el 2008-02-18 (en el EDA) y vuelta el 2008-02-19; 2008-2012 sin volumen y OHLC plano; corr. semanal 0,254 con IEF; fondo lanzado el 2006-12-08 ([iShares](https://www.ishares.com/uk/individual/en/products/342294)) | Recortar historia antes de 2013-01-02 (o anular 2008-02-18/19) y comprobar divisa con el corpus |
| ETHE | Grayscale Ethereum Trust | 4 saltos (×5, ×1,9, ×0,2, ×1,7) en un ETF, 2019-06-20/25 | a | Cotiza en OTCQX desde el 2019-06-20 con primas sobre el NAV de cientos de % ([SEC](https://sec.gov/files/rules/sro/nysearca/2023/34-98780.pdf), [CryptoGlobe](https://cryptoglobe.com/latest/2019/06/5200-ethereum-investor-buys-eth-at-three-times-its-all-time-high)) | Recortar historia antes de 2019-07-01 |
| AIG | American International Group | 3 saltos no persisten (2008-09-15, 2009-03-16, 2009-08-05) | a | −61 % el día de Lehman; +62,7 % el 2009-08-05 ([Insurance Journal](https://amp.insurancejournal.com/news/national/2009/08/06/102798.htm)); el 2009-03-16 lideró el S&P 500 ([123jump/ticker.com](https://ticker.com/marketu/viewMarketUpdate/7647)) | Mantener y marcar revisado (mirar 2009-03-16 en el corpus) |
| C | Citigroup | 1 salto (2008-11-24, ×1,6) | a | +58 % tras el rescate del Tesoro ([CNN Money](https://money.cnn.com/2008/11/24/news/companies/citigroup_reaction/)) | Mantener y marcar revisado |
| CBRE | CBRE Group | 1 salto (2009-03-25, ×1,6) | a | Encabezó las subidas del S&P 500 ese día ([ticker.com](https://ticker.com/marketu/viewMarketUpdate/7706)) | Mantener y marcar revisado |
| COO | Cooper Companies | 1 salto (1993-09-30, ×1,7) | d | Sin fuente del día; en 1993 era una empresa en crisis con capitalización mínima ([10-K/A 1993, SEC](https://www.sec.gov/Archives/edgar/data/711404/000095011794000037/0000950117-94-000037.txt)) | Mantener y marcar revisado (anterior a 2000) |
| DECK | Deckers Outdoor | 1 salto (1998-10-13, ×0,5; y 10-14 ×1,7) | d | Sin fuente; 1998 fue el peor año de la acción ([StatMuse](https://old.statmuse.com/money/ask/worst+performing+sandp+stocks+in+1998)); caída a la mitad y vuelta al día siguiente casi cumple la regla de pico | Comprobar con el corpus; si es vela rota, anular la sesión 1998-10-13 |
| EQIX | Equinix | 1 salto (2001-04-09, ×1,5) | a | Peor día −42 % el 2001-04-06 y mejor día +55 % el 2001-04-09 ([Ticker League](https://tickerleague.com/companies/EQIX/price-character)) | Mantener y marcar revisado |
| HIG | Hartford | 1 salto (2008-10-30, ×0,5) | a | Cayó casi un 50 % por la pérdida del 3T08 ([Insurance Journal](https://amp.insurancejournal.com/news/national/2008/10/30/95130.htm), [InvestmentNews](https://www.investmentnews.com/life-insurance-and-annuities/hartford-may-need-2b-to-maintain-ratings/18340)) | Mantener y marcar revisado |
| LVS | Las Vegas Sands | 1 salto (2008-10-29, ×1,8) | a | +80 % al cierre, mayor subida desde su salida a bolsa ([Money Morning](https://moneymorning.com/2008/10/30/las-vegas-sands-corp/), [Review-Journal](https://www.reviewjournal.com/news/gaming-stocks-rebound)) | Mantener y marcar revisado |
| WMB | Williams Companies | 2 saltos (2002-07-22 ×0,4; 2002-07-29 ×2,0) | a | −60 % por la crisis de liquidez y luego ventas de activos y crédito garantizado ([NGI](https://www.naturalgasintel.com/?p=47187), [10-Q 2002](https://www.sec.gov/Archives/edgar/data/0000107263/000095013402014240/d00961e10vq.txt)) | Mantener y marcar revisado |
| CVNA | Carvana | 1 salto (2023-06-08, ×1,6) | a | +56 % tras subir la previsión del 2T23 ([CNBC](https://www.cnbc.com/2023/06/08/carvana-shares-surge-after-company-boosts-second-quarter-guidance.html)) | Mantener y marcar revisado |
| 002030.KS | Asia Holdings (antes Asia Cement) | 5 dividendos altos (2001-2004, abs_dlog 0,32-0,93) | c (prob.) | Dividendo entre un 27 % y un 61 % del precio, creciente cada año: implausible; además un salto sin split el 2005-09-29 y una escisión en 2013 ([Investing](https://kr.investing.com/equities/asia-cement)) | Anular los 5 dividendos o recortar historia antes de 2005-10-04; comprobar con el corpus y DART |
| 0981.HK | SMIC | 1 salto (2009-11-11, ×1,7) | d (a prob.) | Acuerdo con TSMC del 2009-11-09/10, que ponía fin a todos los pleitos ([InfoWorld](https://www.infoworld.com/article/2271990/tsmc-reaches-290m-settlement-with-china-s-biggest-chip-maker.html), [Digitimes](https://digitimes.com/news/a20091111PD204.html)) | Mantener y marcar revisado |
| BATS.L | British American Tobacco | 7 dividendos altos (1995-1998, D ≥ precio) | c | Toda la historia anterior a la escisión de B.A.T Industries (BAT plc cotiza desde el 1998-09-08: [BAT](https://www.bat.com/investors-and-reporting/shareholder-information/faq/capital-gains-tax)) | Recortar historia antes de 1998-09-08 |
| FMCC | Freddie Mac | 3 saltos (2008-09-19/22/23) | a | Intervención del 2008-09-07 (salto del 2008-09-08) y veto a las ventas en corto del 2008-09-19 ([SEC](https://sec.gov/news/press/2008/2008-211.htm)); acción de céntimos tras la intervención | Mantener y marcar revisado |
| FNMA | Fannie Mae | 3 saltos (2008-09-23, 2008-11-26, 2008-11-28) | a | Igual que FMCC; el 2008-11-25 la Fed anunció la compra de 600 000 M$ en deuda y MBS de las agencias ([Fed](https://federalreserve.gov/newsevents/press/monetary/20081125b.htm)) | Mantener y marcar revisado |
| GME | GameStop | 8 saltos (ene-mar 2021 y 2024-05-13/14) | a | *Short squeeze* de enero de 2021 y vuelta de «Roaring Kitty» en mayo de 2024 (hechos muy conocidos; el curado ya cita el 2021-02-24) | Mantener y marcar revisado |
| GNW | Genworth | 2 saltos (2008-09-19, 2008-11-13) | a | +30 % a media sesión el día del veto a los cortos ([AP vía law.com](https://www.law.com/dailyreportonline/almID/1202551678159/)) | Mantener y marcar revisado |
| MB.MI | Mediobanca | 14 dividendos altos (1987-2000, D ≥ precio) | c | Dividendos de antes de 2002 en liras con precios en euros: ×1936,27 ([Banca d'Italia](https://www.bancaditalia.it/servizi-cittadino/servizi/cambio-banconote/cambio-lira-euro/index.html)) | Corregir los dividendos (÷1936,27) o anularlos y marcar revisado |
| MRO.L | Melrose Industries | 8 dividendos altos (2006-2011, abs_dlog 0,24-0,64) | c (prob.) | Dividendos de entre un 22 % y un 47 % del precio cada semestre; Melrose hizo varias devoluciones de capital con agrupación de acciones (7 por 48 en 2016, 9 por 10 en 2021: [ICE](https://www.theice.com/publicdocs/liffe/corporate_actions/2016/CA-2016-054-Lo.pdf), [RNS](https://lse.co.uk/rns/MRO/return-of-capital-and-total-voting-rights-icms40yn1avgdfl.html)) | Anular los 8 dividendos (o reescalarlos) tras comprobarlo con el corpus |
| MTG | MGIC Investment | 1 salto (2008-09-18, ×1,7) | d (a prob.) | Sin fuente del día; semana del rescate de AIG y del plan TARP, con subidas fuertes de las aseguradoras hipotecarias ([contexto MGIC sep-2008](https://law.com/dailybusinessreview/almID/1202573267322)) | Mantener y marcar revisado |
| NBR | Nabors (antes Anglo Energy) | 1 salto (1987-05-18, ×1,6) | a | Anglo Energy estaba en Chapter 11 de 1983 a 1988; la acción se multiplicó por 10 hasta mediados de 1987 ([FundingUniverse](https://www.fundinguniverse.com/company-histories/nabors-industries-inc-history/)) | Mantener y marcar revisado (opción: recortar antes de 1988-06-01) |
| NKTR | Nektar Therapeutics | 1 salto (2026-02-10, ×1,5) | a | +43-51 % por los datos de rezpeg en REZOLVE-AD ([Benzinga/Finviz](https://finviz.com/news/306082/nektar-therapeutics-stock-is-trending-tuesday-whats-going-on)) | Mantener y marcar revisado |
| PBI | Pitney Bowes | 1 salto (2021-01-26, ×1,8) | a | Subida en la ola de valores *meme* de enero de 2021 ([Motley Fool](https://www.fool.com/investing/2021/01/26/why-pitney-bowes-stock-just-rocketed-52)) | Mantener y marcar revisado |
| REC.MI | Recordati | 7 dividendos altos (1995-2001, D ≥ precio) | c | Liras frente a euros, como MB.MI | Como MB.MI |
| SPM.MI | Saipem | 8 dividendos altos (1987-2001, D ≥ precio) | c | Liras frente a euros, como MB.MI | Como MB.MI |
| SREN.SW | Swiss Re | 7 dividendos altos (1995-2001, abs_dlog 0,26-0,39) | c | Split 20:1 efectivo el 2001-08-17 ([Swiss Re](https://www.swissre.com/investors/shares/share-split.html)); el dividendo sale unas 20 veces más grande de lo normal | Corregir los dividendos anteriores al 2001-08-17 (÷20) o anularlos |
| UIS | Unisys | 1 salto (2009-04-16, ×1,7) | d | Sin fuente del día (resultados del 1T09 el 2009-04-28: [Unisys](https://www.lse.co.uk/rns/unisys-announces-first-quarter-2009-financial-results-hyxgxlquabvbf6s.html)); era acción de céntimos antes del contrasplit 1:10 del 2009-10 | Mantener y marcar revisado (mirar en el corpus) |
| UNI.MI | Unipol | 11 dividendos altos (1991-2001, D ≥ precio) | c | Liras frente a euros, como MB.MI | Como MB.MI |
| 0285.HK | BYD Electronic | 1 salto (2008-10-02, ×1,8) | d | Sin fuente de la filial; la matriz BYD se disparó a finales de sep-2008 con la entrada de Buffett ([Shanghai Daily](https://archive.shine.cn/business/auto/BYD-Stock-Surges-26-In-Biggest-Gain/shdaily.shtml)) | Mantener y marcar revisado (mirar en el corpus) |
| PARA | «Parabolic Technologies» | 4 saltos (2024-01-05, 2024-09-20, 2024-09-24, 2024-10-09) | c | **Ticker reutilizado**: el fichero es Banzai International, ahora Parabolic Technologies, no Paramount. Sus contrasplits coinciden con las fechas del fichero: 1:50 el 2024-09-19, 1:10 el 2025-07-08 y 1:20 el 2026-05-08 ([8-K Banzai](https://www.sec.gov/Archives/edgar/data/1826011/000149315224036413/form8-k.htm), [Panabee](https://www.panabee.com/news/nasdaq-issues-delisting-notice-to-parabolic-technologies-after-cumulative-1-for-2-000-re)). PARA de Paramount dejó de cotizar el 2025-08-06 ([Nasdaq](https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2025-414)) | **Sacar de la lista** (P02, ticker reutilizado) |
| SLR.MC | Solaria | 1 salto (2012-06-05, ×1,5) | d | Sin fuente del día; en 2012 era un valor pequeño y muy volátil | Mantener y marcar revisado (mirar en el corpus) |

## 2. Razonamiento por ticker

**IBTM.L · (c).** En la tabla del EDA hay un salto sin split el 2008-02-18 (entre −33 % y −50 %, fuera del alcance de
P11) y el 2008-02-19 la vuelta (×1,9): son una vela rota de un día que la regla de pico no ve, porque la bajada no
llega al 50 %. El curado ya corrigió otro pico el 2008-07-04/07. De 2008-01-02 a 2012-12-17 hay 257 velas con OHLC
plano sin volumen y 269 con volumen cero: son cotizaciones indicativas, no negociación. La correlación semanal con IEF
(0,254) apunta a una serie mala o a una divisa mezclada (la tabla dice GBP para un fondo en dólares; las líneas en
libras que documenta iShares son IGTM, desde 2019, e IGTA, desde 2024). Lo más limpio es recortar antes de 2013 y
comprobar en el corpus la divisa y si la correlación mejora después.

**ETHE · (a).** ETHE cotiza en OTCQX desde el 2019-06-20, el mismo día del primer salto (×5). En esos primeros días
cotizó con primas del 500 al 1.150 % sobre el NAV y llegó a pagarse varias veces su valor. Los saltos son reales, pero
el mercado era muy estrecho, y las sesiones del 2019-06-14 al 2019-06-19 no tienen volumen y tienen el OHLC plano:
son velas previas a la cotización. ETHE ya es «no invertible» (solo señal y referencia), así que recortar antes de
2019-07-01 cuesta dos semanas y quita 4 saltos de serie de mercado inmaduro.

**AIG · (a).** El 2008-09-15 (×0,4) es la caída del día de Lehman, con la rebaja de rating y el rescate de la Fed del
2008-09-16. El 2009-08-05 (×1,6) es el +62,7 % documentado, con un volumen 17 veces el del día anterior. El
2009-03-16 (×1,7) solo está confirmado en parte (AIG encabezaba el S&P 500 a media sesión con +18,6 %): conviene
mirarlo en el corpus. El contrasplit 1:20 del 2009-07-01 ya está registrado.

**C · (a).** El 2008-11-24 es el rescate de Citigroup (20.000 M$ de capital y garantía sobre unos 306.000 M$ de
activos): +58 %, según CNN y Bloomberg. Coincide con la razón (×1,6). El contrasplit 1:10 del 2011-05-09 está
registrado.

**CBRE · (a).** El 2009-03-25 encabezó las subidas del S&P 500 (ticker.com). En marzo de 2009 CBRE hizo una
ampliación de capital y era un valor de crisis muy castigado. Coincide con la razón (×1,6).

**COO · (d).** En 1993 Cooper Companies salía de una etapa de pérdidas y escándalos, con una capitalización de los no
vinculados de unos 15 M$ a fin de año (10-K/A). Saltos del 60-70 % en un valor así son verosímiles, pero no hay fuente
del día. Es anterior a 2000 y queda fuera del periodo útil del TFM: basta con mantener y marcar.

**DECK · (d), sospechoso de (c).** El 1998-10-13 cae a la mitad (×0,5) y el 1998-10-14 sube ×1,7: neto, vuelve a
≈ 0,85 del nivel previo. Le falta poco para la regla de pico (vuelta a menos de 0,15 en log), así que puede ser una vela
rota que el curado deja pasar por un margen pequeño. Deckers perdió un 72 % en 1998 y una caída real así es posible,
pero un rebote del 70 % al día siguiente sin noticia es raro. Hay que mirar en el corpus el volumen y el OHLC de esas
dos sesiones.

**EQIX · (a).** Equinix tenía un año de cotización y estaba en plena caída de las punto com. Un agregador lista el
peor día de su historia (−42 %, 2001-04-06) y el mejor (+55 %, 2001-04-09) justo en esas fechas; las dos están en la
tabla del EDA. Es un patrón de capitulación y rebote real, aunque esa fuente puede venir de los mismos datos de Yahoo
(evidencia débil).

**HIG · (a).** El 2008-10-30 (×0,5) es la caída de casi el 50 % tras la pérdida de 2.600 M$ del 3T08 (FT,
Bloomberg). El 2008-11-03 (×1,6) y el 2008-12-05 (×2,0, ya en `SALTOS_REALES`) son rebotes de la misma crisis.

**LVS · (a).** El 2008-10-29 sube un +80 % al cierre (+122 % a media sesión), con más de 55 M de acciones. Fue su
mayor subida desde la salida a bolsa de 2004, por el cierre de cortos tras caer a mínimos el 2008-10-28. Coincide con
la razón (×1,8).

**WMB · (a).** El 2002-07-22 (×0,4): Williams avisa de pérdidas en *trading* de energía y no logra renovar su crédito
a corto plazo, y la acción pierde más del 60 % en el día. El 2002-07-29 (×2,0) es el rebote de la semana en que
consigue 1.300 M$ de crédito garantizado y vende activos (10-Q). Son dos saltos reales de la misma crisis.

**CVNA · (a).** El 2023-06-08 sube un +56 % (hasta +68 % en la sesión) al anunciar un EBITDA ajustado positivo para el
2T, con un 69 % del capital flotante vendido en corto. Coincide con la razón (×1,6).

**002030.KS · (c) probable.** Los cinco dividendos (diciembre de 2001 a 2004, y el 2001-01-02) equivalen a entre un
27 % y un 61 % del cierre previo y crecen cada año. Para una cementera coreana eso no es creíble: es casi seguro un
error de escala de Yahoo en los dividendos (o en los precios anteriores a 2005). Además hay un salto sin split el
2005-09-29 (`abs_dlog` 1,62) y un contrasplit en 2013 (la escisión en *holding*). Como **sí se aplican**, inflan el
retorno total previo unas 16 veces. Recomiendo anular los cinco dividendos o, más sencillo, recortar antes del
2005-10-04, que quita también el salto de 2005. No hay que recortar desde el principio sin comprobarlo antes en DART.

**0981.HK · (d), probablemente (a).** El 2009-11-09/10 SMIC firmó con TSMC el acuerdo que cerraba todos los pleitos
(pago en efectivo y acciones, hasta un 10 % para TSMC). Una subida de ×1,7 en la sesión siguiente es verosímil en un
valor de céntimos de HKD, pero no he encontrado la cifra del día. El contrasplit 10:1 de 2016 está registrado.

**BATS.L · (c).** Los siete dividendos (1995-03 a 1998-03) son mayores que el precio: un error de unidad (peniques
frente a libras) o de entidad (son de B.A.T Industries, el grupo de antes de la escisión del 1998-09-08 en BAT y
Allied Zurich, 1 + 1 por cada 2). Hoy no se aplican, así que el daño es pequeño, pero la historia anterior a 1998-09-08
es de otra sociedad, y en USD no sirve antes de 1999 (L6). Recortar antes de 1998-09-08 no cuesta nada y lo resuelve
todo.

**FMCC · (a).** El 2008-09-07 el FHFA intervino Freddie Mac (salto del 2008-09-08, ×0,2). Los tres marcados (09-19,
09-22, 09-23) son de la semana del veto a las ventas en corto y del plan TARP, en un valor que ya cotizaba a céntimos:
oscilaciones de ±50 % diarias son normales. El 2009-08-10 (×2,3) es la subida por los beneficios de Freddie. El pico
del 2013-03-20 ya está corregido.

**FNMA · (a).** Igual que FMCC. El 2008-11-26/28 sigue al anuncio de la Fed del 2008-11-25 (compra de deuda y MBS de
las agencias). 2025-05-22 y 2026-03-30 no salen marcados (no son «no persiste»); son los conocidos saltos por la
posible salida de la intervención y quedan como reales.

**GME · (a).** Los diez saltos son del *short squeeze* de enero-marzo de 2021 (incluido el 2021-02-24, que la regla de
volumen ya separó de un split) y de la vuelta de «Roaring Kitty» el 2024-05-13/14. Todos son públicos y muy
conocidos.

**GNW · (a).** El 2008-09-19 es el día del veto de la SEC a las ventas en corto de 799 financieras: Genworth subía un
30 % a media sesión, según AP. El 2008-11-13 es del rebote financiero de noviembre de 2008 (sin fuente del día), en
plena discusión sobre si las aseguradoras entraban en el TARP. Son reales de crisis.

**MB.MI, REC.MI, SPM.MI, UNI.MI · (c).** Todos los dividendos marcados son anteriores a 2002 y **todos** tienen
`D ≥ precio` (`abs_dlog` 13,816). Es el patrón de dividendos guardados en **liras** con precios en **euros** (factor
1936,27; la lira dejó de ser de curso legal el 2002-02-28). Hoy no se aplican, así que el retorno total de 1999-2001 en
USD (antes de 1999 sale NaN, L6) **no incluye ningún dividendo** de esos años: sesgo a la baja de un 2-5 % por año
según el valor. Lo correcto es dividirlos por 1936,27 (es un hecho de calendario, no una estimación) y registrarlo
como regla; la alternativa barata es anularlos a 0 y marcar revisado.

**MRO.L · (c) probable.** Son ocho dividendos semestrales (2006-04 a 2011-04) de entre un 22 % y un 47 % del precio.
Melrose pagaba dividendos ordinarios pequeños y devolvía el capital aparte, con acciones B y agrupaciones que el EDA
ya ve como contrasplits: 2007-08-16, 2011-08-09, 2014-02-10, 2015-02-23, 2016-01-28 (7 por 48), 2021-08-31 (9 por 10)
y 2023-04-20. Todo apunta a dividendos **no** reescalados por las agrupaciones posteriores, o reescalados dos veces
al deshacer el ajuste de Yahoo. Como sí se aplican, inflan el retorno total previo unas 20 veces. Hay que compararlo
en el corpus con los dividendos publicados por Melrose. Hasta entonces, la opción segura es anularlos.

**MTG · (d), probablemente (a).** El 2008-09-18 es el día de los rumores del plan TARP y de la vuelta de las
financieras tras el rescate de AIG. Las aseguradoras hipotecarias, con mucho corto, subieron con fuerza esa semana,
pero no he encontrado la cifra del día. El 2012-08-02 (×0,4) no sale marcado.

**NBR · (a).** De 1983 a 1988 Nabors era Anglo Energy, en Chapter 11 y con la acción a céntimos. Según la historia de
la empresa, la acción se multiplicó por 10 hasta mediados de 1987 y perdió casi el 90 % con el crac. El salto
marcado (1987-05-18) y el grupo de 1986 encajan con eso. Todo es anterior a 2000; si se quiere limpiar, basta con
recortar antes de 1988-06-01, cuando sale del concurso con el canje de deuda por acciones.

**NKTR · (a).** El 2026-02-10 subió entre un 43 % y un 51 % por los datos a 52 semanas de rezpeg (REZOLVE-AD) y
anunció una ampliación de capital. Los demás saltos de NKTR no salen marcados (2023-02-24 ya está en `SALTOS_REALES`).

**PBI · (a).** El 2021-01-26 sube ≈ +52 % a media sesión (Motley Fool), el día de más subida de los valores *meme*
(GME, AMC, etc.). La razón al cierre (×1,8) es mayor, pero encaja con un día de volatilidad extrema.

**SREN.SW · (c).** Swiss Re hizo un split 20:1 efectivo el 2001-08-17. Los siete dividendos marcados son todos
anteriores (1995-12 a 2001-06) y salen entre un 23 % y un 32 % del precio, unas 20 veces la rentabilidad por dividendo
normal de una reaseguradora de la época. Es el patrón de dividendos sin reescalar por el split. Se aplican e inflan el
retorno total unas 10 veces. Lo correcto es dividirlos por 20 (o anularlos).

**UIS · (d).** Unisys cotizaba a céntimos en abril de 2009 (contrasplit 1:10 el 2009-10-26). No he encontrado noticia
del 2009-04-16; los resultados del 1T09 son del 2009-04-28. Es verosímil (rebote general de abril de 2009), pero
conviene mirar el volumen en el corpus.

**0285.HK · (d).** BYD Electronic llevaba nueve meses en bolsa (desde el 2007-12-20). La matriz BYD se disparó a
finales de septiembre de 2008 con el anuncio de la entrada de Berkshire, y una subida ×1,8 de la filial el 2008-10-02
es verosímil, pero no he encontrado fuente de la filial.

**PARA · (c), el caso grave.** El fichero no es Paramount. El nombre de Yahoo es «Parabolic Technologies», antes
Banzai International (SPAC 7GC, CIK 1826011), y los tres contrasplits del EDA coinciden exactamente con los de
Banzai/Parabolic: 1:50 el 2024-09-19, 1:10 el 2025-07-08 y 1:20 el 2026-05-08. Paramount Global (PARA) dejó de cotizar
el 2025-08-06 y su continuidad es PSKY. Además, el fichero empieza el 2021-02-12 (antes de que Paramount usara PARA)
y tiene 435 sesiones con volumen cero en 2021-2023 (la SPAC). Es un **ticker reutilizado (P02)** y, peor aún, cubre el
tramo de PARA en el S&P 500. La nota de `no_llega_corte` («Yahoo revisa ... tras la fusión con Skydance») es
incorrecta.

**SLR.MC · (d).** En 2012 Solaria era un valor pequeño y muy volátil del mercado continuo. No he encontrado noticia del
2012-06-05. Un +50 % en un día de un valor de céntimos es verosímil; conviene mirarlo en el corpus.

## 3. Decisiones para el usuario

**Aplicado (2026-12-23)** en `curada_precios`: dividendos (`CORRECCIONES_DIVIDENDO`: SREN.SW ÷20, italianos
÷1936,27, MRO.L y 002030.KS anulados si `D/C_previo > 0,2`, con 8 y 5 esperados), recortes (`RECORTES_HISTORIA`:
IBTM.L, ETHE, BATS.L) y DECK sin cambiar, con aviso `comprobar_corpus`; PARA ya está fuera. Sin probar con el corpus.

### 3.1 Sacar de la lista (1)
- **PARA**: ticker reutilizado (Banzai/Parabolic, no Paramount). Marcar `decision: fuera`, `regla: reutilizado`, con
  el aviso «ticker reutilizado: el fichero no es el miembro del S&P» (como ETS, FMY o GNT). Corregir la nota de
  `no_llega_corte`. Revisar si el tramo de Paramount en el S&P 500 debe cubrirse con PSKY/SKYD (lote 3b1) o quedar
  como tramo sin precio.

### 3.2 Corregir o anular dividendos (7). Hace falta una regla nueva: hoy el curado no tiene ninguna para dividendos
- **SREN.SW** (÷20 antes de 2001-08-17), **MRO.L** (anular 2006-2011 o reescalar tras mirarlo en el corpus) y
  **002030.KS** (anular 2001-2004, o recortar, ver 3.3). **Prioridad alta**: hoy inflan el retorno total entre 10 y
  20 veces.
- **MB.MI, REC.MI, SPM.MI, UNI.MI** (÷1936,27 antes de 2002, o anular). **Prioridad baja**: hoy no se aplican; solo
  faltan los dividendos de 1999-2001.
- Opción de regla general (para decidir): en `curada_precios`, todo dividendo con `D/C_previo > 0,2` en un ticker con
  `n_dividendo_alto ≥ 5` pasa a 0 con aviso, salvo una lista de correcciones con factor (liras ÷1936,27, Swiss Re ÷20).

### 3.3 Recortar historia antes de una fecha (3, +1 opcional). Hace falta implementar `desde_curado` en el curado: hoy solo lo lee el examen
- **IBTM.L**: antes de 2013-01-02 (cotizaciones indicativas 2008-2012 y vela rota del 2008-02-18/19).
- **ETHE**: antes de 2019-07-01 (velas anteriores a OTCQX y primeros días de mercado estrecho).
- **BATS.L**: antes de 1998-09-08 (escisión de B.A.T Industries).
- Opcional: **002030.KS** antes de 2005-10-04 (alternativa a anular sus dividendos) y **NBR** antes de 1988-06-01.

### 3.4 Anular una sesión (0 ahora, 1 si el corpus lo confirma)
- **DECK** 1998-10-13 (y 10-14): pasarla a vela plana solo si el corpus lo confirma.

### 3.5 Mantener y marcar como revisado (21)
AIG, C, CBRE, COO, EQIX, HIG, LVS, WMB, CVNA, 0981.HK, FMCC, FNMA, GME, GNW, MTG, NBR, NKTR, PBI, UIS, 0285.HK,
SLR.MC. Para que el examen deje de marcarlos hay que añadir sus sesiones a `saneado_precios.SALTOS_REALES` o crear
una excepción equivalente en el examen. Las sesiones son las de la sección 1. Para GME son las diez; para
FMCC/FNMA, las seis marcadas.

### 3.6 Qué mirar en el PC con el corpus
1. **MRO.L, SREN.SW, 002030.KS**: el factor de dividendos mínimo de `timegate.ajustar_a_fecha` al corte (la columna
   `corpus_factor_div_min` de `examen/precios.py`) y los dividendos de Yahoo frente a los publicados (Melrose RNS,
   Swiss Re, DART). Confirmar el factor ×20 de Swiss Re y si el de Melrose es el producto de las agrupaciones
   posteriores.
2. **Italianos**: que la razón dividendo/precio de 1999-2001 sea ≈ 1936 veces una rentabilidad normal (confirma las
   liras).
3. **IBTM.L**: la divisa real del fichero (USD o GBP) y la correlación semanal con IEF desde 2013 (si pasa de 0,9, el
   recorte basta).
4. **DECK** 1998-10-12/13/14/15: OHLC y volumen. Si el 13 tiene volumen normal y el rango no incluye el nivel previo,
   es real; si el OHLC está roto o el volumen es cero, anular.
5. Volumen del día frente a la mediana de 20 sesiones en **AIG 2009-03-16, UIS 2009-04-16, MTG 2008-09-18, 0285.HK
   2008-10-02, 0981.HK 2009-11-11, SLR.MC 2012-06-05, COO 1993-09-30**. Un volumen varias veces superior confirma un
   movimiento real; con volumen normal o cero, revisar.
6. **PARA**: confirmar el nombre y el `firstTradeDate` en los metadatos guardados del fichero antes de marcarlo fuera.
