"""Tests de la Real-Time Database del BCE (``fuentes.bce_rtd``): PIB, HICP y paro de la zona euro por vintage.

Sin red: CSV sintéticos pequeños con el formato del RTD (``includeHistory=true``: ``ACTION, VALID_FROM, VALID_TO``).
Cubren el parseo de versiones, el margen de un hábil TARGET, la anomalía de carga anticipada, lo anterior a la
primera vintage, la tasa interanual calculada dentro de cada vintage, la descarga reanudable (transporte
sintético), el TimeGate (``get_serie`` nunca devuelve una versión posterior y da la primera publicación, no la
revisada) y que la curada sirve el canónico nuevo con el alias. El test ``live`` baja un tramo real.
"""
from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest

from ingesta.mercados_series import almacen, base, catalogo, catalogo_agentes, curada, preprocesado, tools
from ingesta.mercados_series.contrato import validar_series
from ingesta.mercados_series.fuentes import bce_rtd as r
from ingesta.mercados_series.fuentes.bce import parsear_csv

HICP = "ecbrtd:M.S0.N.P_C_OV.A"
PIB_NIVEL = r.ID_PIB_NIVEL
PIB = r.ID_PIB_INTERANUAL
CABECERA = "KEY,FREQ,REF_AREA,ADJUSTMENT,RT_ECON_CONCEPT,RT_DENOM,TIME_PERIOD,OBS_VALUE,TITLE,ACTION,VALID_FROM,VALID_TO"


def _csv(clave: str, filas: list[tuple]) -> str:
    """``filas``: ``(periodo, valor | None, accion, valid_from | '', valid_to | '')`` → CSV del RTD."""
    f, area, aj, concepto, denom = clave.split(".")
    lineas = [CABECERA]
    for periodo, valor, accion, vf, vt in filas:
        v = "" if valor is None else repr(float(valor))
        lineas.append(f"RTD.{clave},{f},{area},{aj},{concepto},{denom},{periodo},{v},titulo,{accion},{vf},{vt}")
    return "\n".join(lineas) + "\n"


# Crudo sintético del HICP: primera vintage (2001-01-03) con tres meses, revisiones y casos raros.
HICP_FILAS = [
    ("2000-10", 2.7, "Replace", "2001-01-03T13:30:00Z", "2001-02-07T13:30:00Z"),
    ("2000-11", 2.9, "Replace", "2001-01-03T13:30:00Z", "2001-02-07T13:30:00Z"),
    ("2000-12", 2.6, "Replace", "2001-01-03T13:30:00Z", ""),
    # vintage 2: 2000-10 igual (se compacta), 2000-11 revisado, 2001-01 nuevo
    ("2000-10", 2.7, "Replace", "2001-02-07T13:30:00Z", ""),
    ("2000-11", 3.0, "Replace", "2001-02-07T13:30:00Z", ""),
    ("2001-01", 2.4, "Replace", "2001-02-07T13:30:00Z", "2001-02-07T15:00:00Z"),
    # mismo día, otra versión de 2001-01: gana la última
    ("2001-01", 2.5, "Replace", "2001-02-07T15:00:00Z", "2001-03-07T14:30:00Z"),
    # recarga: Delete y Replace un segundo después (no es un borrado)
    ("2001-01", None, "Delete", "", "2001-03-07T14:30:00Z"),
    ("2001-01", 2.5, "Replace", "2001-03-07T14:30:01Z", ""),
    # anomalía: versión cargada más de 3 días antes del fin de su periodo (HICP 2007-01 con VALID_FROM 2007-01-10)
    ("2007-01", 1.9, "Replace", "2007-01-10T13:30:00Z", "2007-02-28T13:30:00Z"),
    ("2007-01", 1.8, "Replace", "2007-02-28T13:30:00Z", ""),
    # carga UN DÍA ANTES de la nota de prensa (2020-04-29, nota el 2020-04-30): con el margen, visible el 30
    ("2020-04", 0.4, "Replace", "2020-04-29T12:30:00Z", ""),
]


@pytest.fixture
def crudo_hicp() -> pd.DataFrame:
    return parsear_csv(_csv("M.S0.N.P_C_OV.A", HICP_FILAS))


