"""Cuentas de empresas por fecha (``estados``, ``fsds``, ``contraste_estados``). Cifras inventadas, sin red."""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from ingesta.empresas import contraste_estados, estados, fsds, identidad_sp500

D = date


def _hecho(inicio, fin, val, form, accn, filed):
    h = {"end": fin, "val": val, "accn": accn, "form": form, "filed": filed, "fy": 2020, "fp": "FY"}
    return h if inicio is None else {"start": inicio, **h}


#: Ejercicio = año natural. 2019 entero y tres trimestres de 2020; el 10-K de 2020 corrige las ventas de 2019.
VENTAS = [
    _hecho("2018-01-01", "2018-12-31", 80e6, "10-K", "a18", "2019-02-20"),
    _hecho("2019-01-01", "2019-03-31", 20e6, "10-Q", "q191", "2019-05-02"),
    _hecho("2019-01-01", "2019-09-30", 70e6, "10-Q", "q193", "2019-11-01"),
    _hecho("2019-01-01", "2019-12-31", 100e6, "10-K", "a19", "2020-02-20"),
    _hecho("2020-01-01", "2020-03-31", 30e6, "10-Q", "q201", "2020-05-04"),
    _hecho("2019-01-01", "2019-03-31", 20e6, "10-Q", "q201", "2020-05-04"),
    _hecho("2020-01-01", "2020-12-31", 150e6, "10-K", "a20", "2021-02-22"),
    _hecho("2019-01-01", "2019-12-31", 90e6, "10-K", "a20", "2021-02-22"),
]
DILUIDAS = [_hecho("2019-01-01", "2019-09-30", 10e6, "10-Q", "q193", "2019-11-01"),
            _hecho("2019-01-01", "2019-12-31", 11e6, "10-K", "a19", "2020-02-20")]
ACTIVO = [_hecho(None, "2019-12-31", 500e6, "10-K", "a19", "2020-02-20"),
          _hecho(None, "2020-03-31", 510e6, "10-Q", "q201", "2020-05-04"),
          _hecho(None, "2020-12-31", 520e6, "10-K", "a20", "2021-02-22")]
CF = {"facts": {"us-gaap": {
    "Revenues": {"units": {"USD": VENTAS}},
    # La etiqueta menos preferida del mismo informe y periodo no puede ganar.
    "SalesRevenueNet": {"units": {"USD": [_hecho("2019-01-01", "2019-12-31", 1.0, "10-K", "a19", "2020-02-20")]}},
    "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": DILUIDAS}},
    "Assets": {"units": {"USD": ACTIVO}}},
    "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        _hecho(None, "2020-02-10", 10.5e6, "10-K", "a19", "2020-02-20")]}}}}}
ACEPTADOS = {"a18": pd.Timestamp("2019-02-20 08:00"), "a19": pd.Timestamp("2020-02-20 17:05"),
             "q201": pd.Timestamp("2020-05-04 09:00"), "a20": pd.Timestamp("2021-02-22 15:59")}


@pytest.fixture
def hechos(monkeypatch) -> pd.DataFrame:
    monkeypatch.setattr(estados.xbrl, "descargar_companyfacts", lambda cik: CF)
    ciks = pd.DataFrame({"cik": [1], "desde": [pd.NaT], "hasta": [pd.NaT]})
    return estados.hechos_empresa("EMP0000001", ciks, ACEPTADOS)


def _foto(f: pd.DataFrame, accession: str) -> pd.Series:
    return f.set_index("accession").loc[accession]


def test_la_fecha_es_la_de_presentacion_y_tras_el_cierre_el_dia_siguiente(hechos) -> None:
    f = hechos.drop_duplicates("accession").set_index("accession")
    assert f.loc["a19", "fecha_publicacion"] == D(2020, 2, 21)          # aceptado a las 17:05
    assert f.loc["a20", "fecha_publicacion"] == D(2021, 2, 22)          # un minuto antes del cierre
    assert f.loc["q193", "fecha_publicacion"] == D(2019, 11, 4) and not f.loc["q193", "hora_verificada"]   # sin hora: lunes


def test_una_correccion_es_otra_fila_y_una_repeticion_no(hechos) -> None:
    v = hechos[hechos["concepto"] == "ventas"]
    anual = v[(v["inicio"] == D(2019, 1, 1)) & (v["fin"] == D(2019, 12, 31))]
    assert list(zip(anual["valor"], anual["accession"], strict=True)) == [(100e6, "a19"), (90e6, "a20")]
    assert (v["fin"] == D(2019, 3, 31)).sum() == 1                      # q201 la repite igual


def test_doce_meses_a_mitad_de_ejercicio(hechos) -> None:
    f = estados.fotos_empresa(hechos)
    assert _foto(f, "a19")["ventas"] == 100e6 and _foto(f, "a19")["ventas_anio_antes"] == 80e6
    assert _foto(f, "q201")["ventas"] == pytest.approx(110e6)           # 100 + 30 - 20
    assert _foto(f, "a20")["ventas_anio_antes"] == 90e6                 # ya con la corrección


def test_las_fotos_viejas_no_cambian_con_informes_nuevos(hechos) -> None:
    corte = D(2020, 5, 4)
    antes = estados.fotos_empresa(hechos[hechos["fecha_publicacion"] <= corte])
    todo = estados.fotos_empresa(hechos)
    pd.testing.assert_frame_equal(todo[todo["fecha_publicacion"] <= corte].reset_index(drop=True), antes)


def test_una_media_de_acciones_no_se_resta(hechos) -> None:
    f = _foto(estados.fotos_empresa(hechos), "a19")
    assert f["acciones_diluidas"] == 11e6                               # no 11 - 10
    assert (f["acciones"], f["acciones_tipo"]) == (10.5e6, "portada")


def test_trimestre_por_resta(hechos) -> None:
    v = estados.vista_en(hechos[hechos["fecha_publicacion"] <= D(2020, 3, 1)])
    assert v.trimestre("ventas", D(2019, 12, 31)) == (D(2019, 10, 1), 30e6)
    assert v.trimestre("ventas", D(2019, 3, 31)) == (D(2019, 1, 1), 20e6)


def test_acciones_que_no_cuadran_con_la_media_se_sustituyen() -> None:
    v = estados.Vista()
    v.poner("acciones", None, D(2020, 1, 15), 2e6)                      # solo una de las dos clases
    v.poner("acciones_diluidas", D(2019, 1, 1), D(2019, 12, 31), 10e6)
    f = estados.calcular_foto(v, D(2019, 12, 31))
    assert (f["acciones"], f["acciones_tipo"]) == (10e6, "media_diluida")


def test_acciones_en_otra_escala() -> None:
    assert estados.elegir_acciones(500e6, None, 505.0, 495e6) == (500e6, "portada")
    assert estados.elegir_acciones(None, None, 711.0, 712e6) == (711e6, "media_diluida")        # venía en millones
    assert estados.elegir_acciones(300e6, None, 298.0, None) == (300e6, "portada")              # el primero no tiene anterior
    assert estados.elegir_acciones(None, None, 298.0, None) == (None, None)
    assert estados.elegir_acciones(6e9, None, 6.1e9, 0.88e9) == (6e9, "portada")                # split 7 a 1
    assert estados.elegir_acciones(1.3e9, None, None, 27e6) == (1.3e9, "portada")               # split 50 a 1


def _ventas(filas) -> pd.DataFrame:
    return pd.DataFrame([{"concepto": c, "inicio": None if c == "activo" else D(2020, 1, 1), "fin": D(2020, 12, 31), "valor": x,
                          "form": form, "accession": acc, "presentado": dia, "fecha_publicacion": dia}
                         for c, x, form, acc, dia in filas])


def test_erratas_de_los_informes() -> None:
    d = _ventas([("activo", 500e6, "10-K", "a", D(2021, 2, 1)), ("ventas", 100e6, "10-K", "a", D(2021, 2, 1)),
                 ("activo", 510.0, "10-Q", "b", D(2021, 5, 1)), ("ventas", 100.0, "10-Q", "b", D(2021, 5, 1)),    # en millones
                 ("activo", 520e6, "10-Q", "c", D(2021, 8, 1)), ("ventas", 3e6, "10-Q", "c", D(2021, 8, 1)),      # una filial
                 ("ventas", 70e6, "10-K", "d", D(2022, 2, 1))])                                                   # escisión
    x = estados.sin_erratas(d)
    assert x.loc[x["concepto"] == "ventas", "accession"].tolist() == ["a", "d"] and "b" not in set(x["accession"])


