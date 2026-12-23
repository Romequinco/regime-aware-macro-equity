"""Hallazgos E01…En del examen completo, las lecturas de las fichas y las figuras de detalle (PRUEBA).

Se redactaron a mano el 2026-12-22, DESPUÉS de mirar ``resultados/`` de la muestra pública y de dos verificaciones
adversariales (una recalculó con código propio las cifras clave de cada familia; la otra revisó cada hallazgo contra
una segunda referencia: la edición oficial de la Fed, el archivo de cierres de la OPM, la API del BCE...). Formato de
``docs/fase2/mercados_series/registro_saneado.md``: gravedad, qué pasa, opciones y la recomendada. Ninguno se ha
aplicado al pipeline: esta carpeta es una prueba externa y no toca ``src/``.

Con el corpus (``--corpus``) las cifras cambiarán un poco; los hallazgos que dependen de la curada (E03, E05, E07, E11)
hay que confirmarlos allí. ``tabla()`` escribe ``examen_hallazgos.csv``.
"""
from __future__ import annotations

import matplotlib.pyplot as plt
import pandas as pd

from . import graficos as gr

H15 = "2015-02-17, 2015-03-05, 2016-01-25, 2016-01-26, 2017-01-20, 2018-03-02, 2019-01-14, 2019-02-20 y 2021-01-20"

