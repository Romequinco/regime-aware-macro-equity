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

#: id, gravedad, familia, series, qué pasa, opciones, recomendación, sección
HALLAZGOS: list[dict] = [
    dict(id="E01", gravedad="Importante", familia="2 y 7",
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
    dict(id="E02", gravedad="Importante", familia="2",
         series="H.10 (DEXUSEU, DEXJPUS, DEXSZUS, DEXUSAL; ~0,9 % de los días)",
         que_pasa="28 días visibles antes que en ALFRED y que la fecha oficial de la H.10 (semanas de 2015-02, 2016-01, "
                  "2018-07, 2018-08, 2019-01 y 2026-11/12; la página de cada semana del archivo de la Fed da el mismo "
                  "«Release Date» que ALFRED). Las de 2018 salieron en martes sin cierre: ningún calendario lo prevé. "
                  "Una semana (2016-03-21) es dudosa: la Fed la fecha el lunes, pero dice que se actualizó el miércoles",
         opciones="a) Nada (ámbar, < 1 %). b) Fechas oficiales de la H.10 (release 17) como calendario, igual que E01",
         recomendacion="b), en el mismo cambio que E01", seccion="§4"),
    dict(id="E03", gravedad="Importante", familia="2",
         series="fred:DTWEXBGS, fred:DTWEXAFEGS (diarias) y fred:TWEXAFEGSMTH (mensual): el dólar amplio de la Fed",
         que_pasa="Look-ahead de VALOR no declarado: desde 2019 el 88,8 % de los días se sirve con el valor de hoy "
                  "(revisión anual de los pesos comerciales: vintages de ALFRED que revisan toda la historia en 2019-06, "
                  "2019-12, 2021-02, 2022-01, 2023-02, 2023-12 y 2026-02). Diferencia mediana ≈ 1 desviación de la "
                  "variación diaria. El catálogo las tiene `revisable: false` y `calendario`, con solo una nota vaga "
                  "(«candidata a ALFRED»); el agente no recibe ningún aviso",
         opciones="a) Aviso «posible fuga» (L9). b) `vintage_exacto` con ALFRED desde 2019-02-04, `revisable: true` y la "
                  "nota de posible fuga antes de esa fecha",
         recomendacion="b): ALFRED es fiable aquí (cargas semanales, como la H.10) y ya está descargado", seccion="§5"),
    dict(id="E04", gravedad="Media", familia="2 y 7",
         series="fred:DCPF3M y deriv:DCPF3M-DFF; correcciones puntuales en ~40 diarias de FRED con calendario",
         que_pasa="DCPF3M (papel comercial a 3 meses): el 1,6 % de los días con un valor que ALFRED aún no tenía "
                  "(revisiones de la Fed de 2016-02 y 2018-08, de 0,01 a 0,09 puntos) y un 14,5 % de huecos de la "
                  "fuente (sin emisiones, sobre todo desde 2020), sin declarar. En el resto de las diarias con "
                  "calendario (tipos, divisas, volatilidad) hay de 1 a 13 correcciones puntuales por serie (< 0,5 %): el "
                  "método `calendario` sirve el valor vigente hoy con la fecha de la regla",
         opciones="a) Declarar (nota en la lista curada y L9). b) DCPF3M a `vintage_exacto` desde 2006-03-22. c) Todas "
                  "las diarias de FRED por vintage (miles de vintages por serie)",
         recomendacion="b) para DCPF3M y declarar sus huecos; a) para las correcciones puntuales", seccion="§5"),
    dict(id="E05", gravedad="Media", familia="3",
         series="ecbrtd:M.S0.S.L_UNETO.F (paro de la zona euro)",
         que_pasa="El periodo 2006-12 se ve el 2007-01-11 (t+10): la RTD lo cargó el 2007-01-10, antes de la cota "
                  "inferior t+27 y cuando Eurostat publicaba a t+30-40. Es la misma carga mal fechada que el cargador ya "
                  "descarta para el HICP 2007-01: aquí es la REFERENCIA (la RTD) la que falla. Solo afecta a la "
                  "historia completa (2006-12 queda fuera de la ventana 2007 → por fecha de referencia, pero es visible "
                  "en 2007). El resto del paro sale verde: con el relleno de Eurostat (`ei_lm_m_vtg`, 22 periodos), el "
                  "hueco más largo es de 71 días y la fuga de valor, 0",
         opciones="a) Nada. b) Aplicar al paro la cota inferior por periodo (t+27) que ya se usa en el HICP",
         recomendacion="b): descartar 2006-12 de esa vintage (se verá desde el 2007-03-07)", seccion="§4"),
    dict(id="E06", gravedad="Importante", familia="5",
         series="ecb:HICP.M.U2.N.XEF000.4D0.ANR (HICP subyacente de la zona euro) y cualquier serie con versiones del "
                "Data Portal",
         que_pasa="El Data Portal del BCE ya no devuelve `ACTION`/`VALID_FROM` con `includeHistory=true` (comprobado el "
                  "2026-12-22 con el HICP general, el subyacente y el EXR). `fuentes.bce.tabla_versiones` devuelve "
                  "entonces una tabla vacía SIN avisar: en el próximo refresco la serie se quedaría parada sin que nadie "
                  "lo note (L8 ya la limita a 2026). Aquí queda pendiente del corpus",
         opciones="a) Que falle de forma visible (o avise) si falta `VALID_FROM`. b) a) + plan B: regla `lag_fijo` con "
                  "el solo-añadir",
         recomendacion="b)", seccion="§3"),
    dict(id="E07", gravedad="Media", familia="5",
         series="Las 31 series del Banco Mundial (wb:*)",
         que_pasa="Metadato erróneo del catálogo de los agentes: dice «revisable sin vintages: posible fuga de "
                  "revisiones», pero el pipeline las sirve con las ediciones del archivo del WDI (P23): fuga medida 0 %. "
                  "La fecha (`lag_fijo`, t+19 meses) sí es correcta, aunque muy prudente (320-425 días de más, L10)",
         opciones="a) Nada. b) Rama en `catalogo_agentes.py` para las series de `wdi_archivo`: «vintages por edición del "
                  "archivo del WDI; fecha por regla»",
         recomendacion="b) y regenerar el catálogo", seccion="§3"),
    dict(id="E08", gravedad="Baja", familia="1",
         series="fred:CPIAUCSL (1988), TOTALSL y REVOLSL (2025), CMDEBT, BCNSDODNS y TNWBSHNO (2026), BOGMBASE (2024)",
         que_pasa="Cambio de base (CPIAUCSL: 1967 → 1982-84) o de unidad (×1.000 o ×0,001) entre vintages, sin marcar "
                  "como `unidad_por_vintage`. `get_serie` sirve la vintage vigente en cada fecha, coherente por dentro: "
                  "el riesgo solo aparece si alguien empalma niveles de primeras publicaciones. Otras 15 que marca la "
                  "medida (GDP, PCE, PI, RSAFS, JTSJOL, las del paso de SIC a NAICS...) son revisiones integrales "
                  "normales: falsos positivos del umbral del 2 %",
         opciones="a) Nada. b) Marcar las 7 como `unidad_por_vintage` en el catálogo",
         recomendacion="b)", seccion="§5"),
    dict(id="E09", gravedad="Media", familia="5",
         series="bbk:BBSIS…R10XX (Bund a 10 años) · L12",
         que_pasa="La API del Bundesbank vuelve a responder (200 con datos hasta el 2026-12-22, también con el "
                  "User-Agent del pipeline), sin reto anti-robots. L12 lo da por bloqueado desde el 2026-10-13, y P22 lo "
                  "dejó como historia previa del 10 años AAA del BCE (que no es exactamente el Bund)",
         opciones="a) Nada. b) Reintentar la descarga en el refresco y, si responde, devolver al Bund su papel de "
                  "canónico y revisar L12",
         recomendacion="b)", seccion="§3"),
    dict(id="E10", gravedad="Baja", familia="4 y 5",
         series="oecd:CP.CHN, ecb:EXR.D.ISK.EUR, bis:WS_CBPOL.M.JP",
         que_pasa="Huecos reales de la fuente, sin fuga, pero sin declarar: la OCDE no tiene ediciones del IPC de China "
                  "de 2009-01 a 2009-10 (el agente ve un dato viejo unos 12 meses); el BCE suspendió la corona islandesa "
                  "de 2008-12 a 2018-02 (46,6 % de huecos); el BIS no da tipo oficial de Japón de 2013-05 a 2016-08 (la "
                  "QQE fijaba la base monetaria)",
         opciones="a) Nada. b) Nota en la lista curada (sale en `avisos`) y, para Japón en ese tramo, remitir a "
                  "boj:FM01.STRDCLUCON",
         recomendacion="b)", seccion="§6"),
    dict(id="E11", gravedad="Media", familia="8",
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
    dict(id="E12", gravedad="Baja", familia="2 y 5",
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

#: las 10 fichas de §8 (rojos o ámbar nuevos más importantes, una o dos por hallazgo)
FICHAS = ["fred:DFII10", "fred:DEXUSEU", "fred:DTWEXBGS", "fred:DCPF3M", "ecbrtd:M.S0.S.L_UNETO.F",
          "fred:TOTALSL", "wb:DEU.NY.GDP.MKTP.KD.ZG", "ecb:EXR.D.ISK.EUR", "bis:WS_CBPOL.M.JP", "ecb:EXR.D.BGN.EUR"]

#: lectura de 3-5 líneas de cada ficha (§8), por id de serie
LECTURAS: dict[str, str] = {
    "fred:DFII10": "Bono real a 10 años (TIPS, H.15). **E01.** El retraso es de 1 día casi siempre; los puntos por "
                   "debajo son los 9 días de cierre de Washington (2015-2021) en que el repo lo enseña antes que el H.15. "
                   "Pasa del 1 % de los días y por eso sale roja; las otras del H.15 rozan el umbral. Los ~1.280 días "
                   "«antes que ALFRED» restantes los explica la fecha oficial: es ALFRED el que carga tarde.",
    "fred:DEXUSEU": "Dólares por euro (H.10). **E02.** 28 días antes que ALFRED y que la H.10 oficial, en semanas "
                    "sueltas; el resto del calendario cuadra. Ámbar (< 1 %). Antes de 2014-03-18 no hay vintages: fecha "
                    "por regla, sin medir (declarado).",
    "fred:DTWEXBGS": "Dólar amplio nominal de la Fed. **E03.** Se revisa entero cada año por los pesos comerciales: "
                     "desde 2019, el 89 % de los días se ve con el valor de hoy. Es look-ahead de valor sin aviso al "
                     "agente. La solución está en la caché: ALFRED desde 2019-02-04.",
    "fred:DCPF3M": "Papel comercial financiero a 3 meses. **E04.** Huecos de la fuente (días sin emisiones, sobre todo "
                   "desde 2020) y revisiones de la Fed de 2016 y 2018 que el repo sirve con la fecha antigua. Arrastra a "
                   "deriv:DCPF3M-DFF.",
    "ecbrtd:M.S0.S.L_UNETO.F": "Paro de la zona euro por vintage (RTD y relleno de Eurostat). **E05.** Verde en 2007 → "
                               "(fuga de valor 0, hueco más largo de 71 días); rojo en la historia completa por un solo "
                               "periodo, 2006-12, que la RTD cargó a t+10: la referencia está mal fechada.",
    "fred:TOTALSL": "Crédito al consumo. **E08.** La vintage del 2025-02-07 multiplica la unidad por 1.000; el panel "
                    "de revisión lo enseña como un salto. `get_serie` sirve cada vintage entera, así que no hay fuga, "
                    "pero conviene marcar la unidad por vintage.",
    "wb:DEU.NY.GDP.MKTP.KD.ZG": "Crecimiento del PIB de Alemania (Banco Mundial). **E07.** Fuga de valor 0 frente al "
                                "archivo del WDI: el catálogo de los agentes dice lo contrario. Fecha muy prudente "
                                "(t+19 meses, L10).",
    "ecb:EXR.D.ISK.EUR": "Corona islandesa (BCE). **E10.** El BCE no la publicó de 2008-12 a 2018-02: el 47 % de los "
                         "días sin dato. Es un hueco real, sin fuga, que no está declarado.",
    "bis:WS_CBPOL.M.JP": "Tipo oficial de Japón (BIS). **E10.** Sin tipo de 2013-05 a 2016-08 (la QQE fijaba la base "
                         "monetaria). En ese tramo, mejor boj:FM01.STRDCLUCON.",
    "ecb:EXR.D.BGN.EUR": "Lev búlgaro (BCE), atado a 1,9558. **E12.** Dos días de 2005 fuera de la paridad que se "
                         "deshacen al día siguiente: errores de dato, para anular.",
}


def tabla() -> pd.DataFrame:
    cols = ["id", "gravedad", "familia", "series", "que_pasa", "opciones", "recomendacion", "seccion"]
    return pd.DataFrame(HALLAZGOS, columns=cols)


def veredicto(R) -> str:
    s = R["examen_series"]
    b = s[s["ventana"] == "backtest"]
    c = s[s["ventana"] == "completa"]
    n, nc = b["semaforo"].value_counts(), c["semaforo"].value_counts()
    ex = int((b["estado"] == "examinada").sum())
    g = pd.Series([h["gravedad"] for h in HALLAZGOS]).value_counts()
    return (
        f"**{ex} de {len(b)} series examinadas con datos** ({len(b) - ex} pendientes del corpus: las 26 de Yahoo y una "
        f"derivada de Yahoo, 12 curvas del BoE (403), 5 de la OFR (403 al pipeline), el HICP subyacente (E06) y el PIB "
        f"del Reino Unido de Eurostat). En 2007 → corte: 🔴 {n.get('rojo', 0)} · 🟠 {n.get('ámbar', 0)} · 🟡 "
        f"{n.get('ámbar conocido', 0)} · 🟢 {n.get('verde', 0)} · ⚪ {n.get('pendiente', 0)} (historia completa: 🔴 "
        f"{nc.get('rojo', 0)} · 🟠 {nc.get('ámbar', 0)} · 🟡 {nc.get('ámbar conocido', 0)} · 🟢 {nc.get('verde', 0)}).\n\n"
        f"**Veredicto.** Ningún invariante del TimeGate falla en ninguna serie, y las referencias con vintages (ALFRED "
        f"en 160 series, la RTD en 4, las ediciones de la OCDE en 24) no encuentran ningún periodo visible antes de "
        f"publicarse fuera de lo que recogen los hallazgos. Los rojos son de **calendario** (E01: 9 días de cierre de "
        f"Washington en el H.15), de **valor sin declarar** (E03, el dólar amplio; E04, el papel comercial) y "
        f"**huecos de la fuente** (E10). El ámbar conocido (L9, L10, lo anterior a ALFRED, las historias previas) es lo "
        f"ya declarado. **{len(HALLAZGOS)} hallazgos**: {g.get('Importante', 0)} importantes, {g.get('Media', 0)} medios "
        f"y {g.get('Baja', 0)} bajos; ninguno bloquea el backtest. Lo más rentable: E01 y E02 (las fechas oficiales del "
        f"H.15 y la H.10, ya descargadas), E03 (ALFRED para el dólar amplio) y E06 (que el BCE no falle en silencio).")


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