def test_no_se_mezcla_un_ano_con_el_negocio_vendido_y_un_trimestre_sin_el() -> None:
    v, q1 = estados.Vista(), (D(2019, 1, 1), D(2019, 3, 31))
    v.poner("ventas", D(2019, 1, 1), D(2019, 12, 31), 400.0)
    v.poner("ventas", *q1, 100.0)
    v.poner("ventas", D(2020, 1, 1), D(2020, 3, 31), 60.0)
    assert v.doce_meses("ventas", D(2020, 3, 31)) == 360.0
    v.poner("ventas", *q1, 50.0)                                        # ya sin el negocio vendido
    assert v.doce_meses("ventas", D(2020, 3, 31)) is None
    v.poner("ventas", D(2019, 1, 1), D(2019, 12, 31), 200.0)            # y el año, también
    assert v.doce_meses("ventas", D(2020, 3, 31)) == 210.0


def test_anos_de_52_semanas() -> None:
    v = estados.Vista()
    for a, b, x in ((D(2017, 10, 1), D(2018, 9, 29), 260.0), (D(2017, 10, 1), D(2017, 12, 30), 88.0),
                    (D(2018, 9, 30), D(2018, 12, 29), 84.0), (D(2018, 9, 30), D(2019, 9, 28), 255.0),
                    (D(2019, 9, 29), D(2019, 12, 28), 92.0)):
        v.poner("ventas", a, b, x)
    f = estados.calcular_foto(v, D(2019, 12, 28))
    assert (f["ventas"], f["ventas_anio_antes"]) == (263.0, 256.0)


def test_ventas_de_un_banco() -> None:
    v, a, b = estados.Vista(), D(2019, 1, 1), D(2019, 12, 31)
    v.poner("interes_neto", a, b, 60.0)
    v.poner("otros_ingresos", a, b, 40.0)
    assert estados.calcular_foto(v, b)["ventas"] == 100.0


def test_deuda_no_cuenta_dos_veces_y_avisa_si_es_parcial() -> None:
    dia, v = D(2020, 12, 31), estados.Vista()
    v.poner("deuda_largo", None, dia, 100.0)
    assert estados.deuda(v, dia) == (100.0, "parcial")
    v.poner("deuda_vence", None, dia, 10.0)
    v.poner("prestamos_corto", None, dia, 5.0)
    assert estados.deuda(v, dia) == (115.0, "largo_y_corto")
    v.poner("deuda_corto", None, dia, 15.0)                             # ya incluye las dos anteriores
    v.poner("deuda_largo_y_vence", None, dia, 110.0)
    assert estados.deuda(v, dia) == (115.0, "largo_y_corto")


def test_la_deuda_no_se_queda_en_una_partida() -> None:
    dia, v = D(2025, 3, 31), estados.Vista()                            # Ball, 2025: «total», 2 millones
    v.poner("deuda_total", None, dia, 2e6)
    v.poner("deuda_largo", None, dia, 6134e6)
    v.poner("deuda_corto", None, dia, 583e6)
    assert estados.deuda(v, dia) == (6717e6, "largo_y_corto")
    v = estados.Vista()                                                 # Biogen, 2016: el largo plazo era un alquiler
    v.poner("deuda_largo", None, dia, 18e6)
    v.poner("deuda_largo_y_vence", None, dia, 6521e6)
    assert estados.deuda(v, dia) == (6521e6, "largo_y_corto")
    v.poner("deuda_total", None, dia, -1.0)
    assert estados.deuda(v, dia)[0] == 6521e6


@pytest.mark.parametrize(("cifras", "esperado"), [
    ({"deuda_total": 3222, "deuda_largo": 2348, "deuda_vence": 874, "prestamos_corto": 874}, 3222),              # AMD, 2025
    ({"deuda_largo": 2978, "deuda_largo_y_vence": 4233, "prestamos_corto": 1255}, 4233),                         # Marvell, 2025
    ({"deuda_largo": 14759, "deuda_largo_y_vence": 20723}, 14759),              # Netflix, 2019: con los intereses futuros
    ({"deuda_total": 39932, "deuda_largo": 36462, "deuda_vence": 3470, "prestamos_corto": 10479}, 50411),        # Walmart, 2026
    ({"deuda_parte": 2461, "deuda_largo_y_vence": 8740}, 8740),                 # Invitation Homes, 2026: solo los bonos
    ({"deuda_parte": 2000, "deuda_largo_y_vence": 4233, "deuda_vence": 1255, "prestamos_corto": 1255}, 4233),    # inventado
    ({"deuda_largo": 12553, "deuda_vence": -1954, "deuda_largo_y_vence": 14507}, 14507)])                        # Delta, 2010
def test_la_deuda_no_se_cuenta_dos_veces(cifras, esperado) -> None:
    dia, v = D(2025, 3, 31), estados.Vista()
    for c, x in cifras.items():
        v.poner(c, None, dia, float(x))
    assert estados.deuda(v, dia)[0] == esperado


def test_deuda_que_no_cuadra_con_intereses_o_pasivo() -> None:
    def foto(deuda, intereses, pasivo=600e6):
        v, a, b = estados.Vista(), D(2019, 1, 1), D(2019, 12, 31)
        for c, x in (("deuda_total", deuda), ("activo", 1000e6), ("pasivo", pasivo)):
            v.poner(c, None, b, x)
        v.poner("intereses", a, b, intereses)
        return (f := estados.calcular_foto(v, b))["deuda"], f["deuda_tipo"]
    assert foto(300e6, 15e6) == (300e6, "total")
    assert foto(12e6, 50e6) == (None, "no_cuadra")                      # Prologis, 2012; Ford, 2020
    assert foto(100e6, 14e6)[1] == "total" and foto(100e6, 16e6)[1] == "no_cuadra"      # el límite, 15 %
    assert foto(700e6, 15e6) == (None, "no_cuadra")                     # más deuda que pasivo
    assert foto(1e6, 0.4e6) == (1e6, "total")                           # intereses de nada: no dicen nada


def test_acciones_tras_una_fusion_o_una_media_erronea() -> None:
    assert estados.elegir_acciones(2.43e9, None, 0.6e9, 0.5e9) == (2.43e9, "portada")           # Warner Bros. Discovery, 2022
    assert estados.elegir_acciones(920e6, None, 40e6, 919e6) == (920e6, "portada")              # Fifth Third, 2011


@pytest.mark.parametrize("previo", [135.1e6, None])
def test_portada_y_media_que_se_contradicen_no_dan_numero(previo) -> None:                      # AIG, 25-02-2011
    assert estados.elegir_acciones(1795.5e6, None, 136.6e6, previo) == (None, "contradictorio")
    assert estados.elegir_acciones(500e6, None, 136.6e6, previo) == (500e6, "portada")          # menos de cinco veces: con aviso


def _cf(**etiquetas) -> dict:
    a, b = "2020-01-01", "2020-12-31"
    unidades = {"EarningsPerShareDiluted": "USD/shares", "WeightedAverageNumberOfDilutedSharesOutstanding": "shares"}
    return {"facts": {"us-gaap": {t: {"units": {unidades.get(t, "USD"): [_hecho(a, b, x, "10-K", "k", "2021-02-26")]}}
                                  for t, x in etiquetas.items()}}}


def _elegidos(cf, *a) -> pd.DataFrame:
    """Lo elegido, sin las cifras de las demás etiquetas («ventas:SalesRevenueNet»), que solo se guardan para los doce meses."""
    d = estados.elegir_hechos(cf, *a)
    return d[~d["concepto"].str.contains(":")]


@pytest.mark.parametrize(("comun", "total", "bpa", "esperado"), [
    (2716e6, 7558e6, 16.96, 7558e6),                                    # PNC, 2020: sin la participación vendida en BlackRock
    (80e6, 586e6, 0.19, 80e6),                                          # Interactive Brokers: casi todo es de minoritarios
    (80e6, 586e6, None, 80e6)])
