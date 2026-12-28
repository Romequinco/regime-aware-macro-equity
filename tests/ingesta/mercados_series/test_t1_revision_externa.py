"""Arreglos de la revisión externa del Tema 1 (notebooks/fase2/revision_mercados, 2026-12-23).

E01/E02 (fechas oficiales del H.15 y la H.10), E05 (cota del paro en la RTD), E12 (errores de dato de un día), A5
(aviso del Banco Mundial) y las bajas de la lista curada.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest
import yaml

from ingesta.mercados_series import catalogo_agentes as ca
from ingesta.mercados_series import curada, visibilidad
from ingesta.mercados_series.fuentes import bce_rtd

RUTA_LISTA = visibilidad.RUTA_PUBLICACIONES.parent / "lista_curada.yaml"


# --- E01/E02: fechas oficiales de la Fed ------------------------------------------------------------------------------
@pytest.mark.parametrize("pub, dato, esperado", [
    ("fed_h15", "2015-02-13", "2015-02-18"),   # martes 17 cerrado por nieve (OPM): sale el miércoles
    ("fed_h15", "2015-03-04", "2015-03-06"),   # jueves 5 cerrado por nieve
    ("fed_h15", "2016-01-22", "2016-01-27"),   # ventisca: lunes 25 y martes 26 cerrados
    ("fed_h15", "2017-01-19", "2017-01-23"),   # toma de posesión el viernes 20
    ("fed_h15", "2021-01-19", "2021-01-21"),   # toma de posesión el miércoles 20
    ("fed_h15", "2010-06-02", "2010-06-03"),   # antes de 2014-03-31: la regla (hábil siguiente), sin cambios
    ("fed_h10", "2018-07-25", "2018-07-31"),   # la edición salió el martes sin festivo ni cierre
    ("fed_h10", "2016-01-20", "2016-01-27"),   # cierre de Washington: sale el miércoles
])
def test_fechas_oficiales_de_h15_y_h10(pub, dato, esperado):
    t = visibilidad.disponible_publicador(pub, dato)
    assert visibilidad.primera_decision(t).date() == pd.Timestamp(esperado).date()


def test_ajustar_fecha_oficial_solo_retrasa_y_respeta_el_tramo(tmp_path):
    f = tmp_path / "f.csv"
    f.write_text("# comentario\npublicador,fecha,origen\np,2020-01-02,x\np,2020-01-06,x\n", encoding="utf-8")
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 1, 3), ruta=f) == date(2020, 1, 6)
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 1, 2), ruta=f) == date(2020, 1, 2)
    assert visibilidad.ajustar_fecha_oficial("p", date(2019, 12, 31), ruta=f) == date(2019, 12, 31)   # antes del tramo
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 2, 3), ruta=f) == date(2020, 2, 3)       # después
    assert visibilidad.ajustar_fecha_oficial("p", date(2020, 1, 3), date(2020, 1, 4), ruta=f) == date(2020, 1, 3)
    assert visibilidad.ajustar_fecha_oficial("otro", date(2020, 1, 3), ruta=f) == date(2020, 1, 3)


def test_fichero_de_fechas_oficiales_versionado():
    t = pd.read_csv(visibilidad.RUTA_FECHAS_OFICIALES, comment="#")
    assert set(t["publicador"]) == {"fed_h15", "fed_h10"}
    assert t.loc[t["publicador"] == "fed_h15", "fecha"].min() >= "2014-03-31"
    for dia in ("2015-02-17", "2015-03-05", "2016-01-25", "2016-01-26", "2018-03-02", "2019-01-14", "2019-02-20",
                "2017-01-20", "2021-01-20"):
        assert dia not in set(t.loc[t["publicador"] == "fed_h15", "fecha"]), dia


# --- E05: cota inferior del paro en la RTD ----------------------------------------------------------------------------
def test_paro_rtd_descarta_lo_cargado_antes_de_t27():
    crudo = pd.DataFrame({
        "TIME_PERIOD": ["2006-11", "2006-12", "2006-12"], "OBS_VALUE": [7.6, 7.5, 7.5],
        "ACTION": ["Replace"] * 3, "VALID_TO": [None] * 3,
        "VALID_FROM": pd.to_datetime(["2007-01-10 12:00", "2007-01-10 12:00", "2007-03-07 12:00"], utc=True)})
    sin, _ = bce_rtd.versiones(crudo, "mensual")
    con, info = bce_rtd.versiones(crudo, "mensual", bce_rtd.SERIES_RTD[bce_rtd.ID_PARO]["cota_inferior_dias"])
    dic = con[con["fecha_referencia"] == pd.Timestamp("2006-12-01")]
    assert len(sin[sin["fecha_referencia"] == pd.Timestamp("2006-12-01")]) >= 1
    assert list(dic["vintage"]) == ["2007-03-07"] and info["anomalias_descartadas"] == 1
    assert (con["fecha_referencia"] == pd.Timestamp("2006-11-01")).any()        # t+41: se queda


# --- E12: errores de dato de un día -----------------------------------------------------------------------------------
def test_corregir_errores_dato_arrastra_el_dia_anterior():
    df = pd.DataFrame({"serie": ["fred:DEXTAUS"] * 3 + ["fred:OTRA"],
                       "fecha_referencia": pd.to_datetime(["2000-01-31", "2000-02-01", "2000-02-02", "2000-02-01"]),
                       "fecha_publicacion": pd.to_datetime(["2000-02-07"] * 4), "vintage": "unico",
                       "valor": [30.75, 31.75, 30.8, 1.0], "nota": [None, "x", None, None]})
    out, n = curada.corregir_errores_dato(df)
    assert n == 1 and out.loc[1, "valor"] == 30.75 and out.loc[1, "nota"].startswith("x; error de dato corregido")
    assert out.loc[[0, 2, 3], "valor"].tolist() == [30.75, 30.8, 1.0]
    assert (out["fecha_publicacion"] == df["fecha_publicacion"]).all()


def test_errores_dato_son_series_que_quedan():
    lista = yaml.safe_load(open(visibilidad.RUTA_PUBLICACIONES.parent / "lista_curada.yaml", encoding="utf-8"))["series"]
    for sid in curada.ERRORES_DATO:
        assert lista[sid]["decision"] == "queda", sid


# --- A5 y bajas -------------------------------------------------------------------------------------------------------
def test_banco_mundial_por_ediciones_del_wdi():
    assert ca._de_archivo_wdi("wb:DEU.NY.GDP.MKTP.KD.ZG")
    assert not ca._de_archivo_wdi("wb:XXX.NY.GDP.MKTP.KD.ZG") and not ca._de_archivo_wdi("fred:GDP")


def test_bajas_de_la_revision_externa():
    lista = yaml.safe_load(open(visibilidad.RUTA_PUBLICACIONES.parent / "lista_curada.yaml", encoding="utf-8"))
    s, p = lista["series"], lista["precios"]
    for sid in ("fred:DED3", "fred:DTWEXBGS", "fred:DTWEXAFEGS", "fred:TWEXAFEGSMTH", "fred:DCPF3M",
                "deriv:DCPF3M-DFF", "fred:CPFF", "ecb:EXR.D.ISK.EUR", "bis:WS_CBPOL.M.JP", "fred:DGS20",
                "fred:DTB1YR", "fred:USRECD", "fred:USREC"):
        assert s[sid]["decision"] == "fuera" and s[sid]["regla"] == "revision_externa_2026_12", sid
    assert s["ust:PAR.20Y"]["decision"] == "queda"
    assert p["NGAS.L"]["decision"] == p["ITPS.L"]["decision"] == "fuera"
    queda = {k for k, v in s.items() if v["decision"] == "queda"}
    assert not [k for k, v in s.items() if v["decision"] == "alias" and v.get("alias_de") not in queda]


# --- A3: correcciones de ALFRED en las series de FRED fechadas por regla ---------------------------------------------
def _obs(filas):
    from ingesta.mercados_series.contrato import FECHA
    df = pd.DataFrame(filas, columns=["fecha_referencia", "valor", "realtime_start", "realtime_end"])
    df["ausente"] = df["valor"].isna()
    for c in ("fecha_referencia", "realtime_start", "realtime_end"):
        df[c] = pd.to_datetime(df[c]).astype(FECHA)
    return df


def _regla(sid="fred:DGS10"):
    from ingesta.mercados_series import catalogo
    from ingesta.mercados_series.fuentes import fred
    e = catalogo.cargar_catalogo()[sid]
    vig = _obs([("2016-02-01", 1.95, "2016-02-02", None), ("2016-02-02", 1.87, "2016-02-03", None)])
    return e, fred.tabla_serie(sid, vig, e)


def test_aplicar_revisiones_primera_con_fecha_de_regla_y_correccion_despues():
    from ingesta.mercados_series.fuentes import alfred
    e, t = _regla()
    assert e["revisiones_alfred"]
    obs = _obs([("2016-02-01", 1.94, "2016-02-02", "2016-02-24"), ("2016-02-01", 1.95, "2016-02-25", None),
                ("2016-02-02", 1.87, "2016-02-03", None)])
    out, info = alfred.aplicar_revisiones(t, "fred:DGS10", obs, e)
    d1 = out[out["fecha_referencia"] == pd.Timestamp("2016-02-01")].sort_values("fecha_publicacion")
    assert list(d1["valor"]) == [1.94, 1.95]                                   # primero, el valor publicado entonces
    assert d1["fecha_publicacion"].iloc[0] == t.loc[t["fecha_referencia"] == pd.Timestamp("2016-02-01"),
                                                    "fecha_publicacion"].iloc[0]   # con la fecha de la regla
    assert d1["fecha_publicacion"].iloc[1] >= pd.Timestamp("2016-02-25")       # la corrección, cuando se publicó
    assert list(d1["metodo_publicacion"]) == ["calendario", "vintage_exacto"]
    assert (out["vintage"] != "unico").all() and info["correcciones"] == 1 and info["valores_primera_distintos"] == 1
    from ingesta.mercados_series.contrato import validar_series
    validar_series(out)


def test_diferencia_por_versiones_ve_lo_de_cada_dia():
    from ingesta.mercados_series import base
    ts = pd.Timestamp
    comp = pd.DataFrame({
        "serie": ["A", "A", "B"], "fecha_referencia": [ts("2020-01-01")] * 3,
        "fecha_publicacion": [ts("2020-01-02"), ts("2020-01-10"), ts("2020-01-05")],
        "disponible_utc": pd.to_datetime([None, None, None], utc=True), "valor": [3.0, 3.5, 1.0],
        "vintage": ["2020-01-02", "2020-01-10", "2020-01-05"]})
    v = base.diferencia_por_versiones(comp, "A", "B")
    assert list(v["fecha_publicacion"]) == [ts("2020-01-05"), ts("2020-01-10")]   # nunca antes de tener los dos
    assert list(v["valor"]) == [2.0, 2.5] and list(v["vintage"]) == ["2020-01-05", "2020-01-10"]


def test_fechas_curadas_no_dejan_una_correccion_antes_del_dato():
    import numpy as np
    from ingesta.mercados_series import preprocesado as pp
    base = pd.DataFrame({"serie": ["fred:DGS10"] * 2, "fecha_referencia": pd.to_datetime(["2004-01-05"] * 2),
                         "fecha_publicacion": pd.to_datetime(["2004-01-06", "2004-01-08"]),
                         "metodo_publicacion": ["calendario", "vintage_exacto"], "nota": [None, None],
                         "disponible_utc": pd.to_datetime([None, None], utc=True)})
    cur = pp.fechas_curadas(base, pp.cargar_plan(), pd.DataFrame(columns=["id", "seccion", "grupo", "regla", "corte"]))
    f = cur["fecha_publicacion_curada"].to_numpy(dtype="datetime64[ns]")
    assert f[0] > np.datetime64("2004-01-08")          # el H.15 antes de 2006-03-02 lleva + 7 días
    assert f[1] >= f[0]                                 # y la corrección no se ve antes que el dato


def test_catalogo_revisiones_alfred_solo_en_fred_con_regla():
    from ingesta.mercados_series import catalogo
    cat = catalogo.cargar_catalogo()
    marcadas = [s for s, e in cat.items() if e.get("revisiones_alfred")]
    assert len(marcadas) >= 50
    assert all(cat[s]["fuente"] == "fred_alfred" and cat[s]["metodo"] in ("calendario", "cierre_mercado", "lag_fijo")
               for s in marcadas)
    assert "vintage_exacto" in catalogo.metodos_admitidos(cat["fred:DGS10"])


def test_aplicar_revisiones_primera_en_punto_y_sin_version():
    """Revisión adversarial de A3: si ALFRED tenía '.', el valor no se ve en la fecha de la regla; los periodos sin
    versión en ALFRED no se sirven (llegan con la siguiente descarga); las correcciones, a las 23:59 de Nueva York."""
    from ingesta.mercados_series.fuentes import alfred
    e, t = _regla()
    obs = _obs([("2016-02-01", None, "2016-02-02", "2020-07-20"), ("2016-02-01", 1.95, "2020-07-21", None)])
    out, info = alfred.aplicar_revisiones(t, "fred:DGS10", obs, e)
    d1 = out[out["fecha_referencia"] == pd.Timestamp("2016-02-01")].sort_values("fecha_publicacion")
    assert d1["valor"].isna().iloc[0] and alfred.NOTA_PUNTO_ALFRED in d1["nota"].iloc[0]
    assert d1["valor"].iloc[1] == 1.95 and d1["fecha_publicacion"].iloc[1] == pd.Timestamp("2020-07-22")
    assert not (out["fecha_referencia"] == pd.Timestamp("2016-02-02")).any() and info["sin_version"] == 1


def test_aplicar_revisiones_base_quita_la_serie_sin_archivo():
    from ingesta.mercados_series.fuentes import alfred
    from ingesta.mercados_series import catalogo
    _e, t = _regla()

    class SinArchivo:
        pass
    import ingesta.mercados_series.fuentes.alfred as a
    viejo = a.observaciones_alfred
    a.observaciones_alfred = lambda *_x, **_k: None
    try:
        out, info = alfred.aplicar_revisiones_base(t, catalogo.cargar_catalogo(), SinArchivo())
    finally:
        a.observaciones_alfred = viejo
    assert out.empty and info["fred:DGS10"]["quitada"]


# --- C1 a C4 (2026-12-23) ----------------------------------------------------------------------------------------------
def test_c2_lo_anterior_a_alfred_se_ve_desde_el_primer_vintage():
    from ingesta.mercados_series import catalogo, preprocesado as pp
    f = pp.primer_vintage_visible([f"{catalogo.NOTA_PREVIA_ALFRED} (2011-07-07)", None,
                                   f"{catalogo.NOTA_PRIMERA_EDICION} (2005-09); French"])
    assert f[0] == np.datetime64("2011-07-08") and np.isnat(f[1]) and f[2] == np.datetime64("2005-10-01")


def test_c4_empalme_sin_ajuste_sin_solape_y_sin_revelar_antes():
    from ingesta.mercados_series import curada
    ts = pd.Timestamp
    refs = [ts("2019-08-30"), ts("2019-09-01"), ts("2019-09-02"), ts("2019-10-01"), ts("2019-10-01")]
    cur = pd.DataFrame({"serie": ["P", "P", "P", "P", "K"], "fecha_referencia": refs,
                        "fecha_publicacion": [ts("2019-09-02"), ts("2019-09-03"), ts("2019-09-03"), ts("2019-10-02"),
                                              ts("2019-10-03")],
                        "disponible_utc": pd.to_datetime([None] * 5, utc=True),
                        "valor": [0.4, 0.42, 0.45, 0.5, -0.5], "unidad": ["% anual"] * 5, "nota": [None] * 5,
                        "vintage": ["unico"] * 5})
    e = curada.empalmar_historia_previa(cur, {"P": {"decision": "queda", "completa_a": "K", "empalme": True}})
    assert list(e["serie"]) == ["K", "K"] and list(e["valor"]) == [0.4, 0.45]   # tal cual, antes de K, sin domingo
    assert (e["fecha_publicacion"] == ts("2019-10-03")).all()                   # K no se ve antes de existir
    assert e["nota"].str.contains("empalme").all()
    assert curada.empalmar_historia_previa(cur, {"P": {"decision": "queda", "completa_a": "K"}}).empty


def test_c1_archivo_oficial_de_french_txt_y_fecha(tmp_path):
    import io
    import zipfile
    from ingesta.mercados_series.fuentes import academicos as ac
    txt = ("This file was created by CMPT_ME_BEME_RETS using the 200506 CRSP database.\n\n"
           "        Mkt-RF     SMB     HML      RF\n192607    2.62   -2.16   -2.92    0.22\n"
           "192608    2.56   -1.49    4.88    0.25\n\n Annual Factors: January-December\n")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("F-F_Research_Data_Factors.txt", txt)
    df, info = ac.leer_french(b.getvalue())
    assert list(df.columns) == ["Mkt-RF", "SMB", "HML", "RF"] and len(df) == 2 and info["crsp"] == "200506"
    assert ac.fecha_edicion_archivo("2005-08") == pd.Timestamp("2005-09-01 04:00", tz="UTC")   # nunca antes
    html = ('<a href="Historical_Archives/08 2005 Update/ftp/F-F_Research_Data_Factors_TXT.zip">x</a>'
            '<a href="Historical_Archives/08 2015 Update/ftp/F-F_Research_Data_Factors_TXT.zip">x</a>'
            '<a href="Historical_Archives/08 2015 Update/ftp/F-F_Research_Data_Factors_CSV.zip">x</a>')
    e = ac.enlaces_archivo_french(html)
    assert [x["etiqueta"] for x in e] == ["2005-08", "2015-08"] and e[1]["formato"] == "CSV"


def test_c1_c3_lista_y_wdi():
    from ingesta.mercados_series import catalogo
    from ingesta.mercados_series.fuentes import wdi_archivo
    lista = yaml.safe_load(RUTA_LISTA.read_text(encoding="utf-8"))["series"]
    cat = catalogo.cargar_catalogo()
    quedan = [s for s, e in lista.items() if e["decision"] == "queda"]
    # ninguna revisable sin versiones (salvo Ken French mensual, con su archivo oficial)
    sin = [s for s in quedan if cat[s].get("revisable") and cat[s]["metodo"] != "vintage_exacto"
           and cat[s]["fuente"] not in ("worldbank",) and s != "ff:F3M.Mkt-RF"]
    assert not sin, sin
    assert wdi_archivo.METODO_EDICION == "vintage_exacto"
    assert "vintage_exacto" in catalogo.metodos_admitidos(cat["wb:DEU.NY.GDP.MKTP.KD.ZG"])
    assert {s for s, e in lista.items() if e.get("empalme")} == {"ecb:EONIA", "fred:DFF"}   # LONGRATE fuera (interpolada)


def test_pasada_definitiva_plan_completo_y_en_orden():
    """La pasada definitiva (revisión del 2026-12-23): archivos de French y del WDI antes de la base, construir-base con
    --reemplazar, preprocesado antes de curar, y nombres únicos (para reanudar con --desde)."""
    from ingesta.mercados_series import pasada_definitiva as pd_, refrescar
    for todo in (False, True):
        ps = pd_.pasos(pd.Timestamp("2026-11-13"), refrescar_todo=todo)
        nombres = [p.nombre for p in ps]
        assert len(nombres) == len(set(nombres))
        i = {n: k for k, n in enumerate(nombres)}
        assert i["archivo-french"] < i["construir-base"] and i["archivo-wdi"] < i["construir-base"]
        assert i["preprocesado"] < i["curar"] < i["curar-precios"]
        assert "--reemplazar" in ps[i["construir-base"]].argv
    r = [p.nombre for p in refrescar.pasos(pd.Timestamp("2026-11-13"), reemplazar=True)]
    assert r.index("preprocesado") < r.index("curar") and "archivo-french" in r and "archivo-wdi" in r


# --- ALFRED por tramos (más de 2000 vintages por petición: FRED responde 400) -------------------------------------
def test_alfred_por_tramos_da_lo_mismo_que_la_peticion_unica(tmp_path):
    from ingesta.mercados_series.fuentes import alfred
    from ingesta.mercados_series.fuentes.fred import ClienteFred, ErrorFred
    dias = [str(d.date()) for d in pd.date_range("2020-01-01", periods=9)]
    fila = lambda d, v, i, f: {"date": d, "value": v, "realtime_start": i, "realtime_end": f}  # noqa: E731
    fin = "9999-12-31"
    todo = [fila("2019-12-01", "1.0", dias[0], fin),                                     # cruza todos los bordes
            fila("2019-12-02", "2.0", dias[1], dias[2]), fila("2019-12-02", "2.5", dias[3], fin),  # cambia en el borde
            fila("2019-12-03", ".", dias[2], dias[3]), fila("2019-12-03", "3.0", dias[4], fin),
            fila("2019-12-04", "4.0", dias[8], fin)]                                     # solo en el último tramo
    unicas = []

    def transporte(url, p):
        ini, hasta = p["realtime_start"], p["realtime_end"]
        if url.endswith("vintagedates"):
            return {"count": len(dias), "vintage_dates": dias}
        if ini == alfred.INICIO_ALFRED and hasta == fin:
            unicas.append(1)
            raise RuntimeError("400 Client Error: Bad Request")
        obs = [o | {"realtime_start": max(o["realtime_start"], ini), "realtime_end": min(o["realtime_end"], hasta)}
               for o in todo if o["realtime_start"] <= hasta and o["realtime_end"] >= ini]
        return {"count": len(obs), "observations": obs}

    cli = ClienteFred("clave", transporte=transporte, carpeta=tmp_path)
    assert alfred.observaciones_por_tramos(cli, "X", por_tramo=3) == todo
    assert alfred.archivo_completo(cli, "X")[1] == todo     # la unión se lee como la descarga única
    with pytest.raises(ErrorFred):                          # un 400 con pocas vintages es otro error: no se tapa
        alfred._observaciones(cli, "Y")
    assert unicas == [1]


# --- Examen con el corpus: descuenta solo las correcciones declaradas -------------------------------------------
@pytest.fixture
def examen_revision(monkeypatch):
    import importlib

    from ingesta.comun.rutas import ROOT
    monkeypatch.syspath_prepend(str(ROOT / "notebooks" / "fase2" / "revision_mercados"))
    return importlib.import_module("examen.datos"), importlib.import_module("examen.familias.fred_medidas")


def test_examen_deshace_solo_lo_declarado(examen_revision):
    datos, _ = examen_revision
    ref = pd.to_datetime(["2020-01-01", "2020-01-01", "2020-02-01"])
    t = pd.DataFrame({"serie": "X", "fecha_referencia": ref, "vintage": ["2020-02-10", "2021-01-10", "2020-03-10"],
                      "valor": [5000.0, 5000.0, 7000.0]})
    plan = {"escalas_por_vintage": {"series": [{"serie": "X", "antes_de_vintage": "2021-01-01", "factor": 1000.0}]}}
    base = t.assign(valor=[5.0, 5000.0, 9.0])
    assert datos.valores_de_la_fuente(t, base, plan, {})["valor"].tolist() == [5.0, 5000.0, 7.0]   # el 7 ≠ 9 se ve
    sin = {"escalas_por_vintage": {"series": []}}
    assert datos.valores_de_la_fuente(t, base, sin, {})["valor"].tolist() == [5000.0, 5000.0, 7000.0]
    err = datos.valores_de_la_fuente(t, base, sin, {"X": {"2020-02-01": "tick malo"}})
    assert err["valor"].tolist() == [5000.0, 5000.0, 9.0]                                       # solo ese día


@pytest.mark.parametrize("desvio, distinto", [(0.0, False), (5e-8, False), (2e-7, True), (0.01, True)])
def test_examen_admite_el_redondeo_de_la_web_y_nada_mas(examen_revision, desvio, distinto):
    _, medidas = examen_revision
    d = pd.to_datetime(["2020-01-01"])
    tr = pd.DataFrame({"date": d, "value": [0.1234567], "realtime_start": pd.to_datetime(["2020-02-01"]),
                       "realtime_end": pd.to_datetime([None])})
    t = pd.DataFrame({"fecha_referencia": d, "fecha_publicacion": pd.to_datetime(["2020-02-01"]), "vintage": "2020-02-01",
                      "valor": [0.1234567 + desvio]})
    assert bool(medidas.fuga(tr, t, "dif")["distinto"].iloc[0]) is distinto
    # publicado el día en que se bajó la referencia o después: esa copia de ALFRED no podía tenerlo y no se juzga
    assert not medidas.fuga(tr, t, "dif", t["fecha_publicacion"].min())["distinto"].any()
    assert bool(medidas.fuga(tr, t, "dif", t["fecha_publicacion"].max() + pd.Timedelta(days=1))["distinto"].iloc[0]) is distinto


def _vista(valores, dias, vintage="unico"):
    d = pd.DatetimeIndex(dias)
    return pd.DataFrame({"serie": "fred:X", "fecha_referencia": d, "fecha_publicacion": d + pd.Timedelta(days=1),
                         "vintage": vintage, "valor": np.asarray(valores, float), "nota": None})


def test_examen_senala_una_edicion_que_no_se_parece_a_la_anterior(examen_revision):
    import importlib
    generico = importlib.import_module("examen.generico")
    meses = pd.date_range("2010-01-01", periods=60, freq="MS")
    x = np.random.default_rng(0).normal(size=60)
    buena, revisada = _vista(x, meses, "2015-01-01"), _vista(x + 0.05, meses, "2015-02-01")
    corrida = _vista(np.roll(x, 3), meses, "2015-03-01")
    for i, t in enumerate((buena, revisada, corrida)):
        t["fecha_publicacion"] = pd.Timestamp("2015-01-01") + pd.DateOffset(months=i)
    todo, sana = pd.concat([buena, revisada, corrida]), pd.concat([buena, revisada])
    ven = (None, pd.Timestamp("2020-01-01"))
    assert generico.ediciones_raras(todo, ven) == ["2015-03-01"]
    assert generico.ediciones_raras(sana, ven) == []


def test_examen_usa_las_sesiones_reales_de_la_bolsa(examen_revision, monkeypatch):
    import importlib
    generico = importlib.import_module("examen.generico")
    a, b = pd.Timestamp("2001-09-10"), pd.Timestamp("2001-09-18")
    con = generico.periodos_esperados(a, b, "diaria", pd.DatetimeIndex([a, b]))
    monkeypatch.setattr(generico, "SESIONES", pd.DatetimeIndex(["2001-09-10", "2001-09-17", "2001-09-18"]))
    sin = generico.periodos_esperados(a, b, "diaria", pd.DatetimeIndex([a, b]))
    assert len(con) == 7 and len(sin) == 3   # del 11 al 14 la bolsa no abrió: no son huecos


def test_examen_no_divide_por_ruido_de_coma_flotante(examen_revision):
    import importlib
    generico = importlib.import_module("examen.generico")
    x = np.full(120, 8.0) + np.tile([0, 1e-15], 60)
    x[60:] += 0.1
    t = _vista(x, pd.date_range("2005-01-01", periods=120, freq="MS"))
    _, o = generico.outliers(t, pd.Timestamp("2020-01-01"), (None, pd.Timestamp("2020-01-01")))
    assert abs(o.get("z_max") or 0) < 1e3


def test_examen_no_senala_una_revision_grande_que_se_queda(examen_revision):
    import importlib
    generico = importlib.import_module("examen.generico")
    meses = pd.date_range("2010-01-01", periods=60, freq="MS")
    r = np.random.default_rng(1)
    partes = [_vista(x, meses, v) for x, v in zip((r.normal(size=60), *([r.normal(size=60)] * 2)),
                                                  ("2015-01-01", "2015-02-01", "2015-03-01"))]
    for i, t in enumerate(partes):
        t["fecha_publicacion"] = pd.Timestamp("2015-01-01") + pd.DateOffset(months=i)
    assert generico.ediciones_raras(pd.concat(partes), (None, pd.Timestamp("2020-01-01"))) == []
