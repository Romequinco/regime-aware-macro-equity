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
    d = estados.compactar(d.assign(fecha_publicacion=d["presentado"], etiqueta="x"))
    return d.assign(id=id_, cik=1, unidad="USD", hora_verificada=True)[estados.COLUMNAS_HECHOS]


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


# --- Capitalización, con una sola empresa inventada ---------------------------------------------
def _informe(acciones, dia, fin="2021-03-31", tipo="portada", **k):
    return {"acciones": acciones, "acciones_tipo": tipo, "fecha_acciones": T(dia), "fin_periodo": T(fin), "presentado": T(dia), **k}


def _serie(*ajustes, hasta="2021-06-15", cierre=50.0) -> pd.DataFrame:
    d = pd.DataFrame({"sesion": pd.bdate_range("2021-01-04", hasta), "close": cierre, "split": 1.0})
    for dia, r in ajustes:
        d.loc[d["sesion"] == T(dia), "split"] = r
    return d


def test_capitalizacion_con_un_split_de_razon_inexacta() -> None:
    m = e.capitalizacion([_informe(10e6, "2021-05-05")], _serie(("2021-06-01", 3.000003)), F)
    assert m.cap == pytest.approx(1500e6, rel=1e-5) and m.escision is None


def test_tras_una_escision_grande_no_hay_ratios_con_precio() -> None:
    f = _informe(10e6, "2021-05-05", sic=3571.0, **dict.fromkeys(
        ("ventas", "ventas_anio_antes", "beneficio_neto", "beneficio_neto_anio_antes", "beneficio_bruto", "beneficio_operativo",
         "patrimonio", "deuda", "caja", "inversiones_corto", "ebitda", "intereses", "flujo_operativo", "inversion"), 10e6))
    for razon, hay in ((1.499982, False), (1.3, False), (1.2, True), (1.0423, True)):
        m = e.capitalizacion([f], _serie(("2021-06-01", razon)), F)
        assert m.cap == 500e6 and m.escision == razon and (e.ratios(f, m)["per"] is not None) == hay
    m = e.capitalizacion([f], _serie(("2021-06-01", 0.3775)), F)            # contrasplit y escisión el mismo día
    assert m.cap is None and "escisión" in m.motivo and e.ratios(f, m)["per"] is None


def test_un_precio_parado_no_da_capitalizacion() -> None:
    informe = [_informe(10e6, "2021-05-05")]
    dias = e.DIAS_PARADO + 3
    assert dias < 20                                                        # dos semanas largas: ni un mes ni un año
    d = _serie().iloc[:-1]
    ultimo = T(F) - pd.Timedelta(days=dias)
    assert e.capitalizacion(informe, d.assign(sesion=d["sesion"] + (ultimo - d["sesion"].iloc[-1])), F).cap == 500e6
    m = e.capitalizacion(informe, d.assign(sesion=d["sesion"] + (ultimo - d["sesion"].iloc[-1]) - pd.Timedelta(days=1)), F)
    assert m.cap is None and m.motivo == "sin precio reciente"


def test_recuento_anterior_a_la_primera_cotizacion() -> None:
    m = e.capitalizacion([_informe(10e6, "2020-12-31", fin="2020-12-31")], _serie(), F)
    assert m.cap == 500e6                                                   # cuatro días sin sesión no son nada
    m = e.capitalizacion([_informe(10e6, "2020-12-20", fin="2020-12-31")], _serie(), F)
    assert m.cap is None and "empezó a cotizar" in m.motivo


def test_cambiar_de_etiqueta_no_es_corregir() -> None:
    def h(*filas):
        return pd.DataFrame([{"concepto": "beneficio_neto", "inicio": T("2020-01-01"), "fin": T("2020-12-31"), "etiqueta": et,
                              "valor": x, "fecha_publicacion": T(dia)} for et, x, dia in filas])
    assert e._correcciones(h(("ProfitLoss", 110e6, "2021-02-01"), ("NetIncomeLoss", 100e6, "2021-05-01")), F) == []
    c = e._correcciones(h(("NetIncomeLoss", 100e6, "2021-02-01"), ("ProfitLoss", 110e6, "2021-03-01"),
                          ("NetIncomeLoss", 90e6, "2021-05-01")), F)
    assert [(x.antes_musd, x.despues_musd) for x in c] == [(100, 90)]


# --- Avisos y límites ---------------------------------------------------------------------------
def _cambiar_foto(monkeypatch, id_: str, **cambios) -> None:
    f = estados.leer("foto").copy()
    for c, x in cambios.items():
        f.loc[f["id"] == id_, c] = x
    real = estados.leer
    monkeypatch.setattr(estados, "leer", lambda t: f if t == "foto" else real(t))


