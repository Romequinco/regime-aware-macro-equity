"""Estados financieros de los miembros del S&P 500 histórico, tal como se conocían en cada fecha.

Parte de ``companyfacts`` (``xbrl.py``) y del índice de informes (``fsds``) y deja dos tablas en
``<corpus>/datos_agentes/empresas/``:

- ``hechos``: una fila por empresa, concepto y periodo CADA VEZ que se publica una cifra nueva. Si un informe posterior
  la corrige, es otra fila con su propia ``fecha_publicacion``; si la repite igual, no se guarda.
- ``foto``: una fila por informe presentado, con las cifras de los últimos doce meses y el balance que se podían calcular
  ese día (``calcular_foto`` solo recibe lo publicado hasta entonces). Las ratios con precio se hacen al consultar.

    python -m ingesta.empresas.estados construir | cobertura

Fechas: manda la presentación en la SEC. Con la hora oficial de aceptación (``fsds``), lo aceptado antes de las 16:00 de
Nueva York se ve ese día y lo demás, el siguiente día hábil; sin hora, siempre el siguiente (``sec_edgar``). La nota de
resultados (8-K) suele salir antes que el informe: estos datos se ven, por tanto, algo tarde, nunca antes.

Conceptos: ``CONCEPTOS`` dice qué etiquetas valen, por orden. Dentro de un informe se usa la primera que haya para ese
periodo. En las ventas, la mayor: las demás suelen ser una partida (servicios, alquileres). En un banco, ventas = intereses
netos + otros ingresos. Erratas de los propios informes que se corrigen o se descartan: ``sin_erratas`` y ``elegir_acciones``.
"""
from __future__ import annotations

import argparse
import functools
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from ingesta.comun.rutas import ROOT, corpus_dir
from ingesta.empresas import fsds, identidad_sp500, sec_edgar, xbrl

