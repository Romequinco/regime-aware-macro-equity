"""Tests propuestos por la auditoría de pruebas (huecos del código nuevo de la revisión externa C1-C4)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ingesta.mercados_series import catalogo, curada, preprocesado as pp
from ingesta.mercados_series.fuentes import alfred, fred


def _obs(filas):
    from ingesta.mercados_series.contrato import FECHA
    df = pd.DataFrame(filas, columns=["fecha_referencia", "valor", "realtime_start", "realtime_end"])
    df["ausente"] = df["valor"].isna()
    for c in ("fecha_referencia", "realtime_start", "realtime_end"):
        df[c] = pd.to_datetime(df[c]).astype(FECHA)
    return df


def _tabla(sid, e):
    vig = _obs([("2016-02-01", 1.95, "2016-02-02", None), ("2016-02-02", 1.87, "2016-02-03", None)])
    return fred.tabla_serie(sid, vig, e)


# --- C2-B: previa_por_regla ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("por_regla", [True, False])
def test_c2b_previa_por_regla_conserva_la_fecha_de_la_regla(por_regla):
    e = dict(catalogo.cargar_catalogo()["fred:DGS10"], previa_por_regla=por_regla)
    t = _tabla("fred:DGS10", e)
    # ALFRED empieza el 2016-02-25: los dos días son anteriores a su primer vintage
    obs = _obs([("2016-02-01", 1.95, "2016-02-25", None), ("2016-02-02", 1.87, "2016-02-25", None)])
    out, info = alfred.aplicar_revisiones(t, "fred:DGS10", obs, e)
    assert info["previas_alfred"] == 2
    assert (out["fecha_publicacion"].to_numpy() == t["fecha_publicacion"].to_numpy()).all()   # la regla, en ambos
    visible = pp.primer_vintage_visible(out["nota"].to_numpy(dtype=object))
    if por_regla:
        assert out["nota"].str.contains(alfred.NOTA_PREVIA_POR_REGLA, regex=False).all()
        assert np.isnat(visible).all()                         # capa 4 no la retrasa
        assert not out["nota"].str.contains(catalogo.NOTA_PREVIA_ALFRED, regex=False).any()
    else:
        assert out["nota"].str.contains(f"{catalogo.NOTA_PREVIA_ALFRED} (2016-02-25)", regex=False).all()
        assert (visible == np.datetime64("2016-02-26")).all()   # se ve desde el vintage (decisión siguiente)


def test_c2b_catalogo_previa_por_regla_solo_con_revisiones_alfred():
    cat = catalogo.cargar_catalogo()
    marcadas = [s for s, e in cat.items() if e["previa_por_regla"]]
    assert marcadas and all(cat[s]["revisiones_alfred"] for s in marcadas)
    base = {"metodo": "calendario", "fuente": "fred_alfred"}
    for malo in ({"previa_por_regla": "si", "revisiones_alfred": True}, {"previa_por_regla": True}):
        with pytest.raises(ValueError, match="previa_por_regla"):
            catalogo._validar_bloque3("fred:X", base | malo, {}, {}, "prueba")


# --- C2: la nota de la primera edición se quita donde ya no hay fuga ---------------------------------------------
def test_c2_sin_nota_primera_edicion_solo_en_las_filas_previas():
    causa = next(iter(curada._CAUSAS_PRIMERA_EDICION))
    n1 = f"{catalogo.NOTA_PRIMERA_EDICION} (2005-09); {causa}"
    notas = np.array([n1, f"otra; {n1}", n1, None, "otra"], dtype=object)
    out = curada.sin_nota_primera_edicion(notas, np.array([True, True, False, True, True]))
    assert list(out) == [None, "otra", n1, None, "otra"]
    assert notas[0] == n1                                        # no cambia la entrada


# --- Excepciones no probadas (punto 2 de la revisión externa) -----------------------------------------------------
@pytest.mark.skipif(not catalogo.RUTA_EXCEPCIONES_NO_PROBADAS.exists(), reason="sin excepciones_no_probadas.csv")
def test_excepciones_no_probadas_coherentes_y_fusionadas():
    from ingesta.mercados_series import preprocesado
    cat = catalogo.cargar_catalogo()
    nop = catalogo.cargar_excepciones(catalogo.RUTA_EXCEPCIONES_NO_PROBADAS)
    pub = catalogo.cargar_excepciones(catalogo.RUTA_EXCEPCIONES)
    assert len(nop) and list(pd.read_csv(catalogo.RUTA_EXCEPCIONES_NO_PROBADAS, comment="#", nrows=1).columns) \
        == list(catalogo.COLUMNAS_EXCEPCIONES)                  # solo fechas, ningún valor
    assert set(nop["serie"]) <= set(cat)
    queda = {s for s, v in preprocesado.cargar_lista().items() if v["decision"] == "queda"}
    assert set(nop["serie"]) <= queda, sorted(set(nop["serie"]) - queda)
    assert (nop["fecha_publicacion"] > nop["fecha_referencia"]).all()
    todas = catalogo.cargar_excepciones()
    assert len(todas) == len(pd.concat([pub, nop]).drop_duplicates(["serie", "fecha_referencia"]))
    clave = todas.set_index(["serie", "fecha_referencia"])["fecha_publicacion"]
    for df in (pub, nop):                                       # la fusión nunca adelanta ninguna de las dos
        k = df.set_index(["serie", "fecha_referencia"])["fecha_publicacion"]
        assert (clave.reindex(k.index) >= k).all()


def test_cargar_excepciones_fusion_la_mas_tardia(tmp_path, monkeypatch):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("serie,fecha_referencia,fecha_publicacion\nS,2020-01-01,2020-01-10\nS,2020-02-01,2020-02-10\n")
    b.write_text("# comentario\nserie,fecha_referencia,fecha_publicacion\nS,2020-01-01,2020-01-15\n"
                 "S,2020-02-01,2020-02-05\nT,2020-01-01,2020-01-03\n")
    monkeypatch.setattr(catalogo, "RUTA_EXCEPCIONES", a)
    monkeypatch.setattr(catalogo, "RUTA_EXCEPCIONES_NO_PROBADAS", b)
    t = catalogo.cargar_excepciones().set_index(["serie", "fecha_referencia"])["fecha_publicacion"]
    ts = pd.Timestamp
    assert len(t) == 3 and t[("S", ts("2020-01-01"))] == ts("2020-01-15") and t[("S", ts("2020-02-01"))] == ts("2020-02-10")
    assert t[("T", ts("2020-01-01"))] == ts("2020-01-03")
    assert len(catalogo.cargar_excepciones(a)) == 2              # con ruta explícita, solo ese fichero


# --- BCE: el estado de las divisas no depende del reloj --------------------------------------------------------------
def test_bce_divisa_retirada_respecto_al_hoy_del_cliente():
    from ingesta.mercados_series.fuentes import bce
    fx = pd.DataFrame({"id": ["ecb:EXR.D.USD.EUR"], "KEY": ["EXR.D.USD.EUR.SP00.A"], "divisa": ["USD"],
                       "TITLE": ["US dollar/Euro"], "ultimo": ["2026-10-12"]})
    assert bce.entradas_bce(fx, hoy="2026-10-13")["ecb:EXR.D.USD.EUR"]["estado"] == "activa"
    assert bce.entradas_bce(fx, hoy="2027-01-15")["ecb:EXR.D.USD.EUR"]["estado"] == "retirada"


# --- C3: archivo del WDI ------------------------------------------------------------------------------------------
def _edicion_wdi(ruta, version, valores, pais="USA"):
    import json
    data = [{"variable": [{"concept": "Country", "id": pais}, {"concept": "Time", "id": f"YR{a}"},
                          {"concept": "Series", "id": "FP.CPI.TOTL.ZG"}, {"concept": "Version", "id": version}],
             "value": v} for a, v in valores.items()]
    (ruta / f"{version}.json").write_text(json.dumps({"source": {"data": data}}), encoding="utf-8")


def test_c3_aplicar_archivo_sustituye_solo_paises_con_archivo(tmp_path, monkeypatch):
    from ingesta.mercados_series.contrato import validar_series
    from ingesta.mercados_series.fuentes import _organismos as org, wdi_archivo as wa
    carpeta = tmp_path / "worldbank" / wa.CARPETA
    carpeta.mkdir(parents=True)
    _edicion_wdi(carpeta, "201004", {2008: 3.8, 2009: -0.4})
    monkeypatch.setattr(wa.org, "ruta_crudo", lambda fuente, raiz=None: tmp_path / fuente)
    usa, arg = "wb:USA.FP.CPI.TOTL.ZG", "wb:ARG.FP.CPI.TOTL.ZG"
    ts = pd.Timestamp
    hoy = org.filas(usa, np.array([ts("2009-01-01"), ts("2010-01-01")]), np.array([ts("2011-07-01")] * 2),
                    np.array([-0.3, 1.6]), vintage=np.array(["unico"] * 2), unidad="% anual", divisa=None,
                    fuente="worldbank", metodo="lag_fijo", nota=np.array([None, None], dtype=object))
    otro = hoy.assign(serie=arg)
    out, n = wa.aplicar_archivo(pd.concat([hoy, otro], ignore_index=True), dia_hoy="2026-12-01")
    validar_series(out)
    assert n == 1
    a = out[out["serie"] == arg]
    assert list(a["valor"]) == [-0.3, 1.6] and (a["metodo_publicacion"] == "lag_fijo").all()   # sin archivo: igual
    u = out[out["serie"] == usa].sort_values(["fecha_referencia", "fecha_publicacion"])
    assert (u["metodo_publicacion"] == wa.METODO_EDICION).all()
    # 2008 solo en el archivo: retirado por la descarga de hoy; 2009 revisado; 2010 nuevo
    a2008 = u[u["fecha_referencia"] == "2008-01-01"]
    assert a2008["valor"].iloc[0] == 3.8 and pd.isna(a2008["valor"].iloc[-1])
    assert list(u.loc[u["fecha_referencia"] == "2009-01-01", "valor"]) == [-0.4, -0.3]
    assert u.loc[u["fecha_referencia"] == "2010-01-01", "fecha_publicacion"].iloc[0] == ts("2026-12-01")
    assert (u["fecha_publicacion"] >= u["fecha_referencia"] + pd.DateOffset(years=1)).all()   # año cerrado
    sin, n0 = wa.aplicar_archivo(otro, dia_hoy="2026-12-01")
    assert n0 == 0 and sin is otro


# --- C1: ediciones del archivo oficial de French ------------------------------------------------------------------
def test_c1_ediciones_archivo_oficial_entran_en_ediciones(tmp_path):
    import io
    import zipfile
    from ingesta.mercados_series.fuentes import academicos as ac
    carpeta = ac.ruta_crudo("ken_french", tmp_path) / ac.CARPETA_ARCHIVO_OFICIAL
    carpeta.mkdir(parents=True)
    for etiqueta, crsp in (("2005-08", "200506"), ("2015-08", "201506")):
        txt = (f"This file was created by CMPT_ME_BEME_RETS using the {crsp} CRSP database.\n\n"
               "        Mkt-RF     SMB     HML      RF\n192607    2.62   -2.16   -2.92    0.22\n")
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("F-F_Research_Data_Factors.txt", txt)
        (carpeta / f"{etiqueta}_{ac.CLAVE_FRENCH_ARCHIVO}_TXT.zip").write_bytes(b.getvalue())
    eds = ac.ediciones_archivo_oficial(tmp_path)
    assert [e.extra["crsp"] for e in eds] == ["200506", "201506"]
    assert [e.fecha_edicion for e in eds] == [ac.fecha_edicion_archivo("2005-08"), ac.fecha_edicion_archivo("2015-08")]
    todas = ac.ediciones("ken_french", ac.CLAVE_FRENCH_ARCHIVO, tmp_path)
    assert [e.sha256 for e in todas] == [e.sha256 for e in eds]
    assert ac.ediciones("ken_french", "F-F_Research_Data_Factors_daily", tmp_path) == []   # solo la mensual


# --- Contra la curada real (en el PC con el corpus) ---------------------------------------------------------------
@pytest.mark.datos
def test_curada_real_c2_c4_sin_fuga_previa_y_con_empalmes():
    """C2: ninguna fila de la curada dice «posible fuga» de la primera edición o de ALFRED (se ven desde su vintage);
    C4: las filas de empalme solo están en las series que completan una historia previa con ``empalme: true``."""
    import pyarrow.parquet as pq
    from ingesta.mercados_series import almacen
    ruta = almacen.ruta_series(curada=True)
    if not ruta.exists():
        pytest.skip("falta la base curada real (python -m ingesta.mercados_series curar)")
    t = pq.read_table(ruta, columns=["serie", "fecha_referencia", "fecha_publicacion", "nota"]).to_pandas()
    nota = t["nota"].fillna("").astype(str)
    assert not nota.str.contains(catalogo.NOTA_PRIMERA_EDICION, regex=False).any()
    assert not nota.str.contains(catalogo.NOTA_FUGA_PREVIA, regex=False).any()
    lista = pp.cargar_lista()
    previas = {p: e["completa_a"] for p, e in lista.items() if e.get("empalme") and e["decision"] == "queda"}
    emp = t[nota.str.contains("empalme (revisión externa C4)", regex=False)]
    assert set(emp["serie"].astype(str)) == set(previas.values())
    for p, k in previas.items():       # el empalme no se ve antes de la primera publicación propia de K
        propia = t[(t["serie"] == k) & ~nota.str.contains("empalme (revisión externa C4)", regex=False)]
        assert (emp.loc[emp["serie"] == k, "fecha_publicacion"] >= propia["fecha_publicacion"].min()).all(), p