#: id, estado (decisión del usuario del 2026-12-23), gravedad, familia, series, qué pasa, opciones, recomendación, sección
HALLAZGOS: list[dict] = [
    dict(id="E01", estado="APLICADO (2026-12-23): fechas oficiales del H.15 (desde 2014-03-31) y la H.10 como calendario (visibilidad.ajustar_fecha_oficial, config/fechas_oficiales_fed.csv); DED3 fuera de la curada; tramo 2005-06 → 2006-02 con la capa h15_diario ampliada al 2006-03-02 (+7 días). El retraso de un día de ALFRED de 2007-2014 se acepta (A2)", gravedad="Importante", familia="2 y 7",
         series="H.15 diario (~30: DGS*, DFII*, DTB*, DFF, DED3, DPCREDIT) y las derivadas DGS10-DFF, DGS5-DFF",
         que_pasa=f"Look-ahead de FECHA de 1 a 3 días en 9 días hábiles de 2015-2021 ({H15}): 7 cierres de la "
                  "administración federal en Washington (nieve, viento; archivo de la OPM) y 2 tomas de posesión "
                  "(festivo legal en Washington). Ese día no salió el H.15, pero la regla «hábil siguiente» del repo "
                  "lo da por publicado: `cierres_extraordinarios` de publicaciones.yaml no los recoge. Lo confirman "
                  "ALFRED y la fecha oficial de la edición (y el archivo semanal de la Fed en 2015 y 2016). Supone el "
                  "0,9-1,0 % de los días 2007 →: DFII10, DFII5, DGS1MO, DGS20 y DED3 pasan del 1 % (rojo). Del resto "
                  "de días «antes que ALFRED» (≈1.290 por serie) es ALFRED el que carga tarde: la lección del boceto, "
                  "ahora en todas las del H.15",
         opciones="a) Nada (1-3 días, 9 veces en 20 años). b) Añadir los 9 días a `cierres_extraordinarios`. c) Usar "
                  "como calendario las fechas oficiales del H.15 (ALFRED, release 18, ya en la caché): fecha = máx.(regla, "
                  "primera edición oficial ≥ regla)",
         recomendacion="c) (y b) como mínimo): arregla también los cierres futuros sin mantener una lista a mano",
         seccion="§4"),
    dict(id="E02", estado="APLICADO (2026-12-23): las fechas oficiales de la H.10, en el mismo cambio que E01", gravedad="Importante", familia="2",
         series="H.10 (DEXUSEU, DEXJPUS, DEXSZUS, DEXUSAL; ~0,9 % de los días)",
         que_pasa="28 días visibles antes que en ALFRED y que la fecha oficial de la H.10 (semanas de 2015-02, 2016-01, "
                  "2018-07, 2018-08, 2019-01 y 2026-11/12; la página de cada semana del archivo de la Fed da el mismo "
                  "«Release Date» que ALFRED). Las de 2018 salieron en martes sin cierre: ningún calendario lo prevé. "
                  "Una semana (2016-03-21) es dudosa: la Fed la fecha el lunes, pero dice que se actualizó el miércoles",
         opciones="a) Nada (ámbar, < 1 %). b) Fechas oficiales de la H.10 (release 17) como calendario, igual que E01",
         recomendacion="b), en el mismo cambio que E01", seccion="§4"),
    dict(id="E03", estado="APLICADO (2026-12-23): DTWEXBGS, DTWEXAFEGS y TWEXAFEGSMTH fuera de la curada", gravedad="Importante", familia="2",
         series="fred:DTWEXBGS, fred:DTWEXAFEGS (diarias) y fred:TWEXAFEGSMTH (mensual): el dólar amplio de la Fed",
         que_pasa="Look-ahead de VALOR no declarado: desde 2019 el 88,8 % de los días se sirve con el valor de hoy "
                  "(revisión anual de los pesos comerciales: vintages de ALFRED que revisan toda la historia en 2019-06, "
                  "2019-12, 2021-02, 2022-01, 2023-02, 2023-12 y 2026-02). Diferencia mediana ≈ 1 desviación de la "
                  "variación diaria. El catálogo las tiene `revisable: false` y `calendario`, con solo una nota vaga "
                  "(«candidata a ALFRED»); el agente no recibe ningún aviso",
         opciones="a) Aviso «posible fuga» (L9). b) `vintage_exacto` con ALFRED desde 2019-02-04, `revisable: true` y la "
                  "nota de posible fuga antes de esa fecha",
         recomendacion="b): ALFRED es fiable aquí (cargas semanales, como la H.10) y ya está descargado", seccion="§5"),
    dict(id="E04", estado="APLICADO (2026-12-23): DCPF3M, deriv:DCPF3M-DFF y su alias CPFF fuera; AAA por vintage de ALFRED (desde 1996-12-03). Segunda tanda (A3): las 55 series de FRED con regla toman de ALFRED la primera versión y cada corrección como fila nueva (fuentes.alfred.aplicar_revisiones; revisiones_alfred en el catálogo): FUGA_VALOR 0 en las familias 2 y 7", gravedad="Media", familia="2 y 7",
         series="fred:DCPF3M y deriv:DCPF3M-DFF; correcciones puntuales en ~40 diarias de FRED con calendario",
         que_pasa="DCPF3M (papel comercial a 3 meses): el 1,6 % de los días con un valor que ALFRED aún no tenía "
                  "(revisiones de la Fed de 2016-02 y 2018-08, de 0,01 a 0,09 puntos) y un 14,5 % de huecos de la "
                  "fuente (sin emisiones, sobre todo desde 2020), sin declarar. En el resto de las diarias con "
                  "calendario (tipos, divisas, volatilidad) hay de 1 a 13 correcciones puntuales por serie (< 0,5 %): el "
                  "método `calendario` sirve el valor vigente hoy con la fecha de la regla",
         opciones="a) Declarar (nota en la lista curada y L9). b) DCPF3M a `vintage_exacto` desde 2006-03-22. c) Todas "
                  "las diarias de FRED por vintage (miles de vintages por serie)",
         recomendacion="b) para DCPF3M y declarar sus huecos; a) para las correcciones puntuales", seccion="§5"),
    dict(id="E05", estado="APLICADO (2026-12-23): cota inferior t+27 en el paro de la RTD (bce_rtd.SERIES_RTD): 2006-12 se ve desde la vintage del 2007-03-07", gravedad="Media", familia="3",
         series="ecbrtd:M.S0.S.L_UNETO.F (paro de la zona euro)",
         que_pasa="El periodo 2006-12 se ve el 2007-01-11 (t+10): la RTD lo cargó el 2007-01-10, antes de la cota "
                  "inferior t+27 y cuando Eurostat publicaba a t+30-40. Es la misma carga mal fechada que el cargador ya "
                  "descarta para el HICP 2007-01: aquí es la REFERENCIA (la RTD) la que falla. Solo afecta a la "
                  "historia completa (2006-12 queda fuera de la ventana 2007 → por fecha de referencia, pero es visible "
                  "en 2007). El resto del paro sale verde: con el relleno de Eurostat (`ei_lm_m_vtg`, 22 periodos), el "
                  "hueco más largo es de 71 días y la fuga de valor, 0",
         opciones="a) Nada. b) Aplicar al paro la cota inferior por periodo (t+27) que ya se usa en el HICP",
         recomendacion="b): descartar 2006-12 de esa vintage (se verá desde el 2007-03-07)", seccion="§4"),
    dict(id="E06", estado="APLICADO (2026-12-23, A9 opción C): el HICP subyacente del BCE fuera de la curada (494 series); las otras tres del BCE por versiones (HICP general, paro y PIB) son alias de la RTD; si includeHistory vuelve sin VALID_FROM, fuentes.bce avisa (aviso en el registro y warning) en vez de dejar de actualizar en silencio (opción A)", gravedad="Importante", familia="5",
         series="ecb:HICP.M.U2.N.XEF000.4D0.ANR (HICP subyacente de la zona euro) y cualquier serie con versiones del "
                "Data Portal",
         que_pasa="El Data Portal del BCE ya no devuelve `ACTION`/`VALID_FROM` con `includeHistory=true` (comprobado el "
                  "2026-12-22 con el HICP general, el subyacente y el EXR). `fuentes.bce.tabla_versiones` devuelve "
                  "entonces una tabla vacía SIN avisar: en el próximo refresco la serie se quedaría parada sin que nadie "
                  "lo note (L8 ya la limita a 2026). Aquí queda pendiente del corpus",
         opciones="a) Que falle de forma visible (o avise) si falta `VALID_FROM`. b) a) + plan B: regla `lag_fijo` con "
                  "el solo-añadir",
         recomendacion="b)", seccion="§3"),
    dict(id="E07", estado="APLICADO (2026-12-23): catalogo_agentes avisa «vintages por edición del archivo del WDI»", gravedad="Media", familia="5",
         series="Las 31 series del Banco Mundial (wb:*)",
         que_pasa="Metadato erróneo del catálogo de los agentes: dice «revisable sin vintages: posible fuga de "
                  "revisiones», pero el pipeline las sirve con las ediciones del archivo del WDI (P23): fuga medida 0 %. "
                  "La fecha (`lag_fijo`, t+19 meses) sí es correcta, aunque muy prudente (320-425 días de más, L10)",
         opciones="a) Nada. b) Rama en `catalogo_agentes.py` para las series de `wdi_archivo`: «vintages por edición del "
                  "archivo del WDI; fecha por regla»",
         recomendacion="b) y regenerar el catálogo", seccion="§3"),
    dict(id="E08", estado="APLICADO (2026-12-23): CPIAUCSL con unidad_por_vintage. Las otras 6 ya las homogeneiza la curada (escalas_por_vintage): en la muestra eran un falso positivo. Segunda tanda (A4): el examen distingue el cambio de base (misma razón en toda la historia) de la revisión integral, y RRSFS, RSAFS y GDP pasan a unidad_por_vintage: 0 CAMBIO_BASE", gravedad="Baja", familia="1",
         series="fred:CPIAUCSL (1988), TOTALSL y REVOLSL (2025), CMDEBT, BCNSDODNS y TNWBSHNO (2026), BOGMBASE (2024)",
         que_pasa="Cambio de base (CPIAUCSL: 1967 → 1982-84) o de unidad (×1.000 o ×0,001) entre vintages, sin marcar "
                  "como `unidad_por_vintage`. `get_serie` sirve la vintage vigente en cada fecha, coherente por dentro: "
                  "el riesgo solo aparece si alguien empalma niveles de primeras publicaciones. Otras 15 que marca la "
                  "medida (GDP, PCE, PI, RSAFS, JTSJOL, las del paso de SIC a NAICS...) son revisiones integrales "
                  "normales: falsos positivos del umbral del 2 %",
         opciones="a) Nada. b) Marcar las 7 como `unidad_por_vintage` en el catálogo",
         recomendacion="b)", seccion="§5"),
    dict(id="E09", estado="APLICADO (2026-12-23): el Bundesbank responde (7.458 días hasta el 2026-12-22): el Bund vuelve a ser serie propia (rol unica); la curva AAA del BCE queda aparte", gravedad="Media", familia="5",
         series="bbk:BBSIS…R10XX (Bund a 10 años) · L12",
         que_pasa="La API del Bundesbank vuelve a responder (200 con datos hasta el 2026-12-22, también con el "
                  "User-Agent del pipeline), sin reto anti-robots. L12 lo da por bloqueado desde el 2026-10-13, y P22 lo "
                  "dejó como historia previa del 10 años AAA del BCE (que no es exactamente el Bund)",
         opciones="a) Nada. b) Reintentar la descarga en el refresco y, si responde, devolver al Bund su papel de "
                  "canónico y revisar L12",
         recomendacion="b)", seccion="§3"),
    dict(id="E10", estado="APLICADO (2026-12-23): fuera la corona islandesa, el tipo de Japón del BIS, DGS20 (el 20 años pasa a ust:PAR.20Y) y DTB1YR; nota en oecd:CP.CHN", gravedad="Baja", familia="4 y 5",
         series="oecd:CP.CHN, ecb:EXR.D.ISK.EUR, bis:WS_CBPOL.M.JP",
         que_pasa="Huecos reales de la fuente, sin fuga, pero sin declarar: la OCDE no tiene ediciones del IPC de China "
                  "de 2009-01 a 2009-10 (el agente ve un dato viejo unos 12 meses); el BCE suspendió la corona islandesa "
                  "de 2008-12 a 2018-02 (46,6 % de huecos); el BIS no da tipo oficial de Japón de 2013-05 a 2016-08 (la "
                  "QQE fijaba la base monetaria)",
         opciones="a) Nada. b) Nota en la lista curada (sale en `avisos`) y, para Japón en ese tramo, remitir a "
                  "boj:FM01.STRDCLUCON",
         recomendacion="b)", seccion="§6"),
    dict(id="E11", estado="APLICADO (2026-12-23): NGAS.L, ITPS.L y PARA (ticker reutilizado) fuera; dividendos corregidos (SREN.SW, MB.MI, REC.MI, SPM.MI, UNI.MI) o anulados (MRO.L, 002030.KS) y historia recortada (IBTM.L, ETHE, BATS.L) en curada_precios; DECK, a comprobar con el corpus", gravedad="Media", familia="8",
         series="NGAS.L, ITPS.L (rojos); IBTM.L, ETHE y 23 acciones con saltos que no persisten; 8 con dividendos «altos»",
         que_pasa="Saltos de más del 50 % que el curado deja como «reales» en ETF/ETP de Londres: NGAS.L ×1.783 el "
                  "2012-01-03 (ni el ×100 de GBp ni una consolidación redonda); ITPS.L con razones de ~2,0 y 1,9 "
                  "alternas en 2008 (≈ GBPUSD: mezcla de USD y GBP) y de ~10⁻⁵ el 2009-01-02, con 274 sesiones sin "
                  "volumen. Errores de Yahoo casi seguros, que aquí no se pueden ver (no hay velas sin el corpus). Las "
                  "acciones (AIG, C, FNMA en 2008, GME en 2021...) parecen reales; los dividendos de MB.MI, UNI.MI... "
                  "de 1987-2001, ¿liras?",
         opciones="a) Nada. b) Recortar NGAS.L antes del 2012-01-03 e ITPS.L antes del 2009-01-02 (o 2012-05), con "
                  "`proxy_previo` (UNG, TIP). c) b) + revisar a mano la lista de §7 con el corpus",
         recomendacion="c)", seccion="§7"),
    dict(id="E12", estado="APLICADO (2026-12-23): curada.ERRORES_DATO: toman el valor del día anterior, con nota. Tras revisar uno a uno los 389 picos (picos_revisados.csv): 293 reales, 7 errores (4 nuevos: DEXCHUS 2008-09-12, OVX 2011-11-25, VXEEM 2021-06-23 y DEXTAUS 2000-01-06), 89 indeterminados (1 en el backtest: la curva del BCE a 3 meses del 2012-05-22, por investigar). La de DEXCHUS 1998-05-01 se retira (era la paridad real) y la del dírham sale con la serie", gravedad="Baja", familia="2 y 5",
         series="ecb:EXR.D.BGN.EUR (2005-04-04, 2005-05-24), ecb:EXR.D.MAD.EUR (2001-05-14), fred:DEXTAUS "
                "(2000-02-01), fred:DEXCHUS (1998-05-01), fred:VXEEMCLS (2021-04-22), fred:VXDCLS (2025-10-16)",
         que_pasa="Seis errores de dato de un día que se deshacen (picos aislados): el lev búlgaro, atado a 1,9558, a "
                  "1,9441 y 1,962; una errata de +1,00 en el dólar taiwanés; el yuan, con el cambio fijo, a 8,2779; "
                  "VXEEM a 53,5 con el resto a ~20; VXD a 36,6 un día en que el VIX subió un 22 %. Los demás picos de "
                  "la cuadrícula de §6 son reales (SOFR 2019-09-17, EFFR en 2008, OVX en 2020-04, finales de mes de "
                  "los tipos a un día)",
         opciones="a) Nada. b) Anular esos días (valor nulo con nota) en el curado y añadir los reales a "
                  "`picos_revisados`",
         recomendacion="b)", seccion="§6"),
]