RUTA_VENTAS = Path(__file__).resolve().parent / "config" / "ventas_etiqueta.csv"
FORMULARIOS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-KT/A", "10-QT", "20-F", "20-F/A", "40-F", "8-K", "8-K/A")
FORM_BASE = ("10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F", "10-K/A", "10-Q/A", "10-KT/A", "20-F/A")
#: concepto -> (tipo, unidad, etiquetas por preferencia). «flujo»: de un periodo; «saldo»: de un día.
CONCEPTOS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "ventas": ("flujo", "USD", ("RevenuesNetOfInterestExpense", "Revenues", "SalesRevenueNet",
                                "RevenueFromContractWithCustomerExcludingAssessedTax",
                                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
                                "RegulatedAndUnregulatedOperatingRevenue", "ElectricUtilityRevenue",
                                "RealEstateRevenueNet", "SalesRevenueServicesNet", "HealthCareOrganizationRevenue",
                                "OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue")),
    "interes_neto": ("flujo", "USD", ("InterestIncomeExpenseNet",)),        # con el siguiente, las ventas de un banco
    "otros_ingresos": ("flujo", "USD", ("NoninterestIncome",)),
    "coste_ventas": ("flujo", "USD", ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold")),
    "beneficio_bruto": ("flujo", "USD", ("GrossProfit",)),
    "beneficio_operativo": ("flujo", "USD", ("OperatingIncomeLoss",)),
    "beneficio_neto": ("flujo", "USD", ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")),
    "bpa_diluido": ("flujo", "USD/shares", ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted",
                                             "EarningsPerShareBasic")),
    "acciones_diluidas": ("flujo", "shares", ("WeightedAverageNumberOfDilutedSharesOutstanding",
                                               "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
                                               "WeightedAverageNumberOfSharesOutstandingBasic")),
    "amortizacion": ("flujo", "USD", ("DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                                       "DepreciationAndAmortization", "DepreciationAndAmortizationExcludingNuclearFuel")),
    "depreciacion": ("flujo", "USD", ("Depreciation",)),
    "amortizacion_intangibles": ("flujo", "USD", ("AmortizationOfIntangibleAssets",)),
    "intereses": ("flujo", "USD", ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                                    "InterestAndDebtExpense")),
    "impuestos": ("flujo", "USD", ("IncomeTaxExpenseBenefit",)),
    "flujo_operativo": ("flujo", "USD", ("NetCashProvidedByUsedInOperatingActivities",
                                          "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")),
    "inversion": ("flujo", "USD", ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                                    "PaymentsForCapitalImprovements", "PaymentsForConstructionInProcess",
                                    "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToExploreAndDevelopOilAndGasProperties",
                                    "PaymentsToAcquireOilAndGasEquipment", "PaymentsToAcquireOilAndGasProperty",
                                    "PaymentsToAcquireOtherPropertyPlantAndEquipment")),
    "inversion_amplia": ("flujo", "USD", ()),               # la otra cifra, mayor, que da la empresa: ver ``_inversion_mayor``
    "activo": ("saldo", "USD", ("Assets",)),
    "pasivo": ("saldo", "USD", ("Liabilities",)),
    "patrimonio": ("saldo", "USD", ("StockholdersEquity",
                                     "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")),
    "activo_corriente": ("saldo", "USD", ("AssetsCurrent",)),
    "pasivo_corriente": ("saldo", "USD", ("LiabilitiesCurrent",)),
    "caja": ("saldo", "USD", ("CashAndCashEquivalentsAtCarryingValue",
                               "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash")),
    "inversiones_corto": ("saldo", "USD", ("ShortTermInvestments", "MarketableSecuritiesCurrent",
                                            "AvailableForSaleSecuritiesCurrent",
                                            "AvailableForSaleSecuritiesDebtSecuritiesCurrent")),
    "deuda_total": ("saldo", "USD", ("DebtLongtermAndShorttermCombinedAmount",)),
    "deuda_largo_y_vence": ("saldo", "USD", ("LongTermDebt",
                                              "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities")),
    "deuda_largo": ("saldo", "USD", ("LongTermDebtNoncurrent",)),
    "deuda_largo_y_alquiler": ("saldo", "USD", ("LongTermDebtAndCapitalLeaseObligations",)),
    "deuda_parte": ("saldo", "USD", ("SeniorLongTermNotes", "UnsecuredDebt")),       # solo los bonos: falta la hipotecaria o bancaria
    "deuda_garantizada": ("saldo", "USD", ("SecuredDebt",)),                         # la otra parte, en las inmobiliarias
    "deuda_pagares": ("saldo", "USD", ("NotesPayable",)),                            # toda la deuda de las constructoras (Pulte)
    "deuda_corto": ("saldo", "USD", ("DebtCurrent",)),
    "deuda_vence": ("saldo", "USD", ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent")),
    "prestamos_corto": ("saldo", "USD", ("ShortTermBorrowings", "CommercialPaper", "OtherShortTermBorrowings")),
    "acciones": ("saldo", "shares", ("EntityCommonStockSharesOutstanding",)),
    "acciones_balance": ("saldo", "shares", ("CommonStockSharesOutstanding",)),
}
_DE_ETIQUETA = {e: (c, i) for c, (_, _, es) in CONCEPTOS.items() for i, e in enumerate(es)}
COLUMNAS_HECHOS = ["id", "cik", "concepto", "etiqueta", "inicio", "fin", "valor", "unidad", "form", "accession",
                   "presentado", "fecha_publicacion", "hora_verificada"]
#: Cifras de doce meses de la foto.
DOCE_MESES = ("ventas", "interes_neto", "otros_ingresos", "coste_ventas", "beneficio_bruto", "beneficio_operativo", "beneficio_neto", "amortizacion",
              "depreciacion", "amortizacion_intangibles", "intereses", "impuestos", "flujo_operativo", "inversion", "inversion_amplia")
RECIENTE = 800                      # días que vale la comparación de dos etiquetas
RESTO, RESTO_INVERSION = (0.6, 1.7), (0.4, 2.5)      # ritmo del final del año sobre el del acumulado, si las dos cifras miden lo mismo
PARTIDAS_VENTAS = frozenset({"ElectricUtilityRevenue", "RealEstateRevenueNet", "SalesRevenueServicesNet",
                             "HealthCareOrganizationRevenue", "OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue"})
MAXIMO_OTRA = {"amortizacion": 1.5, "depreciacion": 1.5, "intereses": 1.5, "inversion": 1.5}      # lo que puede pasar del año elegido el de otra etiqueta
RESTO_FIRME = (0.75, 1.35)           # si además las dos etiquetas no dieron lo mismo hace poco
MEZCLA = 0.03                       # corrección de un trimestre, sobre el año, que hace incoherentes los doce meses
MARGEN = timedelta(days=12)          # ejercicios de 52-53 semanas
MISMO_INICIO = timedelta(days=5)
TRIMESTRE = (75, 125)                # días de un trimestre suelto: de 12 a 17 semanas
PARTE = 0.6                          # por debajo de esto, la deuda del balance es solo una parte de ``LongTermDebt``
DESCUADRE_TRIMESTRES = 0.05          # diferencia entre cuatro trimestres y sus doce meses, sobre la suma de sus tamaños
LARGO_MAYOR = 1.3                    # si la otra etiqueta de deuda a largo pasa de esto, la preferida solo recoge una partida
INTERES_MAXIMO = 0.15                # intereses del año sobre la deuda: por encima, la etiqueta recoge solo una partida


INVERSION_MINIMA = 0.12              # inversión sobre la depreciación: por debajo, la etiqueta recoge solo una partida
COMPRAS = 1.75                       # pagos sobre amortización: por encima, ``ProductiveAssets`` suele ser la compra de negocios
SALTO_SIN_COMPARAR = 3.0
ACTIVO_MINIMO = 50e6                 # con menos activo no es la empresa del índice, sino una matriz aún vacía (Smurfit Westrock, 2024)
SALTO_VENTAS = 1.6                   # cambio de las ventas en un año que hay que contrastar con lo que se publicó entonces


def carpeta() -> Path:
    return corpus_dir() / "datos_agentes" / "empresas"


# --- Hechos -------------------------------------------------------------------------------------
def fechar(filed: date, aceptado: Any) -> tuple[date, bool]:
    """``fecha_publicacion`` de un informe y si se conoce su hora oficial."""
    hora = None if aceptado is None or pd.isna(aceptado) else pd.Timestamp(aceptado).to_pydatetime()
    return sec_edgar.fecha_publicacion(filed, hora), hora is not None


@functools.cache
def ventas_infladas() -> dict[str, tuple[tuple[str, str], ...]]:
    """``id -> (etiqueta mala, etiqueta buena)`` de las empresas cuya cifra mayor no es su línea de ventas.

    Cada par lleva en ``config/ventas_etiqueta.csv`` un informe de la SEC que lo prueba. La lista solo dice qué etiqueta leer:
    la cifra sale siempre del informe que se conocía."""
    d = pd.read_csv(RUTA_VENTAS)
    return {i: tuple(zip(g["mala"], g["buena"], strict=True)) for i, g in d.groupby("id")}


def _sin_ventas_infladas(d: pd.DataFrame, pares: Sequence[tuple[str, str]]) -> pd.DataFrame:
    """Quita la etiqueta mala de los periodos que traen la buena. Si en ese informe las dos no coinciden, la quita entera: en los
    demás periodos no hay cifra neta y es mejor el vacío."""
    for mala, buena in pares:
        clave = ["accession", "inicio", "fin"]
        es = d["etiqueta"] == mala
        netas = d[d["etiqueta"] == buena].drop_duplicates(clave).set_index(clave)["valor"]
        neta = netas.reindex(pd.MultiIndex.from_frame(d[clave])).to_numpy()
        distintas = set(d.loc[es & ((d["valor"] / neta - 1.0).abs() > 0.01), "accession"])
        d = d[~(es & (d["accession"].isin(distintas) | pd.notna(neta)))]
    return d


def elegir_hechos(cf: Mapping[str, Any], infladas: Sequence[tuple[str, str]] = ()) -> pd.DataFrame:
    """De un ``companyfacts``, el valor de cada concepto por informe y periodo, con la etiqueta preferida. ``infladas``: los pares
    de :func:`ventas_infladas` de la empresa."""
    filas = []
    for taxonomia in ("us-gaap", "dei"):
        for etiqueta, info in cf.get("facts", {}).get(taxonomia, {}).items():
            if etiqueta not in _DE_ETIQUETA:
                continue
            concepto, orden = _DE_ETIQUETA[etiqueta]
            tipo, unidad, _ = CONCEPTOS[concepto]
            for h in info.get("units", {}).get(unidad, ()):
                if h.get("form") not in FORMULARIOS or h.get("val") is None or (tipo == "flujo") != ("start" in h):
                    continue
                filas.append((concepto, orden, etiqueta, h.get("start"), h["end"], float(h["val"]), unidad, h["form"],
                              h["accn"], h["filed"]))
    d = pd.DataFrame(filas, columns=["concepto", "orden", "etiqueta", "inicio", "fin", "valor", "unidad", "form",
                                     "accession", "presentado"])
    if d.empty:
        return d
    d = _sin_ventas_infladas(d, infladas)
    clave = ["accession", "concepto", "inicio", "fin"]
    ventas = d["concepto"] == "ventas"
    bancos = set(d.loc[d["concepto"] == "otros_ingresos", "accession"])     # ahí el ingreso por contratos son solo comisiones
    sin_impuestos = pd.MultiIndex.from_frame(d.loc[d["etiqueta"] == "RevenueFromContractWithCustomerExcludingAssessedTax", clave])
    con_impuestos = d["etiqueta"] == "RevenueFromContractWithCustomerIncludingAssessedTax"
    d = d[~(ventas & (d["valor"] <= 0))
          & ~(ventas & d["accession"].isin(bancos) & d["etiqueta"].str.startswith("RevenueFromContract"))
          & ~(con_impuestos & pd.MultiIndex.from_frame(d[clave]).isin(sin_impuestos))]      # Philip Morris: 50.000 M de impuestos
    ventas = d["concepto"] == "ventas"
    mayor = d[ventas].groupby(clave)["valor"].transform("max").reindex(d.index)
    neta = (d["etiqueta"] == "RevenuesNetOfInterestExpense") & (d["valor"] > 0.3 * mayor)
    d["orden"] = d["orden"].astype(float).where(~ventas, 1.0 - d["valor"] / mayor).where(~neta, -1.0)
    d = _inversion_mayor(_signo_de_pagos(_beneficio_segun_bpa(d)))
    # Alquileres del año pasado junto a las ventas de este (Yum, 2019), e intereses que son solo una partida (Equity Residential, 2014).
    otra = d["accession"].isin(d.loc[ventas & (d["etiqueta"] != ALQUILERES), "accession"])
    d = d[~((d["etiqueta"] == ALQUILERES) & otra)]
    x = d[d["concepto"] == "intereses"]
    d = d.drop(x.index[x["valor"] < PARTIDA_INTERESES * x.groupby(clave)["valor"].transform("max")])
    d = d.sort_values([*clave, "orden"], na_position="first", kind="mergesort").drop(columns="orden").drop_duplicates([*clave, "etiqueta"])
    otras = d.duplicated(clave, keep="first")               # las demás etiquetas solo sirven para no mezclar: ver ``Vista.doce_meses``
    d = d[~otras | d["concepto"].isin(DOCE_MESES)]
    d["concepto"] = d["concepto"].where(~otras, d["concepto"] + ":" + d["etiqueta"])
    for c in ("inicio", "fin", "presentado"):
        d[c] = pd.to_datetime(d[c], errors="coerce").dt.date
    # Un saldo o un periodo posterior a la presentación es una errata del informe.
    return d[d["fin"].notna() & (d["fin"] <= d["presentado"] + timedelta(days=1))].reset_index(drop=True)


def _beneficio_segun_bpa(d: pd.DataFrame) -> pd.DataFrame:
    """Sin ``NetIncomeLoss``, el beneficio de los accionistas comunes manda sobre el total (que incluye a los minoritarios),
    salvo que el BPA por las acciones diga que esa etiqueta solo recoge una parte (PNC, 2020: sin lo vendido)."""
    clave = ["accession", "inicio", "fin"]

    def de(filas: pd.Series) -> pd.Series:
        return d[filas].drop_duplicates(clave).set_index(clave)["valor"]
    comun = de(d["etiqueta"] == "NetIncomeLossAvailableToCommonStockholdersBasic")
    bpa = (de(d["etiqueta"] == "EarningsPerShareDiluted")
           * de(d["etiqueta"] == "WeightedAverageNumberOfDilutedSharesOutstanding")).reindex(comun.index)
    total = de(d["etiqueta"] == "ProfitLoss").reindex(comun.index)
    cambia = ((comun - bpa).abs() > 0.1 * bpa.abs()) & ((total - bpa).abs() < 0.1 * bpa.abs())
    malos = set(comun.index[cambia])
    if malos:
        es = pd.MultiIndex.from_frame(d[clave]).isin(malos) & (d["etiqueta"] == "NetIncomeLossAvailableToCommonStockholdersBasic")
        d = d.assign(orden=d["orden"].where(~es, 99.0))
    return d


ALQUILERES = "OperatingLeasesIncomeStatementLeaseRevenue"
PARTIDA_INTERESES = 0.3              # una etiqueta de intereses por debajo de esta parte de la mayor es una partida
#: Lo que nunca baja al alargar el periodo: un trimestre no puede pasar de su año.
CRECIENTES = ("ventas", "inversion", "inversion_amplia", "amortizacion", "depreciacion", "intereses")
#: Partidas que restan en el flujo de caja: algunos informes las dan en negativo.
CON_SIGNO = ("inversion", "amortizacion", "depreciacion", "amortizacion_intangibles", "intereses")
#: Pagos por los pozos: el resto del inmovilizado va aparte, en ``PaymentsToAcquireOtherPropertyPlantAndEquipment``.
PERFORACION = ("PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToExploreAndDevelopOilAndGasProperties",
               "PaymentsToAcquireOilAndGasEquipment")
YACIMIENTOS = "PaymentsToAcquireOilAndGasProperty"       # comprar campos ya descubiertos: no es inversión corriente (Diamondback, 2025)
POZOS = (*PERFORACION, YACIMIENTOS)
INMOVILIZADO, PRODUCTIVOS = "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"


def _signo_de_pagos(d: pd.DataFrame) -> pd.DataFrame:
    """Un informe que da la inversión, la amortización o los intereses en negativo en todos sus periodos solo sigue el signo del flujo de caja:
    vale sin él. Si mezcla signos, es un neto de otra cosa (KKR, 2024) y se quitan los negativos."""
    es = d["concepto"].isin(CON_SIGNO)
    if not (es & (d["valor"] < 0)).any():
        return d
    mayor = d["valor"].where(es).groupby([d["accession"], d["etiqueta"]]).transform("max")
    d = d.assign(valor=d["valor"].where(~(es & (mayor <= 0)), d["valor"].abs()))
    neto = (d["concepto"] == "inversion") & (d["valor"] > -0.15 * mayor)          # un trimestre con más anticipos cobrados (American, 2021)
    return d[~(es & ~neto & (d["valor"] < 0))]


def _inversion_mayor(d: pd.DataFrame) -> pd.DataFrame:
    """En la inversión, la etiqueta mayor: las demás son una partida (American Electric Power, 2014: 45 M de 1.883). En las
    petroleras se le suma el resto del inmovilizado, que va aparte. ``ProductiveAssets`` y ``OtherPropertyPlantAndEquipment``
    pueden ser compras de negocios o de sedes (SBA, Salesforce): solo ganan a la del inmovilizado si esta es casi nada frente a
    la amortización del informe. Si no, la primera queda en ``inversion_amplia``."""
    clave = ["accession", "inicio", "fin"]
    x = d[d["concepto"] == "inversion"]
    if x.empty:
        return d
    x, ambigua = _sin_compra_de_yacimientos(x, d[d["concepto"].isin(("amortizacion", "depreciacion"))])
    pozos = x["etiqueta"].isin(POZOS)
    resto = x[x["etiqueta"] == "PaymentsToAcquireOtherPropertyPlantAndEquipment"].drop_duplicates(clave).set_index(clave)["valor"]
    suma = resto.reindex(pd.MultiIndex.from_frame(x[clave])).fillna(0.0).to_numpy()
    x = x.assign(valor=x["valor"] + suma * pozos)
    # Al año, porque un informe trimestral puede dar la amortización solo del trimestre (United Rentals, 2017).
    y = d[d["concepto"].isin(("inversion", "amortizacion", "depreciacion"))]
    y = y.assign(al_dia=y["valor"] / ((pd.to_datetime(y["fin"]) - pd.to_datetime(y["inicio"])).dt.days + 1))
    y = y[y["fin"] == y.groupby("accession")["fin"].transform("max")]
    y = y[(y["concepto"] != "inversion") | y.index.isin(x.index)]
    pagos, propio = y["concepto"] == "inversion", y["etiqueta"] == INMOVILIZADO
    pago, otro, desgaste = (y[k].groupby("accession")["al_dia"].max() for k in (propio, pagos & ~propio, ~pagos))
    otro, desgaste = otro.reindex(pago.index), desgaste.reindex(pago.index)
    escasa = set(pago.index[(pago == 0) | (pago < 0.02 * desgaste)
                            | ((pago < INVERSION_MINIMA * desgaste) & (otro < COMPRAS * desgaste))])
    con_propia = pd.MultiIndex.from_frame(x[clave]).isin(
        pd.MultiIndex.from_frame(x.loc[x["etiqueta"] == INMOVILIZADO, clave]))
    dudosas = x["etiqueta"].isin((PRODUCTIVOS, "PaymentsToAcquireOtherPropertyPlantAndEquipment"))
    fuera = dudosas & con_propia & ~x["accession"].isin(escasa)
    amplia = x[fuera & (x["etiqueta"] == PRODUCTIVOS)].assign(concepto="inversion_amplia")
    x = x[~fuera]
    # La misma etiqueta en todo el informe: la mayor de su último periodo, y las demás solo donde esa falte.
    ultimo = x[x["fin"] == x.groupby("accession")["fin"].transform("max")]
    peso = ultimo.groupby(["accession", "etiqueta"])["valor"].max()
    x["orden"] = -peso.reindex(pd.MultiIndex.from_frame(x[["accession", "etiqueta"]])).fillna(0.0).to_numpy()
    return pd.concat([d[d["concepto"] != "inversion"], x, amplia, ambigua])


def _sin_compra_de_yacimientos(x: pd.DataFrame, desgaste: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Si el informe trae lo que se gasta en perforar, la compra de campos no cuenta (Diamondback, 2025: 8.920 M frente a 2.867). Y si la
    cifra del inmovilizado es la de activos productivos más esa compra, vale la de activos productivos (Southwestern, 2014).
    Con una perforación mínima frente a la compra y al desgaste no se sabe cuál es cuál: la suma va a ``inversion_amplia`` (Diamondback, 2012)."""
    if not x["etiqueta"].isin(POZOS).any():
        return x, x.iloc[:0]
    clave = ["accession", "inicio", "fin"]
    perfora = set(x.loc[x["etiqueta"].isin(PERFORACION), "accession"])

    def de(etiquetas: Sequence[str]) -> pd.Series:
        return x[x["etiqueta"].isin(etiquetas)].groupby(clave)["valor"].max()
    total, propia = de((INMOVILIZADO,)), de((PRODUCTIVOS,))
    # Activos productivos que son lo perforado más la compra (QEP, 2012). Si no, son toda la inversión (Chevron).
    perforado, con_compra = de(PERFORACION), de((YACIMIENTOS,))
    juntos = propia.reindex(perforado.index)
    junta = set(perforado.index[((perforado + con_compra.reindex(perforado.index)) / juntos - 1.0).abs() < 0.08].get_level_values("accession"))
    propia = propia.reindex(total.index)
    compra = de((YACIMIENTOS, "PaymentsToAcquireOilAndGasPropertyAndEquipment")).reindex(total.index)
    suman = ((propia + compra) / total - 1.0).abs() < 0.08
    malos = set(total.index[suman & (compra > 0.25 * propia)].get_level_values("accession"))
    # Activos productivos de un tamaño parecido, junto a la compra: son lo invertido (Murphy, 2019). Si son mínimos, no (Pioneer).
    activos = de((PRODUCTIVOS,)).reindex(con_compra.index)
    perfora |= set(con_compra.index[activos >= 0.5 * con_compra].get_level_values("accession"))
    fuera = (x["etiqueta"] == YACIMIENTOS) & x["accession"].isin(perfora)
    fuera |= (x["etiqueta"] == PRODUCTIVOS) & x["accession"].isin(junta)
    fuera |= x["accession"].isin(malos) & x["etiqueta"].isin((INMOVILIZADO, *POZOS))
    gasta = desgaste.groupby(clave)["valor"].max().reindex(perforado.index)
    minima = (perforado < 0.2 * con_compra.reindex(perforado.index)) & (perforado < 0.5 * gasta)
    ultimo = perforado.index.get_level_values("fin") == perforado.reset_index().groupby("accession")["fin"].transform("max").to_numpy()
    dudosas = x["accession"].isin(set(perforado.index[minima & ultimo].get_level_values("accession")))
    ambigua = x[dudosas & x["etiqueta"].isin(POZOS)]
    ambigua = ambigua.assign(concepto="inversion_amplia", valor=ambigua.groupby(clave)["valor"].transform("sum"), etiqueta=YACIMIENTOS)
    return x[~fuera & ~dudosas], ambigua.drop_duplicates(clave)


def _es_errata_de_escala(razon: float) -> bool:
    """¿Se ha escrito en miles o millones lo que iba en unidades (o al revés)?"""
    return any(1 / 1.5 < razon * k < 1.5 for k in (1e-6, 1e-3, 1e3, 1e6))


def _mes(d: date) -> int:
    """Mes al que pertenece el borde de un periodo, con unos días de margen."""
    d += timedelta(days=15)
    return 12 * d.year + d.month


def _trimestres_en_miles(d: pd.DataFrame) -> set[tuple[str, str]]:
    """``(informe, concepto)`` cuyos trimestres salen mil o un millón de veces menores que como se publicaron (Harley, 2013)."""
    vistas: dict[tuple, float] = {}
    malos = set()
    for acc, c, a, b, x in zip(d["accession"], d["concepto"], d["inicio"], d["fin"], d["valor"], strict=True):
        if CONCEPTOS[c.split(":")[0]][:2] != ("flujo", "USD") or (b - a).days >= 100:
            continue
        clave = c, _mes(a), _mes(b)
        if (antes := vistas.get(clave)) and 0 < x / antes < 0.01 and _es_errata_de_escala(x / antes):
            malos.add((acc, c))
        else:
            vistas[clave] = x
    return malos


def sin_erratas(d: pd.DataFrame) -> pd.DataFrame:
    """Quita informes o trimestres con las cifras en otra escala y ventas de un periodo ya publicado que se desploman.

    Solo compara con lo publicado antes. Lo segundo pasa cuando se reutiliza la etiqueta para una parte del negocio: si las
    ventas de un año entero bajan del 50 % en un 10-Q, o las de cualquier periodo del 20 % en un 10-K, se queda la cifra que
    había, salvo que el 10-K dé para su último año unas ventas parecidas: es una escisión (Murphy, 2013: 28.626 M y luego 4.620). Un trimestre sí puede desplomarse: es lo normal tras una escisión. Tampoco valen las ventas de un año, dentro de un
    10-Q, menores que las de un trimestre suyo ya publicado: son las de una empresa comprada (Emerson, 2023)."""
    d = d.sort_values(["fecha_publicacion", "presentado", "accession"], kind="mergesort")
    activo = d[d["concepto"] == "activo"].groupby("accession", sort=False)["valor"].max()
    malos, previo = set(), None
    for acc, x in activo.items():
        if previo and x > 0 and _es_errata_de_escala(x / previo):
            malos.add(acc)
        elif x > 0:
            previo = x
    d = _anio_con_fechas_de_trimestre(d[~d["accession"].isin(malos)])
    if en_miles := _trimestres_en_miles(d):
        d = d[[(acc, c) not in en_miles or (b - a).days >= 100
               for acc, c, a, b in zip(d["accession"], d["concepto"], d["inicio"], d["fin"], strict=True)]]
    vistas: dict[tuple, float] = {}
    fuera = []
    v = d[d["concepto"] == "ventas"]
    ultimo: dict[str, tuple[date, float]] = {}              # las ventas del año más reciente de cada informe
    for acc, a, b, x in zip(v["accession"], v["inicio"], v["fin"], v["valor"], strict=True):
        if (b - a).days > 300 and (acc not in ultimo or b > ultimo[acc][0]):
            ultimo[acc] = b, x
    for i, a, b, x, form, acc in zip(v.index, v["inicio"], v["fin"], v["valor"], v["form"], v["accession"], strict=True):
        antes = vistas.get((a, b))
        limite = 0.2 if form.startswith("10-K") else 0.5 if (b - a).days > 300 else 0.0
        if form.startswith("10-K") and (b - a).days > 300 and ultimo[acc][0] > b and 1 / 3 < x / ultimo[acc][1] < 3:
            limite = 0.0
        de_otra = (form.startswith("10-Q") and (b - a).days > 300
                   and any(y > x for (a2, b2), y in vistas.items() if a <= a2 and b2 <= b and (b2 - a2).days < 300))
        if de_otra or (antes is not None and x < limite * antes):
            fuera.append(i)
        else:
            vistas[a, b] = x
    quitadas = pd.MultiIndex.from_frame(d.loc[fuera, ["accession", "inicio", "fin"]])       # con sus otras etiquetas
    return d[~(d["concepto"].str.startswith("ventas") & pd.MultiIndex.from_frame(d[["accession", "inicio", "fin"]]).isin(quitadas))]


def _anio_con_fechas_de_trimestre(d: pd.DataFrame) -> pd.DataFrame:
    """L3Harris, 2026: el informe anual trae las ventas del año con las fechas del cuarto trimestre, y ninguna cifra con las del año.
    Se reconoce porque pasa de los nueve meses ya publicados; se le ponen las fechas del año."""
    v = d[d["concepto"] == "ventas"]
    dias = pd.Series([(b - a).days for a, b in zip(v["inicio"], v["fin"], strict=True)], index=v.index, dtype=float)
    for acc, g in v[v["form"].str.startswith("10-K")].groupby("accession", sort=False):
        ultimo = g[g["fin"] == g["fin"].max()]
        if len(ultimo) != 1 or not TRIMESTRE[0] <= dias[ultimo.index[0]] <= TRIMESTRE[1]:
            continue
        t = ultimo.iloc[0]
        antes = v[(v["presentado"] < t["presentado"]) & dias.between(255, 295)]
        antes = antes[[abs((t["inicio"] - b).days) <= 7 for b in antes["fin"]]]
        if len(antes) and t["valor"] > antes["valor"].iloc[-1]:
            d = d.assign(inicio=d["inicio"].where(d.index != ultimo.index[0], antes["inicio"].iloc[-1]))
    return d


def compactar(d: pd.DataFrame) -> pd.DataFrame:
    """Solo la primera publicación de cada cifra y sus cambios, de valor o de etiqueta, en orden de publicación."""
    clave = ["concepto", "inicio", "fin"]
    d = d.sort_values([*clave, "fecha_publicacion", "presentado", "accession"], na_position="first", kind="mergesort")
    # Dos informes el mismo día: vale el último (es el que se vería al cierre).
    d = d.drop_duplicates([*clave, "fecha_publicacion"], keep="last")
    g = d.groupby(clave, dropna=False)
    previo, etiqueta = g["valor"].shift(), g["etiqueta"].shift()
    return d[previo.isna() | (previo != d["valor"]) | (etiqueta != d["etiqueta"])].reset_index(drop=True)


def hechos_empresa(id_: str, ciks: pd.DataFrame, aceptados: Mapping[str, Any]) -> pd.DataFrame:
    """Hechos de una empresa del índice, uniendo sus CIK sucesivos según la fecha de presentación."""
    partes = []
    for r in ciks.itertuples():
        d = elegir_hechos(xbrl.descargar_companyfacts(int(r.cik)), ventas_infladas().get(id_, ()))
        if d.empty:
            continue
        if pd.notna(r.desde):
            d = d[d["presentado"] >= r.desde.date()]
        if pd.notna(r.hasta):
            d = d[d["presentado"] < r.hasta.date()]
        partes.append(d.assign(cik=int(r.cik)))
    partes = [p for p in partes if len(p)]
    if not partes:
        return pd.DataFrame(columns=COLUMNAS_HECHOS)
    d = pd.concat(partes, ignore_index=True)
    fechas = {a: fechar(f, aceptados.get(a)) for a, f in zip(d["accession"], d["presentado"], strict=True)}
    d["fecha_publicacion"] = [fechas[a][0] for a in d["accession"]]
    d["hora_verificada"] = [fechas[a][1] for a in d["accession"]]
    return compactar(sin_erratas(d.assign(id=id_)))[COLUMNAS_HECHOS]


# --- Foto ---------------------------------------------------------------------------------------
class Vista:
    """Cifras vigentes en un momento: ``concepto -> fin -> {inicio: valor}``. Se alimenta en orden de publicación."""

    def __init__(self) -> None:
        self.datos: dict[str, dict[date, dict[date | None, float]]] = defaultdict(dict)
        self.cambio: dict[tuple[str, date], float] = {}      # (concepto, cierre) -> cuánto se ha corregido un acumulado parcial
        self.rehecho: dict[tuple[str, date], float] = {}     # lo mismo si a la vez cambió la etiqueta: solo la última vez
        self.etiqueta: dict[tuple[str, date, date], str] = {}
        self.pares: dict[tuple[str, str, str], tuple[date, float]] = {}   # dos etiquetas para el mismo periodo: cierre y razón
        self.mezclas: set[tuple[str, date]] = set()          # (concepto, cierre) sin doce meses por no mezclar cifras distintas

    def poner(self, concepto: str, inicio: date | None, fin: date, valor: float, etiqueta: str | None = None) -> None:
        periodo = self.datos[concepto].setdefault(fin, {})
        if inicio is not None and ":" not in concepto:       # con «:» es la cifra de otra etiqueta del informe: solo se guarda
            # El mismo periodo con el inicio unos días movido: vale lo último publicado (Regions, 2012: 31-12-2009 y 01-01-2010).
            for a in [a for a in periodo if a is not None and a != inicio and abs(a - inicio) <= MISMO_INICIO]:
                periodo[inicio] = periodo.pop(a)
                if (e := self.etiqueta.pop((concepto, fin, a), None)) is not None:
                    self.etiqueta[concepto, fin, inicio] = e
            clave = concepto, fin, inicio
            antes, previa = periodo.get(inicio), self.etiqueta.get(clave)
            suya = antes if previa in (None, etiqueta) else None         # lo último que dio esta etiqueta para ese periodo
            if etiqueta is not None:
                if suya is None:                            # quizá sin ser la elegida
                    suya = self.datos[f"{concepto}:{etiqueta}"].get(fin, {}).get(inicio)
                if suya is None and concepto == "ventas" and not {previa, etiqueta} & {*PARTIDAS_VENTAS}:
                    suya = antes                            # las etiquetas generales de ventas son el mismo total (Jacobs, 2019)
                if antes and valor and previa not in (None, etiqueta):
                    self.pares[concepto, etiqueta, previa] = fin, valor / antes
                    self.pares[concepto, previa, etiqueta] = fin, antes / valor
                self.etiqueta[clave] = etiqueta
                self.datos[f"{concepto}:{etiqueta}"].setdefault(fin, {})[inicio] = valor
            if antes is not None and (fin - inicio).days >= 300:       # se corrige el año: sus trimestres vuelven a cuadrar
                for d in (self.cambio, self.rehecho):
                    for k in [k for k in d if k[0] == concepto and inicio <= k[1] <= fin]:
                        del d[k]
            elif antes is not None and previa in (None, etiqueta):     # con otra etiqueta no es una corrección: ver ``_casan``
                self.cambio[concepto, fin] = max(self.cambio.get((concepto, fin), 0.0), abs(valor - antes))
            elif antes is not None and suya is not None and concepto in ("ventas", "beneficio_neto"):
                # Con otra etiqueta, solo si no coincide ni con lo último publicado ni con lo último de la suya (MetLife, 2023).
                self.rehecho[concepto, fin] = min(abs(valor - suya), abs(valor - antes))
        periodo[inicio] = valor

    def saldo(self, concepto: str, dia: date) -> float | None:
        return self.datos[concepto].get(dia, {}).get(None)

    def cerca(self, concepto: str, fin: date) -> Iterator[tuple[date, date, float]]:
        """Periodos que acaban en ``fin`` o a pocos días, del más cercano al más lejano."""
        por_fin = self.datos[concepto]
        for n in range(MARGEN.days + 1):
            for b in ((fin,) if n == 0 else (fin - timedelta(days=n), fin + timedelta(days=n))):
                for a, v in por_fin.get(b, {}).items():
                    if a is not None:
                        yield a, b, v

    def _periodo(self, concepto: str, fin: date, dias: tuple[int, int], inicio: date | None = None) -> tuple[date, float] | None:
        """El periodo de esa duración que acaba en ``fin`` (o a pocos días) y, si se pide, empieza en ``inicio``."""
        for a, b, v in self.cerca(concepto, fin):
            if dias[0] <= (b - a).days + 1 <= dias[1] and (inicio is None or abs(a - inicio) <= MARGEN):
                return a, v
        return None

    def _donde(self, concepto: str, fin: date, dias: tuple[int, int], inicio: date | None) -> tuple[date, date]:
        """Las fechas exactas del periodo que elige :meth:`_periodo`."""
        return next((a, b) for a, b, _ in self.cerca(concepto, fin)
                    if dias[0] <= (b - a).days + 1 <= dias[1] and (inicio is None or abs(a - inicio) <= MARGEN))

    def anual(self, concepto: str, fin: date) -> float | None:
        p = self._periodo(concepto, fin, (350, 380))
        return None if p is None else p[1]

    def ultimo_anual(self, concepto: str, fin: date) -> float:
        """La cifra del último año cerrado antes de ``fin``, o cero."""
        return next((x for b in sorted(self.datos[concepto], reverse=True) if timedelta(0) < fin - b < timedelta(days=350)
                     and (x := self.anual(concepto, b)) is not None), 0.0)

    def _casan(self, concepto: str, periodos: Sequence[tuple[date, date]]) -> bool:
        """¿Miden lo mismo este acumulado, el año anterior y el acumulado de entonces? Sí con la misma etiqueta. Si no, las dos tienen que
        haber dado la misma cifra para un mismo periodo reciente o, si no hay ninguno, lo que le falta al año para completar el
        acumulado tiene que ser de su tamaño: con una partida sale mucho menor (Entergy, 2014)."""
        (_, fin), (a, cierre), _ = periodos
        va, anio, previo = (self.etiqueta.get((concepto, y, x)) for x, y in periodos)

        def pareja(x: str, y: str) -> bool | None:
            cuando, razon = self.pares.get((concepto, x, y), (None, 0.0))
            igual = abs(razon - 1.0) <= MEZCLA
            return None if cuando is None or not (igual or (fin - cuando).days < RECIENTE) else igual
        if None in (va, anio, previo):
            return True
        if va != previo and (casa := pareja(va, previo)) is not True and concepto in CRECIENTES:
            if casa is False or concepto != "ventas" or {va, previo} & {*PARTIDAS_VENTAS, "SalesRevenueGoodsNet"}:
                return False                                # en las ventas, las etiquetas generales son el mismo total (3M, 2018)
        if anio == previo or (casa := pareja(anio, previo)):
            return True
        if concepto not in CRECIENTES:
            return casa is None
        partes = [((b2 - a2).days + 1, x) for b2, ps in self.datos[f"{concepto}:{previo}"].items() if a < b2 < cierre - MARGEN
                  for a2, x in ps.items() if abs(a2 - a) <= MARGEN and x > 0]
        if not partes:
            return casa is None
        dias, x = max(partes)
        ritmo = (self.datos[concepto][cierre][a] - x) / ((cierre - a).days + 1 - dias) / (x / dias)
        menos, mas = RESTO_FIRME if casa is False else RESTO_INVERSION if concepto == "inversion" else RESTO
        return menos < ritmo < mas and (casa is None or dias > 250)

    def _distintas(self, concepto: str, x: tuple[date, date], y: tuple[date, date]) -> bool:
        """¿Van esos dos periodos con etiquetas que hace poco daban cifras distintas para lo mismo?"""
        ex, ey = self.etiqueta.get((concepto, x[1], x[0])), self.etiqueta.get((concepto, y[1], y[0]))
        cuando, razon = self.pares.get((concepto, ex, ey), (None, 1.0)) if ex and ey and ex != ey else (None, 1.0)
        return cuando is not None and (x[1] - cuando).days < RECIENTE and abs(razon - 1.0) > MEZCLA

    def _con_una_etiqueta(self, concepto: str, va: tuple[date, date, float], cierre: date, dias: int) -> float | None:
        """Los doce meses con las tres piezas de la misma etiqueta, si alguna las tiene y no se queda corta en el acumulado."""
        a, b, v = va
        propia, elegido = self.etiqueta.get((concepto, b, a)), self.anual(concepto, cierre) or 0.0
        parcial = self._es_partida(concepto, *reversed(self._donde(concepto, cierre, (350, 380), None))) if elegido else False
        tope = MAXIMO_OTRA.get(concepto, 1 + MEZCLA) if not parcial else 9.0
        menos, mas = RESTO_INVERSION if concepto == "inversion" else RESTO_FIRME if concepto == "ventas" else RESTO

        def seguido(anio: float, previo: tuple[date, float]) -> bool:
            """¿Va el resto de aquel año al ritmo de su acumulado? Si no, son de negocios distintos (GE y FirstEnergy, 2015-2018)."""
            hechos = (_hace_un_anio(b) - previo[0]).days + 1
            return concepto not in CRECIENTES or previo[1] > 0 and menos < (anio / previo[1] - 1) * hechos / (365 - hechos) < mas

        def rehecho(x: float) -> bool:
            """¿Cambió el año pasado la cifra y no solo la etiqueta? Sí, si las dos etiquetas dan hoy lo mismo (Brighthouse, 2023)."""
            for (k, e, otra), (cuando, razon) in self.pares.items():
                if (k, e) == (concepto, propia) and cuando in (cierre, _hace_un_anio(b)) and abs(razon - 1.0) > MEZCLA:
                    y = self.datos[f"{concepto}:{otra}"].get(b, {}).get(a)
                    if y is None or abs(y - x) <= 0.01 * abs(x):
                        return True
            return False
        for c in sorted((c for c in self.datos if c.startswith(concepto + ":")), key=lambda c: (c != f"{concepto}:{propia}", c)):
            x = self.datos[c].get(b, {}).get(a)
            anio, previo = self.anual(c, cierre), self._periodo(c, _hace_un_anio(b), (dias - 12, dias + 12), _hace_un_anio(a))
            if concepto == "beneficio_neto" and c == f"{concepto}:{propia}" and None not in (x, anio, previo) and not rehecho(x):
                return anio + x - previo[1]                 # el de los accionistas, aunque el año se repita luego con minoritarios (Erie, 2012)
            if (None not in (x, anio, previo) and x >= (1 - MEZCLA) * v and (1 - MEZCLA) * elegido <= anio <= tope * elegido
                    and previo[1] <= 1.02 * anio and seguido(anio, previo)):
                return anio + x - previo[1]
        return None

    def _es_partida(self, concepto: str, fin: date, a: date) -> bool:
        """¿La etiqueta de ese año es una partida de las ventas? Lo es si para otro año daba bastante menos que la que se usaba antes."""
        e = self.etiqueta.get((concepto, fin, a))
        return e in PARTIDAS_VENTAS and any(c == concepto and x == e and y not in PARTIDAS_VENTAS and r < 0.9 and abs((fin - b).days) < RECIENTE
                                            for (c, x, y), (b, r) in self.pares.items())

    def doce_meses(self, concepto: str, fin: date) -> float | None:
        """Año completo o, a mitad de ejercicio, año anterior + lo que va de este - lo mismo del año anterior.

        Tras una escisión, los trimestres del año anterior se publican sin el negocio vendido y el año completo, todavía
        con él. Mezclarlos daría una cifra falsa: queda vacía hasta el siguiente informe anual."""
        if (p := self._periodo(concepto, fin, (350, 380))) is not None:
            if concepto == "ventas" and self._es_partida(concepto, self._cierre(concepto, fin), p[0]):
                self.mezclas.add((concepto, fin))
                return None
            return p[1]
        pedido, fin = fin, self._cierre(concepto, fin)      # con años de 52 semanas, el cierre cambia unos días
        va = [(a, fin, v) for a, v in self.datos[concepto].get(fin, {}).items()
              if a is not None and 80 <= (fin - a).days + 1 < 350]
        if not va:
            return None
        a, b, v = min(va)                                   # el acumulado más largo
        dias = (b - a).days + 1
        cierre = a - timedelta(days=1)
        previo_anual = self.anual(concepto, cierre)
        previo = self._periodo(concepto, _hace_un_anio(b), (dias - 12, dias + 12), _hace_un_anio(a))
        if previo_anual is not None and previo is not None and (dias > 100 or self._es_primer_trimestre(a, cierre)):
            tramos = [(a, b), *(self._donde(concepto, *x) for x in ((cierre, (350, 380), None), (_hace_un_anio(b), (dias - 12, dias + 12), _hace_un_anio(a))))]
            if max(d.get((concepto, tramos[2][1]), 0.0) for d in (self.cambio, self.rehecho)) > MEZCLA * abs(previo_anual):
                self.mezclas.add((concepto, pedido))
                return None
            repetido = concepto == "ventas" and dias < 300 and previo[1] == previo_anual > 0
            if (concepto in CRECIENTES and previo[1] > 1.02 * previo_anual) or repetido or not self._casan(concepto, tramos):
                if (x := self._con_una_etiqueta(concepto, (a, b, v), cierre, dias)) is not None:
                    return x
                self.mezclas.add((concepto, pedido))        # con etiquetas distintas (United Rentals, 2017) o con el año entero
                return None                                 # escrito como si fuera el semestre (CVS, 2020)
            return previo_anual + v - previo[1]
        return self._cuatro_trimestres(concepto, fin)

    def _cierre(self, concepto: str, fin: date) -> date:
        """El cierre publicado más cercano a ``fin``."""
        return next((b for _, b, _ in self.cerca(concepto, fin)), fin)

    def _es_primer_trimestre(self, inicio: date, cierre: date) -> bool:
        """Un trimestre suelto solo es el acumulado del año si el ejercicio anterior acaba justo antes."""
        return any(self.anual(c, cierre) is not None for c in ("ventas", "beneficio_neto"))

    def _cuatro_trimestres(self, concepto: str, fin: date) -> float | None:
        suma, b = 0.0, fin
        for _ in range(4):
            p = self.trimestre(concepto, b)
            if p is None:
                return None
            suma += p[1]
            b = p[0] - timedelta(days=1)
        return suma

    def trimestre(self, concepto: str, fin: date, solo_resta: bool = False) -> tuple[date, float] | None:
        """``(inicio, valor)`` del trimestre que acaba en ``fin``; el cuarto (o los que falten), por resta.

        Hay trimestres de 12 a 17 semanas (Kroger, Costco, PepsiCo)."""
        if not solo_resta and (p := self._periodo(concepto, fin, TRIMESTRE)) is not None:
            return p
        for a, b, v in self.cerca(concepto, fin):
            if 170 <= (b - a).days + 1 <= 380:
                previos = [(b2, v2) for b2, periodos in self.datos[concepto].items() if TRIMESTRE[0] <= (b - b2).days <= TRIMESTRE[1]
                           for a2, v2 in periodos.items() if a2 is not None and abs(a2 - a) <= MARGEN and (b2 - a2).days > 75]
                if previos:
                    b2, v2 = max(previos)
                    a2 = next(a2 for a2, x in self.datos[concepto][b2].items() if a2 is not None and x == v2 and abs(a2 - a) <= MARGEN)
                    if self._distintas(concepto, (a, b), (a2, b2)):
                        continue
                    return b2 + timedelta(days=1), v - v2
        return None


def ventas_de_banco(v: Vista, fin: date) -> bool:
    """¿Las ventas son intereses netos + otros ingresos? Ahí ``ventas`` recoge solo una partida."""
    return v.doce_meses("interes_neto", fin) is not None and v.doce_meses("otros_ingresos", fin) is not None


def ventas_doce(v: Vista, fin: date) -> float | None:
    return _suma(*(v.doce_meses(c, fin) for c in PARTES_BANCO)) if ventas_de_banco(v, fin) else v.doce_meses("ventas", fin)


CIFRAS_TRIMESTRE = ("ventas", "beneficio_operativo", "beneficio_neto")
PARTES_BANCO = ("interes_neto", "otros_ingresos")


def trimestres(v: Vista, fin: date, n: int) -> tuple[list[dict[str, Any]], set[str]]:
    """Los últimos ``n`` trimestres, del más reciente al más antiguo, y las cifras que se han vaciado.

    De cuatro en cuatro, la suma tiene que dar los doce meses. Si no, y un trimestre trae la cifra del año entero (Oracle, 2022), se
    saca por resta. En los demás casos la cifra se vacía en los cuatro: una resta cuadraría siempre, también con un año corregido.
    Sin doce meses con que comparar, no valen los sacados por resta (ConocoPhillips, 2012: el año aún llevaba el negocio separado).
    En un banco, si los cuatro de ``ventas`` cuadran, mandan ellos: a los de las partes les puede faltar algo que la resta mete en
    el cuarto (State Street, 2020)."""
    filas: list[dict[str, Any]] = []
    vacias: set[str] = set()
    dia = fin
    while len(filas) < n:
        banco, grupo, otras = ventas_de_banco(v, dia), [], []
        cierre = dia

        def uno(c: str, dia: date, resta: bool = False, banco: bool = banco) -> tuple[date, float] | None:
            partes = [v.trimestre(p, dia, resta) for p in (PARTES_BANCO if c == "ventas" and banco else (c,))]
            return None if None in partes else (min(p[0] for p in partes), sum(p[1] for p in partes))

        def uno_suelto(c: str, dia: date, banco: bool) -> bool | None:
            partes = PARTES_BANCO if c == "ventas" and banco else (c,)
            return None if any(v._periodo(p, dia, TRIMESTRE) is None for p in partes) else True
        for _ in range(4):
            t = {c: uno(c, dia) for c in CIFRAS_TRIMESTRE}
            inicios = [x[0] for x in t.values() if x is not None]
            if not inicios:
                break
            grupo.append({"fin": dia, **{c: None if x is None else x[1] for c, x in t.items()}})
            otras.append({c: uno(c, dia, True) for c in CIFRAS_TRIMESTRE})
            dia = min(inicios) - timedelta(days=1)
        for c in CIFRAS_TRIMESTRE:
            xs, anio = [g[c] for g in grupo], ventas_doce(v, cierre) if c == "ventas" else v.doce_meses(c, cierre)
            if anio is None:
                for g in grupo:
                    if g[c] is not None and (uno_suelto(c, g["fin"], banco) is None or (c == "ventas" and g[c] < 0)):
                        g[c] = None
                        vacias.add(c)
                continue
            if len(grupo) < 4 or None in xs:
                continue
            if c == "ventas" and banco:
                enteras = [v.trimestre("ventas", g["fin"]) for g in grupo]
                if None not in enteras and _cuadran([x[1] for x in enteras], anio):
                    for g, x in zip(grupo, enteras, strict=True):
                        g[c] = x[1]
                    continue
            if _cuadran(xs, anio):
                continue
            arreglos = ((i, o[c][1]) for i, o in enumerate(otras)
                        if o[c] is not None and abs(xs[i] - anio) <= DESCUADRE_TRIMESTRES * abs(anio))
            i, x = next(((i, x) for i, x in arreglos if _cuadran([*xs[:i], x, *xs[i + 1:]], anio)), (None, None))
            for k, g in enumerate(grupo):
                g[c] = None if i is None else x if k == i else g[c]
            if i is None:
                vacias.add(c)
        filas += grupo
        if len(grupo) < 4:
            break
    return filas[:n], vacias


def _cuadran(trimestres_: Sequence[float], anio: float) -> bool:
    return abs(sum(trimestres_) - anio) <= DESCUADRE_TRIMESTRES * max(sum(abs(x) for x in trimestres_), abs(anio))


def _hace_un_anio(d: date) -> date:
    return d - timedelta(days=364) if d.month == 2 and d.day == 29 else d.replace(year=d.year - 1)


def _suma(*xs: float | None) -> float | None:
    vivos = [x for x in xs if x is not None]
    return sum(vivos) if vivos else None


def deuda(v: Vista, dia: date, previa: float | None = None) -> tuple[float | None, str | None]:
    """La deuda de :func:`_deuda_del_balance` o, si es mucho menor, los pagarés (PulteGroup, 2024: 1.962 M frente a 74 M de
    hipotecas). Si solo hay pagarés no se dan: en muchas empresas son una partida."""
    x, tipo = _deuda_del_balance(v, dia, previa)
    pagares = v.saldo("deuda_pagares", dia)
    return (pagares, "parcial") if x and pagares and x < PARTE * pagares else (x, tipo)


def _deuda_del_balance(v: Vista, dia: date, previa: float | None) -> tuple[float | None, str | None]:
    """Deuda financiera del balance y cómo se ha compuesto. ``parcial``: falta la parte a corto o no consta.

    Las empresas usan la misma etiqueta para toda la deuda o para una sola partida. Manda el balance: largo más corto, o el
    total si es mayor. ``LongTermDebt`` (a veces, el valor de reembolso o con intereses futuros) solo entra si el balance no está
    o es claramente una parte. Si solo están ella y la deuda a corto, puede llevarla dentro o no (Adobe, 2019): no la lleva si es
    menor, o si solo la suma se parece a la deuda del informe anterior (``previa``). En las inmobiliarias se suman los bonos y las
    hipotecas. Unos préstamos a corto iguales a lo que vence son lo mismo con otro nombre: no se suman."""
    x = {c: v.saldo(c, dia) for c in CONCEPTOS if c.startswith("deuda") or c == "prestamos_corto"}
    hay_negativos = any(y is not None and y < 0 for y in x.values())
    x = {c: None if y is None else abs(y) for c, y in x.items()}           # en negativo: lo que se resta al pasar a corto plazo
    corto, vence, prestamos, todo = x["deuda_corto"], x["deuda_vence"], x["prestamos_corto"], x["deuda_largo_y_vence"]
    largo, otro = x["deuda_largo"], x["deuda_largo_y_alquiler"]
    if largo is None or (otro and otro > LARGO_MAYOR * largo
                         and all(abs(otro / (largo + y) - 1.0) > 0.06 for y in (corto or vence or 0.0, prestamos or 0.0))):
        largo = largo if otro is None else otro             # la otra etiqueta puede llevar el corto plazo dentro (UPS, IGT)
    if corto and vence and largo and abs(corto - largo - vence) < 1e-4 * corto:
        return corto, "total"                               # toda la deuda con la etiqueta del corto plazo (Cisco, 2011)
    if corto is not None and vence and largo and vence > 1.02 * corto and any(abs(vence / y - 1.0) < 0.02 for y in (largo, largo + corto)):
        vence = None                                        # el largo plazo, otra vez, con la etiqueta de lo que vence (Kraft, 2010)

    def repetido(y: float | None) -> bool:
        return bool(prestamos and y and abs(prestamos / y - 1.0) < 0.02)
    balance: tuple[float | None, str | None] = (None, None)
    if largo is None and x["deuda_parte"] is not None and x["deuda_garantizada"] is not None:
        balance = x["deuda_parte"] + x["deuda_garantizada"], "parcial"
    elif largo is not None or x["deuda_parte"] is not None:
        otros = max(corto, vence or 0.0) if corto is not None else vence if repetido(vence) else _suma(vence, prestamos)
        balance = (_suma(largo if largo is not None else x["deuda_parte"], otros),
                   "parcial" if otros is None or largo is None else "largo_y_corto")
    if x["deuda_total"] is not None and x["deuda_total"] >= (balance[0] or 0.0):
        balance = x["deuda_total"], "total"
    if todo is None:
        return balance
    if balance[0] is None:
        dentro = corto and vence and vence < corto and not repetido(corto)     # si no, es la línea de corto plazo del balance (Celgene)
        fuera = (corto or 0.0) - (vence or 0.0) if dentro else corto or vence or 0.0
        solo_la_suma = previa and 0.78 < (todo + fuera) / previa < 1.28 and todo < 0.74 * previa
        if (vence and fuera < (corto or 0.0)) or fuera > 1.02 * todo or solo_la_suma:
            return todo + fuera, "largo_y_corto"
    ya = repetido(vence) or (largo is not None and repetido(todo - largo))
    todo += 0.0 if ya else prestamos or 0.0
    es_parte = balance[1] != "total" and (largo is None or hay_negativos)
    if balance[0] is None or balance[0] < PARTE * todo or (es_parte and balance[0] < todo):
        return todo, "largo_y_corto"
    return balance


def deuda_cuadra(deuda_: float, intereses: float | None, pasivo: float | None, activo: float | None) -> bool:
    """¿Es creíble esa deuda? No si pasa del pasivo o si los intereses del año son demasiados para ella."""
    if pasivo is not None and deuda_ > 1.02 * pasivo:
        return False
    return intereses is None or intereses <= max(INTERES_MAXIMO * deuda_, 0.0005 * (activo or 0.0))


def ebitda(f: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """Resultado operativo + amortización o, sin resultado operativo, neto + impuestos + intereses + amortización."""
    if f["amortizacion"] is None:
        return None, None
    if f["beneficio_operativo"] is not None:
        return f["beneficio_operativo"] + f["amortizacion"], "operativo"
    if None not in (f["beneficio_neto"], f["impuestos"], f["intereses"]):
        return f["beneficio_neto"] + f["impuestos"] + f["intereses"] + f["amortizacion"], "desde_neto"
    return None, None


#: Acciones que no sirven para calcular el valor en bolsa: Berkshire cuenta en acciones A y en el índice cotiza la B.
SIN_ACCIONES = frozenset({"BRK.B"})
ACCIONES_POSIBLES = (5e6, 3.2e10)


def elegir_acciones(portada: float | None, balance: float | None, diluidas: float | None, previo: float | None
                    ) -> tuple[float | None, str | None]:
    """Acciones de la empresa y de dónde salen.

    Manda la portada. Si se queda corta frente a la media diluida (varias clases, solo se cuenta una), la media, que es de toda
    la empresa. Si la supera, la portada es más reciente (una fusión pagada con acciones, un split), salvo que se dispare. Entre
    dos muy distintas, la que se parezca al informe anterior; si la portada pasa de cinco veces la media y el anterior no la
    respalda (AIG, 2011: 1.796 M tras la ampliación del Tesoro frente a una media de 137 M), no se sabe cuál vale y no hay dato. Un
    número en miles o millones se reconoce por el del informe anterior y se pone en unidades; si no hay anterior, no vale el que se
    sale de ``ACCIONES_POSIBLES``."""
    def escalar(x: float | None) -> float | None:
        if x is None or x <= 0:
            return None
        if previo and not 0.01 < x / previo < 100:
            return next((x * k for k in (1e3, 1e6, 1e-3, 1e-6) if 0.5 < x * k / previo < 2), None)
        return x if previo or ACCIONES_POSIBLES[0] <= x <= ACCIONES_POSIBLES[1] else None
    portada, balance, diluidas = map(escalar, (portada, balance, diluidas))
    x, tipo = (portada, "portada") if portada else (balance, "balance") if balance else (None, None)
    if not diluidas or (x and 0.6 <= x / diluidas <= 5):
        return x, tipo
    if x and previo and 0.5 < x / previo < 2 and not 0.5 < diluidas / previo < 2:
        return x, tipo
    if x and x / diluidas > 5:
        return None, "contradictorio"
    return diluidas, "media_diluida"


def calcular_foto(v: Vista, fin: date, acciones_previas: float | None = None, deuda_previa: float | None = None
                  ) -> dict[str, Any]:
    """Cifras de la empresa con el último cierre ``fin``. Solo usa lo que haya en ``v`` y las acciones y la deuda del informe
    anterior."""
    f: dict[str, Any] = {"fin_periodo": fin}
    antes = _hace_un_anio(fin)
    for c in DOCE_MESES:
        f[c] = v.doce_meses(c, fin)
    banco = ventas_de_banco(v, fin)
    f["ventas"] = ventas_doce(v, fin)
    f["ventas_anio_antes"] = v.doce_meses("ventas", antes) if not banco else ventas_doce(v, antes) if ventas_de_banco(v, antes) else None
    for c in ("ventas", "ventas_anio_antes"):
        f[c] = f[c] if f[c] is not None and f[c] > 0 else None
    f["beneficio_neto_anio_antes"] = v.doce_meses("beneficio_neto", antes)
    if f["amortizacion"] is None and f["depreciacion"] is not None:
        parte = v.ultimo_anual("amortizacion_intangibles", fin) if ("amortizacion_intangibles", fin) in v.mezclas else 0.0
        if parte <= 0.05 * f["depreciacion"]:
            f["amortizacion"] = f["depreciacion"] + (f["amortizacion_intangibles"] or 0.0)
        else:
            v.mezclas.add(("amortizacion", fin))            # sin los intangibles sería solo una parte (Elevance, 2014)
        if f["amortizacion"] is not None and ("amortizacion", fin) in v.mezclas:      # a la suma le puede faltar una partida que el año sí tenía (McGraw-Hill, 2012)
            if f["amortizacion"] < 0.8 * v.ultimo_anual("amortizacion", fin):
                f["amortizacion"] = None
    if f["beneficio_bruto"] is None and None not in (f["ventas"], f["coste_ventas"]):
        f["beneficio_bruto"] = f["ventas"] - f["coste_ventas"] if f["ventas"] > f["coste_ventas"] else None
    if f["intereses"] is not None:
        f["intereses"] = abs(f["intereses"])            # algunas empresas los declaran como ingreso negativo
    f["ebitda"], f["ebitda_tipo"] = ebitda(f)
    f["desgaste"] = (f["depreciacion"] if f["depreciacion"] is not None else None if f["amortizacion"] is None
                     else f["amortizacion"] - (f["amortizacion_intangibles"] or 0.0))
    f["mezclas"] = [c for c, dia in [*((c, fin) for c in DOCE_MESES), ("ventas_anio_antes", antes), ("beneficio_neto_anio_antes", antes)]
                    if f[c] is None and (c.removesuffix("_anio_antes"), dia) in v.mezclas]
    for c in ("coste_ventas", "depreciacion", "amortizacion_intangibles", "interes_neto", "otros_ingresos"):
        del f[c]
    for c in ("activo", "pasivo", "patrimonio", "activo_corriente", "pasivo_corriente", "caja", "inversiones_corto"):
        f[c] = v.saldo(c, fin)
    if f["pasivo"] is None and None not in (f["activo"], f["patrimonio"]):
        f["pasivo"] = f["activo"] - f["patrimonio"]
    f["deuda"], f["deuda_tipo"] = deuda(v, fin, deuda_previa)
    if f["deuda"] is not None and not deuda_cuadra(f["deuda"], f["intereses"], f["pasivo"], f["activo"]):
        f["deuda"], f["deuda_tipo"] = None, "no_cuadra"
        f["mezclas"].append("deuda")
    # Ganar más de lo que se vende, y vender menos del 1 % del activo: la etiqueta solo recoge una partida.
    if None not in (f["ventas"], f["activo"], f["beneficio_neto"]) and f["ventas"] < min(0.01 * f["activo"], f["beneficio_neto"]):
        f["mezclas"] += [c for c in ("ventas", "ventas_anio_antes", "beneficio_bruto") if f[c] is not None]
        f["ventas"] = f["ventas_anio_antes"] = f["beneficio_bruto"] = None
    # Una media no se resta: vale la del trimestre o, si no hay, la del periodo más corto publicado.
    f["inversion_minima"] = f.pop("desgaste")
    media = v._periodo("acciones_diluidas", fin, (80, 100)) or v._periodo("acciones_diluidas", fin, (80, 380))
    f["acciones_diluidas"] = None if media is None or media[1] <= 0 else media[1]
    dia, portada = max(((b, x[None]) for b, x in v.datos["acciones"].items() if b >= fin and x.get(None, 0) > 0),
                       default=(None, None))
    f["acciones_balance"] = v.saldo("acciones_balance", fin)
    f["acciones"], f["acciones_tipo"] = elegir_acciones(portada, f["acciones_balance"], f["acciones_diluidas"], acciones_previas)
    f["fecha_acciones"] = {"portada": dia, "balance": fin}.get(f["acciones_tipo"])
    return f


def revisar(f: dict[str, Any], anteriores: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Control general: vacía las cifras imposibles o que no casan con otras del informe o con las ya publicadas, y las apunta en
    ``no_cuadra``. No busca empresas concretas: cada regla vale para todas y solo mira hacia atrás."""
    f = dict(f)
    malas = [c for c in f.pop("mezclas") if c in f and c not in ("inversion_amplia", "impuestos")]
    if f["inversion"] is None and f["inversion_amplia"] is not None and "inversion" not in malas:
        malas.append("inversion")
    desgaste = f.pop("inversion_minima")

    def quitar(c: str, si: bool | None) -> None:
        if si:
            f[c] = None
            malas.append(c)
    ventas, antes, inversion, activo = f["ventas"], f["ventas_anio_antes"], f["inversion"], f["activo"]
    # Los pagos y el desgaste no pueden ser negativos; si salen así es por mezclar informes con distinto signo.
    if f["amortizacion"] is not None and f["amortizacion"] < 0:
        quitar("amortizacion", True)
        quitar("ebitda", f["ebitda"] is not None)
        f["ebitda_tipo"] = None
    quitar("inversion", inversion is not None and (
        inversion < 0 or (desgaste is not None and inversion < INVERSION_MINIMA * desgaste)))
    # Ventas del año anterior muy distintas de las que se dieron entonces y que además disparan o hunden el crecimiento.
    hace_un_anio = next((x["ventas"] for x in reversed(anteriores) if abs((f["fin_periodo"] - x["fin_periodo"]).days - 365) <= 20
                         and x["ventas"]), None)
    if ventas and antes and not hace_un_anio:               # sin nada con que comparar, solo un cambio enorme
        quitar("ventas_anio_antes", not 1 / SALTO_SIN_COMPARAR < ventas / antes < SALTO_SIN_COMPARAR)
    elif ventas and antes:
        quitar("ventas_anio_antes", abs(antes / hace_un_anio - 1.0) > 0.25 and not 1 / SALTO_VENTAS < ventas / antes < SALTO_VENTAS
               and 1 / SALTO_VENTAS < ventas / hace_un_anio < SALTO_VENTAS)
    for c in ("beneficio_bruto", "beneficio_operativo"):
        quitar(c, None not in (f[c], ventas) and f[c] > 1.02 * ventas)
    quitar("patrimonio", None not in (f["patrimonio"], activo) and f["patrimonio"] > 1.02 * activo)
    if activo is not None and activo < ACTIVO_MINIMO:
        for c in ("activo", "pasivo", "patrimonio", "caja"):
            quitar(c, f[c] is not None)
    f["no_cuadra"] = ",".join(dict.fromkeys(malas)) or None
    return f


def _en_orden(hechos: pd.DataFrame) -> pd.DataFrame:
    """Por publicación y, el mismo día, por informe: la foto y las consultas tienen que leer los hechos en el mismo orden. Dentro
    del informe, el año antes que sus trimestres: ver ``Vista.poner``."""
    return hechos.sort_values(["fecha_publicacion", "presentado", "accession", "concepto", "inicio", "fin"], kind="mergesort")


def fotos_empresa(hechos: pd.DataFrame) -> pd.DataFrame:
    """Una fila por día con un informe nuevo: se añaden sus cifras a la vista y se recalcula."""
    v, filas = Vista(), []
    ultimo = acciones = debe = None
    d = _en_orden(hechos)
    inicio = d["inicio"].astype(object).where(d["inicio"].notna(), None)
    for publicado, g in d.assign(inicio=inicio).groupby("fecha_publicacion", sort=True):
        for r in g.itertuples():
            v.poner(r.concepto, r.inicio, r.fin, r.valor, r.etiqueta)
        base = g[g["form"].isin(FORM_BASE)]
        cierres = base.loc[base["concepto"].isin(["activo", "beneficio_neto", "ventas"]), "fin"]
        if len(cierres):
            ultimo = max(cierres) if ultimo is None else max(ultimo, max(cierres))
        if ultimo is None or base.empty:
            continue
        fila = base.iloc[-1]
        filas.append({"id": fila["id"], "fecha_publicacion": publicado, "cik": fila["cik"], "form": fila["form"],
                      "accession": fila["accession"], "presentado": fila["presentado"], **(f := revisar(calcular_foto(v, ultimo, acciones, debe), filas))})
        acciones, debe = f["acciones"] or acciones, f["deuda"] or debe
    return pd.DataFrame(filas)


# --- Construir ----------------------------------------------------------------------------------
def _guardar(d: pd.DataFrame, nombre: str) -> None:
    d = d.copy()
    for c in ("inicio", "fin", "presentado", "fecha_publicacion", "fin_periodo", "fecha_acciones"):
        if c in d:
            d[c] = pd.to_datetime(d[c])
    ruta = carpeta() / f"{nombre}.parquet"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    d.to_parquet(tmp, index=False, compression="zstd")
    tmp.replace(ruta)


def _construir_lote(hasta_fsds: str, corte: date, ids: Sequence[str]) -> tuple[list[pd.DataFrame], list[pd.DataFrame]]:
    indice = fsds.cargar(hasta_fsds)
    aceptados = dict(zip(indice["adsh"], indice["accepted"], strict=True))
    sic = dict(zip(indice["adsh"], pd.to_numeric(indice["sic"], errors="coerce"), strict=True))
    mapa = identidad_sp500.leer().dropna(subset=["cik"])
    hechos, fotos = [], []
    for id_, g in mapa[mapa["id"].isin(set(ids))].groupby("id"):
        h = hechos_empresa(str(id_), g, aceptados)
        h = h[[f <= corte for f in h["fecha_publicacion"]]]
        if h.empty:
            continue
        hechos.append(h)
        f = fotos_empresa(h)
        if len(f):
            if set(g["simbolo"]) & SIN_ACCIONES:
                f = f.assign(acciones=None, acciones_tipo=None, fecha_acciones=None)
            fotos.append(f.assign(sic=f["accession"].map(sic).ffill()))
    return hechos, fotos


def construir(hasta_fsds: str, corte: date, ids: Sequence[str] | None = None, procesos: int = 2
              ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``(hechos, foto)`` de todas las empresas con CIK (o de ``ids``), con lo publicado hasta ``corte``."""
    ids = sorted(identidad_sp500.leer().dropna(subset=["cik"])["id"].unique()) if ids is None else list(ids)
    lotes = [ids[i::procesos] for i in range(procesos)]
    if procesos == 1:
        partes = [_construir_lote(hasta_fsds, corte, ids)]
    else:
        with ProcessPoolExecutor(procesos) as ex:
            partes = list(ex.map(_construir_lote, [hasta_fsds] * procesos, [corte] * procesos, lotes))
    hechos, fotos = ([d.astype(object) for p in partes for d in p[i]] for i in (0, 1))
    h = pd.concat(hechos, ignore_index=True).infer_objects()
    f = pd.concat(fotos, ignore_index=True).infer_objects()
    return (h.sort_values(["id", "fecha_publicacion", "concepto"], kind="mergesort").reset_index(drop=True),
            f.sort_values(["id", "fecha_publicacion"], kind="mergesort").reset_index(drop=True))


# --- Leer ---------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=4)
def _leer(ruta: str, firma: tuple[int, int]) -> pd.DataFrame:
    return pd.read_parquet(ruta)


def leer(tabla: str) -> pd.DataFrame:
    """``hechos`` o ``foto``, en caché. No modificar la tabla devuelta."""
    ruta = carpeta() / f"{tabla}.parquet"
    st = ruta.stat()                       # FileNotFoundError si no está
    return _leer(str(ruta), (st.st_mtime_ns, st.st_size))


def fotos_en(ids: Iterable[str], fecha: Any) -> pd.DataFrame:
    """La última foto visible en ``fecha`` de cada empresa, con ``id`` de índice."""
    f = leer("foto")
    f = f[(f["fecha_publicacion"] <= pd.Timestamp(fecha)) & f["id"].isin(set(ids))]
    return f.drop_duplicates("id", keep="last").set_index("id")


def informes_en(ids: Iterable[str], fecha: Any, ultimos: int = 6) -> dict[str, list[dict[str, Any]]]:
    """Las últimas fotos visibles en ``fecha`` de cada empresa, de la más antigua a la más reciente."""
    f = leer("foto")
    f = f[f["id"].isin(set(ids))]
    f = f[f["fecha_publicacion"] <= pd.Timestamp(fecha)].groupby("id", sort=False).tail(ultimos)
    return {str(i): g.to_dict("records") for i, g in f.groupby("id", sort=False)}


def hechos_en(id_: str, fecha: Any) -> pd.DataFrame:
    """Los hechos visibles en ``fecha`` de una empresa, en orden de publicación."""
    h = leer("hechos")
    h = _en_orden(h[(h["id"] == id_) & (h["fecha_publicacion"] <= pd.Timestamp(fecha))].astype({"concepto": str}))
    for c in ("inicio", "fin"):
        h[c] = h[c].dt.date.astype(object).where(h[c].notna(), None)
    return h


def vista_en(hechos: pd.DataFrame) -> Vista:
    v = Vista()
    for r in hechos.itertuples():
        v.poner(r.concepto, r.inicio, r.fin, r.valor, getattr(r, "etiqueta", None))
    return v


# --- Cobertura ----------------------------------------------------------------------------------
MEDIDAS_COBERTURA = ("ventas", "beneficio_neto", "beneficio_operativo", "ebitda", "deuda", "caja", "flujo_operativo",
                     "inversion", "patrimonio", "acciones")
DIAS_VIGENTE = 200      # una foto con el cierre más viejo que esto está atrasada


def cobertura(corte: date) -> pd.DataFrame:
    """% de los miembros reales del S&P 500 con foto vigente y con cada cifra, media de los finales de trimestre del año.

    ``siguen`` son los que aún están en el índice en el corte; ``salieron``, los que no (absorbidas, quebradas...)."""
    from ingesta.mercados_series import sp500_master

    def miembros(dia: pd.Timestamp) -> set[str]:
        t = sp500_master.tramos_en(dia)
        return set(t.loc[t["hasta"].isna(), "id"])
    hoy, filas = miembros(pd.Timestamp(corte)), []
    for dia in pd.date_range("2009-06-30", corte, freq="QE"):
        m = miembros(dia)
        f = fotos_en(m, dia)
        f = f[f["fin_periodo"] >= dia - pd.Timedelta(days=DIAS_VIGENTE)]
        for grupo, ids in (("todos", m), ("siguen", m & hoy), ("salieron", m - hoy)):
            g = f[f.index.isin(ids)]
            filas.append({"anio": dia.year, "grupo": grupo, "miembros": len(ids), "foto": 100 * len(g) / max(len(ids), 1),
                          **{c: 100 * g[c].notna().sum() / max(len(ids), 1) for c in MEDIDAS_COBERTURA}})
    return pd.DataFrame(filas).groupby(["anio", "grupo"], sort=True).mean().round(1).reset_index()


def main(argv: Sequence[str] | None = None) -> None:
    from ingesta.mercados_series.corte import corte_vigente

    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("construir", "cobertura"))
    p.add_argument("--fsds", default="2026q3", help="último trimestre publicado del índice de la SEC")
    a = p.parse_args(argv)
    corte = pd.Timestamp(corte_vigente()).date()
    if a.accion == "cobertura":
        d = cobertura(corte)
        d.to_csv(ROOT / "results" / "ingesta" / "empresas" / "cobertura_estados.csv", index=False)
        print(d[d["grupo"] == "todos"].to_string(index=False))
        return
    h, f = construir(a.fsds, corte)
    h = h.astype({c: "category" for c in ("concepto", "etiqueta", "unidad", "form")})
    _guardar(h, "hechos")
    _guardar(f, "foto")
    print(f"hechos: {len(h):,} filas; foto: {len(f):,} filas; {f['id'].nunique()} empresas")


if __name__ == "__main__":
    main()