@pytest.fixture
def tabla_hicp(crudo_hicp) -> pd.DataFrame:
    return r.tabla_rtd({HICP: crudo_hicp})


# --- Parseo de versiones ---------------------------------------------------------------------------
def test_versiones_parseo(crudo_hicp):
    v, info = r.versiones(crudo_hicp, "mensual")
    clave = {(str(f.date())[:7], vin): val for f, vin, val in zip(v["fecha_referencia"], v["vintage"], v["valor"])}
    # 2000-10: una sola versión (la de la vintage 2 tiene el mismo valor: compactada)
    assert [k for k in clave if k[0] == "2000-10"] == [("2000-10", "2001-01-03")]
    # 2000-11: revisión en la vintage 2
    assert clave[("2000-11", "2001-01-03")] == 2.9 and clave[("2000-11", "2001-02-07")] == 3.0
    # 2001-01: dos versiones el mismo día → la última; la recarga del 2001-03-07 tiene el mismo valor: fuera
    assert clave[("2001-01", "2001-02-07")] == 2.5 and ("2001-01", "2001-03-07") not in clave
    assert info["mismo_dia"] == 1 and info["recargas_ignoradas"] == 1 and info["borradas_sin_reposicion"] == 0
    assert info["sin_cambio"] >= 2
    # vintage = día de VALID_FROM en Fráncfort
    assert set(v["vintage"]) == {"2001-01-03", "2001-02-07", "2007-02-28", "2020-04-29"}


def test_anomalia_de_carga_anticipada_descartada(crudo_hicp):
    v, info = r.versiones(crudo_hicp, "mensual")
    ene07 = v[v["fecha_referencia"] == pd.Timestamp("2007-01-01")]
    assert info["anomalias_descartadas"] == 1
    assert list(ene07["vintage"]) == ["2007-02-28"] and list(ene07["valor"]) == [1.8]


def test_borrado_sin_reposicion_deja_fila_nula():
    crudo = parsear_csv(_csv("M.S0.N.P_C_OV.A", [
        ("2010-01", 1.0, "Replace", "2010-02-03T13:30:00Z", "2010-03-03T13:30:00Z"),
        ("2010-01", None, "Delete", "", "2010-03-03T13:30:00Z"),
        ("2010-02", 1.1, "Replace", "2010-03-03T13:30:00Z", "")]))
    t = r.tabla_rtd({HICP: crudo})
    nula = t[t["valor"].isna()]
    assert len(nula) == 1 and nula["vintage"].iloc[0] == "2010-03-03"
    assert r.NOTA_BORRADA in nula["nota"].iloc[0]


# --- Fechas: margen de un hábil TARGET -----------------------------------------------------------------
def test_margen_un_habil_target(tabla_hicp):
    t = tabla_hicp.set_index(["fecha_referencia", "vintage"])
    # cargada el 2020-04-29 (un día ANTES de la nota de prensa de Eurostat del 30): visible el 30, no el 29
    assert t.loc[(pd.Timestamp("2020-04-01"), "2020-04-29"), "fecha_publicacion"] == pd.Timestamp("2020-04-30")
    # disponible_utc = 00:00 de Fráncfort del hábil TARGET siguiente (posterior a VALID_FROM)
    disp = t.loc[(pd.Timestamp("2020-04-01"), "2020-04-29"), "disponible_utc"]
    assert disp == pd.Timestamp("2020-04-30 00:00", tz="Europe/Berlin")
    assert (tabla_hicp["metodo_publicacion"] == "vintage_exacto").all()
    assert (tabla_hicp["fuente"] == "bce_rtd").all()


def test_margen_salta_festivos_target():
    crudo = parsear_csv(_csv("M.S0.N.P_C_OV.A", [("2026-11", 2.1, "Replace", "2026-12-24T13:30:00Z", "")]))
    t = r.tabla_rtd({HICP: crudo})
    # 24-dic (jueves) → 25 y 26 son festivos TARGET y 26-27 fin de semana: lunes 28
    assert t["fecha_publicacion"].iloc[0] == pd.Timestamp("2026-12-28")


def test_contrato_coherente(tabla_hicp):
    validar_series(tabla_hicp)           # fecha_publicacion == primera_decision(disponible_utc)
    vf = pd.Timestamp("2001-02-07T15:00:00Z")
    fila = tabla_hicp[(tabla_hicp["vintage"] == "2001-02-07")].iloc[0]
    assert fila["disponible_utc"] > vf