#: las 10 fichas de §8: una o dos por hallazgo, con lo que queda en la curada tras los arreglos del 2026-12-23
FICHAS = ["fred:DFII10", "fred:DEXUSEU", "fred:AAA", "ecbrtd:M.S0.S.L_UNETO.F", "fred:CPIAUCSL",
          "wb:DEU.NY.GDP.MKTP.KD.ZG", "ecb:EXR.D.BGN.EUR", "oecd:CP.CHN", "fred:PCEC96", "fred:DGS10"]

#: lectura de 3-5 líneas de cada ficha (§8), por id de serie
LECTURAS: dict[str, str] = {
    "fred:DFII10": "Bono real a 10 años (TIPS, H.15). **E01, aplicado.** Los 9 días de cierre de Washington ya salen con "
                   "la publicación oficial siguiente. Lo que queda «antes que ALFRED» (unos 25 días de 2007-2014, un día) "
                   "es el retraso de carga de ALFRED de esa época, sin publicación oficial diaria para probarlo (A2: se "
                   "acepta).",
    "fred:DEXUSEU": "Dólares por euro (H.10). **E02, aplicado:** la fecha de cada semana es la de la edición oficial (las "
                    "que salieron en martes o miércoles ya no se adelantan). Antes de 2014-03-18 no hay vintages en "
                    "ALFRED: fecha por regla (declarado).",
    "fred:AAA": "Aaa de Moody's, media mensual. **E04, aplicado:** ahora por vintage de ALFRED desde 1996-12-03: las "
                "correcciones de Moody's ya no se ven con la fecha antigua. Lo anterior, con el valor de la primera "
                "vintage (L9).",
    "ecbrtd:M.S0.S.L_UNETO.F": "Paro de la zona euro por vintage (RTD y relleno de Eurostat). **E05, aplicado:** la cota "
                               "t+27 descarta la carga mal fechada del 2007-01-10; 2006-12 se ve desde el 2007-03-07. Fuga "
                               "de valor 0 y hueco más largo de 71 días.",
    "fred:CPIAUCSL": "IPC de EE. UU. **E08, aplicado:** la vintage del 1988-02-26 cambia de base (1967 → 1982-84); la serie "
                     "lleva ahora `unidad_por_vintage` y la nota en cada fila. `get_serie` ya servía cada vintage entera.",
    "wb:DEU.NY.GDP.MKTP.KD.ZG": "Crecimiento del PIB de Alemania (Banco Mundial). **E07, aplicado:** el catálogo ya dice "
                                "«vintages por edición del archivo del WDI». Fuga 0 y, desde C3, la fecha de cada edición "
                                "(antes, t+19 meses); un año entra cuando ha terminado. Única serie del PIB de Alemania "
                                "(el trimestral de Eurostat salió en C1).",
    "ecb:EXR.D.BGN.EUR": "Lev búlgaro (BCE), atado a 1,9558. **E12, aplicado:** los dos días de 2005 fuera de la paridad "
                         "toman el valor del día anterior. Quedan otros picos más pequeños de la misma serie para revisar a "
                         "mano.",
    "oecd:CP.CHN": "IPC de China (OCDE). **E10, aplicado:** nota en la lista curada por los 10 meses de 2009 sin edición; "
                   "el agente ve el dato de 2008 hasta la edición de 2009-11.",
    "fred:PCEC96": "Consumo real de EE. UU. **R8, aplicado:** los nulos son años que ALFRED retiró en vintages "
                   "posteriores, con la nota de la fuente: ya no cuentan. Lo anterior a su primer vintage se ve "
                   "desde ese vintage (C2).",
    "fred:DGS10": "Bono a 10 años (H.15). **E01, aplicado:** sin fugas confirmadas. El tramo de 2005-06 a 2006-02, en que "
                  "ALFRED cargaba semanalmente, lleva ahora el margen de 7 días de la curada.",
}


