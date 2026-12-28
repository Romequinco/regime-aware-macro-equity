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
    assert foto(700e6, 15e6) == (None, "no_cuadra")                     # más deuda que pasivo
    assert foto(1e6, 0.4e6) == (1e6, "total")                           # intereses de nada: no dicen nada


def test_acciones_tras_una_fusion_o_una_media_erronea() -> None:
    assert estados.elegir_acciones(2.43e9, None, 0.6e9, 0.5e9) == (2.43e9, "portada")           # Warner Bros. Discovery, 2022
    assert estados.elegir_acciones(920e6, None, 40e6, 919e6) == (920e6, "portada")              # Fifth Third, 2011
    assert estados.elegir_acciones(920e6, None, 40e6, None) == (40e6, "media_diluida")          # sin anterior no hay con qué ver


def _cf(**etiquetas) -> dict:
    a, b = "2020-01-01", "2020-12-31"
    unidades = {"EarningsPerShareDiluted": "USD/shares", "WeightedAverageNumberOfDilutedSharesOutstanding": "shares"}
    return {"facts": {"us-gaap": {t: {"units": {unidades.get(t, "USD"): [_hecho(a, b, x, "10-K", "k", "2021-02-26")]}}
                                  for t, x in etiquetas.items()}}}


@pytest.mark.parametrize(("comun", "total", "bpa", "esperado"), [
    (2716e6, 7558e6, 16.96, 7558e6),                                    # PNC, 2020: sin la participación vendida en BlackRock
    (80e6, 586e6, 0.19, 80e6),                                          # Interactive Brokers: casi todo es de minoritarios
    (80e6, 586e6, None, 80e6)])
def test_beneficio_de_los_accionistas_segun_el_bpa(comun, total, bpa, esperado) -> None:
    x = {"NetIncomeLossAvailableToCommonStockholdersBasic": comun, "ProfitLoss": total,
         "WeightedAverageNumberOfDilutedSharesOutstanding": 427e6}
    d = estados.elegir_hechos(_cf(**x, **({} if bpa is None else {"EarningsPerShareDiluted": bpa})))
    assert d.loc[d["concepto"] == "beneficio_neto", "valor"].tolist() == [esperado]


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