def test_beneficio_de_los_accionistas_segun_el_bpa(comun, total, bpa, esperado) -> None:
    x = {"NetIncomeLossAvailableToCommonStockholdersBasic": comun, "ProfitLoss": total,
         "WeightedAverageNumberOfDilutedSharesOutstanding": 427e6}
    d = estados.elegir_hechos(_cf(**x, **({} if bpa is None else {"EarningsPerShareDiluted": bpa})))
    assert d.loc[d["concepto"] == "beneficio_neto", "valor"].tolist() == [esperado]


def _anio(v, concepto, valores, anio=2019, acumulados=True) -> None:
    """Cuatro trimestres; con ``acumulados``, el cuarto solo sale del año entero."""
    limites = [(D(anio, m, 1), D(anio, m + 2, 30 if m + 2 in (6, 9) else 31)) for m in (1, 4, 7, 10)]
    for (a, b), x in zip(limites[:3] if acumulados else limites, valores, strict=False):
        v.poner(concepto, a, b, float(x))
    v.poner(concepto, limites[0][0], limites[2][1], float(sum(valores[:3])))
    v.poner(concepto, limites[0][0], limites[3][1], float(sum(valores)))


def test_trimestres_de_un_banco_suman_las_dos_partes() -> None:         # Fifth Third: «ventas» era una partida de 22 M
    v, fin = estados.Vista(), D(2019, 12, 31)
    _anio(v, "ventas", (5, 5, 5, 5))
    _anio(v, "interes_neto", (60, 61, 62, 63))
    _anio(v, "otros_ingresos", (40, 41, 42, 43))
    _anio(v, "beneficio_neto", (10, 11, 12, 13))
    q, vacias = estados.trimestres(v, fin, 4)
    assert [t["ventas"] for t in q] == [106, 104, 102, 100] and [t["beneficio_neto"] for t in q] == [13, 12, 11, 10] and not vacias
    assert sum(t["ventas"] for t in q) == estados.calcular_foto(v, fin)["ventas"]


def test_un_trimestre_con_la_cifra_del_ano_se_saca_por_resta() -> None:                         # Oracle, 2022
    v, fin = estados.Vista(), D(2019, 12, 31)
    _anio(v, "ventas", (97, 104, 105, 118))
    v.poner("ventas", D(2019, 10, 1), fin, 424.0)
    q, vacias = estados.trimestres(v, fin, 2)                           # se comprueban los cuatro aunque se pidan dos
    assert [t["ventas"] for t in q] == [118, 105] and not vacias


def test_trimestres_que_no_suman_el_ano_se_vacian() -> None:            # Murphy, 2014: el año, ya sin el negocio separado
    v, fin = estados.Vista(), D(2019, 12, 31)
    _anio(v, "ventas", (100, 100, 100, 100), acumulados=False)
    _anio(v, "beneficio_neto", (10, 11, 12, 13))
    v.poner("ventas", D(2019, 1, 1), fin, 416.0)                        # un 4 %: redondeos y reclasificaciones
    q, vacias = estados.trimestres(v, fin, 4)
    assert [t["ventas"] for t in q] == [100] * 4 and not vacias
    v.poner("ventas", D(2019, 1, 1), fin, 428.0)                        # un 7 % ya no
    assert estados.trimestres(v, fin, 4)[1] == {"ventas"}
    v.poner("ventas", D(2019, 1, 1), fin, 200.0)
    q, vacias = estados.trimestres(v, fin, 4)
    assert vacias == {"ventas"} and [t["ventas"] for t in q] == [None] * 4 and q[0]["beneficio_neto"] == 13


def test_trimestres_por_resta_sin_doce_meses_con_que_comparar() -> None:                        # ConocoPhillips, 2012
    v, fin = estados.Vista(), D(2019, 9, 30)
    for c in ("ventas", "beneficio_neto"):
        v.poner(c, D(2018, 1, 1), D(2018, 9, 30), 180.0)
        v.poner(c, D(2018, 1, 1), D(2018, 12, 31), 240.0)
        v.poner(c, D(2018, 1, 1), D(2018, 9, 30), 50.0)                 # ya sin el negocio que se separó: 190 por resta
        v.poner(c, D(2019, 1, 1), fin, 45.0)
        for a, b in ((D(2019, 1, 1), D(2019, 3, 31)), (D(2019, 4, 1), D(2019, 6, 30)), (D(2019, 7, 1), fin)):
            v.poner(c, a, b, 15.0)
    q, vacias = estados.trimestres(v, fin, 4)
    assert [t["ventas"] for t in q] == [15, 15, 15, None] == [t["beneficio_neto"] for t in q] and vacias == {"ventas", "beneficio_neto"}
    v.poner("ventas", D(2019, 7, 1), fin, -3.0)
    assert estados.trimestres(v, fin, 4)[0][0]["ventas"] is None        # unas ventas negativas no son un trimestre


def test_trimestres_de_un_banco_que_solo_cuadran_con_las_ventas() -> None:                      # State Street, 2020
    v, fin = estados.Vista(), D(2019, 12, 31)
    _anio(v, "ventas", (100, 101, 102, 97))
    _anio(v, "interes_neto", (60, 60, 60, 60))
    _anio(v, "otros_ingresos", (40, 41, 42, 37), acumulados=False)
    v.poner("otros_ingresos", D(2019, 1, 1), D(2019, 3, 31), 440.0)
    q, vacias = estados.trimestres(v, fin, 4)
    assert [t["ventas"] for t in q] == [97, 102, 101, 100] and not vacias
    v.poner("otros_ingresos", D(2019, 1, 1), D(2019, 3, 31), 1.0)       # al año le faltan 39, que la resta mete en el cuarto
    v.poner("otros_ingresos", D(2019, 10, 1), fin, 76.0)
    assert [t["ventas"] for t in estados.trimestres(v, fin, 4)[0]] == [97, 102, 101, 100]


def test_ventas_del_ano_anterior_de_un_banco_que_no_daba_las_dos_partes() -> None:
    v = estados.Vista()
    _anio(v, "ventas", (5, 5, 5, 5), 2018)                              # sin las dos partes: puede ser una partida
    for c, x in (("interes_neto", 60), ("otros_ingresos", 40)):
        _anio(v, c, (x,) * 4)
    assert estados.calcular_foto(v, D(2019, 12, 31))["ventas_anio_antes"] is None
    for c, x in (("interes_neto", 50), ("otros_ingresos", 30)):
        _anio(v, c, (x,) * 4, 2018)
    assert estados.calcular_foto(v, D(2019, 12, 31))["ventas_anio_antes"] == 320


_PPE, _PROD = "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"
_OTRO, _POZOS, _DDA = ("PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireOilAndGasPropertyAndEquipment",
                       "DepreciationDepletionAndAmortization")


@pytest.mark.parametrize(("cifras", "esperado"), [
    ({_PPE: 45.0, "PaymentsForConstructionInProcess": 1883.0}, 1883),                           # American Electric Power, 2014
    ({_PROD: 35.0, "PaymentsForCapitalImprovements": 4441.0}, 4441),                            # Entergy, 2023
    ({_OTRO: 479.0, _POZOS: 6115.0}, 6594), ({_PPE: 5.0, _POZOS: 1149.0}, 1149),                # EOG, 2025; Range, 2018
    ({_PPE: 225.0, _PROD: 1290.0, _DDA: 700.0}, 225), ({_PPE: 225.0, _PROD: 1290.0}, 225),      # SBA: compras de torres
    ({_PPE: 93.0, _PROD: 1339.0, _DDA: 1245.0}, 1339), ({_PPE: 87.0, _PROD: 1663.0, _DDA: 827.0}, 87),      # United Rentals; Ventas
    ({_PPE: 0.0, _PROD: 2570.0}, 2570), ({_PPE: 284.0, _OTRO: 425.0, _DDA: 525.0}, 284),        # Xcel; Salesforce
    ({_PPE: -1447.0}, 1447)])                                                                   # CSX, 2010
def test_inversion_entre_varias_etiquetas(cifras, esperado) -> None:
    d = _elegidos(_cf(**cifras))
    assert d.loc[d["concepto"] == "inversion", "valor"].tolist() == [esperado]
    amplia = d.loc[d["concepto"] == "inversion_amplia", "valor"].tolist()
    assert amplia == ([cifras[_PROD]] if _PROD in cifras and esperado == cifras.get(_PPE) else [])