def tabla() -> pd.DataFrame:
    cols = ["id", "estado", "gravedad", "familia", "series", "que_pasa", "opciones", "recomendacion", "seccion"]
    return pd.DataFrame(HALLAZGOS, columns=cols)


def veredicto(R) -> str:
    s = R["examen_series"]
    b = s[s["ventana"] == "backtest"]
    c = s[s["ventana"] == "completa"]
    n, nc = b["semaforo"].value_counts(), c["semaforo"].value_counts()
    ex = int((b["estado"] == "examinada").sum())
    g = pd.Series([h["gravedad"] for h in HALLAZGOS]).value_counts()
    return (
        f"**{ex} de {len(b)} series examinadas con datos** ({len(b) - ex} pendientes del corpus: las 26 de Yahoo, una "
        f"derivada de Yahoo y las 12 curvas del BoE, que da 403). En 2007 → corte: 🔴 {n.get('rojo', 0)} · 🟠 {n.get('ámbar', 0)} · 🟡 "
        f"{n.get('ámbar conocido', 0)} · 🟢 {n.get('verde', 0)} · ⚪ {n.get('pendiente', 0)} (historia completa: 🔴 "
        f"{nc.get('rojo', 0)} · 🟠 {nc.get('ámbar', 0)} · 🟡 {nc.get('ámbar conocido', 0)} · 🟢 {nc.get('verde', 0)}).\n\n"
        f"**Veredicto (tras los arreglos del 2026-12-23).** Ningún invariante del TimeGate falla en ninguna serie, **no "
        f"queda ningún rojo en ninguna ventana y la fuga de valor es 0 en todas las series examinadas** (eran 14 rojos "
        f"en 2007 → corte y 74 series con fuga por revisiones: arregladas con versiones de ALFRED, ediciones archivadas "
        f"y las del WDI, o fuera de la curada, que pasa a 410 series). Lo anterior a ALFRED se ve desde su primer "
        f"vintage (C2). **{len(HALLAZGOS)} hallazgos**: {g.get('Importante', 0)} importantes, {g.get('Media', 0)} "
        f"medios y {g.get('Baja', 0)} bajos; su estado, en la tabla. Quedan por decidir las 33 de precios del informe "
        f"A11 en el PC (curar-precios) y el pico de la curva del BCE a 3 meses del 2012-05-22.")


