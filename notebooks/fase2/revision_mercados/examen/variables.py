"""Las 10 variables del boceto y el caso que prueba cada una.

``id`` es el id canónico de la base curada del Tema 1 (con el corpus, se lee ese). ``origen_muestra`` dice de dónde
baja la muestra pública cuando no hay corpus.
"""
from __future__ import annotations

VARIABLES: list[dict] = [
    dict(id="fred:PAYEMS", corto="PAYEMS", nombre="Empleo no agrícola (EE. UU.)", zona="US", frecuencia="mensual",
         publicador="BLS · Employment Situation (viernes, 08:30 NY)", metodo_esperado="vintage_exacto",
         origen_muestra="alfred", alfred_id="PAYEMS",
         caso="Revisiones grandes (2008: primera estimación muy distinta de la revisada) y vintages desde 1955"),
    dict(id="fred:GDPC1", corto="GDPC1", nombre="PIB real (EE. UU.)", zona="US", frecuencia="trimestral",
         publicador="BEA · GDP (08:30 NY)", metodo_esperado="vintage_exacto",
         origen_muestra="alfred", alfred_id="GDPC1",
         caso="Unidad por vintage (dólares encadenados de años base distintos) y nada en ALFRED antes de 1991-12-04",
         picos_revisados={"2020-04-01": "COVID, caída del 2T y rebote del 3T de 2020 (real)"}),
    dict(id="fred:CPIAUCSL", corto="CPIAUCSL", nombre="IPC (EE. UU.)", zona="US", frecuencia="mensual",
         publicador="BLS · CPI (08:30 NY)", metodo_esperado="vintage_exacto",
         origen_muestra="alfred", alfred_id="CPIAUCSL",
         caso="Revisiones pequeñas (desestacionalización) y el hueco de octubre de 2025 por el cierre del Gobierno"),
    dict(id="fred:INDPRO", corto="INDPRO", nombre="Producción industrial (EE. UU.)", zona="US", frecuencia="mensual",
         publicador="Fed · G.17 (09:15 NY)", metodo_esperado="vintage_exacto",
         origen_muestra="alfred", alfred_id="INDPRO",
         caso="Revisiones que cambian el signo de la variación mensual"),
    dict(id="fred:ICSA", corto="ICSA", nombre="Peticiones iniciales de paro (EE. UU.)", zona="US", frecuencia="semanal",
         publicador="DOL · jueves 08:30 NY", metodo_esperado="vintage_exacto",
         origen_muestra="alfred", alfred_id="ICSA",
         caso="Semanal; el saneado P12 corrigió un exceso de prudencia de 8 semanas en 2007–2009"),
    dict(id="fred:DGS10", corto="DGS10", nombre="Bono del Tesoro a 10 años", zona="US", frecuencia="diaria",
         publicador="Fed · H.15 (hábil siguiente, 16:15 NY)", metodo_esperado="calendario",
         origen_muestra="alfred", alfred_id="DGS10",
         caso="Dato de mercado sin revisiones, fechado por calendario; antes de 2005-06-28 no se puede medir con ALFRED"),
    dict(id="fred:T10Y2Y", corto="T10Y2Y", nombre="Pendiente 10 años − 2 años", zona="US", frecuencia="diaria",
         publicador="FRED · calculado con la curva del Tesoro (17:03 NY → decisión de D+1)", metodo_esperado="calendario",
         origen_muestra="alfred", alfred_id="T10Y2Y",
         caso="Serie calculada: su fecha depende de la hora de cálculo de FRED y antes de 2019-06-21 de la del H.15"),
    # Desde el 2026-12-22 (fuentes.bce_rtd), HICP_EA y PIB_EA de la curada van por vintage del RTD del BCE; la de
    # Eurostat («id_antes») queda en la base de trabajo y aquí sirve de contraste (la fuga que se evita).
    dict(id="ecbrtd:M.S0.N.P_C_OV.A", corto="HICP_EA", nombre="Inflación HICP de la zona euro (tasa anual)", zona="EA",
         frecuencia="mensual", publicador="BCE · Real-Time Database (hábil TARGET siguiente al VALID_FROM)",
         metodo_esperado="vintage_exacto", origen_muestra="bce_rtd", id_antes="eurostat:HICP_EMP.EA",
         caso="Fuera de EE. UU.: zona euro cambiante; Eurostat no guarda vintages, el RTD del BCE sí (desde 2001)"),
    dict(id="deriv:PIB_EA_VINTAGES", corto="PIB_EA", nombre="PIB real de la zona euro (tasa interanual)",
         zona="EA", frecuencia="trimestral",
         publicador="BCE · Real-Time Database (nivel por vintage; tasa dentro de cada vintage)",
         metodo_esperado="vintage_exacto", origen_muestra="bce_rtd",
         id_antes="eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EA",
         caso="Fuera de EE. UU. y muy revisable: por vintage del RTD del BCE; la de Eurostat (antes) lleva el valor de hoy",
         picos_revisados={"2020-04-01": "COVID, caída del 2T y rebote del 3T de 2020 (real)"}),
    dict(id="oecd:LI_AA.DEU", corto="CLI_DEU", nombre="Indicador adelantado de la OCDE (Alemania)", zona="DE",
         frecuencia="mensual", publicador="OCDE · CLI (ediciones mensuales)", metodo_esperado="vintage_exacto",
         origen_muestra="oecd",
         caso="Fuera de EE. UU. con ediciones reales de la OCDE (fecha aproximada: fin de mes de la edición)"),
]

POR_ID = {v["id"]: v for v in VARIABLES}
