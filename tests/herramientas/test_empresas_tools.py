"""``get_fundamentales`` y ``comparar_fundamentales`` con empresas inventadas: cuentas, splits, avisos y look-ahead.

Dos mundos iguales hasta ``F`` y distintos después (cuentas corregidas, otro split, otras altas): en ``F`` las respuestas
tienen que ser idénticas.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herramientas import empresas as e
from herramientas import invocar
from ingesta.empresas import estados
from ingesta.mercados_series import almacen
from ingesta.mercados_series import sp500_master as sp

F = date(2021, 6, 15)
T = pd.Timestamp
AAA, BAN, CCC, FUT = "EMP0000001", "EMP0000002", "EMP0000003", "EMP0000004"
SESIONES = pd.bdate_range("2020-01-02", "2021-12-31")


def _miembros(otro: bool) -> pd.DataFrame:
    filas = [(AAA, "2015-01-02", None, "AAA"), (BAN, "2015-01-02", "2021-09-01" if otro else None, "BAN"),
             (CCC, "2015-01-02", None, None), (FUT, "2021-08-02", None, "FUT")]
    d = pd.DataFrame(filas, columns=["id", "alta", "baja", "ticker"])
    d["alta"], d["baja"] = pd.to_datetime(d["alta"]), pd.to_datetime(d["baja"])
    return d.assign(ticker_desde=d["alta"], ticker_hasta=pd.NaT)


def _precios(id_: str, otro: bool) -> pd.DataFrame:
    split = np.ones(len(SESIONES))
    if id_ == AAA:
        split[SESIONES.get_loc(T("2021-06-01"))] = 2.0       # después de la portada del 10-Q
        split[SESIONES.get_loc(T("2021-06-08"))] = 1.0423    # una escisión: no cambia las acciones
        if otro:
            split[SESIONES.get_loc(T("2021-07-01"))] = 10.0
    cierre = np.where(SESIONES < T("2021-06-01"), 100.0, 50.0)
    cierre = np.where(otro & (SESIONES > T(F)), 7.0, cierre)
    d = pd.DataFrame({"ticker": id_, "sesion": SESIONES, "mercado": "XNYS", "close": cierre, "volume": 1e6, "dividendo": 0.0,
                      "split": split, "divisa": "USD", "fecha_publicacion": SESIONES, "fuente": "x",
                      "disponible_utc": pd.Series(SESIONES).dt.tz_localize("UTC"), "descargado": T("2022-01-01", tz="UTC")})
    return d.assign(open=d["close"], high=d["close"], low=d["close"])


def _hechos(id_: str, otro: bool) -> pd.DataFrame:
    filas = []

    def informe(acc, form, publicado, cierre, ventas, neto, inicio_previo=None):
        ini = date(cierre.year, 1, 1)
        for c, a, v in (("ventas", ini, ventas), ("beneficio_neto", ini, neto), ("beneficio_operativo", ini, neto * 1.5),
                        ("amortizacion", ini, 10e6), ("flujo_operativo", ini, neto + 10e6), ("inversion", ini, 5e6),
                        ("activo", None, 1000e6), ("patrimonio", None, 400e6), ("caja", None, 50e6),
                        ("deuda_largo", None, 170e6), ("deuda_corto", None, 30e6),
                        ("acciones", None, 10e6)):
            fin = publicado if c == "acciones" else cierre
            filas.append((c, a, fin, v, form, acc, publicado))
    informe("k19", "10-K", date(2020, 2, 20), date(2019, 12, 31), 400e6, 40e6)
    informe("q1", "10-Q", date(2020, 5, 5), date(2020, 3, 31), 100e6, 10e6)
    informe("k20", "10-K", date(2021, 2, 18), date(2020, 12, 31), 500e6, 60e6)
    filas.append(("ventas", date(2019, 1, 1), date(2019, 12, 31), 380e6, "10-K", "k20", date(2021, 2, 18)))   # corregida
    informe("q2", "10-Q", date(2021, 5, 5), date(2021, 3, 31), 150e6, -20e6 if id_ == CCC else 20e6)
    informe("q3", "10-Q", date(2021, 8, 5), date(2021, 6, 30), 999e6 if otro else 300e6, 45e6)
    filas.append(("ventas", date(2020, 1, 1), date(2020, 12, 31), 1e6 if otro else 500e6, "10-Q", "q3", date(2021, 8, 5)))
    d = pd.DataFrame(filas, columns=["concepto", "inicio", "fin", "valor", "form", "accession", "presentado"])
    d = estados.compactar(d.assign(fecha_publicacion=d["presentado"]))
    return d.assign(id=id_, cik=1, etiqueta="x", unidad="USD", hora_verificada=True)[estados.COLUMNAS_HECHOS]


def _mundo(raiz: Path, otro: bool) -> Path:
    (raiz / sp.CARPETA).mkdir(parents=True)
    _miembros(otro).to_parquet(raiz / sp.CARPETA / "miembros.parquet", index=False)
    p = pd.concat([_precios(i, otro) for i in (AAA, BAN, CCC, FUT)])
    p.to_parquet(raiz / sp.CARPETA / "precios_empresa.parquet", index=False)
    p.sort_values(["sesion", "ticker"]).to_parquet(raiz / sp.CARPETA / "precios.parquet", index=False)
    h = {i: _hechos(i, otro) for i in (AAA, BAN, CCC, FUT)}
    f = pd.concat([estados.fotos_empresa(x).assign(sic=6021.0 if i == BAN else 3571.0) for i, x in h.items()])
    estados._guardar(pd.concat(h.values()), "hechos")
    estados._guardar(f, "foto")
    return raiz


def _apuntar(mp, raiz: Path) -> None:
    def corpus_dir(tema=None):
        return raiz / tema if tema else raiz
    mp.setattr(almacen, "corpus_dir", corpus_dir)
    mp.setattr(estados, "corpus_dir", corpus_dir)
    mp.delenv(sp.VARIABLE_FUENTE, raising=False)


@pytest.fixture(scope="module")
def mundos(tmp_path_factory) -> dict[bool, Path]:
    out = {}
    with pytest.MonkeyPatch.context() as mp:
        for otro in (False, True):
            raiz = tmp_path_factory.mktemp(f"m{otro}")
            _apuntar(mp, raiz)
            out[otro] = _mundo(raiz, otro)
    return out


@pytest.fixture
def mundo(mundos, monkeypatch) -> Path:
    _apuntar(monkeypatch, mundos[False])
    return mundos[False]


def _una(ticker: str, fecha: date = F, **k):
    s = invocar("get_fundamentales", {"tickers": [ticker], **k}, fecha=fecha)
    return s, s.empresas[0]


@pytest.mark.parametrize("fecha", [date(2021, 2, 17), F])
def test_alterar_el_futuro_no_cambia_la_respuesta(mundos, monkeypatch, fecha) -> None:
    out = []
    for otro in (False, True):
        _apuntar(monkeypatch, mundos[otro])
        out.append([invocar("get_fundamentales", {"tickers": ["AAA", "BAN", CCC, "FUT"], "trimestres": 8},
                            fecha=fecha).model_dump_json(),
                    invocar("comparar_fundamentales", {"ordenar_por": "per"}, fecha=fecha).model_dump_json()])
    assert out[0] == out[1]
    despues = []
    for otro in (False, True):
        _apuntar(monkeypatch, mundos[otro])
        despues.append(invocar("get_fundamentales", {"tickers": ["AAA"]}, fecha=date(2021, 9, 1)).model_dump_json())
    assert despues[0] != despues[1]


def test_doce_meses_ratios_y_split(mundo) -> None:
    _, x = _una("AAA")
    assert (x.informe, x.cierre_cuentas, x.publicado, x.codigo) == ("10-Q", date(2021, 3, 31), date(2021, 5, 5), AAA)
    assert x.doce_meses_musd["ventas"] == 550 and x.doce_meses_musd["beneficio_neto"] == 70      # 500 + 150 - 100
    assert x.doce_meses_musd["ebitda"] == 115 and x.balance_musd["deuda"] == 200
    assert x.capitalizacion_musd == 1000            # 10 M x 2 (split) x 50; la escisión no cuenta
    assert x.veces["per"] == pytest.approx(1000 / 70, rel=1e-3) and x.veces["deuda_ebitda"] == pytest.approx(200 / 115, rel=1e-3)
    assert x.porcentajes["margen_neto"] == pytest.approx(100 * 70 / 550, rel=1e-3)
    assert x.trimestres[0].ventas_musd == 150


def test_la_cita_no_lleva_el_registro_de_la_sec(mundo) -> None:
    s = invocar("get_fundamentales", {"tickers": ["AAA"]}, fecha=date(2020, 6, 1))
    assert s.citas[0].id == f"{AAA}:10-Q:2020-03-31" and "q1" not in s.model_dump_json()


def test_antes_del_informe_manda_el_anterior(mundo) -> None:
    assert _una("AAA", date(2021, 2, 17))[1].cierre_cuentas == date(2020, 3, 31)
    assert _una("AAA", date(2021, 2, 18))[1].cierre_cuentas == date(2020, 12, 31)


def test_correcciones_solo_desde_que_se_publican(mundo) -> None:
    assert _una("AAA", date(2021, 2, 17))[1].correcciones == []
    c = _una("AAA")[1].correcciones
    assert [(x.cifra, x.antes_musd, x.despues_musd, x.publicada) for x in c] == [("ventas", 400, 380, date(2021, 2, 18))]


def test_un_banco_no_lleva_ratios_que_no_significan_nada(mundo) -> None:
    s, x = _una("BAN")
    assert x.veces["deuda_ebitda"] is None and x.balance_musd["deuda"] is None and x.porcentajes["margen_operativo"] is None
    assert x.veces["per"] is not None and any("banco" in a for a in s.avisos)


def test_no_se_dice_que_una_empresa_entrara_en_el_indice(mundo) -> None:
    s, x = _una("FUT")
    otra, y = _una("NOEXISTE")
    assert not x.encontrado and x.codigo is None and s.citas == []
    assert [a.replace("FUT", "") for a in s.avisos] == [a.replace("NOEXISTE", "") for a in otra.avisos]
    assert _una("FUT", date(2021, 9, 1))[1].encontrado


def test_comparar_ordena_filtra_y_cuenta(mundo) -> None:
    s = invocar("comparar_fundamentales", {"ordenar_por": "per", "sentido": "menor_a_mayor"}, fecha=F)
    assert (s.miembros, s.con_cuentas) == (3, 3) and "FUT" not in {x.ticker for x in s.empresas}
    assert [x.ticker for x in s.empresas] == ["BAN", "AAA", CCC]        # BAN no tuvo split: 10 M x 50
    s = invocar("comparar_fundamentales", {"ordenar_por": "margen_neto", "actividad": "banca y mercados"}, fecha=F)
    assert [x.ticker for x in s.empresas] == ["BAN"] and s.comparados == 1


def test_antes_de_2009_declara_el_hueco(mundo) -> None:
    s = invocar("comparar_fundamentales", {"ordenar_por": "per"}, fecha=date(2008, 6, 2))
    assert not s.encontrado
    s = invocar("comparar_fundamentales", {"ordenar_por": "per"}, fecha=date(2015, 6, 2))
    assert not s.encontrado and s.avisos


def test_sin_datos_locales_es_un_error_claro(monkeypatch, tmp_path) -> None:
    _apuntar(monkeypatch, tmp_path)
    assert invocar("get_fundamentales", {"tickers": ["AAA"]}, fecha=F).error == "datos_no_disponibles"


def test_que_es_un_split() -> None:
    assert all(map(e.es_split, (2.0, 1.5, 0.1, 7.0, 4 / 3, 1.05, 1 / 8)))
    assert not any(map(e.es_split, (1.0, 1.0423, 1.2847, 1.01, float("nan"))))