def test_la_deuda_que_no_cuadra_se_avisa_y_no_entra_en_el_orden(mundo, monkeypatch) -> None:
    _cambiar_foto(monkeypatch, AAA, deuda=None, deuda_tipo="no_cuadra")
    s, x = _una("AAA")
    assert x.balance_musd["deuda"] is None and x.veces["deuda_ebitda"] is None and any("no cuadra" in a for a in s.avisos)
    s = invocar("comparar_fundamentales", {"ordenar_por": "deuda_ebitda", "sentido": "menor_a_mayor"}, fecha=F)
    assert "AAA" not in {y.ticker for y in s.empresas}


def test_cuentas_atrasadas_se_avisan_y_no_se_comparan(mundo) -> None:
    dia = date(2021, 7, 30)                                                 # el informe de junio sale el 5 de agosto
    assert invocar("comparar_fundamentales", {"ordenar_por": "per"}, fecha=dia).con_cuentas == 3
    s = invocar("comparar_fundamentales", {"ordenar_por": "per"}, fecha=date(2021, 2, 10))      # las últimas, de marzo de 2020
    assert s.con_cuentas == 0 and not s.encontrado
    s, _ = _una("AAA", date(2021, 2, 10))
    assert any("puede haber informes posteriores que no están aquí" in a for a in s.avisos)
    assert not any("informes posteriores" in a for a in _una("AAA", dia)[0].avisos)


def _comparar(medida="per", sentido="menor_a_mayor", fecha=F):
    s = invocar("comparar_fundamentales", {"ordenar_por": medida, "sentido": sentido}, fecha=fecha)
    return s, {x.ticker: x for x in s.empresas}


def _cambiar_ultima(monkeypatch, id_: str, **cambios) -> None:
    """Cambia solo el informe de mayo de 2021, el vigente en ``F``."""
    f = estados.leer("foto").copy()
    for c, x in cambios.items():
        f.loc[(f["id"] == id_) & (f["fecha_publicacion"] == T("2021-05-05")), c] = x
    real = estados.leer
    monkeypatch.setattr(estados, "leer", lambda t: f if t == "foto" else real(t))


def test_recuento_dudoso_se_avisa_en_las_dos_tools(mundo, monkeypatch) -> None:
    assert not any("dudosa" in a for a in _una("AAA")[0].avisos) and _comparar()[1]["BAN"].dudas == []
    _cambiar_ultima(monkeypatch, BAN, acciones=7e6, acciones_diluidas=10e6)             # una portada a la que le falta un trozo
    assert any("se aparta" in a and "dudosa" in a for a in _una("BAN")[0].avisos)
    s, x = _comparar()
    assert s.empresas[0].ticker == "BAN" and "se aparta" in x["BAN"].dudas[0]
    assert "per dudoso en 1 de las primeras (BAN)" in s.avisos[0]
    assert not any("dudoso" in a for a in _comparar("margen_neto")[0].avisos)           # ahí las acciones no cuentan


def test_portada_y_media_que_se_contradicen_dejan_vacia_la_capitalizacion(mundo, monkeypatch) -> None:
    _cambiar_ultima(monkeypatch, BAN, acciones=None, acciones_tipo="contradictorio")
    s, x = _una("BAN")
    assert x.capitalizacion_musd is None and x.veces["per"] is None and any("se contradicen" in a for a in s.avisos)
    assert "BAN" not in _comparar()[1]


def test_comparar_mira_el_informe_anterior_para_saber_si_el_split_esta_contado(mundo, monkeypatch) -> None:
    assert _comparar()[1]["AAA"].capitalizacion_musd == 1000                            # 10 M antes y ahora: falta por contar
    _cambiar_ultima(monkeypatch, AAA, acciones=20e6, acciones_diluidas=20e6)            # la portada ya lo trae
    assert _comparar()[1]["AAA"].capitalizacion_musd == 1000
    assert _una("AAA")[1].capitalizacion_musd == 1000


def test_avisos_de_escision_media_diluida_y_deuda_parcial(mundo, monkeypatch) -> None:
    s, _ = _una("AAA")                                                                  # hubo una escisión el 8 de junio
    assert any("se ha separado un negocio" in a for a in s.avisos)
    assert not any("se ha separado" in a for a in _una("AAA", date(2021, 6, 7))[0].avisos)
    assert not any("media diluida" in a or "corto plazo" in a for a in s.avisos)
    _cambiar_foto(monkeypatch, AAA, acciones_tipo="media_diluida", deuda_tipo="parcial")
    s, _ = _una("AAA")
    assert any("media diluida" in a for a in s.avisos) and any("no incluir la parte a corto plazo" in a for a in s.avisos)
    assert _comparar()[1]["AAA"].dudas == ["acciones según la media diluida", "escisión o canje posterior a las cuentas",
                                           "la deuda puede no incluir el corto plazo"]
    assert "deuda_ebitda dudoso" in _comparar("deuda_ebitda")[0].avisos[0]