_CAMPOS, _PERFORA, _EQUIPO = ("PaymentsToAcquireOilAndGasProperty", "PaymentsToExploreAndDevelopOilAndGasProperties",
                               "PaymentsToAcquireOilAndGasEquipment")


@pytest.mark.parametrize(("cifras", "inversion", "amplia"), [
    ({_CAMPOS: 8920.0, _PERFORA: 2867.0, _DDA: 2850.0}, [2867], []),                            # Diamondback, 2024: compra de Endeavor
    ({_CAMPOS: 1401.0, _EQUIPO: 1399.0, _PROD: 2800.0, _DDA: 900.0}, [1399], []),               # QEP, 2012: la suma de las dos
    ({_CAMPOS: 100.0, _PERFORA: 4028.0, _PROD: 9000.0}, [9000], []),                            # Chevron: es toda la inversión
    ({_CAMPOS: 102.0, _PERFORA: 10.0, _DDA: 26.0}, [], [112]),                                  # Diamondback, 2012: no se sabe cuál es cuál
    ({_CAMPOS: 1860.0, _PERFORA: 108.0, _DDA: 59.0}, [108], []),                                # Diamondback, 2017: una compra grande
    ({_CAMPOS: 102.0, _PERFORA: 25.0, _DDA: 26.0}, [25], []), ({_CAMPOS: 3326.0}, [3326], []),  # Apache, 2009: solo da esa
    ({_PPE: 7447.0, _PROD: 2043.0, _CAMPOS: 5298.0}, [2043], []),                               # Southwestern, 2014: con la compra dentro
    ({_PROD: 645.0, _CAMPOS: 1226.0}, [645], []), ({_PROD: 136.0, _CAMPOS: 2365.0}, [2365], []),  # Murphy, 2019, y Pioneer, 2017
    ({_PPE: 2100.0, _PROD: 2043.0, _CAMPOS: 100.0}, [2100], [2043])])
def test_la_compra_de_yacimientos_no_es_inversion(cifras, inversion, amplia) -> None:
    d = _elegidos(_cf(**cifras))
    assert d.loc[d["concepto"] == "inversion", "valor"].tolist() == inversion
    assert d.loc[d["concepto"] == "inversion_amplia", "valor"].tolist() == amplia


def test_una_inversion_neta_algo_negativa_vale() -> None:               # American, primer semestre de 2021: -118 M
    h = {"form": "10-Q", "accn": "a", "filed": "2021-07-22"}

    def caso(x):
        y = [{**h, "start": f"{a}-01-01", "end": f"{a}-06-30", "val": v} for a, v in ((2020, 1233.0), (2021, x))]
        return _elegidos({"facts": {"us-gaap": {_PROD: {"units": {"USD": y}}}}})["valor"].tolist()
    assert sorted(caso(-118.0)) == [-118, 1233] and caso(-300.0) == [1233]


def test_las_demas_etiquetas_se_guardan_aparte() -> None:
    d = estados.elegir_hechos(_cf(Revenues=100.0, SalesRevenueNet=90.0)).set_index("concepto")["valor"]
    assert d.to_dict() == {"ventas": 100, "ventas:SalesRevenueNet": 90}


# --- Doce meses con una sola etiqueta -----------------------------------------------------------
def _anio_y_medio(concepto, anual, previo, actual, otras=()) -> estados.Vista:
    """Cada cifra es ``(etiqueta, valor)``: el año 2020, su primer semestre y el de 2021. ``otras``: ``(etiqueta, inicio, fin, valor)``."""
    v = estados.Vista()
    for e, a, b, x in otras:
        v.poner(concepto, a, b, x, e)
    for (e, x), a, b in ((previo, D(2020, 1, 1), D(2020, 6, 30)), (anual, D(2020, 1, 1), D(2020, 12, 31)),
                         (actual, D(2021, 1, 1), D(2021, 6, 30))):
        v.poner(concepto, a, b, x, e)
    return v


S19 = D(2019, 1, 1), D(2019, 6, 30)


@pytest.mark.parametrize(("concepto", "anual", "previo", "actual", "otras", "esperado"), [
    ("inversion", ("A", 200.0), ("A", 90.0), ("A", 110.0), (), 220),
    ("inversion", ("A", 1684.0), ("B", 41.0), ("B", 52.0), (), None),                           # United Rentals, 2014
    ("inversion", ("A", 200.0), ("B", 100.0), ("B", 110.0), (), 210),                           # el resto del año va al mismo ritmo
    ("inversion", ("A", 200.0), ("B", 100.0), ("B", 110.0), (("A", *S19, 50.0), ("B", *S19, 80.0)), None),      # no miden lo mismo
    ("inversion", ("A", 200.0), ("B", 20.0), ("B", 25.0), (("A", *S19, 80.0), ("B", *S19, 80.0)), 205),         # sí: dieron lo mismo
    ("inversion", ("A", 200.0), ("A", 90.0), ("B", 110.0), (), None),
    ("ventas", ("ElectricUtilityRevenue", 8942.0), ("Revenues", 5300.0), ("Revenues", 5700.0),
     (("ElectricUtilityRevenue", *S19, 3900.0), ("Revenues", *S19, 5100.0)), None),                            # Entergy, 2014
    ("ventas", ("SalesRevenueNet", 31657.0), ("Revenues", 15495.0), ("Revenues", 16668.0), (), 32830),          # 3M, 2018
    ("ventas", ("Revenues", 200.0), ("Revenues", 100.0), ("ElectricUtilityRevenue", 90.0), (), None),
    ("ventas", ("Revenues", 194579.0), ("Revenues", 194579.0), ("Revenues", 125077.0), (), None),               # CVS, 2019: año repetido
    ("ventas", ("Revenues", 2209.0), ("Revenues", 2208.0), ("Revenues", 93.0), (), 94),                         # Royal Caribbean, 2021
    ("beneficio_neto", ("A", 619.0), ("B", 130.0), ("B", 127.0), (("A", *S19, 300.0), ("B", *S19, 100.0)), None)])
def test_doce_meses_sin_mezclar_etiquetas(concepto, anual, previo, actual, otras, esperado) -> None:
    v, fin = _anio_y_medio(concepto, anual, previo, actual, otras), D(2021, 6, 30)
    assert v.doce_meses(concepto, fin) == esperado
    assert ((concepto, fin) in v.mezclas) is (esperado is None)


@pytest.mark.parametrize(("previo_a", "esperado"), [(95.0, 205), (10.0, None)])        # con 10, el resto del año no casa (GE, 2016)
def test_doce_meses_con_la_etiqueta_que_esta_en_los_tres(previo_a, esperado) -> None:
    v = _anio_y_medio("ventas", ("Revenues", 200.0), ("ElectricUtilityRevenue", 60.0), ("Revenues", 100.0))
    v.poner("ventas:Revenues", D(2020, 1, 1), D(2020, 6, 30), previo_a)
    assert v.doce_meses("ventas", D(2021, 6, 30)) == esperado


@pytest.mark.parametrize(("nueva", "esperado"), [("SalesRevenueNet", None), ("ElectricUtilityRevenue", 14985 + 6175 - 4654)])
def test_unas_ventas_rehechas_con_etiqueta_nueva(nueva, esperado) -> None:                      # Jacobs, mayo de 2019: sin el negocio vendido
    v = _anio_y_medio("ventas", (nueva, 14985.0), ("Revenues", 7000.0), (nueva, 6175.0))
    v.poner("ventas", D(2020, 1, 1), D(2020, 6, 30), 4654.0, nueva)
    assert v.doce_meses("ventas", D(2021, 6, 30)) == esperado


def test_un_trimestre_rehecho_se_nota_aunque_se_eligiera_otra_etiqueta() -> None:              # MetLife, mayo de 2023
    v = _anio_y_medio("beneficio_neto", ("A", 2539.0), ("B", 677.0), ("A", 80.0))
    v.poner("beneficio_neto:A", D(2020, 1, 1), D(2020, 6, 30), 672.0)
    v.poner("beneficio_neto", D(2020, 1, 1), D(2020, 6, 30), 1634.0, "A")
    assert v.doce_meses("beneficio_neto", D(2021, 6, 30)) is None
    v.poner("beneficio_neto", D(2020, 1, 1), D(2020, 6, 30), 677.0, "B")             # y si vuelve a la de antes, vale (Xylem, 2023)
    v.poner("beneficio_neto", D(2020, 1, 1), D(2020, 6, 30), 677.0, "A")
    assert v.doce_meses("beneficio_neto", D(2021, 6, 30)) == 2539 + 80 - 677