def figuras_fecha(R) -> None:
    """El contraste del H.15 por año: días antes que ALFRED, los que explica la fecha oficial y los que confirma."""
    f = R.get("familia_2_fechas_anuales", pd.DataFrame())
    if not len(f) or "n_va_tarde" not in f:
        return None
    f = f[f["serie"].isin(["fred:DGS10", "fred:DFII10", "fred:DTB3", "fred:DFF"])]
    g = f.groupby("anio")[["n_antes", "n_va_tarde", "n_confirmado_oficial"]].sum()
    g = g[g.index >= 2005]
    fig, ax = plt.subplots(figsize=(11, 3.4), constrained_layout=True)
    x = g.index.to_numpy()
    ax.bar(x, g["n_antes"], color=gr.SOMBRA, edgecolor=gr.EJE, label="visibles antes que ALFRED")
    ax.bar(x, g["n_va_tarde"], color=gr.AQUA, label="… de ellos, la fecha oficial prueba que ALFRED va tarde")
    ax.bar(x, g["n_confirmado_oficial"], bottom=g["n_va_tarde"], color=gr.CRITICO,
           label="… y antes también que la fecha oficial del H.15 (fuga, E01)")
    ax.set_yscale("symlog", linthresh=10)
    ax.set_ylabel("días (4 series del H.15)")
    ax.set_title("H.15 diario (DGS10, DFII10, DTB3, DFF): ¿quién va tarde, el repo o ALFRED?", loc="left")
    ax.legend(fontsize=7.5, loc="upper right")
    plt.show(fig)


def seccion_precios(R) -> None:
    from . import informe
    informe.seccion_precios(R)
