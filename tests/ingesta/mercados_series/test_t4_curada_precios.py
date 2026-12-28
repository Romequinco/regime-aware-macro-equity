"""Paso 4 del Tema 1 · ``curada_precios``: precios curados con datos SINTÉTICOS y sin red.

Un ticker de la NYSE de junio a noviembre de 2026 con una vela de relleno en el Día del Trabajo (2026-09-07,
cerrado: repite el cierre y no tiene volumen), una vela con movimiento el 2026-07-03 (cerrado, pero no es
relleno: se queda con aviso), dos aperturas de relleno (open == high == low == close, con y sin volumen) y sesiones
publicadas después del corte G2. Se comprueba: se quita el relleno, se anula la apertura sin tocar el cierre, el
corte, un ticker «fuera» no se copia, una vela de relleno con dividendo se queda, una verificación que falla no
publica nada (y deja lo anterior como estaba), la orden es idempotente y ``precios/`` no cambia.

La última prueba lleva ``@pytest.mark.datos`` y se salta si falta la base real del corpus (como el resto del tema):
cura unos pocos tickers reales en una carpeta temporal y, si ya existen, mira las tablas reales.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from ingesta.comun.rutas import resultados_dir
from ingesta.mercados_series import almacen, curada_precios, visibilidad
from ingesta.mercados_series.contrato import COLUMNAS_PRECIOS, primera_decision_vec

CORTE = pd.Timestamp("2026-11-13")           # fijo: los datos sintéticos son de junio a noviembre de 2026
RELLENO = pd.Timestamp("2026-09-07")         # Labor Day: NYSE cerrada
CERRADO_CON_MOVIMIENTO = pd.Timestamp("2026-07-03")
PLANA_SIN_VOLUMEN = pd.Timestamp("2026-08-10")
PLANA_CON_VOLUMEN = pd.Timestamp("2026-08-11")
NORMAL = pd.Timestamp("2026-08-12")
META_VACIA = pd.DataFrame(columns=["proveedor", "ticker", "clase", "mercado", "tipo_yahoo"]).set_index(
    ["proveedor", "ticker"])


def _precios(ticker: str, semilla: int = 0, dividendo_relleno: float = 0.0, sin_apertura: bool = False) -> pd.DataFrame:
    """Tabla del contrato (as-traded) con fechas de publicación reales del cierre de la NYSE."""
    rng = np.random.default_rng(semilla)
    ses = pd.bdate_range("2026-06-29", "2026-11-20")
    n = len(ses)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    open_ = close * np.exp(rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * 1.004
    low = np.minimum(open_, close) * 0.996
    vol = np.full(n, 1e6)
    div = np.zeros(n)
    i = ses.get_loc(RELLENO)
    close[i] = close[i - 1]
    open_[i] = high[i] = low[i] = close[i]
    vol[i] = 0.0
    div[i] = dividendo_relleno
    for d, v in ((PLANA_SIN_VOLUMEN, np.nan), (PLANA_CON_VOLUMEN, 5e5)):
        j = ses.get_loc(d)
        open_[j] = high[j] = low[j] = close[j]
        vol[j] = v
    if sin_apertura:                                 # fondo con valor liquidativo: sin apertura ni rango
        open_, high, low = close.copy(), close.copy(), close.copy()
    disp = visibilidad.disponible_cierre_serie(pd.Series(ses), "XNYS")
    df = pd.DataFrame({
        "ticker": ticker, "sesion": ses, "mercado": "XNYS", "open": open_, "high": high, "low": low,
        "close": close, "volume": vol, "dividendo": div, "split": 1.0, "divisa": "USD",
        "fecha_publicacion": primera_decision_vec(disp).to_numpy(), "disponible_utc": disp.to_numpy(),
        "fuente": "sintetico", "descargado": pd.Timestamp("2026-11-21", tz="UTC")})
    return df[list(COLUMNAS_PRECIOS)]


LISTA = {"AAA": {"decision": "queda"}, "BBB": {"decision": "queda", "aviso": "serie sospechosa"},
         "ZZZ": {"decision": "fuera"}}


@pytest.fixture
def entorno(tmp_path):
    origen = tmp_path / "precios"
    for k, tk in enumerate(("AAA", "BBB", "ZZZ")):
        almacen.escribir_precios(_precios(tk, semilla=k, dividendo_relleno=0.5 if tk == "BBB" else 0.0), "yahoo",
                                 ruta=origen / "yahoo")
    return {"origen": origen, "destino": tmp_path / "corpus" / "precios_curados", "tablas": tmp_path / "tablas"}


def _curar(e, **kw):
    return curada_precios.curar_precios(e["origen"], e["destino"], e["tablas"], kw.pop("lista", LISTA), corte=CORTE,
                                        meta=META_VACIA, registro=None, **kw)


def _leer(e, tk):
    return curada_precios.leer_precios_curados(tk, "yahoo", raiz=e["destino"])


def _bytes(carpeta):
    return {p.relative_to(carpeta).as_posix(): p.read_bytes() for p in sorted(carpeta.rglob("*")) if p.is_file()}


def test_quita_la_vela_de_relleno_y_deja_la_que_se_mueve(entorno):
    r = _curar(entorno)
    assert r["ok"], r["verificaciones"]
    c = _leer(entorno, "AAA")
    assert RELLENO not in set(c["sesion"])
    assert CERRADO_CON_MOVIMIENTO in set(c["sesion"])             # día cerrado con movimiento: solo aviso
    av = r["avisos"].set_index(["ticker", "tipo"])
    assert av.loc[("AAA", "sesion_fuera_calendario_relleno"), "accion"] == "quitada"
    assert av.loc[("AAA", "sesion_fuera_calendario_relleno"), "n"] == 1
    assert av.loc[("AAA", "sesion_fuera_calendario"), "accion"] == "solo aviso"
    res = r["resumen"].set_index("ticker")
    assert res.loc["AAA", "velas_quitadas"] == 1
    assert res.loc["AAA", "sesiones_despues"] == res.loc["AAA", "sesiones_antes"] - 1 - res.loc["AAA", "fuera_corte"]


def test_anula_la_apertura_de_relleno_sin_tocar_el_cierre(entorno):
    r = _curar(entorno)
    o = almacen.leer_precios("AAA", "yahoo", ruta=entorno["origen"] / "yahoo").set_index("sesion")
    c = _leer(entorno, "AAA").set_index("sesion")
    for d in (PLANA_SIN_VOLUMEN, PLANA_CON_VOLUMEN):              # la regla exacta del EDA: con o sin volumen
        assert c.loc[d, ["open", "high", "low"]].isna().all()
        assert c.loc[d, "close"] == o.loc[d, "close"]
        assert c.loc[d, "volume"] == o.loc[d, "volume"] or (np.isnan(c.loc[d, "volume"]) and np.isnan(o.loc[d, "volume"]))
    assert (c.loc[NORMAL, ["open", "high", "low", "close"]] == o.loc[NORMAL, ["open", "high", "low", "close"]]).all()
    assert c["open"].isna().sum() == 2
    assert (c["close"] == o.loc[c.index, "close"]).all()
    av = r["avisos"].set_index(["ticker", "tipo"])
    sin, con = av.loc[("AAA", "apertura_igual_cierre")], av.loc[("AAA", "apertura_igual_cierre_con_volumen")]
    assert sin["accion"] == con["accion"] == "nulo" and sin["n"] == con["n"] == 1
    assert sin["primera"] == "2026-08-10" and con["primera"] == "2026-08-11"
    assert r["resumen"].set_index("ticker").loc["AAA", "aperturas_anuladas"] == 2


def test_avisos_de_apertura_con_volumen_y_sin_apertura(tmp_path):
    origen = tmp_path / "precios"
    almacen.escribir_precios(_precios("AAA"), "yahoo", ruta=origen / "yahoo")
    almacen.escribir_precios(_precios("FND", semilla=7, sin_apertura=True), "yahoo", ruta=origen / "yahoo")
    lista = {"AAA": {"decision": "queda"}, "FND": {"decision": "queda"}}
    r = curada_precios.curar_precios(origen, tmp_path / "precios_curados", tmp_path / "tablas", lista, corte=CORTE,
                                     meta=META_VACIA, registro=None)
    assert r["ok"], r["verificaciones"]
    av = r["avisos"].set_index(["ticker", "tipo"])
    n = curada_precios.leer_precios_curados("FND", "yahoo", raiz=tmp_path / "precios_curados")
    assert n["open"].isna().all() and n["close"].notna().all()
    assert av.loc[("FND", "apertura_igual_cierre_con_volumen"), "n"] == len(n) - 1   # todas con volumen salvo una
    assert av.loc[("FND", "apertura_igual_cierre"), "n"] == 1
    fila = av.loc[("FND", "sin_apertura")]
    assert fila["accion"] == "solo aviso" and fila["n"] == len(n) and "cierre" in fila["nota"]
    assert ("AAA", "sin_apertura") not in av.index                  # 2 de ~100 sesiones sin open: no
    guardado = pd.read_csv(tmp_path / "tablas" / "precios_curados_avisos.csv")
    assert {"apertura_igual_cierre_con_volumen", "sin_apertura"} <= set(guardado["tipo"])


def test_aviso_no_llega_corte_con_su_motivo(tmp_path):
    """3b-2: un fichero cuyo último dato es anterior a la última sesión de su calendario antes del corte lleva
    ``no_llega_corte`` con el motivo de ``estado_3b.MOTIVOS_REFRESCO``; uno que llega, no."""
    from ingesta.mercados_series import estado_3b

    origen = tmp_path / "precios"
    corto = _precios("NESN.SW")
    almacen.escribir_precios(corto[corto["sesion"] <= "2026-10-13"], "yahoo", ruta=origen / "yahoo")
    almacen.escribir_precios(_precios("AAA"), "yahoo", ruta=origen / "yahoo")
    lista = {"AAA": {"decision": "queda"}, "NESN.SW": {"decision": "queda"}}
    r = curada_precios.curar_precios(origen, tmp_path / "precios_curados", tmp_path / "tablas", lista, corte=CORTE,
                                     meta=META_VACIA, registro=None)
    assert r["ok"], r["verificaciones"]
    av = r["avisos"].set_index(["ticker", "tipo"])
    fila = av.loc[("NESN.SW", "no_llega_corte")]
    assert fila["primera"] == "2026-10-13" and fila["ultima"] == "2026-11-13" and fila["n"] == 23
    assert estado_3b.MOTIVOS_REFRESCO["NESN.SW"] in fila["nota"]
    assert ("AAA", "no_llega_corte") not in av.index
    # sin calendario del mercado: días L-V; Coinbase publica al día siguiente (retraso 1: el 12 es la última)
    assert curada_precios.ultima_sesion_esperada(None, CORTE) == pd.Timestamp("2026-11-13")
    assert curada_precios.ultima_sesion_esperada("CRYPTO", CORTE, retraso_dias=1) == pd.Timestamp("2026-11-12")


def test_corte_g2(entorno):
    r = _curar(entorno)
    c = _leer(entorno, "AAA")
    assert c["fecha_publicacion"].max() <= CORTE
    assert c["sesion"].max() == CORTE                              # viernes 13: se publica ese día a las 16:30 NY
    res = r["resumen"].set_index("ticker")
    assert res.loc["AAA", "fuera_corte"] == 5                      # del 16 al 20 de noviembre
    assert res.loc["AAA", "hasta"] == "2026-11-13" and res.loc["AAA", "hasta_original"] == "2026-11-20"


def test_salto_junto_al_corte_queda_fuera_hasta_que_se_puede_ver():
    """Un salto a 2 sesiones del corte se publica 3 sesiones después (P11, look-ahead): sus velas no están al corte.
    La verificación lo admite solo porque P11 las retrasó: si faltan sin ese motivo, o se quedan, falla."""
    o = _precios("AAA")
    salto = pd.Timestamp("2026-11-12")
    o.loc[o["sesion"] >= salto, ["open", "high", "low", "close"]] *= 1.8
    r = curada_precios.curar_ticker(o, CORTE, clase="accion")
    assert r.curado["sesion"].max() == pd.Timestamp("2026-11-11")
    assert r.curado["fecha_publicacion"].max() <= CORTE
    assert r.saneado.tras_corte == {salto, CORTE} and r.fuera_corte == 5 + 2
    f = curada_precios.verificar_ticker(o, r.curado, CORTE, saneado=r.saneado)
    assert not any(f.values()), f
    sin_motivo = curada_precios.verificar_ticker(o, r.curado, CORTE)
    assert sin_motivo["quitadas_solo_relleno"] == 2
    de_mas = curada_precios.verificar_ticker(o, r.curado[r.curado["sesion"] != NORMAL], CORTE, saneado=r.saneado)
    assert de_mas["quitadas_solo_relleno"] == 1


def test_ticker_fuera_no_se_copia(entorno):
    r = _curar(entorno)
    assert r["tickers"] == 2 and r["queda"] == 2
    assert not curada_precios.ruta_precios_curados("yahoo", "ZZZ", entorno["destino"]).exists()
    assert curada_precios.ruta_precios_curados("yahoo", "AAA", entorno["destino"]).exists()
    assert "ZZZ" not in set(r["resumen"]["ticker"]) and "ZZZ" not in set(r["avisos"]["ticker"])
    assert r["avisos"].set_index(["ticker", "tipo"]).loc[("BBB", "aviso_lista"), "nota"] == "serie sospechosa"


def test_relleno_con_dividendo_se_conserva(entorno):
    r = _curar(entorno)
    c = _leer(entorno, "BBB")
    assert RELLENO in set(c["sesion"])
    assert c.set_index("sesion").loc[RELLENO, "dividendo"] == 0.5
    av = r["avisos"].set_index(["ticker", "tipo"])
    assert av.loc[("BBB", "relleno_con_evento"), "accion"] == "solo aviso"
    assert ("BBB", "sesion_fuera_calendario_relleno") not in av.index


def test_verificacion_que_falla_no_publica_nada(entorno, monkeypatch):
    assert _curar(entorno)["ok"]
    antes = _bytes(entorno["destino"])
    tablas_antes = {n: (entorno["tablas"] / n).read_bytes() for n in ("precios_curados_avisos.csv",
                                                                       "precios_curados_resumen.csv")}
    original = curada_precios.curar_ticker

    def roto(p, *a, **k):                                          # un error al montar la tabla: cambia un cierre
        r = original(p, *a, **k)
        r.curado.loc[r.curado.index[0], "close"] *= 1.01
        return r

    monkeypatch.setattr(curada_precios, "curar_ticker", roto)
    r = _curar(entorno)
    assert not r["ok"]
    ver = pd.read_csv(entorno["tablas"] / "precios_curados_verificaciones.csv").set_index("verificacion")
    assert ver.loc["close_intacto", "estado"] == "fallo" and ver.loc["close_intacto", "n_fallos"] == 2
    assert ver.loc["fechas_intactas", "estado"] == "ok"
    assert _bytes(entorno["destino"]) == antes                     # lo anterior, tal cual
    assert {n: (entorno["tablas"] / n).read_bytes() for n in tablas_antes} == tablas_antes
    assert not list(entorno["destino"].parent.glob("precios_curados.*"))


def test_recuento_que_no_cuadra_no_publica(entorno):
    lista = {**LISTA, "SINFICHERO": {"decision": "queda"}}
    r = _curar(entorno, lista=lista)
    assert not r["ok"]
    ver = r["verificaciones"].set_index("verificacion")
    assert ver.loc["recuento_tickers", "estado"] == "fallo" and ver.loc["queda_sin_fichero", "estado"] == "fallo"
    assert not entorno["destino"].exists()


def test_idempotente_y_sin_tocar_el_origen(entorno):
    origen_antes = _bytes(entorno["origen"])
    r1 = _curar(entorno)
    b1 = _bytes(entorno["destino"])
    t1 = _bytes(entorno["tablas"])
    r2 = _curar(entorno)
    assert r1["ok"] and r2["ok"]
    assert _bytes(entorno["destino"]) == b1 and _bytes(entorno["tablas"]) == t1
    assert _bytes(entorno["origen"]) == origen_antes
    assert not list(entorno["destino"].parent.glob("precios_curados.*"))     # ni temporales ni previas
    assert set(r2["verificaciones"]["estado"]) <= {"ok", "no aplica"}
    assert not (set(r2["avisos"].columns) | set(r2["resumen"].columns)) & {"open", "high", "low", "close", "volume"}


def test_misma_ruta_que_almacen_curada():
    for pv, tk in (("yahoo", "^GSPC"), ("coinbase", "cb:BTC-USD")):
        ruta = almacen.ruta_precios(pv, tk, curada=True)
        assert curada_precios.ruta_precios_curados(pv, tk) == ruta
        assert ruta.parent.parent == curada_precios.ruta_curados()


def test_solo_no_escribe_en_el_corpus():
    with pytest.raises(ValueError, match="solo"):
        curada_precios.curar_precios(solo=["AAPL"], registro=None)


# --- Revisión externa A11: dividendos, recortes y sesiones por comprobar --------------------------------------
DIV_FECHAS = {"2026-07-15": 1.0, "2026-08-20": 30.0, "2026-09-15": 1.0, "2026-10-15": 30.0}


def _con_dividendos(tk: str, semilla: int) -> pd.DataFrame:
    p = _precios(tk, semilla=semilla)
    for d, v in DIV_FECHAS.items():
        p.loc[p["sesion"] == pd.Timestamp(d), "dividendo"] = v
    return p


@pytest.fixture
def entorno_a11(tmp_path, monkeypatch):
    """FAC: ×0,5 antes del 2026-09-01; ANU: anular D/C_previo > 0,2 entre el 2026-07-01 y el 2026-09-30 (1
    esperado: el del 08-20; el del 10-15 queda fuera de la ventana y los de 1,0 no pasan el umbral); REC: recorte
    antes del 2026-08-03; DEK: sesiones por comprobar; AAA: sin regla."""
    R = curada_precios.ReglaDividendo
    monkeypatch.setitem(curada_precios.CORRECCIONES_DIVIDENDO, "FAC",
                        R("prueba factor", pd.Timestamp("2026-09-01"), factor=0.5))
    monkeypatch.setitem(curada_precios.CORRECCIONES_DIVIDENDO, "ANU",
                        R("prueba anular", pd.Timestamp("2026-10-01"), desde=pd.Timestamp("2026-07-01"), umbral=0.2,
                          n_esperado=1))
    monkeypatch.setitem(curada_precios.RECORTES_HISTORIA, "REC", (pd.Timestamp("2026-08-03"), "prueba recorte"))
    monkeypatch.setitem(curada_precios.COMPROBAR_CORPUS, "DEK", (("2026-08-12",), "comprobar con el corpus"))
    origen = tmp_path / "precios"
    lista = {}
    for k, tk in enumerate(("AAA", "FAC", "ANU", "REC", "DEK")):
        almacen.escribir_precios(_con_dividendos(tk, k), "yahoo", ruta=origen / "yahoo")
        lista[tk] = {"decision": "queda"}
    e = {"origen": origen, "destino": tmp_path / "curados", "tablas": tmp_path / "tablas", "lista": lista}
    return e


def _a11(e, **kw):
    return curada_precios.curar_precios(e["origen"], e["destino"], e["tablas"], e["lista"], corte=CORTE, meta=META_VACIA,
                                        registro=None, **kw)


def _div(e, tk, curado=True):
    t = _leer(e, tk) if curado else almacen.leer_precios(tk, "yahoo", ruta=e["origen"] / "yahoo")
    return t.set_index("sesion")["dividendo"]


def test_a11_factor_anulacion_recorte_y_sin_regla(entorno_a11):
    e = entorno_a11
    r = _a11(e)
    assert r["ok"], r["verificaciones"]
    assert set(r["verificaciones"]["estado"]) <= {"ok", "no aplica"}
    # factor: los anteriores a la fecha × 0,5, los posteriores intactos
    fac = _div(e, "FAC")
    assert fac[pd.Timestamp("2026-07-15")] == 0.5 and fac[pd.Timestamp("2026-08-20")] == 15.0
    assert fac[pd.Timestamp("2026-09-15")] == 1.0 and fac[pd.Timestamp("2026-10-15")] == 30.0
    # anular: solo el que supera el umbral dentro de la ventana
    anu = _div(e, "ANU")
    assert anu[pd.Timestamp("2026-08-20")] == 0.0
    assert anu[pd.Timestamp("2026-07-15")] == 1.0 and anu[pd.Timestamp("2026-10-15")] == 30.0
    # recorte: nada antes de la fecha y el resto, igual
    rec = _leer(e, "REC")
    assert rec["sesion"].min() == pd.Timestamp("2026-08-03")
    assert (_div(e, "REC")[pd.Timestamp("2026-08-20"):] == _div(e, "REC", False)[pd.Timestamp("2026-08-20"):]
            .loc[rec["sesion"][rec["sesion"] >= "2026-08-20"]].to_numpy()).all()
    # sin regla: dividendos y primera sesión como el original
    aaa, orig = _div(e, "AAA"), _div(e, "AAA", False)
    assert (aaa == orig.loc[aaa.index]).all() and aaa.index.min() == orig.index.min()
    o = almacen.leer_precios("FAC", "yahoo", ruta=e["origen"] / "yahoo")
    assert o.set_index("sesion").loc[pd.Timestamp("2026-07-15"), "dividendo"] == 1.0     # el crudo no cambia
    # avisos y resumen
    av = r["avisos"].set_index(["ticker", "tipo"])
    assert av.loc[("FAC", "dividendo_corregido"), "accion"] == "corregido" and av.loc[("FAC", "dividendo_corregido"), "n"] == 2
    fila = av.loc[("ANU", "dividendo_anulado")]
    assert fila["accion"] == "nulo" and fila["n"] == 1 and "1 de 1 esperados" in fila["nota"]
    fila = av.loc[("REC", "historia_recortada")]
    assert fila["accion"] == "quitada" and fila["ultima"] == "2026-07-31" and fila["n"] == 25
    fila = av.loc[("DEK", "comprobar_corpus")]
    assert fila["accion"] == "solo aviso" and fila["primera"] == "2026-08-12"
    assert not {t for t, _ in av.index if _ in {"dividendo_corregido", "dividendo_anulado", "historia_recortada",
                                                  "comprobar_corpus"}} & {"AAA"}
    res = r["resumen"].set_index("ticker")
    assert res.loc["REC", "recortadas"] == 25 and res.loc["FAC", "dividendos_corregidos"] == 2
    assert res.loc["ANU", "dividendos_anulados"] == 1 and res.loc["AAA", ["recortadas", "dividendos_corregidos",
                                                                         "dividendos_anulados"]].sum() == 0
    assert res.loc["REC", "sesiones_despues"] == (res.loc["REC", "sesiones_antes"] - res.loc["REC", "recortadas"]
                                                  - res.loc["REC", "fuera_corte"] - res.loc["REC", "velas_quitadas"])


def test_a11_verificaciones_solo_admiten_lo_de_la_regla(entorno_a11, monkeypatch):
    """Sin aplicar las reglas, las verificaciones fallan; un dividendo cambiado en un ticker sin regla, también."""
    e = entorno_a11
    original = curada_precios.curar_ticker

    def sin_reglas(p, *a, **k):
        with monkeypatch.context() as m:
            m.setattr(curada_precios, "aplicar_reglas_a11", lambda x: (x, curada_precios.AjustesA11()))
            return original(p, *a, **k)

    monkeypatch.setattr(curada_precios, "curar_ticker", sin_reglas)
    r = _a11(e, escribir=False)
    ver = r["verificaciones"].set_index("verificacion")
    assert not r["ok"]
    assert ver.loc["correcciones_dividendo_validas", "n_fallos"] == 3          # 2 de FAC y 1 de ANU
    assert ver.loc["recortes_validos", "n_fallos"] == 25
    monkeypatch.setattr(curada_precios, "curar_ticker", original)

    # un dividendo cambiado sin regla: resto_intacto
    o = _con_dividendos("AAA", 0)
    c = curada_precios.curar_ticker(o, CORTE)
    c.curado.loc[c.curado["sesion"] == pd.Timestamp("2026-07-15"), "dividendo"] = 0.0
    f = curada_precios.verificar_ticker(c.referencia, c.curado, CORTE, saneado=c.saneado)
    assert f["resto_intacto"] == 1 and f["correcciones_dividendo_validas"] == 0


@pytest.mark.parametrize("n_esperado", [0, 2])
def test_a11_descuadre_solo_afecta_a_su_ticker(entorno_a11, monkeypatch, n_esperado):
    """Otro número de anulaciones del que dice el informe: se publica todo, con la ventana entera de ese ticker a 0 y
    su aviso; los demás tickers no cambian."""
    e = entorno_a11
    regla = curada_precios.CORRECCIONES_DIVIDENDO["ANU"]
    monkeypatch.setitem(curada_precios.CORRECCIONES_DIVIDENDO, "ANU", replace(regla, n_esperado=n_esperado))
    r = _a11(e)
    assert r["ok"] and r["tickers"] == 5, r["verificaciones"]
    anu = _div(e, "ANU")
    assert (anu[pd.to_datetime(["2026-07-15", "2026-08-20", "2026-09-15"])] == 0.0).all()
    assert anu[pd.Timestamp("2026-10-15")] == 30.0                       # fuera de la ventana de la regla
    av = r["avisos"]
    assert list(av.loc[av["tipo"] == "dividendo_descuadre", "ticker"]) == ["ANU"]
    assert f"informe A11 dice {n_esperado}" in av.loc[av["tipo"] == "dividendo_descuadre", "nota"].iloc[0]
    assert _div(e, "FAC")[pd.Timestamp("2026-08-20")] == 15.0 and _div(e, "AAA")[pd.Timestamp("2026-08-20")] == 30.0


def test_a11_reglas_del_informe():
    """Las reglas validadas por el usuario (informe A11 §3)."""
    C, R = curada_precios.CORRECCIONES_DIVIDENDO, curada_precios.RECORTES_HISTORIA
    assert C["SREN.SW"].factor == 1 / 20 and C["SREN.SW"].antes_de == pd.Timestamp("2001-08-17")
    for tk in ("MB.MI", "REC.MI", "SPM.MI", "UNI.MI"):
        assert C[tk].factor == 1 / 1936.27 and C[tk].antes_de == pd.Timestamp("2002-01-01") and C[tk].umbral is None
    assert (C["MRO.L"].factor, C["MRO.L"].umbral, C["MRO.L"].n_esperado) == (0.0, 0.08, 20)
    assert (C["MRO.L"].desde, C["MRO.L"].antes_de) == (pd.Timestamp("2006-01-01"), pd.Timestamp("2016-01-28"))
    assert (C["002030.KS"].factor, C["002030.KS"].umbral, C["002030.KS"].n_esperado) == (0.0, 0.2, 5)
    assert (C["002030.KS"].desde, C["002030.KS"].antes_de) == (pd.Timestamp("2001-01-01"), pd.Timestamp("2005-01-01"))
    assert {tk: f"{f:%Y-%m-%d}" for tk, (f, _) in R.items() if tk[0] != "^"} == {
        "IBTM.L": "2013-01-02", "ETHE": "2019-07-01", "BATS.L": "1998-09-08"}
    # índices de Cboe: el precio empieza el mismo día en que la serie empieza a verse
    cboe = {tk: f"{f:%Y-%m-%d}" for tk, (f, _) in R.items() if tk[0] == "^"}
    from ingesta.mercados_series import preprocesado as pp
    desde = pp.publicado_desde(pp.cargar_plan(), [f"yf:{tk}" for tk in cboe])
    assert len(cboe) == 5 and cboe == {tk: desde[f"yf:{tk}"] for tk in cboe}
    assert curada_precios.COMPROBAR_CORPUS["DECK"][0] == ("1998-10-13", "1998-10-14")
    assert {"correcciones_dividendo_validas", "recortes_validos"} <= set(curada_precios.VERIFICACIONES)


# --- Datos reales -------------------------------------------------------------------------------
@pytest.mark.datos
@pytest.mark.skipif(not almacen.ruta_series().exists(), reason="falta la base real (construir-base --sin-red)")
def test_precios_curados_reales(tmp_path):
    if not almacen.tickers_guardados("yahoo"):
        pytest.skip("faltan los precios de Yahoo en el corpus")
    tickers = ["AAPL", "^GSPC", "SGRO.L", "cb:BTC-USD"]
    r = curada_precios.curar_precios(destino=tmp_path / "precios_curados", tablas=tmp_path / "tablas", solo=tickers,
                                     registro=None)
    assert r["ok"], r["verificaciones"]
    assert r["tickers"] == 4 and r["por_proveedor"] == {"coinbase": 1, "yahoo": 3}
    for tk in tickers:
        pv = "coinbase" if tk.startswith("cb:") else "yahoo"
        c = curada_precios.leer_precios_curados(tk, pv, raiz=tmp_path / "precios_curados")
        o = almacen.leer_precios(tk, pv).set_index("sesion")
        assert c["fecha_publicacion"].max() <= curada_precios.CORTE_G2
        # Saneado (P28 y P11): las sesiones añadidas son rellenos de huecos y las de cierre cambiado, picos
        # corregidos; el resto del cierre, intacto.
        avisos_tk = r["avisos"][r["avisos"]["ticker"] == tk].set_index("tipo")
        propias = c[c["sesion"].isin(o.index)]
        assert len(c) - len(propias) == (avisos_tk.loc["relleno_ffill", "n"] if "relleno_ffill" in avisos_tk.index
                                         else 0)
        distinto = propias["close"].to_numpy() != o.loc[propias["sesion"], "close"].to_numpy()
        assert distinto.sum() == (r["resumen"].set_index("ticker").loc[tk, "picos_corregidos"])
    res = r["resumen"].set_index("ticker")
    assert res.loc["SGRO.L", "velas_quitadas"] > 0 and res.loc["^GSPC", "aperturas_anuladas"] > 0
    # Tablas reales del paso 4, si ya se generaron
    tablas = resultados_dir(curada_precios.TEMA) / "tablas"
    if (tablas / "precios_curados_resumen.csv").exists():
        ver = pd.read_csv(tablas / "precios_curados_verificaciones.csv")
        assert set(ver["estado"]) <= {"ok", "no aplica"}
        resumen = pd.read_csv(tablas / "precios_curados_resumen.csv")
        queda = [tk for tk, e in curada_precios.cargar_lista_precios().items() if e.get("decision") == "queda"]
        assert sorted(resumen["ticker"]) == sorted(queda)
        assert pd.to_datetime(resumen["hasta"]).max() <= curada_precios.CORTE_G2
        avisos = pd.read_csv(tablas / "precios_curados_avisos.csv")
        assert list(avisos.columns) == list(curada_precios.COLUMNAS_AVISOS)
        assert set(avisos["accion"]) <= {"quitada", "nulo", "solo aviso", "relleno", "corregido", "split registrado"}