def test_beneficio_de_los_accionistas_aunque_el_ano_se_repita_con_minoritarios() -> None:       # Erie, noviembre de 2012
    v = _anio_y_medio("beneficio_neto", ("NetIncomeLoss", 169.0), ("NetIncomeLoss", 143.0), ("NetIncomeLoss", 130.0))
    v.poner("beneficio_neto", D(2020, 1, 1), D(2020, 12, 31), 268.0, "ProfitLoss")
    for a, b, x in (((2020, 1, 1), (2020, 6, 30), -13.0), ((2021, 1, 1), (2021, 6, 30), 500.0)):
        v.poner("beneficio_neto:ProfitLoss", D(*a), D(*b), x)
    assert v.doce_meses("beneficio_neto", D(2021, 6, 30)) == 169 + 130 - 143
    v.poner("beneficio_neto:ProfitLoss", D(2021, 1, 1), D(2021, 6, 30), 130.5)      # hoy dan lo mismo: el año se rehizo (Brighthouse, 2023)
    v.datos["beneficio_neto:ProfitLoss"][D(2020, 6, 30)].clear()
    assert v.doce_meses("beneficio_neto", D(2021, 6, 30)) is None


@pytest.mark.parametrize(("escala", "corregido", "esperado"), [
    (1.0, 124.0, 108 + 245 + 53 - 50 + 108 - 124), (1.0, 110.0, None), (0.01, 110.0, 111)])     # Elevance, julio de 2014; con poco peso, vale
def test_sin_los_intangibles_no_hay_amortizacion(escala, corregido, esperado) -> None:
    v = estados.Vista()
    for c, anio, previo, actual in (("depreciacion", 108.0, 50.0, 53.0), ("amortizacion_intangibles", *(escala * x for x in (245.0, 124.0, 108.0)))):
        for a, b, x in (((2020, 1, 1), (2020, 12, 31), anio), ((2020, 1, 1), (2020, 6, 30), previo), ((2021, 1, 1), (2021, 6, 30), actual)):
            v.poner(c, D(*a), D(*b), x, c)
    v.poner("amortizacion_intangibles", D(2020, 1, 1), D(2020, 6, 30), escala * corregido, "amortizacion_intangibles")
    f = estados.calcular_foto(v, D(2021, 6, 30))
    assert f["amortizacion"] == esperado
    assert ("amortizacion" in f["mezclas"]) is (esperado is None)


def test_un_ano_de_ventas_con_una_partida_no_vale() -> None:            # Entergy, 10-K de 2013
    v, fin = estados.Vista(), D(2013, 12, 31)
    v.poner("ventas", D(2012, 1, 1), D(2012, 12, 31), 10302.0, "Revenues")
    v.poner("ventas", D(2013, 1, 1), fin, 8942.0, "ElectricUtilityRevenue")
    assert v.doce_meses("ventas", fin) == 8942                          # sin nada que lo desmienta
    v.poner("ventas", D(2012, 1, 1), D(2012, 12, 31), 7871.0, "ElectricUtilityRevenue")
    assert v.doce_meses("ventas", fin) is None and ("ventas", fin) in v.mezclas


def test_dos_inicios_casi_iguales_son_el_mismo_periodo() -> None:       # Regions, 10-K de 2011
    v, fin = estados.Vista(), D(2010, 12, 31)
    v.poner("ventas", D(2010, 1, 1), fin, 6963.0, "x")
    v.poner("ventas", D(2009, 12, 31), fin, 5878.0, "x")
    assert v.datos["ventas"][fin] == {D(2009, 12, 31): 5878.0} and v.doce_meses("ventas", fin) == 5878
    v.poner("ventas", D(2010, 1, 20), fin, 1.0, "x")
    assert len(v.datos["ventas"][fin]) == 2                             # otro periodo


def test_un_trimestre_no_se_saca_restando_etiquetas_distintas() -> None:
    def trimestre(e):
        v = estados.Vista()
        v.poner("ventas", *S19, 39.0, "ElectricUtilityRevenue")
        v.poner("ventas", *S19, 51.0, "Revenues")
        v.poner("ventas", D(2020, 1, 1), D(2020, 9, 30), 70.0, e)
        v.poner("ventas", D(2020, 1, 1), D(2020, 12, 31), 80.0, "ElectricUtilityRevenue")
        return v.trimestre("ventas", D(2020, 12, 31))
    assert trimestre("ElectricUtilityRevenue") == (D(2020, 10, 1), 10) and trimestre("Revenues") is None


@pytest.mark.parametrize(("partes", "esperado"), [((60.0, 101.0), None), ((200.0, 130.0), 330)])
def test_amortizacion_por_partes_que_se_queda_corta(partes, esperado) -> None:                  # McGraw-Hill, 2012: 161 M de 378
    v = _anio_y_medio("amortizacion", ("A", 378.0), ("B", 60.0), ("B", 60.0))
    for c, x in zip(("depreciacion", "amortizacion_intangibles"), partes, strict=True):
        v.poner(c, D(2020, 7, 1), D(2021, 6, 30), x, "x")
    f = estados.calcular_foto(v, D(2021, 6, 30))
    assert f["amortizacion"] == esperado and ("amortizacion" in f["mezclas"]) is (esperado is None)


@pytest.mark.parametrize(("cifras", "esperado"), [
    ({"InterestExpense": 1.3, "InterestExpenseDebt": -457.0}, [457]),                           # Equity Residential, 2014
    ({"InterestExpense": 138.0, "InterestExpenseDebt": 165.0}, [138]), ({"InterestExpense": 0.0}, [0]),
    ({"InterestExpenseDebt": 0.0, "InterestAndDebtExpense": 85.0}, [85])])                      # VF, 2015
def test_intereses_que_son_solo_una_partida(cifras, esperado) -> None:
    assert _elegidos(_cf(**cifras))["valor"].tolist() == esperado


def test_un_informe_que_mezcla_signos_pierde_los_negativos() -> None:   # KKR, 2024: es un neto de otra cosa
    h = {"form": "10-Q", "accn": "a", "filed": "2024-08-09"}
    x = [{**h, "start": f"{a}-01-01", "end": f"{a}-06-30", "val": y} for a, y in ((2023, 37.0), (2024, -41.0))]
    assert estados.elegir_hechos({"facts": {"us-gaap": {_DDA: {"units": {"USD": x}}}}})["valor"].tolist() == [37]


def test_los_alquileres_no_son_las_ventas_del_ano_anterior() -> None:   # Yum, 2019
    h = {"form": "10-K", "accn": "a", "filed": "2019-02-21"}
    x = {t: {"units": {"USD": [{**h, "start": f"{a}-01-01", "end": f"{a}-12-31", "val": y}]}}
         for t, a, y in ((estados.ALQUILERES, 2017, 86.0), ("Revenues", 2018, 5688.0))}
    assert estados.elegir_hechos({"facts": {"us-gaap": x}})["valor"].tolist() == [5688]
    assert estados.elegir_hechos(_cf(**{estados.ALQUILERES: 86.0}))["valor"].tolist() == [86]


def _trozo(a, b, x, form, dia, acc, concepto="ventas"):
    return concepto, a, b, float(x), form, acc, dia


@pytest.mark.parametrize(("nueve", "extra", "inicio"), [
    (16217, (), D(2025, 1, 4)), (30000, (), D(2025, 10, 4)),            # L3Harris, 2026; un trimestre normal no pasa de los nueve meses
    (16217, ((D(2025, 1, 4), D(2026, 1, 2), 21865),), D(2025, 10, 4))])                         # Prudential, 2012: el año sí viene
def test_el_ano_con_fechas_de_trimestre(nueve, extra, inicio) -> None:
    dia, fin = D(2026, 2, 12), D(2026, 1, 2)
    filas = [_trozo(D(2025, 1, 4), D(2025, 10, 3), nueve, "10-Q", D(2025, 10, 30), "q"),
             _trozo(D(2025, 10, 4), fin, 21865, "10-K", dia, "k"), *(_trozo(*e, "10-K", dia, "k") for e in extra)]
    d = pd.DataFrame(filas, columns=["concepto", "inicio", "fin", "valor", "form", "accession", "presentado"])
    x = estados.sin_erratas(d.assign(fecha_publicacion=d["presentado"]))
    assert x["inicio"].tolist()[1] == inicio and (d["inicio"][1:2] == D(2025, 10, 4)).all()


