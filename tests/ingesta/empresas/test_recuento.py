"""Acciones y splits (``recuento``). Los casos llevan las razones reales de la tabla de precios; las acciones, redondeadas."""
from __future__ import annotations

import pandas as pd
import pytest

from ingesta.empresas import recuento as r

T = pd.Timestamp


def _inf(acciones, contadas, presentado, fin, tipo="portada"):
    return {"acciones": acciones, "acciones_tipo": tipo, "fecha_acciones": T(contadas) if tipo == "portada" else pd.NaT,
            "presentado": T(presentado), "fin_periodo": T(fin)}


def _factor(informes, *cambios):
    return r.factor(informes, [(T(d), x, r.clasificar(x)) for d, x in cambios])


@pytest.mark.parametrize(("razon", "clase"), [
    (50.0000028, "split"), (14.999925, "split"), (3.000003, "split"), (1.998064, "split"), (1.499999, "split"),
    (1.2499999, "split"), (0.1, "split"), (1 / 8, "split"),
    (1.499982, "escision"),                                                 # Kraft, 2012: las acciones no cambiaron
    (1.333953, "escision"), (1.0423, "escision"),
    (0.2442, "mezcla"), (0.4725, "mezcla"), (0.3775, "mezcla"), (3.0159, "mezcla"),     # Motorola, DuPont, Willis, ITT
    (1.935825, "mezcla"),                                                   # Under Armour, 2016: reparte una clase nueva
    (1.0, "nada"), (1.01, "nada"), (0.0, "nada"), (float("nan"), "nada")])
def test_clasificar(razon, clase) -> None:
    assert r.clasificar(razon) == clase


def test_split_posterior_al_recuento_se_aplica() -> None:                   # Chipotle, 2024
    i = [_inf(27.5e6, "2024-02-02", "2024-02-08", "2023-12-31"), _inf(27.5e6, "2024-04-19", "2024-04-25", "2024-03-31")]
    assert _factor(i, ("2024-06-26", 50.0000028))[0] == pytest.approx(50)


def test_split_que_la_portada_ya_trae_no_se_cuenta_dos_veces() -> None:     # Sherwin-Williams, 2021
    i = [_inf(89e6, "2021-01-31", "2021-02-19", "2020-12-31"), _inf(265e6, "2021-03-31", "2021-04-28", "2021-03-31")]
    assert _factor(i, ("2021-04-01", 3.000003)) == (1.0, None)
    sin_contar = [i[0], _inf(88.5e6, "2021-03-31", "2021-04-28", "2021-03-31")]
    assert _factor(sin_contar, ("2021-04-01", 3.000003))[0] == pytest.approx(3)


def test_recuento_que_no_cuadra_da_vacio() -> None:
    i = [_inf(100e6, "2021-01-31", "2021-02-19", "2020-12-31"), _inf(170e6, "2021-03-31", "2021-04-28", "2021-03-31")]
    k, motivo = _factor(i, ("2021-04-01", 3.0))
    assert k is None and "no cuadra" in motivo


def test_un_split_ya_visto_entre_los_dos_informes_no_confunde() -> None:
    i = [_inf(50e6, "2020-11-01", "2020-11-05", "2020-09-30"), _inf(100e6, "2021-01-31", "2021-02-05", "2020-12-31")]
    assert _factor(i, ("2020-12-10", 2.0), ("2021-03-01", 2.0))[0] == 2.0


def test_sin_informe_anterior() -> None:
    i = [_inf(10e6, "2021-01-31", "2021-02-10", "2020-12-31")]
    assert _factor(i, ("2021-03-01", 2.0)) == (2.0, None)                   # posterior al informe: no podía contarlo
    assert _factor(i, ("2021-02-05", 2.0))[0] is None                       # entre el recuento y el informe: no se sabe


def test_un_split_poco_despues_del_informe_puede_estar_ya_contado() -> None:
    i = [_inf(100e6, "2021-01-31", "2021-02-05", "2020-12-31"), _inf(200e6, "2021-04-30", "2021-05-05", "2021-03-31")]
    assert _factor(i, ("2021-06-10", 2.0)) == (1.0, None)                   # a 36 días, anunciado: la portada ya lo trae
    assert _factor(i, ("2021-06-25", 2.0)) == (2.0, None)                   # a 51 días no podía saberlo


def test_un_split_el_mismo_dia_del_recuento_ya_esta_contado() -> None:
    i = [_inf(100e6, "2021-01-31", "2021-02-05", "2020-12-31"), _inf(145e6, "2021-04-30", "2021-05-05", "2021-03-31")]
    assert _factor(i, ("2021-04-30", 2.0)) == (1.0, None)


