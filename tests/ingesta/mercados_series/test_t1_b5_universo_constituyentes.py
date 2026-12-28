"""Tests de ``ingesta.mercados_series.fuentes.constituyentes`` (bloque 5).

Sin red: CSV SINTÉTICO con el formato de ``fja05680/sp500`` (``date,tickers`` con la lista completa
entrecomillada) y tablas sintéticas con la forma de las de Wikipedia. ``@pytest.mark.live``: la
descarga real del CSV (``INGESTA_LIVE=1``).
"""
from __future__ import annotations

import pandas as pd
import pytest

from ingesta.mercados_series.fuentes import constituyentes as C

CSV = """date,tickers
1996-01-02,"AAA,BBB,CCC"
1997-05-01,"AAA,BBB,DDD"
2001-03-15,"AAA,DDD,EEE"
2005-07-01,"AAA,BBB,DDD,EEE"
2005-07-01,"AAA,BBB,DDD,EEE"
"""


@pytest.fixture()
def tramos():
    return C.tramos_sp500(C.leer_sp500_historico(CSV))


def test_t1_b5_cons_lectura(tramos):
    h = C.leer_sp500_historico(CSV.encode())
    assert len(h) == 4 and h["miembros"].iloc[0] == frozenset({"AAA", "BBB", "CCC"})
    assert list(tramos.columns) == list(C.COLUMNAS_SP500)


def test_t1_b5_cons_tramos(tramos):
    t = tramos.set_index(["ticker", "alta"])
    assert pd.isna(t.loc[("AAA", pd.Timestamp("1996-01-02")), "baja"])
    assert t.loc[("CCC", pd.Timestamp("1996-01-02")), "baja"] == pd.Timestamp("1997-05-01")
    bbb = tramos[tramos["ticker"] == "BBB"]
    assert len(bbb) == 2 and bbb["nota"].str.contains("reutilizado").all()
    assert (tramos["fecha_publicacion"] == tramos["alta"]).all()
    assert tramos.loc[tramos["alta"] == pd.Timestamp("1996-01-02"), "nota"].str.contains("truncada").all()
    assert pd.isna(tramos.loc[tramos["ticker"] == "EEE", "nota"]).all()


def test_t1_b5_cons_miembros_en(tramos):
    assert C.miembros_en(tramos, "1996-06-01") == ["AAA", "BBB", "CCC"]
    assert C.miembros_en(tramos, "1997-05-01") == ["AAA", "BBB", "DDD"]   # el día del cambio ya vale
    assert C.miembros_en(tramos, "2003-01-01") == ["AAA", "DDD", "EEE"]
    assert C.miembros_en(tramos, "1995-01-01") == []


def test_t1_b5_cons_cabecera_incorrecta():
    with pytest.raises(ValueError, match="cabecera"):
        C.leer_sp500_historico("fecha,lista\n2000-01-01,A\n")


def test_t1_b5_cons_elegir_tabla_y_normalizar():
    ruido = pd.DataFrame({"Year": range(30), "Closing level": range(30)})
    buena = pd.DataFrame({"Company": [f"Empresa {i}" for i in range(39)],
                          "Ticker": [f"T{i}[1]" for i in range(39)], "Sector": "x"})
    pequena = pd.DataFrame({"Symbol": ["A", "B"]})
    t = C.elegir_tabla([ruido, pequena, buena], 40)
    assert t is buena
    df = C.normalizar_foto(t, "dax", pd.Timestamp("2026-10-13"), "https://en.wikipedia.org/wiki/DAX")
    assert list(df.columns) == list(C.COLUMNAS_FOTO)
    assert df["ticker"].iloc[0] == "T0" and df["foto_actual"].all() and df["nombre"].iloc[0] == "Empresa 0"
    assert (df["fecha_publicacion"] == pd.Timestamp("2026-10-13")).all()
    assert df["nota"].str.contains("supervivencia").all()
    assert C.elegir_tabla([ruido], 40) is None


def test_t1_b5_cons_limpiar_ticker():
    s = pd.Series(["SEHK:\xa05", "NSE: RELIANCE", "ADS.DE[2]", " 005930 "])
    assert C.limpiar_ticker(s).tolist() == ["5", "RELIANCE", "ADS.DE", "005930"]


def test_t1_b5_cons_indices_configurados():
    assert len(C.INDICES) == 12 and C.INDICES["ftse100"][1] == 100