@pytest.mark.parametrize(("ultimo", "esperado"), [(5390, 4620), (28000, 28626)])
def test_el_ano_anterior_tras_una_escision(ultimo, esperado) -> None:   # Murphy, 2013
    a12, a13 = (D(2012, 1, 1), D(2012, 12, 31)), (D(2013, 1, 1), D(2013, 12, 31))
    filas = [_trozo(*a12, 28626, "10-K", D(2013, 2, 28), "a"), _trozo(*a12, 4620, "10-K", D(2014, 2, 28), "b"),
             _trozo(*a13, ultimo, "10-K", D(2014, 2, 28), "b")]
    d = pd.DataFrame(filas, columns=["concepto", "inicio", "fin", "valor", "form", "accession", "presentado"])
    x = estados.sin_erratas(d.assign(fecha_publicacion=d["presentado"]))
    assert x.loc[x["fin"] == a12[1], "valor"].tolist()[-1] == esperado


def test_las_ventas_de_una_empresa_comprada_no_son_las_del_ano() -> None:                       # Emerson, 2023
    filas = [_trozo(D(2022, 10, 1), D(2022, 12, 31), 3373, "10-Q", D(2023, 2, 9), "a"),
             _trozo(D(2022, 1, 1), D(2022, 12, 31), 1660, "10-Q", D(2023, 8, 3), "b"),
             _trozo(D(2022, 10, 1), D(2023, 6, 30), 11075, "10-Q", D(2023, 8, 3), "b")]
    d = pd.DataFrame(filas, columns=["concepto", "inicio", "fin", "valor", "form", "accession", "presentado"])
    assert estados.sin_erratas(d.assign(fecha_publicacion=d["presentado"]))["valor"].tolist() == [3373, 11075]


def test_un_ano_menor_que_sus_trimestres_no_da_doce_meses() -> None:    # United Rentals, 2017: dos etiquetas distintas
    v = estados.Vista()
    for a, b, x in ((D(2018, 1, 1), D(2018, 12, 31), 93), (D(2018, 1, 1), D(2018, 6, 30), 764), (D(2019, 1, 1), D(2019, 6, 30), 968)):
        for c in ("inversion", "beneficio_neto"):
            v.poner(c, a, b, float(x))
    assert v.doce_meses("inversion", D(2019, 6, 30)) is None and v.doce_meses("beneficio_neto", D(2019, 6, 30)) == 297


def _revisar(anteriores=(), **cambios):
    f = {"fin_periodo": D(2019, 12, 31), "ventas": 100.0, "ventas_anio_antes": 95.0, "inversion": 10.0, "activo": 200.0,
         "amortizacion": 20.0, "inversion_minima": 15.0, "ebitda": 40.0, "ebitda_tipo": "operativo", "beneficio_bruto": 50.0,
         "beneficio_operativo": 20.0, "patrimonio": 80.0, "pasivo": 120.0, "caja": 5.0, "mezclas": [], "inversion_amplia": None} | cambios
    f = {c: x * 1e6 if isinstance(x, float) else x for c, x in f.items()}               # en millones
    antes = [{"fin_periodo": D(2018, 12, 31), "ventas": x * 1e6} for x in anteriores]
    x = estados.revisar(f, antes)
    assert "inversion_minima" not in x and all(x[c] is None for c in (x["no_cuadra"] or "").split(",") if c)
    return x["no_cuadra"]


@pytest.mark.parametrize(("anteriores", "cambios", "esperado"), [
    ((95.0,), {}, None), ((), {"inversion": -1.0, "inversion_minima": None}, "inversion"),
    ((), {"inversion": 1.7}, "inversion"), ((), {"inversion": 1.9}, None),                      # el límite, 12 %
    ((), {"inversion": 0.1, "inversion_minima": None}, None),
    ((), {"amortizacion": -1.0}, "amortizacion,ebitda"),
    ((90.0,), {"ventas_anio_antes": 10.0}, "ventas_anio_antes"),        # entonces se publicaron 90
    ((12.0,), {"ventas_anio_antes": 10.0}, None),                       # el salto es de verdad
    ((100.0,), {"ventas_anio_antes": 70.0}, None),                      # una corrección normal
    ((), {"ventas_anio_antes": 10.0}, "ventas_anio_antes"), ((), {"ventas_anio_antes": 40.0}, None),
    ((), {"beneficio_operativo": 101.0}, None), ((), {"beneficio_operativo": 103.0}, "beneficio_operativo"),
    ((), {"beneficio_bruto": 103.0}, "beneficio_bruto"), ((), {"patrimonio": 210.0}, "patrimonio"),
    ((), {"beneficio_bruto": 103.0, "patrimonio": 210.0}, "beneficio_bruto,patrimonio"),
    ((), {"mezclas": ["flujo_operativo", "impuestos"], "flujo_operativo": None}, "flujo_operativo"),            # lo vaciado antes también
    ((), {"inversion": None, "inversion_amplia": 9.0}, "inversion"),
    # Una matriz que aún no ha cerrado la fusión presenta un balance casi vacío (Smurfit Westrock, 2024)
    ((), {"activo": 0.026762, "pasivo": 0.0123, "patrimonio": 0.014462, "caja": 0.026762}, "activo,pasivo,patrimonio,caja"),
    ((), {"activo": 0.0, "pasivo": 0.0, "patrimonio": 0.0, "caja": None}, "activo,pasivo,patrimonio"),
    ((), {"activo": 49.9, "patrimonio": 40.0}, "activo,pasivo,patrimonio,caja"), ((), {"activo": 50.0, "patrimonio": 40.0}, None),
    ((), {"activo": None}, None)])
def test_control_general_de_coherencia(anteriores, cambios, esperado) -> None:
    assert _revisar(anteriores, **cambios) == esperado


def test_sin_amortizacion_creible_no_hay_ebitda() -> None:
    f = estados.revisar({"fin_periodo": D(2019, 12, 31), "inversion_minima": None, "mezclas": [], "inversion_amplia": None, "amortizacion": -5.0, "ebitda": 3.0, "ebitda_tipo": "x",
                         **dict.fromkeys(("ventas", "ventas_anio_antes", "inversion", "activo", "beneficio_bruto", "beneficio_operativo",
                                          "patrimonio"))}, [])
    assert f["ebitda"] is None and f["ebitda_tipo"] is None


def test_la_foto_y_la_consulta_leen_los_informes_en_el_mismo_orden(monkeypatch) -> None:        # PNC, 04-08-2020
    dia, a, b = pd.Timestamp("2021-02-01"), D(2020, 1, 1), D(2020, 12, 31)
    d = pd.DataFrame([("E", "ventas", a, b, 100.0, "a2"), ("E", "activo", None, b, 5.0, "a1"), ("E", "ventas", a, b, 90.0, "a1")],
                     columns=["id", "concepto", "inicio", "fin", "valor", "accession"])
    d = d.assign(fecha_publicacion=dia, presentado=dia, inicio=pd.to_datetime(d["inicio"]), fin=pd.to_datetime(d["fin"]))
    d = d.astype({"concepto": "category"})
    monkeypatch.setattr(estados, "leer", lambda t: d)
    for x in (d, d.iloc[::-1]):
        monkeypatch.setattr(estados, "leer", lambda t, x=x: x)
        assert estados.vista_en(estados.hechos_en("E", dia)).anual("ventas", b) == 100


def test_trimestres_en_miles_en_el_informe_anual() -> None:             # Harley-Davidson, 10-K de 2012
    q1, anio = (D(2012, 1, 1), D(2012, 4, 1)), (D(2012, 1, 1), D(2012, 12, 31))
    d = pd.DataFrame([("beneficio_neto", *q1, 172.0e6, "q"), ("beneficio_neto", D(2011, 12, 31), D(2012, 3, 31), 0.172e6, "k"),
                      ("beneficio_neto", D(2012, 10, 1), anio[1], 0.0706e6, "k"), ("beneficio_neto", *anio, 623.9e6, "k"),
                      ("impuestos", *q1, 50e6, "q"), ("impuestos", *q1, 20e6, "k")],
                     columns=["concepto", "inicio", "fin", "valor", "accession"])
    d = d.assign(form="10-K", presentado=[D(2012, 5, 1) if a == "q" else D(2013, 2, 22) for a in d["accession"]])
    x = estados.sin_erratas(d.assign(fecha_publicacion=d["presentado"]))
    assert x["valor"].tolist() == [172.0e6, 50e6, 623.9e6, 20e6]        # el año y otras correcciones, sí