# --- Lo anterior a la primera vintage ------------------------------------------------------------------
def test_anterior_a_la_primera_vintage(tabla_hicp):
    t = tabla_hicp
    primeras = t[t["vintage"] == "2001-01-03"]
    assert len(primeras) == 3
    assert primeras["nota"].str.contains("anterior al RTD", regex=False).all()
    assert (primeras["fecha_publicacion"] == pd.Timestamp("2001-01-04")).all()
    # las posteriores no llevan la nota
    assert not t[t["vintage"] != "2001-01-03"]["nota"].fillna("").str.contains("anterior al RTD").any()


# --- PIB: tasa interanual dentro de cada vintage ------------------------------------------------------
def _nivel_pib() -> pd.DataFrame:
    trimestres = [f"{a}-Q{q}" for a in (2000, 2001) for q in (1, 2, 3, 4)]
    v1 = [100, 101, 102, 103, 104, 105, 106, 107]                 # vintage 1 (2002-02-06), base A
    filas = [(p, x, "Replace", "2002-02-06T13:30:00Z", "") for p, x in zip(trimestres, v1)]
    # vintage 2: cambio de año base (todo ×1,1) y revisión SOLO de 2000-Q2 (x_{t-4} de 2001-Q2)
    v2 = [x * 1.1 for x in v1]
    v2[1] = 101.5 * 1.1
    filas += [(p, x, "Replace", "2002-03-06T13:30:00Z", "") for p, x in zip(trimestres, v2)]
    # vintage 3: nuevo trimestre 2002-Q1
    filas += [("2002-Q1", 108 * 1.1, "Replace", "2002-05-08T13:30:00Z", "")]
    return r.tabla_rtd({PIB_NIVEL: parsear_csv(_csv("Q.S0.S.G_GDPM_TO_C.E", filas))})


def test_interanual_dentro_de_cada_vintage():
    nivel = _nivel_pib()
    tasa = validar_series(r.interanual_por_vintage(nivel))
    t = tasa.set_index(["fecha_referencia", "vintage"])["valor"]
    q = pd.Timestamp
    # vintage 1: 2001-Q1 = 104/100
    assert np.isclose(t[(q("2001-01-01"), "2002-02-06")], 4.0)
    # el cambio de base (×1,1) no cambia la tasa: 2001-Q1 no tiene fila en la vintage 2
    assert (q("2001-01-01"), "2002-03-06") not in t.index
    # revisar x_{t-4} (2000-Q2) cambia la tasa de 2001-Q2 aunque 2001-Q2 no se revise
    assert np.isclose(t[(q("2001-04-01"), "2002-02-06")], 100 * (105 / 101 - 1))
    assert np.isclose(t[(q("2001-04-01"), "2002-03-06")], 100 * (105 / 101.5 - 1))
    # nuevo trimestre en la vintage 3, con el nivel de t-4 de la instantánea de la vintage 3
    assert np.isclose(t[(q("2002-01-01"), "2002-05-08")], 100 * (108 / 104 - 1))
    # 2000 no tiene t-4: sin filas
    assert tasa["fecha_referencia"].min() == q("2001-01-01")
    # fechas = las del nivel de la misma vintage
    fn = nivel.groupby("vintage")["fecha_publicacion"].min()
    assert (tasa["fecha_publicacion"].to_numpy() == fn.reindex(tasa["vintage"]).to_numpy()).all()
    assert tasa["nota"].str.contains("dentro de cada vintage").all()


def test_base_deriva_pib_ea_vintages():
    cat = catalogo.cargar_catalogo()
    b, n = base.derivar_pib_ea_vintages(_nivel_pib(), cat)
    assert n > 0 and set(b["serie"]) == {PIB_NIVEL, PIB}
    catalogo.validar_contra_catalogo(validar_series(b), base.catalogo_efectivo(cat))
    # sin el nivel en la base, no hace nada
    assert base.derivar_pib_ea_vintages(b[b["serie"] == "otra"], cat)[1] == 0