def test_t1_b5_cons_empalme_de_la_composicion():
    """Lo publicado sale del fichero congelado; lo posterior, del nuevo, y solo si los dos coinciden en el empalme."""
    fin = pd.Timestamp("2026-08-18")
    viejo = C.leer_sp500_historico('date,tickers\n2000-01-03,"A,B"\n2026-08-18,"A,C"\n')
    nuevo = 'date,tickers\n2000-01-03,"A,BOLD"\n2026-08-18,"A,C"\n2026-12-02,"A,SN"\n'
    h = C.unir_historicos(viejo, C.leer_sp500_historico(nuevo), fin)
    assert [sorted(m) for m in h["miembros"]] == [["A", "B"], ["A", "C"], ["A", "SN"]]
    with pytest.raises(ValueError, match="no coinciden"):
        C.unir_historicos(viejo, C.leer_sp500_historico(nuevo.replace('18,"A,C"', '18,"A,X"')), fin)
    a, b = C.tramos_sp500(viejo), C.tramos_sp500(h)
    assert C.cambios_en_lo_guardado(a, b) == []                      # un cambio nuevo no es una corrección
    assert C.cambios_en_lo_guardado(b, a) == ["ya no está: C, baja 2026-12-02", "ya no está: SN, alta 2026-12-02"]


def test_t1_b5_cons_composicion_guardada_no_se_cambia_sola(tmp_path, monkeypatch, capsys):
    """Ni retrocede ni corrige lo guardado: para, y lo guardado sigue igual. Salvo la corrección apuntada con su motivo."""
    from ingesta.comun import http
    base = 'date,tickers\n2000-01-03,"A,B"\n2026-08-18,"A,C"\n'
    fuente = {}
    monkeypatch.setattr(http, "robots_permite", lambda _u: True)
    monkeypatch.setattr(http, "get", lambda *_a, **_k: type("R", (), {"content": fuente["csv"].encode(), "status_code": 200})())
    monkeypatch.setattr(C, "_congelado", lambda _r: base.encode())
    monkeypatch.setattr(C, "MIEMBROS_RAZONABLES", (1, 9))
    monkeypatch.setattr(C, "RUTA_CORRECCIONES", tmp_path / "c.yaml")
    C.RUTA_CORRECCIONES.write_text("[]\n", encoding="utf-8")
    ruta = tmp_path / "constituyentes" / "sp500.parquet"

    fuente["csv"] = base + '2026-12-02,"A,SN"\n'
    C.descargar_sp500(raiz=tmp_path)
    fuente["csv"] += '2026-12-04,"A,RKT"\n'
    C.descargar_sp500(raiz=tmp_path)                                         # un cambio nuevo entra
    antes = ruta.read_bytes()
    fuente["csv"] = base + '2026-12-02,"A,SN"\n'
    with pytest.raises(ValueError, match="retrocedido"):
        C.descargar_sp500(raiz=tmp_path)
    fuente["csv"] = base + '2026-12-03,"A,SN"\n2026-12-04,"A,RKT"\n'          # el alta de SN pasa del 2 al 3
    with pytest.raises(ValueError, match="ya no está: SN, alta 2026-12-02"):
        C.descargar_sp500(raiz=tmp_path)
    assert ruta.read_bytes() == antes
    cambios = ["ya no está: C, baja 2026-12-02", "ya no está: SN, alta 2026-12-02", "aparece: C, baja 2026-12-03",
               "aparece: SN, alta 2026-12-03"]
    C.RUTA_CORRECCIONES.write_text("".join(f"- cambio: '{c}'\n  motivo: prueba\n" for c in cambios[:-1]), encoding="utf-8")
    with pytest.raises(ValueError, match="cambia 1 altas"):
        C.descargar_sp500(raiz=tmp_path)                                     # aceptada a medias: no vale
    C.RUTA_CORRECCIONES.write_text("".join(f"- cambio: '{c}'\n  motivo: prueba\n" for c in cambios), encoding="utf-8")
    df, _ = C.descargar_sp500(raiz=tmp_path)
    assert df.set_index("ticker").at["SN", "alta"] == pd.Timestamp("2026-12-03") and "aceptada" in capsys.readouterr().out


def test_t1_b5_cons_correcciones_aceptadas_del_repo():
    assert all(motivo.strip() for motivo in C.correcciones_aceptadas().values())


@pytest.mark.live
def test_t1_b5_cons_live_sp500(tmp_path):
    df, med = C.descargar_sp500(raiz=tmp_path)
    assert med["inicio"] == "1996-01-02" and 480 <= med["miembros_ultimo"] <= 510
    assert len(C.miembros_en(df, "2008-09-15")) >= 495
    assert (tmp_path / "constituyentes" / "sp500.parquet").exists()