def test_ventas_sin_impuestos_especiales() -> None:                     # Philip Morris, 2018
    x = {"RevenueFromContractWithCustomerIncludingAssessedTax": 79823e6}
    d = estados.elegir_hechos(_cf(**x))
    assert d["valor"].tolist() == [79823e6]                             # si es lo único que da, vale
    d = estados.elegir_hechos(_cf(**x, RevenueFromContractWithCustomerExcludingAssessedTax=29625e6))
    assert d["valor"].tolist() == [29625e6]


_CON, _SIN = "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenueFromContractWithCustomerExcludingAssessedTax"


@pytest.mark.parametrize(("id_", "cifras", "esperado"), [
    ("EMP_MA", {_SIN: 21831e6, "Revenues": 14950e6}, 14950e6),                          # Mastercard, 2018: antes de descuentos
    ("EMP_RSG", {"Revenues": 11892e6, _SIN: 10041e6}, 10041e6),                         # Republic, 2018: con ventas internas
    ("EMP_RSG", {"Revenues": 11355e6, "SalesRevenueNet": 9388e6}, 9388e6),              # Republic, 2016
    ("EMP_TAP", {"Revenues": 11724e6, _SIN: 11724e6, _CON: 9654e6}, 9654e6),            # Molson Coors, 2020: impuestos especiales
    ("EMP_UHS", {"HealthCareOrganizationRevenue": 10508e6, "SalesRevenueNet": 9766e6}, 9766e6),
    ("EMP_MA", {_SIN: 25098e6}, 25098e6),                                               # desde 2023, la única que da es la neta
    ("otra", {"Revenues": 2090e6, _SIN: 18560e6}, 18560e6)])                            # General Mills: la menor es una partida
def test_ventas_netas_de_descuentos_y_de_ventas_internas(id_, cifras, esperado) -> None:
    ids = {s: i for s, i in pd.read_csv(estados.RUTA_VENTAS)[["simbolo", "id"]].itertuples(index=False)}
    pares = estados.ventas_infladas().get(ids.get(id_.removeprefix("EMP_"), id_), ())
    assert bool(pares) == id_.startswith("EMP_")
    assert _elegidos(_cf(**cifras), pares)["valor"].tolist() == [esperado]


def test_ventas_brutas_sin_su_neta_en_el_mismo_informe_se_vacian() -> None:
    h = {"form": "10-K", "accn": "a", "filed": "2021-02-01"}

    def periodo(anio, x, **o):
        return {**h, "start": f"{anio}-01-01", "end": f"{anio}-12-31", "val": x, **o}
    otro = periodo(2018, 90e6, accn="b", filed="2019-02-01")
    cf = {"facts": {"us-gaap": {_SIN: {"units": {"USD": [periodo(2020, 130e6), periodo(2019, 120e6), otro]}},
                                "Revenues": {"units": {"USD": [periodo(2020, 100e6)]}}}}}
    d = _elegidos(cf, [(_SIN, "Revenues")])
    assert dict(zip(d["fin"], d["valor"], strict=True)) == {D(2018, 12, 31): 90e6, D(2020, 12, 31): 100e6}
    assert len(_elegidos(cf)) == 3


def test_la_lista_de_ventas_lleva_su_prueba() -> None:
    d = pd.read_csv(estados.RUTA_VENTAS)
    validas = set(estados.CONCEPTOS["ventas"][2])
    assert set(d["mala"]) | set(d["buena"]) <= validas and (d["mala"] != d["buena"]).all() and d["motivo"].notna().all()
    assert not d.duplicated(["id", "mala", "buena"]).any() and d["informe"].str.fullmatch(r"\d{10}-\d{2}-\d{6}").all()
    assert (d["valor_mala"] > 1.01 * d["valor_buena"]).all()


def test_los_hechos_de_una_empresa_usan_su_lista(monkeypatch) -> None:
    monkeypatch.setattr(estados.xbrl, "descargar_companyfacts", lambda cik: _cf(**{_SIN: 21831e6, "Revenues": 14950e6}))
    monkeypatch.setattr(estados, "ventas_infladas", lambda: {"X": ((_SIN, "Revenues"),)})
    ciks = pd.DataFrame([{"cik": 1, "desde": pd.NaT, "hasta": pd.NaT}])
    todos = [estados.hechos_empresa(i, ciks, {}) for i in ("X", "Y")]
    assert [d.loc[d["concepto"] == "ventas", "valor"].tolist() for d in todos] == [[14950e6], [21831e6]]


@pytest.mark.parametrize(("cifras", "previa", "esperado"), [
    ({"deuda_largo": 1500, "deuda_largo_y_alquiler": 9638, "deuda_vence": 188}, None, 9826),                     # Halliburton, 2020
    ({"deuda_largo": 9941, "deuda_largo_y_alquiler": 13104, "deuda_corto": 3163}, None, 13104),                  # UPS: ya lo incluye
    ({"deuda_largo": 9941, "deuda_largo_y_alquiler": 11000, "deuda_corto": 3163}, None, 13104),                  # poca diferencia
    ({"deuda_largo": 1000, "deuda_largo_y_alquiler": 2000, "deuda_vence": 100}, None, 2100),                     # el doble: ya es otra
    ({"deuda_largo": 1356, "deuda_largo_y_alquiler": 2193, "deuda_largo_y_vence": 2150, "prestamos_corto": 836}, None, 2192),   # IGT
    ({"deuda_corto": 15241, "deuda_largo": 12152, "deuda_vence": 3089}, None, 15241),                            # Cisco, 2011
    ({"deuda_corto": 0, "deuda_largo": 3346, "deuda_vence": 3346, "deuda_largo_y_vence": 3311}, None, 3346),     # Pitney Bowes, 2014
    ({"deuda_corto": 1363, "deuda_largo_y_vence": 6256, "deuda_vence": 502, "prestamos_corto": 1363}, None, 7619),              # Celgene
    ({"deuda_corto": -636, "deuda_largo": 29103, "deuda_vence": 29739, "prestamos_corto": 291}, None, 29739),    # Kraft, 2010
    ({"deuda_largo_y_vence": -5395, "prestamos_corto": 376}, None, 5771),                                        # SCANA, 2014
    ({"deuda_largo_y_vence": 74, "deuda_pagares": 1962}, None, 1962),                                            # PulteGroup, 2024
    ({"deuda_largo_y_vence": 1500, "deuda_pagares": 1962}, None, 1500), ({"deuda_pagares": 1962}, None, None),
    ({"deuda_largo_y_vence": 988, "deuda_corto": 3146}, None, 4134),            # Adobe, 2019: más a corto que en «toda la deuda»
    ({"deuda_largo_y_vence": 2138, "deuda_corto": 1497}, 3634, 3635),           # Adobe, 2024: solo cuadra la suma
    ({"deuda_largo_y_vence": 2138, "deuda_corto": 1497}, 2200, 2138),
    ({"deuda_largo_y_vence": 2138, "deuda_corto": 1497}, None, 2138),
    ({"deuda_largo_y_vence": 23730, "deuda_corto": 15626, "deuda_vence": 4999}, 35975, 34357),                   # Chevron, 2019
    ({"deuda_largo_y_vence": 23730, "deuda_corto": 15626, "deuda_vence": 4999}, None, 34357),
    ({"deuda_largo": 3642, "deuda_vence": 3642, "deuda_corto": 375}, None, 4017),                                # Pitney Bowes, 2013
    ({"deuda_largo": 1496, "deuda_vence": 1334, "deuda_corto": 2}, None, 2830),                                  # Parker, 2013
    ({"deuda_largo": 496, "deuda_vence": 499}, None, 995),                                                       # Fortinet, 2025
    ({"deuda_parte": 2617, "deuda_garantizada": 2246, "deuda_largo_y_vence": 2246}, None, 4863)])                # Essex, 2015