# --- Recuentos dudosos: los casos son reales; el número es el de la portada -----------------------
def _dos(antes, ahora, media, balance=None, media_antes=None, tipo="portada", cambios=()):
    i = [_inf(antes, "2018-08-01", "2018-08-10", "2018-06-30") | {"acciones_diluidas": media_antes or antes, "acciones_balance": None},
         _inf(ahora, "2018-11-01", "2018-11-09", "2018-09-30", tipo) | {"acciones_diluidas": media, "acciones_balance": balance}]
    return r.duda(i, [(T(d), x, r.clasificar(x)) for d, x in cambios])


@pytest.mark.parametrize(("antes", "ahora", "media", "balance"), [
    (88.4e6, 122.9e6, 92.1e6, 88.7e6),                                      # Corpay, 2018
    (67.3e6, 46.2e6, 57.1e6, 67.3e6),                                       # Martin Marietta, 2015
    (854e6, 663e6, 857e6, 855e6),                                           # Exelon, 2013
    (491e6, 954e6, 493e6, None),                                            # Kroger, 2015
    (661e6, 902e6, 672e6, 661e6)])                                          # Fifth Third, 2026: una fusión; entonces no se distingue
def test_portada_que_se_aparta_de_todo_lo_demas(antes, ahora, media, balance) -> None:
    assert "se aparta" in _dos(antes, ahora, media, balance)


@pytest.mark.parametrize(("antes", "ahora", "media", "balance"), [
    (100e6, 110e6, 100e6, None),                                            # un 10 %: lo normal
    (100e6, 160e6, 158e6, None),                                            # la media ya lo dice
    (100e6, 150e6, 110e6, 149e6),                                           # el balance da lo mismo
    (150e6, 152e6, 110e6, None),                                            # el informe anterior, también
    (100e6, 101e6, 100.0, None)])                                           # una media en otra escala no dice nada
def test_portada_que_algo_respalda(antes, ahora, media, balance) -> None:
    assert _dos(antes, ahora, media, balance) is None


def test_split_que_aun_no_se_ve_en_el_precio() -> None:                     # Eaton, 25-02-2011
    x = {"antes": 168.3e6, "ahora": 340.4e6, "media": 339.5e6, "media_antes": 170.3e6}
    assert "split" in _dos(**x)
    assert _dos(**x, cambios=[("2018-10-15", 2.0)]) is None                 # ya se ve
    assert _dos(**{**x, "ahora": 290e6, "media": 289e6}) is None            # 1,7 veces: una fusión que la media recoge


def test_media_diluida_que_salta() -> None:                                 # TKO, 2026: de 194,6 M a 75,9 M
    assert "cambia mucho" in _dos(194.6e6, 75.9e6, 75.9e6, tipo="media_diluida")
    assert _dos(194.6e6, 160e6, 160e6, tipo="media_diluida") is None


def test_sin_informe_anterior_solo_cuenta_la_media() -> None:
    i = _inf(117e6, "2017-02-24", "2017-03-01", "2016-12-31")
    assert "casi dobla" in r.duda([i | {"acciones_diluidas": 59e6}], [])
    assert r.duda([i | {"acciones_diluidas": 100e6}], []) is None and r.duda([i | {"acciones": None}], []) is None


def test_mezcla_solo_estorba_hasta_el_siguiente_recuento() -> None:         # Motorola, 2011
    i = [_inf(2349e6, "2010-10-02", "2010-11-03", "2010-10-02")]
    assert _factor(i, ("2011-01-04", 0.2442))[0] is None
    i.append(_inf(337e6, "2011-01-31", "2011-02-18", "2010-12-31"))
    assert _factor(i, ("2011-01-04", 0.2442)) == (1.0, None)


def test_sin_acciones() -> None:
    assert _factor([_inf(None, "2021-01-31", "2021-02-10", "2020-12-31")])[0] is None


def test_ajustes_lee_solo_lo_que_importa() -> None:
    d = pd.DataFrame({"sesion": pd.to_datetime(["2021-01-04", "2021-01-05", "2021-01-06"]), "split": [1.0, 2.0, 1.01]})
    assert r.ajustes(d) == [(T("2021-01-05"), 2.0, "split")]


def test_el_recuento_se_compara_con_el_informe_anterior_y_no_con_el_primero() -> None:
    i = [_inf(x, d, d, fin) | {"acciones_diluidas": m, "acciones_balance": None} for x, m, d, fin in (
        (100e6, 100e6, "2018-02-10", "2017-12-31"), (150e6, 120e6, "2018-05-10", "2018-03-31"), (150e6, 125e6, "2018-08-10", "2018-06-30"))]
    assert "se aparta" in r.duda(i[:2], []) and r.duda(i, []) is None       # la segunda vez ya no es un salto
