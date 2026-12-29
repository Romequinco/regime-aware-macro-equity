"""Calendario de publicaciones y reuniones: analizadores, versiones y ausencia de fuga (sin red ni corpus)."""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd
import pytest

from ingesta.mercados_series.fuentes import calendario as c

HOY = dt.date(2026, 12, 28)
D = dt.date


def _omb():
    return c.leer_omb(c.CSV_OMB.read_text(encoding="utf-8"))


def _vista(filas, fecha):
    return c.vista_a_fecha(c.tabla(filas), fecha)


# ------------------------------------------------------------------ OMB

def test_omb_cubre_1998_2027_en_dias_laborables():
    omb = _omb()
    assert {f.year for v in omb.values() for _, f, _ in v} == set(range(1998, 2028))
    assert all(f.weekday() < 5 for v in omb.values() for _, f, _ in v)
    assert omb[("us_empleo", "2013-09")][0][:2] == (D(2012, 9, 28), D(2013, 10, 4))
    assert omb[("us_ipc", "2025-10")][0][:2] == (D(2024, 9, 30), D(2025, 11, 13))


def test_omb_pib_asigna_trimestre_y_estimacion():
    omb = _omb()
    assert omb[("us_pib", "2013T4-1")][0][1] == D(2014, 1, 30)
    assert omb[("us_pib", "2014T3-3")][0][1] == D(2014, 12, 23)
    assert c.periodo("2013T4-1") == D(2013, 10, 1) and c.periodo("2020-03-18") is None


def test_omb_rechaza_un_anio_incompleto():
    cab = "anio,edicion,conocido_desde,evento,ene,feb,mar,abr,may,jun,jul,ago,sep,oct,nov,dic,url\n"
    with pytest.raises(ValueError, match="12 fechas"):
        c.leer_omb(cab + "2020,original,2019-09-30,us_pce,31,28,27,30,29,26,31,28,--,1,25,23,x\n")


# ------------------------------------------------------------------ Fed

def test_comunicado_fed_formatos():
    viejo = ["Release Date: June 25, 2004", "The Committee on Friday announced its tentative meeting schedule for 2005:",
             "February 1-2 (Tuesday-Wednesday)", "March 22", "January 31-February 1, 2006 (Tuesday-Wednesday)"]
    assert c.fechas_fed_comunicado(viejo) == [D(2005, 2, 2), D(2005, 3, 22), D(2006, 2, 1)]
    nuevo = ["announced its tentative meeting schedule for 2025 and 2026.", "For 2025:",
             "Tuesday, January 28, and Wednesday, January 29", "For 2026:",
             "Tuesday, January 26, and Wednesday, January 27, 2027"]
    assert c.fechas_fed_comunicado(nuevo) == [D(2025, 1, 29), D(2027, 1, 27)]


def test_pagina_fomc_antigua_omite_las_no_programadas():
    lin = ["2002", "2001", "January", "3", "Unscheduled", "Statement", "30/31", "Statement", "September", "17",
           "Unscheduled", "2002", "January", "29/30"]
    assert c.fechas_fomc_pagina(lin) == [D(2001, 1, 31), D(2002, 1, 30)]


HISTORICO = """
<h5>April 11 Conference Call - 2001</h5><a href="/fomc/minutes/20010320.htm">Minutes</a>
<h5>September 17 Conference Call - 2001</h5><a href="/boarddocs/press/general/2001/20010917/">Statement</a>
<h5>October 7 Conference Call - 2008</h5><a href="/newsevents/press/monetary/20081008a.htm">Statement</a>
<h5>March 2 (unscheduled) Meeting - 2020</h5><a href="/x/monetary20200303a.htm">Statement</a>
<h5>March 17-18 (cancelled) Meeting - 2020</h5>
<h5>Jan/Feb 31-1 Meeting - 2017</h5><h5>June 27-28 Meeting - 2000</h5>
"""