# --- Descarga reanudable (transporte sintético) ------------------------------------------------------
def test_descarga_reanudable_y_tramo_partido(tmp_path):
    llamadas = []

    def transporte(url, params):
        llamadas.append((url, params["startPeriod"], params["endPeriod"]))
        if params["startPeriod"] == "2000-01" and params["endPeriod"] == "2001-12":
            raise r.ErrorRtd("HTTP 504")                       # el tramo entero no responde: se parte
        return _csv("M.S0.N.P_C_OV.A", [(params["startPeriod"], 1.0, "Replace", "2001-01-03T13:30:00Z", "")])

    raiz = tmp_path / "crudo" / "bce_rtd"
    kw = dict(raiz=raiz, series=[HICP], transporte=transporte, hoy="2026-12-22", desde=1998, hasta=2001, anios=2,
              pausa=0, registro=lambda m: None)
    carpeta = r.descargar(**kw)
    n1 = len(llamadas)
    pedidas = [(a, b) for _, a, b in llamadas]
    # tramo 1998-1999 bien; 2000-2001 falla 2 veces (2 intentos) y se parte en 2000 y 2001
    assert pedidas.count(("2000-01", "2001-12")) == 2 and ("2000-01", "2000-12") in pedidas
    assert ("2001-01", "2001-12") in pedidas
    assert (carpeta / "manifiesto.json").exists()
    m = r._manifiesto(carpeta)
    assert m["series"][HICP]["completa"] and not m["completa"]     # faltan las otras dos series
    assert m["series"][HICP]["ficheros"] == ["M.S0.N.P_C_OV.A_1998-01_1999-12.csv", "M.S0.N.P_C_OV.A_2000-01_2000-12.csv",
                                              "M.S0.N.P_C_OV.A_2001-01_2001-12.csv"]
    # reanudar: la serie ya está, no se repite ninguna petición
    r.descargar(**kw)
    assert len(llamadas) == n1
    with pytest.raises(FileNotFoundError):                    # sin descarga completa, sin_red no inventa
        r.leer_descarga(raiz)
    crudos = r.leer_descarga(carpeta=carpeta)
    assert set(crudos) == {HICP} and len(crudos[HICP]) == 3


def test_cache_por_defecto_en_el_corpus(tmp_path, monkeypatch):
    monkeypatch.setenv("INGESTA_CORPUS_DIR", str(tmp_path / "corpus"))
    monkeypatch.setattr(almacen, "corpus_dir", lambda tema=None: tmp_path / "corpus" / (tema or ""))
    assert r.carpeta_crudo() == tmp_path / "corpus" / "mercados_series" / "crudo" / "bce_rtd"


# --- TimeGate ------------------------------------------------------------------------------------------
def test_timegate_get_serie_primera_publicacion_no_la_revisada(tabla_hicp):
    # El 2001-01-04 (decisión del hábil siguiente a la primera vintage): 2000-11 = 2,9 (primera publicación)
    d = tools.get_serie(HICP, "2001-01-04", base=tabla_hicp).datos.set_index("fecha_referencia")["valor"]
    assert d[pd.Timestamp("2000-11-01")] == 2.9 and pd.Timestamp("2001-01-01") not in d.index
    # El 2001-02-07 (día de la carga de la vintage 2): aún NO se ve (margen de un hábil)
    d = tools.get_serie(HICP, "2001-02-07", base=tabla_hicp).datos.set_index("fecha_referencia")["valor"]
    assert d[pd.Timestamp("2000-11-01")] == 2.9
    # El 2001-02-08: la revisión
    d = tools.get_serie(HICP, "2001-02-08", base=tabla_hicp).datos.set_index("fecha_referencia")["valor"]
    assert d[pd.Timestamp("2000-11-01")] == 3.0 and d[pd.Timestamp("2001-01-01")] == 2.5
    # Antes de la primera vintage: nada (KeyError neutro)
    with pytest.raises(KeyError):
        tools.get_serie(HICP, "2001-01-03", base=tabla_hicp)


def test_timegate_nunca_una_version_posterior(tabla_hicp):
    for f in pd.date_range("2001-01-01", "2020-06-01", freq="17D"):
        try:
            d = tools.get_serie(HICP, f, base=tabla_hicp).datos
        except KeyError:
            continue
        vis = tabla_hicp[tabla_hicp["fecha_publicacion"] <= f]
        assert (pd.to_datetime(d["vintage"]) <= f).all()
        ultima = vis.sort_values("fecha_publicacion").drop_duplicates("fecha_referencia", keep="last")
        assert set(d["vintage"]) <= set(ultima["vintage"])


