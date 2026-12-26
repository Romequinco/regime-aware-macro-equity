"""Correcciones de la auditoría variable a variable (2026-12-24): ``correcciones.py`` y las de cada fuente."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ingesta.mercados_series import catalogo, correcciones, curada, tools
from ingesta.mercados_series.contrato import COLUMNAS_SERIES
from ingesta.mercados_series.fuentes import alfred, bce, oecd


def _t(filas, serie="fred:X"):
    """``(referencia, publicación, vintage, valor)`` → filas del contrato."""
    d = pd.DataFrame([{"serie": serie, "fecha_referencia": pd.Timestamp(r), "fecha_publicacion": pd.Timestamp(p),
                       "disponible_utc": pd.NaT, "vintage": v, "valor": x, "unidad": "u", "divisa": None, "fuente": "f",
                       "metodo_publicacion": "vintage_exacto", "nota": None} for r, p, v, x in filas])
    d["disponible_utc"] = pd.to_datetime(d["disponible_utc"], utc=True)
    return d[list(COLUMNAS_SERIES)]


def _asof(t, fecha, ref):
    g = t[(t["fecha_referencia"] == pd.Timestamp(ref)) & (t["fecha_publicacion"] <= pd.Timestamp(fecha))]
    return None if g.empty else g.sort_values(["fecha_publicacion", "vintage"], kind="mergesort")["valor"].iloc[-1]


def test_una_edicion_descartada_deja_ver_la_anterior_y_no_pierde_revisiones_buenas():
    t = _t([("2020-01-01", "2020-03-01", "2020-03-01", 1.0), ("2020-02-01", "2020-04-01", "2020-04-01", 2.0),
            ("2020-01-01", "2020-05-01", "2020-05-01", 99.0), ("2020-02-01", "2020-05-01", "2020-05-01", 2.5),
            ("2020-01-01", "2020-06-01", "2020-06-01", 1.1)])   # la de junio corrige enero y no toca febrero
    r = [{"serie": "fred:X", "ediciones": ["2020-05-01"], "motivo": "m"}]
    out, n = correcciones.descartar_ediciones(t, r)
    assert n == {"fred:X": 2} and 99.0 not in out["valor"].tolist()
    assert _asof(out, "2020-05-15", "2020-01-01") == 1.0 and _asof(out, "2020-06-01", "2020-01-01") == 1.1
    assert _asof(out, "2020-05-15", "2020-02-01") == 2.0 and _asof(out, "2020-06-01", "2020-02-01") == 2.5
    # con tramo, solo se descarta dentro de él
    out, n = correcciones.descartar_ediciones(t, [r[0] | {"hasta": "2020-01-31"}])
    assert n == {"fred:X": 1} and _asof(out, "2020-05-15", "2020-02-01") == 2.5


def test_ediciones_con_otro_significado_salen_enteras():
    t = _t([("2008-01-01", "2008-03-01", "2008-02", 104.0), ("2008-01-01", "2009-12-01", "2009-11", 112.0)])
    out, _ = correcciones.descartar_ediciones(t, [{"serie": "fred:X", "antes_de_edicion": "2009-11", "motivo": "m"}])
    assert out["valor"].tolist() == [112.0]


def test_un_anio_que_vuelve_no_se_da_por_retirado():
    t = _t([("2010-01-01", "2012-01-01", "2012-01-01", 3.0), ("2010-01-01", "2017-01-01", "2017-01-01", np.nan),
            ("2010-01-01", "2017-04-01", "2017-04-01", 3.0), ("2011-01-01", "2013-01-01", "2013-01-01", 4.0),
            ("2011-01-01", "2017-01-01", "2017-01-01", np.nan)], serie="wb:X")
    out, info = correcciones.aplicar(t, {"retiradas_que_vuelven": ["wb:*"]})
    assert info["retiradas_que_vuelven"] == 1
    assert _asof(out, "2017-02-01", "2010-01-01") == 3.0
    assert np.isnan(_asof(out, "2017-02-01", "2011-01-01"))   # retirado de verdad: sigue vacío


def test_festivo_largo_no_se_ve_antes_del_siguiente_dato_y_mismo_fichero_no_deja_hueco():
    t = _t([("2019-04-26", "2019-05-01", "unico", 1.0), ("2019-05-07", "2019-05-08", "unico", 2.0)])
    out, info = correcciones.aplicar(t, {"no_antes_del_siguiente_dato": ["fred:X"]})
    assert info["no_antes_del_siguiente_dato"] == 1
    assert out["fecha_publicacion"].tolist() == [pd.Timestamp("2019-05-07"), pd.Timestamp("2019-05-08")]
    t = _t([("2005-01-01", "2007-01-07", "2005-09", 1.0), ("2006-01-01", "2006-09-01", "2006-09", 2.0),
            ("2006-07-01", "2006-10-07", "2006-09", 3.0)], serie="ff:F3M.X")
    out, _ = correcciones.aplicar(t, {"no_despues_que_los_posteriores": ["ff:F3M.*"]})
    assert out["fecha_publicacion"].dt.strftime("%Y-%m-%d").tolist() == ["2006-09-01", "2006-09-01", "2006-10-07"]


def test_sesiones_de_cboe_solo_rellenan_dias_de_bolsa_sin_dato(tmp_path):
    (tmp_path / "S.csv").write_text("DATE,S\n01/02/2020,1\n01/03/2020,140.5\n01/04/2020,7\n01/06/2020,3\n")
    t = pd.concat([_t([("2020-01-02", "2020-01-03", "unico", 1.0), ("2020-01-06", "2020-01-07", "unico", 3.0)], "yf:^S"),
                   _t([(d, d, "unico", 1.0) for d in ("2020-01-02", "2020-01-03", "2020-01-06")], "yf:^GSPC")])
    out, info = correcciones.aplicar(t, {"sesiones_de_cboe": {"yf:^S": {"fichero": "S.csv", "columna": "S"}}},
                                     carpeta_cboe=tmp_path)
    n = out[out["nota"].notna()]
    assert info["sesiones_de_cboe"] == {"yf:^S": 1} and n["valor"].tolist() == [140.5]
    assert n["fecha_referencia"].iloc[0] == pd.Timestamp("2020-01-03")
    assert n["fecha_publicacion"].iloc[0] > pd.Timestamp("2020-01-03")
    regla = {"fichero": "S.csv", "columna": "S", "no_antes_de": "2021-02-01"}
    out, _ = correcciones.aplicar(t, {"sesiones_de_cboe": {"yf:^S": regla}}, carpeta_cboe=tmp_path)
    assert out.loc[out["nota"].notna(), "fecha_publicacion"].tolist() == [pd.Timestamp("2021-02-01")]


def test_manda_cboe_cambia_el_valor_y_no_la_fecha(tmp_path):
    (tmp_path / "S.csv").write_text("DATE,S\n01/02/2020,120.5\n01/03/2020,131.004\n")
    t = _t([("2020-01-02", "2020-01-03", "unico", 118.0), ("2020-01-03", "2020-01-06", "unico", 131.0),
            ("2020-01-06", "2020-01-07", "unico", 9.0)], "yf:^S")
    regla = {"fichero": "S.csv", "columna": "S", "manda_cboe": True}
    out, info = correcciones.aplicar(t, {"sesiones_de_cboe": {"yf:^S": regla}}, carpeta_cboe=tmp_path)
    assert out["valor"].tolist() == [120.5, 131.0, 9.0] and info["manda_cboe"] == {"yf:^S": 1}   # sin Cboe, Yahoo
    assert out["fecha_publicacion"].tolist() == t["fecha_publicacion"].tolist()
    assert "Yahoo daba 118.00" in out["nota"].iloc[0] and out["nota"].iloc[1:].isna().all()


def test_el_skew_no_se_ve_antes_de_su_lanzamiento_tampoco_lo_completado():
    c = correcciones.cargar()["sesiones_de_cboe"]["yf:^SKEW"]
    assert c["no_antes_de"] == curada.pp.publicado_desde(curada.pp.cargar_plan(), ["yf:^SKEW"])["yf:^SKEW"]


def test_el_relleno_sigue_las_revisiones_del_mes_anterior():
    t = _t([("2025-09-01", "2025-10-24", "2025-10-24", 100.0), ("2025-11-01", "2025-12-18", "2025-12-18", 102.0),
            ("2025-09-01", "2026-02-13", "2026-02-13", 99.0)])
    _, nuevas = curada.rellenar_meses_no_publicados(t, {"fred:X": {"frecuencia": "mensual", "fuente": "fred_alfred"}})
    todo = pd.concat([t, nuevas], ignore_index=True)
    assert _asof(todo, "2025-12-31", "2025-10-01") == 100.0
    assert _asof(todo, "2026-02-13", "2025-10-01") == _asof(todo, "2026-02-13", "2025-09-01") == 99.0
    assert _asof(todo, "2025-12-17", "2025-10-01") is None


def test_ocde_deja_de_mostrar_lo_que_la_edicion_vigente_ya_no_trae():
    e = pd.to_datetime
    d = pd.DataFrame({"area": "USA", "medida": "CP", "unidad_sdmx": "IX", "actividad": "_T",
                      "edicion": e(["2011-01", "2011-01", "2018-01", "2018-02"]),
                      "periodo": e(["1959-12", "1960-01", "1960-01", "1960-01"]), "valor": [15.0, 15.1, 12.3, 12.3]})
    t = oecd.tabla_oecd("USA", "CP", d)
    assert _asof(t, "2017-01-01", "1959-12-01") == 15.0 and np.isnan(_asof(t, "2018-03-01", "1959-12-01"))
    assert _asof(t, "2018-03-01", "1960-01-01") == 12.3


def test_previsiones_del_fomc_se_ven_desde_su_reunion_tambien_las_de_anios_futuros():
    obs = pd.DataFrame({"fecha_referencia": pd.to_datetime(["2027-01-01", "2027-01-01", "2028-01-01"]),
                        "valor": [3.4, 3.9, np.nan], "ausente": [False, False, True],
                        "realtime_start": pd.to_datetime(["2026-06-17", "2026-09-16", "2026-09-16"])})
    e = catalogo.cargar_catalogo()["fred:FEDTARMD"]
    t = alfred.tabla_previsiones("fred:FEDTARMD", obs, e)
    assert t["valor"].tolist() == [3.4, 3.9]
    assert (t["fecha_publicacion"] >= pd.to_datetime(t["vintage"])).all()
    assert (t["fecha_publicacion"] < t["fecha_referencia"]).all()


def test_bce_tramo_de_subastas_a_tipo_variable_no_pisa_la_serie():
    base = _t([("2000-06-09", "2000-06-09", "unico", 4.25), ("2008-10-15", "2008-10-15", "unico", 3.75)], "ecb:MRO")
    tramo = _t([("2003-06-06", "2003-06-06", "unico", 2.0), ("2008-10-15", "2008-10-15", "unico", 9.0)], "ecb:MRO")
    t = bce.anadir_tramo(base, tramo, "n")
    assert t["valor"].tolist() == [4.25, 2.0, 3.75] and t["nota"].tolist()[1] == "n"


def test_cada_correccion_declarada_nombra_una_serie_de_la_curada():
    lista = curada.pp.cargar_lista()
    c = correcciones.cargar()
    ids = [r["serie"] for r in c["ediciones_descartadas"]] + list(c["filas_quitadas"]) + list(c["sesiones_de_cboe"])
    ids += [s for r in c["anotar"] for s in r.get("series", [])] + c["no_antes_del_siguiente_dato"]
    ids += list(curada.ERRORES_DATO)
    assert not [s for s in ids if lista.get(s, {}).get("decision") != "queda"]
    assert all(r.get("motivo") for r in c["ediciones_descartadas"])


@pytest.mark.parametrize("serie", ["yf:^SKEW", "ecb:YC.AAA.2Y", "yf:^VVIX", "yf:^VIX9D", "fred:VXTYN"])
def test_indices_reconstruidos_nuevos_estan_en_el_plan(serie):
    assert curada.pp.publicado_desde(curada.pp.cargar_plan(), [serie])[serie] in (
        "2011-02-23", "2007-07-10", "2012-03-14", "2013-10-01", "2013-05-23")


def test_una_fecha_citada_a_medias_se_puede_nombrar_y_una_futura_no():
    f = pd.Timestamp("2025-06-15")
    citas = tools.fechas_citadas
    assert all(d <= f for d in citas("retirada en 2025, edición 2025-06", inicio=True))
    assert not all(d <= f for d in citas("vintage 2025-07-01", inicio=True))
    assert not all(d <= f for d in citas("retirada en 2025"))