@pytest.mark.parametrize(("deuda", "pasivo", "avisa"), [(100e6, 600e6, True), (100e6, 480e6, False), (130e6, 600e6, False)])
def test_deuda_que_baja_sin_que_baje_el_pasivo(mundo, monkeypatch, deuda, pasivo, avisa) -> None:
    _cambiar_ultima(monkeypatch, AAA, deuda=deuda, pasivo=pasivo)                       # antes, 200 de 600
    assert any("le puede faltar una parte" in a for a in _una("AAA")[0].avisos) == avisa
    assert ("a la deuda le puede faltar una parte" in _comparar()[1]["AAA"].dudas) == avisa


def test_trimestres_que_no_cuadran_con_aviso(mundo, monkeypatch) -> None:
    assert not any("no suman" in a for a in _una("AAA")[0].avisos)
    monkeypatch.setattr(estados, "trimestres", lambda v, fin, n: ([{"fin": fin, "ventas": None, "beneficio_operativo": 1e6,
                                                                    "beneficio_neto": 1e6}], {"ventas"}))
    assert any("no suman los doce meses en ventas" in a for a in _una("AAA", trimestres=1)[0].avisos)


def test_ventas_que_la_foto_quito_tampoco_salen_por_trimestre(mundo, monkeypatch) -> None:
    _cambiar_ultima(monkeypatch, AAA, ventas=None)
    s, x = _una("AAA")
    assert {t.ventas_musd for t in x.trimestres} == {None} and x.trimestres[0].beneficio_neto_musd == 20
    assert any("no suman los doce meses en ventas" in a for a in s.avisos)


def test_correcciones_solo_de_los_ultimos_tres_anos() -> None:
    h = pd.DataFrame([{"concepto": "ventas", "inicio": T("2017-01-01"), "fin": T("2017-12-31"), "etiqueta": "x", "valor": x,
                       "fecha_publicacion": T(dia)} for x, dia in ((100e6, "2018-02-01"), (90e6, "2018-06-10"))])
    assert e._correcciones(h, date(2021, 6, 9)) and e._correcciones(h, F) == []
    assert e._correcciones(h, date(2021, 6, 9), sin_ventas=True) == []                  # en un banco, «ventas» es una partida


def test_faltan_trimestres_y_recuento_con_aviso(mundo) -> None:
    s, x = _una("AAA", trimestres=12)
    assert x.acciones_a == date(2021, 5, 5) and any(f"{len(x.trimestres)} de los 12" in a for a in s.avisos)
    assert e.AVISO_RECUENTO in s.avisos
    assert e.AVISO_RECUENTO in invocar("comparar_fundamentales", {"ordenar_por": "per"}, fecha=F).avisos


# --- Cifras que se dan con reservas -------------------------------------------------------------
_BASE = {"sic": 3711.0, "ventas": 1000.0, "inversion": 50.0, "amortizacion": 60.0, "intereses": 10.0, "deuda": 200.0, "pasivo": 600.0,
         "beneficio_operativo": 100.0, "ventas_anio_antes": 950.0, "fin_periodo": T("2020-12-31")}


def _fotos(**series) -> list[dict]:
    """Fotos trimestrales que acaban en _BASE, con las cifras dadas de la más antigua a la más reciente."""
    n = len(next(iter(series.values())))
    fines = pd.date_range(end="2020-12-31", periods=n, freq="QE")
    return [_BASE | {"fin_periodo": f} | {c: x[k] for c, x in series.items()} for k, f in enumerate(fines)]


@pytest.mark.parametrize(("cambios", "previo", "esperado"), [
    ({}, {}, {}), ({"inversion": 7.0}, {}, {"inversion"}), ({"inversion": 7.3}, {"inversion": 7.3}, set()),
    ({"inversion": 160.0}, {}, {"inversion"}), ({"inversion": 70.0}, {}, set()),
    ({"inversion_amplia": 101.0}, {}, {"inversion"}), ({"inversion_amplia": 99.0}, {}, set()),
    ({"inversion": 9.0}, {"inversion": 28.0}, set()),                   # triplica, pero no llega al 2 % de las ventas
    ({"intereses": 0.9}, {}, {"intereses"}), ({"intereses": 1.1}, {"intereses": 1.1}, set()),
    ({"intereses": 0.9, "deuda": 10.0, "pasivo": 600.0}, {"intereses": 0.9}, set()),
    ({"intereses": 31.0}, {}, {"intereses"}), ({"intereses": 3.0}, {}, {"intereses"}),
    ({"beneficio_operativo": 700.0}, {}, set()), ({"beneficio_operativo": 700.0, "sic": 6798.0}, {}, {"operativo"}),
    ({"beneficio_operativo": 590.0, "sic": 6798.0}, {}, set()),
    ({"inversion": 1.0, "sic": 6021.0}, {}, set())])                    # en un banco no se da el flujo de caja libre
