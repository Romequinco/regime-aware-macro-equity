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