def test_historico_fed_fecha_por_comunicado_y_calla_las_llamadas_secretas():
    r = [(d, k) for d, k, _ in c.reuniones_fed_historico(HISTORICO)]
    assert r == [(D(2001, 9, 17), "extraordinaria"), (D(2008, 10, 8), "extraordinaria"),
                 (D(2020, 3, 3), "extraordinaria"), (D(2020, 3, 18), "anulada"), (D(2017, 2, 1), "programada"),
                 (D(2000, 6, 28), "programada")]


# ------------------------------------------------------------------ otros analizadores

def test_calendario_eurostat_html():
    f = "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>Yes</td><td>Eurostat</td></tr>"
    html = ("<table><tr><td colspan=6>January&nbsp;2011</td></tr>"
            + f.format("Flash Estimate Euro area inflation", "December", 4, "Released")
            + f.format("National accounts (GDP)", "Q3/2010 - 2nd release", 12, "Released")
            + f.format("National accounts (GDP)", "Q3/2010 - 1st release", 13, "Released")
            + f.format("Unemployment", "November 2010", 7, "Preliminary") + "</table>")
    assert c.calendario_eurostat(html) == [
        ("ea_hicp_avance", "2010-12", D(2011, 1, 4), "Released"), ("ea_pib", "2010T3", D(2011, 1, 13), "Released"),
        ("ea_paro", "2010-11", D(2011, 1, 7), "Preliminary")]


def test_eventos_eurostat_json_e_incrustados():
    j = json.dumps([{"title": "Inflation (HICP)", "period": "December 2026", "start": "2027-01-19T11:00Z"},
                    {"title": "Preliminary flash estimate GDP - EU and euro area", "period": "Q4/2026",
                     "start": "2027-01-29T11:00Z"},
                    {"title": "GDP main aggregates and employment - update", "period": "Q3/2026", "start": "2027-01-20"}])
    assert c.eventos_eurostat(j) == [("ea_hicp", "2026-12", D(2027, 1, 19)), ("ea_pib_avance", "2026T4", D(2027, 1, 29))]
    js = ("{ title: 'Unemployment',\n theme: 'x',\n period: 'January 2021',\n types: [],\n"
          " start: '2021-03-04T11:00:00Z',\n //end: '2021-03-04T11:00:00Z'")
    pib = js.replace("Unemployment", "Flash estimate GDP - euro area").replace("January 2021", "Q1 2022")
    assert c.eventos_eurostat(pib)[0][:2] == ("ea_pib_flash", "2022T1")
    assert c.eventos_eurostat(js) == [("ea_paro", "2021-01", D(2021, 3, 4))]


def test_bce_solo_cuenta_la_reunion_con_decision():
    cal = c.calendario_bce(["03/02/2027", "Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1)",
                            "04/02/2027", "Governing Council: monetary policy meeting (Day 2), followed by press conference",
                            "24/02/2027", "Governing Council of the ECB: non-monetary policy meeting (virtual)"])
    assert len(cal) == 3 and c.bce_con_decision(cal) == {D(2027, 2, 4)}


def test_bls_boe_y_boj():
    assert c.calendario_bls(["September 2008", "Nov. 13, 2008", "10:00 AM"]) == [("2008-09", D(2008, 11, 13))]
    assert c.calendario_boe(["2022 provisional dates", "Thursday 15 September", "MPC"]) == [D(2022, 9, 15)]
    boj = ("<h2>2027</h2><table><tr><th>Date of MPM</th></tr><tr><td>Jan. 21 (Thurs.), 22 (Fri.) [PDF 1KB]</td>"
           "<td>Feb. 1 (Mon.)</td></tr><tr><td>July 31 (Thurs.), Aug. 1 (Fri.)</td></tr></table>")
    assert c.calendario_boj(boj) == [D(2027, 1, 22), D(2027, 8, 1)]


# ------------------------------------------------------------------ versiones y vistas

def _empleo_2013():
    return c.versiones("us_empleo", "2013-09", [(D(2012, 9, 28), D(2013, 10, 4), "u", "calendario_omb")],
                       D(2013, 10, 22), hoy=HOY)