def test_cifras_dudosas(cambios, previo, esperado) -> None:
    assert set(e.cifras_dudosas([_BASE | previo, _BASE | cambios])) == set(esperado)


@pytest.mark.parametrize(("inversion", "esperado"), [
    ([334.0, 525.0], True), ([334.0, 490.0], False),                    # Con Edison, 2018: 1,57 veces
    ([334.0, 525.0, 520.0, 530.0, 500.0], True),                        # los doce meses la arrastran un año
    ([334.0, 525.0, 520.0, 530.0, 500.0, 510.0], False),                # y después ya no
    ([334.0, 525.0, 350.0], False),                                     # ha vuelto a su sitio
    ([10.0, 18.0], False), ([None, 525.0], False), ([334.0, None], False)])
def test_subida_de_la_inversion(inversion, esperado) -> None:
    assert e.sube_la_inversion(_fotos(inversion=inversion)) is esperado
    assert ("inversion" in e.cifras_dudosas(_fotos(inversion=inversion, amortizacion=[None] * len(inversion)))) is esperado


@pytest.mark.parametrize(("cambios", "esperado"), [
    ({"deuda": 5.0}, True), ({"deuda": 0.0}, True), ({"deuda": 7.0}, False), ({"deuda": None}, False),
    ({"deuda": 5.0, "sic": 6021.0}, False)])
def test_deuda_minima_frente_al_pasivo(cambios, esperado) -> None:      # CarMax, 2011: 29 M de unos 5.000
    assert ("deuda" in e.cifras_dudosas([_BASE, _BASE | cambios])) is esperado


@pytest.mark.parametrize(("publicadas", "hoy", "antes", "texto"), [
    ([None] * 5, 2250.0, 1000.0, "no se pueden contrastar"),            # DXC, 2018: +125 %
    ([None] * 5, 1450.0, 1000.0, None), ([None] * 5, 600.0, 1000.0, "no se pueden contrastar"),
    ([1000.0] * 5, 2250.0, 1000.0, None),                               # crece de verdad: es lo que se publicó entonces
    ([700.0] * 5, 750.0, 1000.0, "se han rehecho"), ([950.0] * 5, 750.0, 1000.0, None),
    ([700.0] * 5, 1100.0, 1000.0, None)])                               # rehechas, pero el crecimiento es normal
def test_crecimiento_con_una_base_dudosa(publicadas, hoy, antes, texto) -> None:
    informes = _fotos(ventas=[*publicadas[:-1], hoy], ventas_anio_antes=[*publicadas[:-1], antes], sic=[6021.0] * 5)
    aviso = e.cifras_dudosas(informes).get("crecimiento")
    assert aviso is None if texto is None else texto in aviso


def test_el_crecimiento_dudoso_se_avisa_al_ordenar(mundo, monkeypatch) -> None:
    _cambiar_ultima(monkeypatch, AAA, ventas=5000e6, ventas_anio_antes=100e6)
    assert "crecimiento_ventas dudoso" in _comparar("crecimiento_ventas")[0].avisos[0]


def test_las_cifras_dudosas_se_avisan_en_las_dos_tools(mundo, monkeypatch) -> None:
    _cambiar_ultima(monkeypatch, AAA, inversion=1e6, amortizacion=20e6, no_cuadra="ventas_anio_antes,patrimonio")
    avisos = _una("AAA")[0].avisos
    assert any("inversión muy baja" in a for a in avisos) and any("no se da ventas de hace un año, patrimonio" in a for a in avisos)
    assert "flujo_caja_libre_sobre_precio dudoso" in _comparar("flujo_caja_libre_sobre_precio")[0].avisos[0]
    assert not any("dudoso" in a for a in _comparar("margen_neto")[0].avisos)


def test_vale_menos_que_su_patrimonio(mundo, monkeypatch) -> None:      # AIG, 2010
    assert not any("patrimonio" in x for x in _comparar()[1]["BAN"].dudas)
    _cambiar_ultima(monkeypatch, BAN, patrimonio=1e12)
    s, x = _comparar("precio_valor_libros")
    assert any("patrimonio" in y for y in x["BAN"].dudas) and "precio_valor_libros dudoso" in s.avisos[0]
    assert "rentabilidad_patrimonio dudoso" in _comparar("rentabilidad_patrimonio")[0].avisos[0]


def test_un_resultado_operativo_dudoso_tambien_avisa_en_el_margen_neto(mundo, monkeypatch) -> None:
    _cambiar_ultima(monkeypatch, AAA, sic=6798, ventas=100e6, beneficio_operativo=70e6, beneficio_neto=60e6)
    assert all(f"{m} dudoso" in _comparar(m)[0].avisos[0] for m in ("margen_neto", "margen_operativo"))