# --- Curada: canónico nuevo con el alias -------------------------------------------------------------
def test_lista_curada_canonicos_nuevos():
    lista = preprocesado.cargar_lista()
    for sid in (PIB, HICP, "ecbrtd:M.S0.S.L_UNETO.F"):
        assert lista[sid]["decision"] == "queda" and lista[sid]["rol"] == "canonico", sid
    al = curada.tabla_alias(lista).set_index("alias")["canonico"]
    assert al["eurostat:namq_10_gdp.Q.CLV_PCH_SM.SCA.B1GQ.EA"] == PIB
    assert al["eurostat:HICP_EMP.EA"] == HICP and al["ecb:HICP.M.U2.N.000000.4D0.ANR"] == HICP
    assert al["ecb:LFSI.M.U2.S.UNEHRT.TOTAL0.15_74.T"] == "ecbrtd:M.S0.S.L_UNETO.F"
    # todo alias apunta a una serie que queda (sin cadenas)
    assert all(lista[c]["decision"] == "queda" for c in al)
    cat = catalogo.cargar_catalogo()
    assert catalogo.resolver("PIB_EA", cat) == PIB and catalogo.resolver("HICP_EA", cat) == HICP
    assert catalogo.resolver("PARO_EA", cat) == "ecbrtd:M.S0.S.L_UNETO.F"


def test_curada_sirve_el_canonico_nuevo_con_el_alias(tmp_path, monkeypatch, tabla_hicp):
    def corpus_dir(tema=None):
        p = tmp_path / "corpus" / tema if tema else tmp_path / "corpus"
        p.mkdir(parents=True, exist_ok=True)
        return p
    monkeypatch.setattr(almacen, "corpus_dir", corpus_dir)
    almacen.escribir_series(tabla_hicp, almacen.ruta_series(curada=True))
    curada.tabla_alias(preprocesado.cargar_lista()).to_parquet(almacen.ruta_alias(), index=False)
    for pedido in ("eurostat:HICP_EMP.EA", "HICP_EA"):
        res = tools.get_serie(pedido, "2001-02-08", base="curada")
        assert res.serie == HICP and res.fuente == "bce_rtd"
        assert res.datos.set_index("fecha_referencia")["valor"][pd.Timestamp("2000-11-01")] == 3.0
    res = tools.get_serie("eurostat:HICP_EMP.EA", "2001-02-08", base="curada")
    assert any(f"alias de {HICP}" in a for a in res.avisos)


def test_aviso_del_catalogo_de_agentes_dice_rtd():
    assert "RTD del BCE" in catalogo_agentes._aviso_vintages("bce_rtd")
    assert "ALFRED" not in catalogo_agentes._aviso_vintages("bce_rtd")
    assert "ALFRED" not in catalogo_agentes._aviso_vintages("oecd")
    assert catalogo_agentes._aviso_vintages("fred_alfred") == "vintages exactos de ALFRED"


# --- Live (opcional) ---------------------------------------------------------------------------------
@pytest.mark.live
def test_live_rtd_un_tramo(tmp_path):
    cli = r.ClienteRtd(tmp_path)
    texto = cli.tramo("M.S0.N.P_C_OV.A", "2008-09", "2008-10")
    crudo = parsear_csv(texto)
    assert {"VALID_FROM", "ACTION"} <= set(crudo.columns) and len(crudo) > 10
    t = r.tabla_rtd({HICP: crudo})
    assert t["fecha_publicacion"].min() > pd.Timestamp("2008-09-30")
    assert io.StringIO(texto).readline().startswith("KEY,")


# --- Relleno de los huecos del paro con las vintages de Eurostat -----------------------------------------
PARO = r.ID_PARO