def test_publicacion_retrasada_se_ve_como_entonces():
    f = _empleo_2013()
    assert _vista(f, "2012-09-27").empty
    v = _vista(f, "2013-10-03").iloc[0]
    assert (v.estado, v.fecha_evento) == ("programado", pd.Timestamp("2013-10-04"))
    v = _vista(f, "2013-10-21").iloc[0]                 # ya falló, pero nadie sabe que saldrá el 22
    assert v.estado == "anulado" and "22" not in v.notas and v.fecha_evento == pd.Timestamp("2013-10-04")
    v = _vista(f, "2013-10-22").iloc[0]
    assert (v.estado, v.fecha_evento, v.version) == ("realizado", pd.Timestamp("2013-10-22"), 3)


def test_cambio_avisado_y_adelanto():
    p = [(D(2025, 9, 30), D(2026, 2, 6), "a", "m"), (D(2026, 2, 4), D(2026, 2, 11), "b", "m")]
    f = c.versiones("us_empleo", "2026-01", p, D(2026, 2, 11), hoy=HOY)
    assert [x["estado"] for x in f] == ["programado", "programado", "realizado"]
    assert _vista(f, "2026-02-04").iloc[0].fecha_evento == pd.Timestamp("2026-02-11")
    f = c.versiones("us_empleo", "1998-10", [(D(1997, 12, 4), D(1998, 11, 6), "a", "m")], D(1998, 11, 5), hoy=HOY)
    assert [x["estado"] for x in f] == ["programado", "realizado"]


def test_dato_nunca_publicado_y_dato_sin_confirmar():
    p = [(D(2024, 9, 30), D(2025, 11, 13), "a", "m")]
    f = c.versiones("us_ipc", "2025-10", p, None, hoy=HOY)
    assert [x["estado"] for x in f] == ["programado", "anulado"] and f[1]["conocido_desde"] == D(2025, 11, 13)
    assert [x["estado"] for x in c.versiones("ea_paro", "2025-10", p, None, hoy=HOY, fallo_seguro=False)] == ["programado"]


def test_lo_probado_despues_del_evento_no_cuenta_como_aviso():
    f = c.versiones("ea_paro", "2010-11", [(D(2011, 5, 20), D(2011, 1, 7), "u", "captura_web_archive")],
                    D(2011, 1, 7), hoy=HOY)
    assert len(f) == 1 and f[0]["conocido_desde"] == D(2011, 1, 7) and f[0]["metodo_conocido"] == c.MISMO_DIA


def test_reunion_de_urgencia_solo_se_ve_el_dia():
    progs = [(D(2019, 5, 17), D(2020, 3, 18), "u", "comunicado_fed")]
    reales = {D(2020, 3, 3): ("extraordinario", "x"), D(2020, 3, 15): ("extraordinario", "y")}
    f = c._reuniones("fed_reunion", progs, reales, {}, HOY, {D(2020, 3, 18): D(2020, 3, 18)})
    c.validar(c.tabla(f))
    assert list(_vista(f, "2020-03-02").fecha_evento) == [pd.Timestamp("2020-03-18")]
    assert set(_vista(f, "2020-03-15").estado) == {"programado", "extraordinario"}
    assert set(_vista(f, "2020-03-18").estado) == {"anulado", "extraordinario"}


def test_reunion_movida_conserva_la_ocurrencia():
    progs = [(D(2025, 9, 5), D(2027, 12, 8), "a", "m"), (D(2026, 11, 12), D(2027, 11, 17), "b", "m"),
             (D(2025, 9, 5), D(2027, 10, 27), "a", "m")]
    f = c._reuniones("fed_reunion", progs, {}, {D(2027, 12, 8): D(2027, 11, 17)}, HOY,
                     {D(2027, 10, 27): D(2026, 11, 12)})
    antes, luego = _vista(f, "2026-11-11"), _vista(f, "2026-11-12")
    assert list(antes.fecha_evento.dt.strftime("%m-%d")) == ["10-27", "12-08"] and set(antes.estado) == {"programado"}
    assert dict(zip(luego.ocurrencia, luego.fecha_evento.dt.strftime("%m-%d"))) == {
        "2027-10-27": "10-27", "2027-12-08": "11-17"}
    assert luego.set_index("ocurrencia").estado["2027-10-27"] == "anulado"


