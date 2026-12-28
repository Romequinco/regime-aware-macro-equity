"""La actualización mensual con una orden: comprobaciones previas, altas del S&P 500, publicación e informe. Sin red."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from ingesta.mercados_series import altas_sp500, almacen, curada_precios, informe_pasada, inventario, refrescar
from ingesta.mercados_series import pasada_definitiva as pasada

T = pd.Timestamp
CORTE = T("2026-12-24")


# --- Plan ---------------------------------------------------------------------------------------
def _indices(**kw):
    ps = pasada.pasos(CORTE, refrescar_todo=True, **kw)
    return ps, {p.nombre: k for k, p in enumerate(ps)}


def test_el_plan_lleva_todo_y_en_orden():
    ps, i = _indices()
    orden = ["comprobar-entorno", "foto-previa", "descargar-bancos", "composicion-sp500", "altas-sp500", "precios-yahoo",
             "completar-altas-sp500", "comprobar-descarga-precios", "construir-base", "curar-precios", "comprobar-precios",
             "sp500-master", "comprobar-sp500", "sesgo-supervivencia", "catalogo-agentes", "examen", "fijar-corte", "pruebas",
             "comprobar-verde", "publicar-limpios", "publicar-originales", "publicar-sp500"]
    assert [i[x] for x in orden] == sorted(i[x] for x in orden) and len(i) == len(ps)
    assert "tests/herramientas" in pasada.PRUEBAS and "tests/ingesta/mercados_series" in pasada.PRUEBAS


def test_las_curvas_bajan_tambien_el_historico_del_banco_de_inglaterra():
    """El fichero corto solo trae el mes en curso: con más de un mes entre pasadas, sin el histórico faltarían días."""
    from ingesta.mercados_series.__main__ import FUENTES_CLI
    assert "--historico-boe" in FUENTES_CLI["curvas"][1]


def test_sin_publicar_solo_se_simula():
    for publicar in (False, True):
        ps, i = _indices(publicar=publicar, revision=3)
        subidas = [ps[i[f"publicar-{x}"]] for x in ("limpios", "originales", "sp500")]
        assert [("--ejecutar" in p.argv) for p in subidas] == [publicar] * 3
        assert "2026-12-24_r3" in subidas[2].argv and subidas[0].argv[1:3] == ("--revision", "3")
    ps, i = _indices(nube=False)
    assert not any(n.startswith("publicar") for n in i) and "--sin-nube" in ps[0].argv


def test_publicar_no_admite_una_pasada_recortada(capsys):
    for x in ("--sin-examen", "--sin-pruebas", "--sin-nube"):
        with pytest.raises(SystemExit):
            pasada.main(["--publicar", x, "--plan"])
    capsys.readouterr()


# --- Comprobaciones previas ---------------------------------------------------------------------
@pytest.fixture
def entorno(tmp_path, monkeypatch):
    raiz = tmp_path / "repo"
    (raiz / "data" / "raw" / "x").mkdir(parents=True)
    base = tmp_path / "corpus"
    base.mkdir()
    (base / "b.parquet").touch()
    claves = {"FRED_API_KEY": "secreta-123"}
    monkeypatch.setattr(pasada, "RAIZ", raiz)
    monkeypatch.setattr(pasada, "env", claves.get)
    monkeypatch.setattr(almacen, "ruta_series", lambda *_a, **_k: base / "b.parquet")
    monkeypatch.setenv("INGESTA_CORPUS_DIR", str(base))
    for n in ("_probar_fred", "_probar_bund", "_probar_aws"):
        monkeypatch.setattr(pasada, n, lambda: "bien")
    monkeypatch.setattr(pasada.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10**12, 0, 10**12))
    monkeypatch.setattr(pasada.subprocess, "run", lambda *_a, **_k: type("R", (), {"stdout": ""})())
    return claves


def test_entorno_bien(entorno):
    assert pasada.comprobar_entorno() == 0


def test_entorno_junta_todos_los_problemas(entorno, monkeypatch, capsys):
    def mal():
        raise RuntimeError("caducada")
    monkeypatch.setattr(pasada, "_probar_aws", mal)
    monkeypatch.setattr(pasada, "_probar_bund", mal)
    monkeypatch.setattr(pasada.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10**12, 0, 10**9))
    entorno["INGESTA_CORPUS_DIR"] = "D:/otro_corpus"
    assert pasada.comprobar_entorno() == 1
    s = capsys.readouterr().out
    assert all(x in s for x in ("AWS", "aws login", "Bund", "GB", "otro_corpus")) and "secreta" not in s
    monkeypatch.setattr(pasada, "_probar_bund", lambda: "bien")
    monkeypatch.setattr(pasada.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10**12, 0, 10**12))
    del entorno["INGESTA_CORPUS_DIR"]
    assert pasada.comprobar_entorno(sin_nube=True) == 0      # sin nube no hace falta la sesión de AWS


# --- Publicar solo en verde ---------------------------------------------------------------------
PLAN = ["curar", "examen", "pruebas"]


def _estado(*filas, huella="h"):
    return pd.DataFrame([{"paso": p, "codigo": c, "inicio": f"2026-12-28T{h:02d}:00:00+00:00", "huella": huella}
                         for p, c, h in filas])


@pytest.mark.parametrize(("filas", "texto"), [
    ([("curar", 0, 1), ("examen", 0, 2), ("pruebas", 0, 3)], None),
    ([("curar", 1, 1), ("curar", 0, 2), ("examen", 0, 3), ("pruebas", 0, 4)], None),              # arreglado y repetido
    ([("curar", 0, 1), ("examen", 0, 2)], "pruebas: no se ha hecho"),
    ([("curar", 0, 1), ("examen", 0, 2), ("pruebas", 1, 3)], "pruebas: acabó con código 1"),
    ([("curar", 0, 1), ("examen", 0, 2), ("pruebas", 0, 3), ("curar", 0, 4)], "es anterior a la última vez que se hizo curar"),
])
def test_verde(filas, texto):
    malos = pasada.problemas_verde(PLAN, _estado(*filas), "h")
    assert (malos == []) if texto is None else any(texto in m for m in malos)


def test_verde_pide_examen_y_pruebas():
    assert len(pasada.problemas_verde(["curar"], _estado(("curar", 0, 1)), "h")) == 2


@pytest.mark.parametrize(("probada", "ahora", "texto"), [
    ("h", "h2", "han cambiado"), ("h", "", "no se sabe"), (np.nan, "h", "no se sabe"), ("", "h", "no se sabe")])
def test_verde_pide_el_mismo_codigo_que_las_pruebas(probada, ahora, texto):
    e = _estado(("curar", 0, 1), ("examen", 0, 2), ("pruebas", 0, 3), huella=probada)
    (malo,) = pasada.problemas_verde(PLAN, e, ahora)
    assert texto in malo
    assert any("no se sabe" in m for m in pasada.problemas_verde(PLAN, e.drop(columns="huella"), "h"))   # registro viejo


def _git(d, *a):
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", *a], cwd=d, check=True, capture_output=True)


def test_la_huella_es_del_contenido_y_no_del_commit(tmp_path):
    def v():
        return refrescar.version_codigo(tmp_path, ("src", "tests", "no_esta"))
    for f in ("src/a.py", "tests/t.py", "docs/d.md"):
        (tmp_path / f).parent.mkdir(exist_ok=True)
        (tmp_path / f).write_text("1\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "uno")
    uno = v()
    assert uno["huella"] and uno["cambios"] == "0"
    (tmp_path / "docs/d.md").write_text("2\n", encoding="utf-8")
    assert v() == uno                                                       # la documentación no cuenta
    (tmp_path / "src/nuevo.py").write_text("2\n", encoding="utf-8")
    dos = v()
    assert dos["huella"] != uno["huella"] and (dos["cambios"], dos["commit"]) == ("1", uno["commit"])
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "dos")
    tres = v()
    assert tres["huella"] == dos["huella"] and tres["commit"] != dos["commit"] and tres["cambios"] == "0"


def test_el_registro_viejo_gana_las_columnas_nuevas(tmp_path):
    r = tmp_path / "estado.csv"
    r.write_text("corte,paso,grupo,inicio,fin,codigo,intentos,log\n20261224,curar,curado,a,b,0,1,x.log\n", encoding="utf-8")
    refrescar._anotar(r, {"corte": "20261224", "paso": "pruebas", "codigo": 0, "huella": "abc"})
    d = pd.read_csv(r, dtype=str)
    assert tuple(d.columns) == refrescar.COLUMNAS_ESTADO and d["paso"].tolist() == ["curar", "pruebas"]
    assert d["log"].iloc[0] == "x.log" and d["huella"].iloc[1] == "abc"


@pytest.fixture
def cadena(tmp_path, monkeypatch):
    """``main`` con pasos de mentira: ``hechos`` son los lanzados y ``codigos`` lo que devuelve cada uno."""
    hechos, codigos, version = [], {}, {"commit": "c", "cambios": "0", "huella": "h"}

    def lanzar(cmd, *, env, log):
        hechos.append(log.stem.split("_", 1)[1])
        return codigos.get(hechos[-1], 0)
    monkeypatch.setattr(almacen, "corpus_dir", lambda *_a: tmp_path)
    monkeypatch.setattr(refrescar, "_lanzar", lanzar)
    monkeypatch.setattr(refrescar, "version_codigo", lambda *_a: dict(version))
    monkeypatch.setattr(refrescar, "tickers_yahoo", lambda: ["AAA"])
    monkeypatch.setattr(pasada, "_escribir_informe", lambda _c: None)
    for x in ("PYTHONPATH", "PYTHONUTF8", "INGESTA_CORPUS_DIR"):
        monkeypatch.setenv(x, os.environ.get(x, "") or str(tmp_path))
    return hechos, codigos, version


SUBIDAS = ["publicar-limpios", "publicar-originales", "publicar-sp500"]


def test_publicar_siempre_comprueba_el_verde(cadena, capsys):
    hechos, codigos, version = cadena
    corte = ["--corte", "2026-12-24"]
    for x in (["--desde", "publicar-limpios"], ["--solo", "publicar-limpios"], ["--solo", "publicar-sp500"]):
        assert pasada.main([*corte, "--publicar", *x]) == 1 and hechos == []          # no hay ninguna pasada
    codigos["pruebas"] = 1
    assert pasada.main(corte) == 1 and hechos[-1] == "pruebas"
    hechos.clear()
    assert pasada.main([*corte, "--publicar", "--desde", "publicar-limpios"]) == 1 and hechos == []
    codigos.clear()
    assert pasada.main([*corte, "--desde", "pruebas"]) == 0
    hechos.clear()
    version["huella"] = "otra"                                                       # se ha tocado el código después
    assert pasada.main([*corte, "--publicar", "--solo", "publicar-limpios"]) == 1 and hechos == []
    version["huella"] = "h"
    assert pasada.main([*corte, "--publicar", "--desde", "publicar-limpios"]) == 0 and hechos == SUBIDAS
    assert "han cambiado" in capsys.readouterr().out


def test_un_plan_mas_corto_no_borra_un_paso_fallido(cadena, capsys):
    hechos, codigos, _ = cadena
    corte = ["--corte", "2026-12-24"]
    codigos["precios-yahoo"] = 1
    assert pasada.main([*corte, "--refrescar"]) == 1
    codigos.clear()
    hechos.clear()
    assert pasada.main(corte) == 1 and hechos == [] and "--plan-nuevo" in capsys.readouterr().out
    assert "precios-yahoo" in pasada.leer_plan(CORTE)
    assert pasada.main([*corte, "--plan-nuevo"]) == 0 and "precios-yahoo" not in pasada.leer_plan(CORTE)


def test_solo_con_un_nombre_mal_escrito_se_dice(capsys):
    with pytest.raises(SystemExit):
        pasada.main(["--solo", "examen", "prueba", "--plan"])
    assert "'prueba'" in capsys.readouterr().err


# --- Comprobaciones de los datos ----------------------------------------------------------------
@pytest.mark.parametrize(("mal", "codigo"), [(5, 0), (6, 1)])
@pytest.mark.parametrize("como", ["error", "sin enlazar", "no intentado"])
def test_limite_de_precios_que_fallan(tmp_path, monkeypatch, capsys, mal, codigo, como):
    """Hasta el 5 % de lo pedido, y cuenta igual lo que falla, lo que no enlaza y lo que no se llegó a pedir."""
    from ingesta.mercados_series.proveedores import yahoo
    monkeypatch.setattr(almacen, "corpus_dir", lambda *_a: tmp_path)
    monkeypatch.setattr(pasada.corte_mod, "corte_vigente", lambda: CORTE)
    lista = pasada._ruta_tickers(tmp_path / "logs" / refrescar.CARPETA_LOGS, CORTE)
    assert pasada.comprobar_descarga_precios() == 1                                   # sin lista de pedidos
    lista.parent.mkdir(parents=True)
    tk = [f"T{i}" for i in range(99)] + ["NA"]                                         # NA es un ticker, no un vacío
    pd.DataFrame({"ticker": tk}).to_csv(lista, index=False)
    r = pd.DataFrame({"ticker": tk, "estado": "ok", "error": None, "avisos": [[] for _ in tk]})
    if como == "error":
        r.loc[r.index[-mal:], ["estado", "error"]] = ["error", "HTTP 500"]
    elif como == "sin enlazar":
        r["avisos"] = [[f"{yahoo.AVISO_SIN_ENLAZAR}: x"] if i >= 100 - mal else [] for i in range(100)]
    else:
        r = r.iloc[:-mal]
    monkeypatch.setattr(yahoo, "leer_registro", lambda _e: r)
    assert pasada.comprobar_descarga_precios() == codigo
    assert f"{100 - mal} de 100" in capsys.readouterr().out


@pytest.mark.parametrize(("sin", "codigo"), [(3, 0), (4, 1)])
def test_limite_de_miembros_sin_precio(monkeypatch, tmp_path, sin, codigo):
    from ingesta.mercados_series import sp500_master
    ids = [f"E{i}" for i in range(500)]
    monkeypatch.setattr(pasada.corte_mod, "corte_vigente", lambda: CORTE)
    monkeypatch.setattr(sp500_master, "tramos_en", lambda _c: pd.DataFrame(
        {"id": ids, "clave": ids, "desde": T("2026-12-21"), "hasta": pd.NaT}))
    pd.DataFrame({"ticker": ids[sin:], "sesion": CORTE, "fecha_publicacion": CORTE}).to_parquet(tmp_path / "p.parquet")
    monkeypatch.setattr(sp500_master, "ruta", lambda _t: tmp_path / "p.parquet")
    assert pasada.comprobar_sp500() == codigo


def test_una_tabla_de_verificaciones_vacia_no_pasa(tmp_path, monkeypatch, capsys):
    from ingesta.comun import rutas
    t = tmp_path / "tablas"
    t.mkdir()
    avisos = [(tk, "dividendo_anulado", 1, "") for tk in pasada.ANULACIONES_A11]
    pd.DataFrame(avisos, columns=["ticker", "tipo", "n", "nota"]).to_csv(t / "precios_curados_avisos.csv", index=False)
    pd.DataFrame({"serie": ["s"]}).to_csv(t / "curada_resumen.csv", index=False)
    (tmp_path / "curada_manifiesto.json").touch()
    monkeypatch.setattr(rutas, "resultados_dir", lambda *_a: tmp_path)
    monkeypatch.setattr(almacen, "ruta_series", lambda *_a: tmp_path / "x.parquet")
    monkeypatch.setattr(pasada, "_lista", lambda: (None, None, {"s"}, None, None))
    for f, comprobar in (("precios_curados", pasada.comprobar_precios), ("curada", pasada.comprobar_curada)):
        v = pd.DataFrame({"verificacion": ["a"], "estado": ["ok"], "filas_fallan": [0], "detalle": [""]})
        v.to_csv(t / f"{f}_verificaciones.csv", index=False)
        assert comprobar() == 0
        v.iloc[:0].to_csv(t / f"{f}_verificaciones.csv", index=False)
        assert comprobar() == 1 and "vacía" in capsys.readouterr().out


def test_ficha_sin_la_ruta_del_pc(tmp_path):
    from ingesta.comun.fichas import sin_ruta_local
    raiz = tmp_path / "corpus"
    x = {"a": [{"ruta": str(raiz / "crudo" / "x.json"), "n": 1}], "b": f"{raiz}_copia/x", "c": raiz.as_posix() + "/y"}
    assert sin_ruta_local(x, raiz) == {"a": [{"ruta": "<corpus>/crudo/x.json", "n": 1}], "b": f"{raiz}_copia/x", "c": "<corpus>/y"}


def test_publicacion_cortada_devuelve_todo_el_conjunto_previo(tmp_path):
    """Sin manifiesto, lo que haya puede ser ya de la publicación nueva: no se mezcla con la anterior."""
    from ingesta.mercados_series import curada
    nombres = ["base_curada.parquet", "alias.parquet", curada.FICHERO_MANIFIESTO]
    previa = tmp_path / f"{curada.PREFIJO_PREVIA}x"

    def monta(en_previa, en_series):
        previa.mkdir()
        for d, ns, texto in ((previa, en_previa, "vieja"), (tmp_path, en_series, "nueva")):
            for n in ns:
                (d / n).write_text(texto, encoding="utf-8")
    monta(nombres, nombres[:1])                                    # cortada al mover lo nuevo, antes del manifiesto
    curada._limpiar_restos(tmp_path, nombres)
    assert {(tmp_path / n).read_text(encoding="utf-8") for n in nombres} == {"vieja"} and not previa.exists()
    monta(nombres, nombres)                                        # ya estaba todo cambiado: se queda lo nuevo
    curada._limpiar_restos(tmp_path, nombres)
    assert {(tmp_path / n).read_text(encoding="utf-8") for n in nombres} == {"nueva"} and not previa.exists()


def test_una_reanudacion_no_recorta_el_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(almacen, "corpus_dir", lambda *_a: tmp_path)
    ps = pasada.pasos(CORTE, refrescar_todo=True)
    pasada.apuntar_plan(CORTE, ps, completa=True)
    entero = json.loads(pasada._ruta_plan(CORTE).read_text(encoding="utf-8"))
    assert "precios-yahoo" in entero and not any(x.startswith("publicar") for x in entero)
    pasada.apuntar_plan(CORTE, pasada.pasos(CORTE, pruebas=False), completa=False)       # --desde sin --refrescar
    assert json.loads(pasada._ruta_plan(CORTE).read_text(encoding="utf-8")) == entero


def test_fijar_corte_no_retrocede_y_conserva_los_comentarios(tmp_path):
    r = tmp_path / "corte.yaml"
    r.write_text('# nota\ncorte: "2026-11-13"\n', encoding="utf-8")
    assert pasada.fijar_corte(CORTE, r) == 0
    assert r.read_text(encoding="utf-8") == '# nota\ncorte: "2026-12-24"\n'
    assert pasada.fijar_corte(T("2026-11-13"), r) == 0 and "2026-12-24" in r.read_text(encoding="utf-8")


# --- Altas del S&P 500 --------------------------------------------------------------------------
def _lista(ruta):
    ruta.write_text("# cabecera\n# Series: 1 (queda 1).\n# Precios: 3 (fuera 1, queda 2). Nota que se conserva.\nseries:\n"
                    "  s: {decision: queda}\nprecios:\n  AAPL: {decision: queda, regla: r, motivo: 'a: b'}\n"
                    "  PARA: {decision: fuera, regla: r}\n  'cb:BTC-USD': {decision: queda, regla: r}\n", encoding="utf-8")
    return ruta


TRAMOS = pd.DataFrame({"ticker": ["AAPL", "VIEJA", "SN", "BF.C", "PARA", "ECHO"],
                       "alta": pd.to_datetime(["1996-01-02", "2025-01-02", "2026-12-02", "2026-12-21", "2026-12-21", "2026-12-21"]),
                       "baja": pd.NaT})


def test_altas_se_apuntan_una_vez_y_sin_tocar_lo_demas(tmp_path, capsys):
    ruta = _lista(tmp_path / "lista.yaml")
    antes = ruta.read_text(encoding="utf-8").splitlines()
    nuevas = altas_sp500.anotar(TRAMOS, ruta)
    assert nuevas == {"SN": T("2026-12-02"), "BF-C": T("2026-12-21"), "ECHO": T("2026-12-21")}      # VIEJA: del fichero
    assert "PARA" in capsys.readouterr().out                                              # fuera: se avisa y no se toca
    despues = ruta.read_text(encoding="utf-8").splitlines()
    assert "# Precios: 6 (fuera 1, queda 5). Nota que se conserva." in despues
    assert set(antes) - set(despues) == {antes[2]} and curada_precios.queda_cabecera(ruta) == 5
    lista = curada_precios.cargar_lista_precios(ruta)
    assert list(lista) == sorted(lista) and lista["SN"]["regla"] == refrescar.REGLA_ALTA
    assert altas_sp500.anotar(TRAMOS, ruta) == {} and ruta.read_text(encoding="utf-8").splitlines() == despues


def test_altas_solo_hasta_el_corte(tmp_path):
    """La fuente puede traer ya cambios de después del corte: esos son de la pasada siguiente."""
    lista = curada_precios.cargar_lista_precios(_lista(tmp_path / "lista.yaml"))
    assert set(altas_sp500.altas(TRAMOS, lista, T("2026-12-20"))[0]) == {"SN"}
    assert set(altas_sp500.altas(TRAMOS, lista, T("2026-12-21"))[0]) == {"SN", "BF-C", "ECHO"}


def test_las_altas_se_descargan_aunque_no_tengan_fichero(tmp_path):
    ruta = _lista(tmp_path / "lista.yaml")
    altas_sp500.anotar(TRAMOS, ruta)
    (tmp_path / "precios" / "yahoo").mkdir(parents=True)
    (tmp_path / "precios" / "yahoo" / "AAPL.parquet").touch()
    assert refrescar.tickers_yahoo(ruta, tmp_path / "precios") == ["AAPL", "BF-C", "ECHO", "SN"]


def test_completar_pide_el_precio_y_llena_el_inventario(tmp_path, monkeypatch):
    ruta, tablas, precios = _lista(tmp_path / "lista.yaml"), tmp_path / "t", tmp_path / "precios"
    tablas.mkdir()
    (precios / "yahoo").mkdir(parents=True)
    pd.DataFrame([{**dict.fromkeys(inventario.COLUMNAS_PRECIOS_INV, ""), "ticker": "AAPL", "proveedor": "yahoo"}]).to_csv(
        tablas / "inventario_precios.csv", index=False)
    monkeypatch.setattr(altas_sp500.seleccion, "tablas_desde_lista", lambda *_a: {})
    altas_sp500.anotar(TRAMOS[TRAMOS["ticker"] == "SN"], ruta)
    with pytest.raises(RuntimeError, match="SN"):
        altas_sp500.completar("x", ruta_lista=ruta, tablas=tablas, precios=precios)
    ses = pd.bdate_range("2015-01-01", "2026-12-24")
    pd.DataFrame({"sesion": ses, "open": 1.0, "close": 1.0, "volume": 5.0, "mercado": "XNYS", "divisa": "USD",
                  "descargado": T("2026-12-28", tz="UTC")}).to_parquet(precios / "yahoo" / "SN.parquet")
    assert altas_sp500.completar("x", ruta_lista=ruta, tablas=tablas, precios=precios) == ["SN"]
    fila = pd.read_csv(tablas / "inventario_precios.csv", dtype=str).set_index("ticker").loc["SN"]
    assert (fila["mercado"], fila["divisa"], fila["tipo_yahoo"], fila["desde"]) == ("XNYS", "USD", "EQUITY", "2015-01-01")
    e = curada_precios.cargar_lista_precios(ruta)["SN"]
    assert e["desde_2016"] is True and "desde_2007" not in e and e["con_volumen"] is True
    assert altas_sp500.completar("x", ruta_lista=ruta, tablas=tablas, precios=precios) == []


# --- Informe ------------------------------------------------------------------------------------
CP = T("2026-11-13")


def _series(filas):
    d = pd.DataFrame(filas, columns=["serie", "fecha_referencia", "vintage", "fecha_publicacion", "valor"])
    return d.assign(fecha_referencia=pd.to_datetime(d["fecha_referencia"]), fecha_publicacion=pd.to_datetime(d["fecha_publicacion"]))


def test_comparar_series_separa_lo_nuevo_de_lo_corregido():
    pytest.importorskip("duckdb")
    a = _series([("A", "2026-10-01", "u", "2026-10-05", 1.0), ("A", "2026-11-02", "u", "2026-11-05", 2.0),
                 ("B", "2026-10-01", "u", "2026-10-05", 1.0), ("B", "2026-10-02", "u", "2026-10-06", np.nan)])
    b = _series([("A", "2026-10-01", "u", "2026-10-05", 1.0 + 1e-12), ("A", "2026-11-02", "u", "2026-11-05", 2.0),
                 ("A", "2026-12-01", "u", "2026-12-04", 3.0),                                  # dato nuevo
                 ("A", "2026-10-01", "v2", "2026-12-04", 1.1),                                 # revisión normal
                 ("B", "2026-10-01", "u", "2026-10-07", 1.5), ("B", "2026-09-01", "u", "2026-09-04", 1.0)])
    r = informe_pasada.comparar_series(a, b, CP)
    assert r.loc["A"].to_dict() == {"nuevas": 2, "de_periodos_viejos": 1, "cambia_valor": 0, "cambia_fecha": 0,
                                    "quitadas": 0, "anadidas_atras": 0}
    assert r.loc["B"].to_dict() == {"nuevas": 0, "de_periodos_viejos": 0, "cambia_valor": 1, "cambia_fecha": 1,
                                    "quitadas": 1, "anadidas_atras": 1}


def _precios(n=5, inicio="2026-11-10"):
    s = pd.bdate_range(inicio, periods=n)
    return pd.DataFrame({"sesion": s, "fecha_publicacion": s, **dict.fromkeys(informe_pasada.CAMPOS_PRECIO, 1.0)})


def test_comparar_precios_y_sp500():
    a, b = _precios(4), _precios(6)
    assert informe_pasada.comparar_precios(a, b, CP) == {"nuevas": 2, "cambia_valor": 0, "campos": "", "cambia_fecha": 0,
                                                         "quitadas": 0, "anadidas_atras": 0}
    b.loc[0, "close"], b.loc[1, "volume"] = 1.1, np.nan
    r = informe_pasada.comparar_precios(a, b, CP)
    assert (r["cambia_valor"], r["campos"]) == (2, "close+volume")
    assert informe_pasada.comparar_precios(None, _precios(2), CP)["anadidas_atras"] == 2          # ticker nuevo
    pytest.importorskip("duckdb")
    x = informe_pasada.comparar_sp500(a.assign(ticker="E1"), pd.concat([b.assign(ticker="E1"), _precios(2).assign(ticker="E2")]), CP)
    assert (x["nuevas"], x["cambia_valor"], x["empresas_cambian"], x["anadidas_atras"], x["empresas_atras"]) == (2, 2, 1, 2, 1)


def test_comparar_miembros():
    a = pd.DataFrame({"id": ["E1", "E2"], "ticker": ["AES", "KO"], "alta": T("2000-01-03"), "baja": pd.NaT})
    b = pd.DataFrame({"id": ["E1", "E2", "E3"], "ticker": ["AES", "KO", "SN"],
                      "alta": pd.to_datetime(["2000-01-03", "2000-01-03", "2026-12-02"]),
                      "baja": pd.to_datetime(["2026-12-02", None, None])})
    assert informe_pasada.comparar_miembros(a, b, CP) == (["2026-12-02 entra SN", "2026-12-02 sale AES"], 0)
    assert informe_pasada.comparar_miembros(a, b.assign(alta=T("2001-01-02")), CP)[1] > 0


def test_paradas():
    pytest.importorskip("duckdb")
    dias = pd.bdate_range("2026-06-01", CORTE)
    viva = pd.DataFrame({"serie": "viva", "fecha_referencia": dias, "fecha_publicacion": dias, "vintage": "u", "valor": 1.0})
    muerta = viva[viva["fecha_referencia"] <= CP].assign(serie="muerta")
    assert informe_pasada.paradas(pd.concat([viva, muerta]), CORTE) == {"muerta": "2026-11-13"}


def test_redactar_cabe_en_una_pagina_y_cuenta_los_fallos():
    pasos = pd.DataFrame([("alfred", 1, 600.0), ("alfred", 0, 1200.0), ("curar", 1, 300.0), ("comprobar-wdi", 0, 2.0)],
                         columns=["paso", "codigo", "segundos"]).assign(
        inicio=T("2026-12-28 10:00", tz="UTC"), log="x.log", grupo="g")
    muchas = {f"s{k}": "2026-01-01" for k in range(200)}
    series = pd.DataFrame({"nuevas": 3, "de_periodos_viejos": 1, "cambia_valor": 1, "cambia_fecha": 0, "quitadas": 0,
                           "anadidas_atras": 0}, index=list(muchas))
    sem = pd.DataFrame({"id": ["AAA"], "antes": ["verde"], "ahora": ["rojo"]})
    t = informe_pasada.redactar(CORTE, {"pasos": pasos, "corte_previo": "2026-11-13", "series": series, "paradas": muchas,
                                        "paradas_antes": {"s0": "2026-01-01"}, "semaforos": sem, "tickers_mal": ["PARA"]})
    assert "PARADA en `curar`" in t and "resuelto al repetirlo" in t and "**sin resolver**" in t
    assert "verde → rojo: 1 (`AAA`)" in t and "paradas desde esta pasada (199)" in t and "| alfred | 30 min | 2 |" in t
    assert len(t.splitlines()) < 70 and max(map(len, t.splitlines())) < 700


def test_una_fuente_que_no_da_datos_sale_en_el_informe(tmp_path):
    """El paso acaba con 0 porque se sigue con lo guardado: tiene que verse igual."""
    desde = T("2026-12-28 10:00", tz="UTC")

    def meta(fuente, nombre, hora, **kw):
        (tmp_path / "crudo" / fuente).mkdir(parents=True, exist_ok=True)
        p = tmp_path / "crudo" / fuente / f"{nombre}.meta.json"
        p.write_text(json.dumps({"descargado_utc": f"2026-12-28T{hora}:00:00+00:00", **kw}), encoding="utf-8")
        os.utime(p, (desde.timestamp() + 60,) * 2)
        return p
    meta("bis", "20261228_WS_DSR.csv", 11, error="503")
    meta("oecd", "20261228_a.csv", 11, error="503")
    meta("oecd", "20261229_a.csv", 12)                                       # al repetir, bien
    os.utime(meta("mof", "20261120_b.csv", 11, error="x"), (0, 0))           # de otra pasada
    log = tmp_path / "logs" / refrescar.CARPETA_LOGS / f"{CORTE:%Y%m%d}_descargar-bancos.log"
    log.parent.mkdir(parents=True)
    log.write_text("\n### 1\nNO SE HAN DESCARGADO (se conserva lo guardado): bbk:X\n\n### 2\n"
                   "AVISO: el sitio no permite la descarga; se sigue con lo guardado: rba:A, rba:B\n", encoding="utf-8")
    r = informe_pasada.fuentes_sin_datos(tmp_path, CORTE, desde)
    assert r == {"bis": ["WS_DSR.csv"], "rba": ["rba:A", "rba:B"]}
    pasos = pd.DataFrame({"paso": ["x"], "codigo": 0, "segundos": 1.0, "inicio": desde, "log": "x"})
    assert "bis (`WS_DSR.csv`); rba (`rba:A`, `rba:B`)" in informe_pasada.redactar(CORTE, {"pasos": pasos, "sin_datos": r})


def test_foto_no_se_rehace_ni_la_toca_una_publicacion(tmp_path, monkeypatch):
    monkeypatch.setattr(almacen, "corpus_dir", lambda *_a: tmp_path / "corpus")
    base, man = tmp_path / "base.parquet", tmp_path / "man.json"
    base.write_bytes(b"viejo")
    man.write_text('{"corte_g2": "2026-11-13"}', encoding="utf-8")
    origenes = {"base_curada.parquet": base, "curada_manifiesto.json": man, "falta.csv": tmp_path / "no.csv"}
    f = informe_pasada.foto(CORTE, origenes)
    (tmp_path / "tmp").write_bytes(b"nuevo")
    os.replace(tmp_path / "tmp", base)                         # así publica el almacén
    man.write_text('{"corte_g2": "2026-12-24"}', encoding="utf-8")
    assert informe_pasada.foto(CORTE, origenes) == f
    assert (f / "base_curada.parquet").read_bytes() == b"viejo"
    assert json.loads((f / informe_pasada.FICHERO_FOTO).read_text(encoding="utf-8"))["corte_previo"] == "2026-11-13"


# --- Fechas medidas: solo se acumulan (pasada del 2026-12-28: se perdían 203 excepciones y 321 fechas de la Fed) ---
def test_excepciones_medidas_no_se_pierden():
    from ingesta.mercados_series.fuentes import fred
    cols = ["serie", "fecha_referencia", "fecha_publicacion"]
    previas = pd.DataFrame([("fred:UNRATE", "2025-09-01", "2025-11-20"), ("fred:BAA", "2020-01-01", "2020-02-05")], columns=cols)
    nuevas = pd.DataFrame([("fred:BAA", "2020-01-01", "2020-02-03"), ("fred:BAA", "2026-11-01", "2026-12-02")], columns=cols)
    t = fred.unir_excepciones(previas, nuevas).set_index(cols[:2])["fecha_publicacion"]
    assert len(t) == 3
    assert t[("fred:UNRATE", pd.Timestamp("2025-09-01"))] == pd.Timestamp("2025-11-20")    # no se ha vuelto a medir
    assert t[("fred:BAA", pd.Timestamp("2020-01-01"))] == pd.Timestamp("2020-02-05")       # nunca antes


def test_fechas_oficiales_de_la_fed_solo_crecen(tmp_path):
    from ingesta.mercados_series.fuentes import fred
    ruta = tmp_path / "fed.csv"
    ruta.write_text("publicador,fecha,origen\nfed_h15,2026-11-25,web\nfed_h15,2026-11-27,web\nfed_h10,2026-11-23,web\n",
                    encoding="utf-8")

    class Cliente:
        hoy = pd.Timestamp("2026-12-01")

        def fechas_release(self, _rid, **_k):       # sin la del 27; con una intermedia que no estaba y una futura
            return ["2026-11-25", "2026-11-26", "2026-11-30", "2026-12-02"]

    t = fred.descargar_fechas_oficiales(Cliente(), ruta)
    assert t[t["publicador"] == "fed_h15"]["fecha"].tolist() == ["2026-11-25", "2026-11-27", "2026-11-30"]
    assert set(t.loc[t["fecha"] == "2026-11-27", "origen"]) == {"web"}
    pd.testing.assert_frame_equal(fred.descargar_fechas_oficiales(Cliente(), ruta), t)      # repetirla no cambia nada