def _paro_con_hueco():
    """RTD con vintages el 2024-01-24 y el 2024-03-06 y, tras un hueco, el 2025-07-23; Eurostat publica cada mes."""
    filas = [("2023-11", 6.5, "Replace", "2024-01-24T13:30:00Z", ""), ("2023-12", 6.4, "Replace", "2024-01-24T13:30:00Z", ""),
             ("2024-01", 6.4, "Replace", "2024-03-06T13:30:00Z", ""),
             ("2024-01", 6.5, "Replace", "2025-07-23T13:30:00Z", ""), ("2024-02", 6.5, "Replace", "2025-07-23T13:30:00Z", ""),
             ("2024-03", 6.4, "Replace", "2025-07-23T13:30:00Z", "")]
    crudo = parsear_csv(_csv("M.S0.S.L_UNETO.F", filas))
    relleno = pd.DataFrame({
        "fecha_referencia": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-01-01", "2024-02-01", "2024-03-01",
                                            "2023-11-01"]),
        "vintage": ["2024-03-01", "2024-04-03", "2024-04-03", "2024-04-03", "2024-05-03", "2024-01-09"],
        "valor": [6.4, 6.5, 6.4, 6.5, 6.5, 6.5]})
    return crudo, relleno


def test_relleno_solo_dentro_de_los_huecos():
    crudo, relleno = _paro_con_hueco()
    t = r.tabla_rtd({PARO: crudo, r.CLAVE_RELLENO: relleno})
    eu = t[t["nota"].fillna("").str.contains("vintage de Eurostat")]
    # solo las vintages publicadas DENTRO del hueco (2024-03-06, 2025-07-23): 2024-04-03 y 2024-05-03
    assert set(eu["vintage"]) == {"2024-04-03", "2024-05-03"}
    # fechadas con su publicación: 11:00 de Luxemburgo del mismo día (decisión de ese día)
    f = eu.set_index(["fecha_referencia", "vintage"])["fecha_publicacion"]
    assert f[(pd.Timestamp("2024-02-01"), "2024-04-03")] == pd.Timestamp("2024-04-03")
    assert (eu["metodo_publicacion"] == "vintage_exacto").all() and (eu["fuente"] == "bce_rtd").all()
    validar_series(t)


def test_relleno_timegate_y_vuelta_al_rtd():
    crudo, relleno = _paro_con_hueco()
    t = r.tabla_rtd({PARO: crudo, r.CLAVE_RELLENO: relleno})
    d = lambda f: tools.get_serie(PARO, f, base=t).datos.set_index("fecha_referencia")["valor"]  # noqa: E731
    assert d("2024-04-02").index.max() == pd.Timestamp("2024-01-01")      # antes de la nota de Eurostat, nada nuevo
    assert d("2024-04-03")[pd.Timestamp("2024-02-01")] == 6.5             # el día de la nota, febrero
    assert d("2024-05-03")[pd.Timestamp("2024-03-01")] == 6.5
    # al cerrar el hueco manda el RTD, también donde el RTD no cambió respecto a su vintage anterior
    despues = d("2025-07-24")
    assert despues[pd.Timestamp("2024-03-01")] == 6.4 and despues[pd.Timestamp("2024-01-01")] == 6.5


def test_sin_relleno_la_tabla_no_cambia():
    crudo, _ = _paro_con_hueco()
    a = r.tabla_rtd({PARO: crudo})
    b = r.tabla_rtd({PARO: crudo, r.CLAVE_RELLENO: pd.DataFrame(columns=["fecha_referencia", "vintage", "valor"])})
    pd.testing.assert_frame_equal(a, b)
    assert r.huecos_rtd(["2024-01-24", "2024-03-06", "2025-07-23"]) == [(pd.Timestamp("2024-03-06"),
                                                                         pd.Timestamp("2025-07-23"))]


def test_parsear_relleno():
    texto = ("DATAFLOW,LAST UPDATE,freq,unit,s_adj,sex,age,geo,revdate,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
             "ESTAT:EI_LM_M_VTG(1.0),x,M,PC_ACT,SA,T,TOTAL,EA,2024-03-01,2024-01,6.4,,\n"
             "ESTAT:EI_LM_M_VTG(1.0),x,M,PC_ACT,SA,T,TOTAL,EA,2024-03-01,2024-02,,,\n")
    p = r.parsear_relleno(texto)
    assert len(p) == 1 and p["vintage"].iloc[0] == "2024-03-01" and p["fecha_referencia"].iloc[0] == pd.Timestamp("2024-01-01")