def test_anadir_filas_futuras_no_cambia_la_vista():
    base = _empleo_2013() + c.versiones("us_ipc", "2013-08", [(D(2012, 9, 28), D(2013, 9, 17), "u", "m")],
                                        D(2013, 9, 17), hoy=HOY)
    futuras = c.versiones("us_ipc", "2025-10", [(D(2024, 9, 30), D(2025, 11, 13), "a", "m")], None, hoy=HOY)
    t0, t1 = c.tabla(base), c.tabla(base + futuras)
    for f in pd.date_range("2012-09-01", "2013-12-31", freq="7D"):
        pd.testing.assert_frame_equal(c.vista_a_fecha(t0, f), c.vista_a_fecha(t1, f))
        corte = t1[t1.conocido_desde <= f]
        pd.testing.assert_frame_equal(c.vista_a_fecha(corte, f), c.vista_a_fecha(t1, f))


def test_validar_detecta_fuga():
    f = _empleo_2013()
    f[-1]["conocido_desde"] = D(2013, 10, 21)
    with pytest.raises(ValueError, match="antes de ocurrir"):
        c.validar(c.tabla(f))


def test_fechas_reales_retrasos_y_carga_en_bloque():
    omb = {("us_ventas_minoristas", "1999-01"): [(D(1998, 12, 1), D(1999, 2, 11), "u")],
           ("us_ipc", "2025-10"): [(D(2024, 9, 30), D(2025, 11, 13), "u")],
           ("us_pib", "2025T3-1"): [(D(2024, 9, 30), D(2025, 10, 30), "u")],
           ("us_pib", "2025T3-2"): [(D(2024, 9, 30), D(2025, 11, 26), "u")],
           ("us_pib", "2025T3-3"): [(D(2024, 9, 30), D(2025, 12, 19), "u")]}
    cur = {"RSAFS": {D(1999, m, 1): [D(2001, 6, 14)] for m in range(1, 6)}, "CPIAUCSL": {D(2025, 10, 1): [D(2025, 12, 18)]},
           "GDPC1": {D(2025, 7, 1): [D(2025, 12, 23), D(2026, 1, 22)]}}
    fred = {e: set() for e in c.FRED} | {"us_ventas_minoristas": {D(1999, 2, 11)},
                                        "us_pib": {D(2025, 12, 23), D(2026, 1, 22)}}
    r = c.reales_eeuu(omb, cur, fred, HOY)
    assert r[("us_ventas_minoristas", "1999-01")] == D(1999, 2, 11)
    assert r[("us_ipc", "2025-10")] is None                       # la BLS nunca lo publicó
    assert [r[("us_pib", f"2025T3-{k}")] for k in (1, 2, 3)] == [D(2025, 12, 23), D(2026, 1, 22), None]


def test_una_reunion_retirada_se_anula_con_el_primer_calendario_que_no_la_trae() -> None:
    d = dt.date
    vieja, nueva, junio = d(2015, 1, 8), d(2015, 1, 22), d(2015, 6, 3)
    cals = [(d(2013, 6, 28), {vieja, junio}, {vieja, junio}), (d(2014, 7, 10), {d(2014, 8, 7)}, {d(2014, 8, 7)}),
            (d(2014, 11, 30), {nueva, junio}, {nueva, junio})]
    fuera = c.retiradas(cals, [d(2014, 8, 7), nueva, junio])        # el de julio no llega a 2015: no prueba nada
    assert fuera == {vieja: d(2014, 11, 30)}
    progs = [(dia, f, "u", "captura_web_archive") for dia, _, con in cals for f in con]
    t = c.tabla(c._reuniones("bce_reunion", progs, {nueva: ("realizado", "u")}, {}, d(2015, 2, 1), fuera))
    c.validar(t)
    ver = lambda f: c.vista_a_fecha(t, f).set_index("ocurrencia")["estado"].get("2015-01-08")  # noqa: E731
    assert (ver(d(2014, 11, 29)), ver(d(2014, 11, 30))) == ("programado", "anulado")