def test_deuda_a_la_que_le_faltaba_una_parte(cifras, previa, esperado) -> None:
    dia, v = D(2025, 3, 31), estados.Vista()
    for c, x in cifras.items():
        v.poner(c, None, dia, float(x))
    assert estados.deuda(v, dia, previa)[0] == esperado


def test_la_deuda_del_informe_anterior_llega_a_la_foto() -> None:       # Adobe, 2024: solo con ella se sabe que falta el corto plazo
    def caso(*cierres):
        filas = [("deuda_largo_y_vence", None, dia, x, i) for i, (dia, x, _) in enumerate(cierres) if x]
        filas += [("deuda_corto", None, dia, x, i) for i, (dia, _, x) in enumerate(cierres) if x]
        filas += [("activo", None, dia, 30000.0, i) for i, (dia, _, _) in enumerate(cierres)]
        d = pd.DataFrame(filas, columns=["concepto", "inicio", "fin", "valor", "accession"]).astype({"accession": str})
        d = d.assign(id="E", cik=1, etiqueta="x", unidad="USD", form="10-K", hora_verificada=True, aceptado=pd.NaT)
        d["presentado"] = d["fecha_publicacion"] = [x + pd.Timedelta(days=40) for x in d["fin"]]
        return [None if pd.isna(x) else x for x in estados.fotos_empresa(d)["deuda"]]
    antes, hueco, hoy = (D(2023, 12, 1), 3634.0, None), (D(2024, 3, 1), None, None), (D(2024, 5, 31), 2138.0, 1497.0)
    assert caso(hoy) == [2138] and caso(antes, hoy) == [3634, 3635]
    assert caso(antes, hueco, hoy) == [3634, None, 3635]                # un informe sin deuda no borra la última conocida


@pytest.mark.parametrize(("balance", "esperado"), [(59, 100), (61, 61)])
def test_cuando_el_balance_es_solo_una_parte(balance, esperado) -> None:
    dia, v = D(2025, 3, 31), estados.Vista()
    v.poner("deuda_largo", None, dia, float(balance))
    v.poner("deuda_largo_y_vence", None, dia, 100.0)
    assert estados.deuda(v, dia)[0] == esperado


def test_con_dos_informes_el_mismo_dia_vale_el_ultimo() -> None:
    d = _ventas([("ventas", 100e6, "10-K", "a", D(2021, 2, 1)), ("ventas", 90e6, "10-K/A", "b", D(2021, 2, 1))])
    for orden in (d, d.iloc[::-1]):
        assert estados.compactar(orden.assign(etiqueta="x"))["valor"].tolist() == [90e6]


def test_la_misma_cifra_con_otra_etiqueta_se_conserva() -> None:        # sin ella no se sabría que las dos miden lo mismo
    d = _ventas([("ventas", 100e6, "10-K", "a", D(2021, 2, 1)), ("ventas", 100e6, "10-K", "b", D(2022, 2, 1))])
    assert len(estados.compactar(d.assign(etiqueta=["x", "x"]))) == 1 and len(estados.compactar(d.assign(etiqueta=["x", "y"]))) == 2


def test_trimestres_de_16_semanas() -> None:
    v, a = estados.Vista(), D(2022, 1, 30)
    v.poner("ventas", a, D(2022, 5, 21), 44.0)                          # Kroger: 16 semanas
    assert v.trimestre("ventas", D(2022, 5, 21)) == (a, 44.0)
    a = D(2022, 8, 29)                                                  # Costco: el cuarto, por resta, 17 semanas
    v.poner("ventas", a, D(2023, 5, 7), 160.0)
    v.poner("ventas", a, D(2023, 9, 3), 240.0)
    assert v.trimestre("ventas", D(2023, 9, 3)) == (D(2023, 5, 8), 80.0)


def test_un_cierre_posterior_al_informe_se_descarta() -> None:
    cf = {"facts": {"us-gaap": {"Assets": {"units": {"USD": [_hecho(None, "2020-12-31", 1.0, "10-K", "a", "2021-02-22"),
                                                            _hecho(None, "2021-12-31", 2.0, "10-K", "a", "2021-02-22")]}}}}}
    assert estados.elegir_hechos(cf)["fin"].tolist() == [D(2020, 12, 31)]


def test_cada_cik_solo_en_sus_fechas(monkeypatch) -> None:
    def cf(cik):
        return {"facts": {"us-gaap": {"Assets": {"units": {"USD": [
            _hecho(None, "2019-12-31", cik * 100e6, "10-K", f"v{cik}", "2020-02-20"),
            _hecho(None, "2020-12-31", cik * 100e6 + 1e6, "10-K", f"n{cik}", f"2021-02-2{cik}")]}}}}}
    monkeypatch.setattr(estados.xbrl, "descargar_companyfacts", cf)
    T = pd.Timestamp
    ciks = pd.DataFrame({"cik": [1, 2], "desde": [pd.NaT, T("2020-06-01")], "hasta": [T("2020-06-01"), pd.NaT]})
    assert estados.hechos_empresa("EMP0000001", ciks, {})["accession"].tolist() == ["v1", "n2"]


def test_construir_corta_por_fecha_y_deja_a_berkshire_sin_acciones(monkeypatch) -> None:
    monkeypatch.setattr(estados.xbrl, "descargar_companyfacts", lambda cik: CF)
    monkeypatch.setattr(estados.fsds, "cargar", lambda _: pd.DataFrame(
        {"adsh": list(ACEPTADOS), "accepted": list(ACEPTADOS.values()), "sic": 3571}))
    monkeypatch.setattr(estados.identidad_sp500, "leer", lambda: pd.DataFrame(
        {"id": ["EMP0000001", "EMP0000002"], "simbolo": ["AAA", "BRK.B"], "cik": [1, 2], "desde": pd.NaT, "hasta": pd.NaT}))
    h, f = estados.construir("x", D(2020, 6, 1), procesos=1)
    assert h["fecha_publicacion"].max() == f["fecha_publicacion"].max() == D(2020, 5, 4)
    assert f[f["id"] == "EMP0000001"]["acciones"].notna().any() and f[f["id"] == "EMP0000002"]["acciones"].isna().all()


def test_prefijo_de_instancia() -> None:
    assert fsds.prefijo_instancia("aapl-20120929.xml") == "AAPL"
    assert fsds.prefijo_instancia("0001_htm.xml") is None and fsds.prefijo_instancia(None) is None


def test_la_lista_de_cik_es_coherente() -> None:
    d = identidad_sp500.leer()
    assert d["id"].str.match(r"^EMP\d{7}$").all() and d["id"].nunique() > 800
    for _, g in d.dropna(subset=["cik"]).groupby("id"):                 # los CIK sucesivos no se pisan
        g = g.sort_values("desde", na_position="first")
        assert all(a <= b for a, b in zip(g["hasta"].iloc[:-1], g["desde"].iloc[1:], strict=True))


def test_el_contraste_lee_el_informe() -> None:
    tabla = contraste_estados.filas("<table><tr><td>Total&nbsp;revenues</td><td>$</td><td>1,234.5</td><td>1,100</td></tr>"
                                    "<tr><td>Net loss</td><td>(56</td><td>)</td></tr></table>")
    assert contraste_estados.buscar(1234.5e6, tabla, "revenue") == ("ok", "total revenues")
    assert contraste_estados.buscar(-56e6, tabla, "net loss")[0] == "ok"
    assert contraste_estados.buscar(1234.5e6, tabla, "cash")[0] == "otro_rotulo"
    assert contraste_estados.buscar(777e6, tabla, "revenue") == ("no_encontrada", None)


def test_la_foto_pasa_el_control_de_coherencia(hechos) -> None:
    f = hechos[(hechos["accession"] == "a19") & (hechos["concepto"] == "activo")]
    d = pd.concat([hechos, f.assign(concepto="patrimonio", valor=600e6)])                       # el activo son 500
    x = _foto(estados.fotos_empresa(d), "a19")
    assert pd.isna(x["patrimonio"]) and x["no_cuadra"] == "patrimonio"


def test_con_dos_informes_el_mismo_dia_la_foto_es_del_ultimo(hechos) -> None:
    f = hechos[(hechos["accession"] == "a19") & (hechos["concepto"] == "activo")]
    x = estados.fotos_empresa(pd.concat([f.assign(accession="a19b"), hechos]))
    assert "a19b" in set(x["accession"]) and "a19" not in set(x["accession"])
