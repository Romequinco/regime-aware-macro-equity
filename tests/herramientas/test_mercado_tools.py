"""Tools de mercado y cartera (``herramientas.mercado``).

Unitarios: un corpus sintético en ``tmp_path`` (precios inventados con tickers del catálogo) que se lee con las
funciones reales del Tema 1. El look-ahead se prueba con tres mundos iguales hasta la fecha de consulta y distintos
después. Los ``@pytest.mark.datos`` leen el corpus real y comparan con un cálculo aparte; no llevan valores escritos.
"""
from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herramientas import catalogo, invocar, json_schema
from herramientas import mercado as m
from herramientas.contrato import SalidaError
from ingesta.comun import rutas
from ingesta.mercados_series import almacen, contrato, timegate, visibilidad

TOOLS = {
    "get_resumen_mercado": {"macro", "equity", "cio"},
    "get_riesgo": {"equity", "risk", "portfolio"},
    "get_correlaciones": {"risk", "portfolio"},
    "get_momentum": {"equity", "portfolio"},
    "get_constituyentes": {"equity"},
    "get_amplitud": {"equity", "risk"},
    "comparar_acciones": {"equity", "portfolio"},
    "simular_cartera": {"risk", "portfolio", "cio"},
}
#: Una llamada normal por tool.
LLAMADAS = {
    "comparar_acciones": {"n": 5},
    "get_resumen_mercado": {},
    "get_riesgo": {"tickers": ["TLT", "^N225"], "ventana": "1a"},
    "get_correlaciones": {"tickers": ["SPY", "TLT", "GLD"]},
    "get_momentum": {"grupo": "sectores"},
    "get_constituyentes": {"indice": "sp500"},
    "get_amplitud": {"indice": "sp500"},
    "simular_cartera": {"pesos": {"SPY": 50, "GLD": 50}, "desde": "2020-01-15"},
}
F = date(2023, 6, 15)
ANTES_DE_TODO = date(1990, 1, 2)


# --- Corpus sintético ---------------------------------------------------------------------------
#: ticker: (mercado, divisa, primera sesión, deriva diaria, volatilidad diaria)
UNIVERSO = {
    "SPY": ("ARCX", "USD", "2017-01-02", 0.0005, 0.010), "AGG": ("ARCX", "USD", "2017-01-02", 0.0001, 0.003),
    "TLT": ("ARCX", "USD", "2017-01-02", 0.0000, 0.008), "GLD": ("ARCX", "USD", "2017-01-02", 0.0002, 0.009),
    "XLK": ("ARCX", "USD", "2017-01-02", 0.0015, 0.002), "XLE": ("ARCX", "USD", "2017-01-02", -0.0010, 0.002),
    "XLF": ("ARCX", "USD", "2017-01-02", 0.0004, 0.002), "XLRE": ("ARCX", "USD", "2023-02-01", 0.0004, 0.002),
    "XLC": ("ARCX", "USD", "2024-01-02", 0.0004, 0.002), "^N225": ("XTKS", "JPY", "2017-01-02", 0.0003, 0.010),
    "^VIX": ("CBOE_IDX", "USD", "2017-01-02", 0.0, 0.03), "AAPL": ("XNAS", "USD", "2017-01-02", 0.0010, 0.004),
    "MSFT": ("XNAS", "USD", "2017-01-02", 0.0010, 0.004), "JPM": ("XNYS", "USD", "2017-01-02", -0.0010, 0.004),
    "KO": ("XNYS", "USD", "2017-01-02", 0.0002, 0.004), "NVDA": ("XNAS", "USD", "2017-01-02", 0.0010, 0.004),
    "XOM": ("XNYS", "USD", "2017-01-02", -0.0010, 0.004), "EWG": ("ARCX", "USD", "2017-01-02", 0.0001, 0.01),
}
#: (ticker, alta, baja, publicación del alta, publicación de la baja)
SP500 = [
    ("AAPL", "1996-01-02", None, "1996-01-02", None), ("MSFT", "1996-01-02", None, "1996-01-02", None),
    ("JPM", "1996-01-02", "2024-02-01", "1996-01-02", "2024-02-01"),   # baja futura
    ("KO", "1996-01-02", "2022-09-01", "1996-01-02", "2022-09-01"),
    ("XOM", "2022-09-01", None, "2022-09-01", None),
    ("ZZZQ", "1996-01-02", None, "1996-01-02", None),                  # la Q es de una quiebra posterior
    ("GE", "2023-06-12", None, "2023-06-20", None),                    # efectiva antes, publicada después
    ("NVDA", "2024-02-01", None, "2024-02-01", None),                  # alta futura
]


def _precios(ticker: str, *, futuro: str) -> pd.DataFrame:
    """Precios as-traded inventados. ``futuro``: 'igual', 'cortado' (nada tras F) o 'otro' (todo cambia tras F)."""
    mercado, divisa, desde, deriva, vol = UNIVERSO[ticker]
    sesiones = pd.bdate_range(desde, "2024-12-31")
    rng = np.random.default_rng(sum(map(ord, ticker)))
    r = np.clip(deriva + vol * rng.standard_normal(len(sesiones)), -0.2, 0.2)
    pub = visibilidad.fecha_publicacion_cierre_serie(pd.Series(sesiones), mercado)
    despues = (pub > pd.Timestamp(F)).to_numpy()
    if futuro == "otro":
        r = np.where(despues, -r * 3 + 0.002, r)
    cierre = (20.0 if ticker == "^VIX" else 100.0) * np.cumprod(1.0 + r)
    split, dividendo = np.ones(len(sesiones)), np.zeros(len(sesiones))
    if ticker == "SPY":
        dividendo[60::63] = 0.5
        i = int(np.searchsorted(sesiones, pd.Timestamp("2021-08-02")))
        split[i] = 4.0
        cierre[i:] /= 4.0
        dividendo[i:] /= 4.0
        if futuro == "otro":   # un split y un dividendo enormes que aún no se conocen
            j = int(np.flatnonzero(despues)[5])
            split[j], cierre[j:] = 10.0, cierre[j:] / 10.0
            dividendo[int(np.flatnonzero(despues)[20])] = 0.2 * cierre[int(np.flatnonzero(despues)[19])]
    apertura = np.r_[cierre[0], cierre[:-1] / split[1:]] * 1.001
    d = pd.DataFrame({
        "ticker": ticker, "sesion": sesiones, "mercado": mercado, "open": apertura,
        "high": np.maximum(apertura, cierre) * 1.002, "low": np.minimum(apertura, cierre) * 0.998, "close": cierre,
        "volume": 1e7, "dividendo": dividendo, "split": split, "divisa": divisa, "fecha_publicacion": pub.to_numpy(),
        "disponible_utc": visibilidad.disponible_cierre_serie(pd.Series(sesiones), mercado).to_numpy(),
        "fuente": "sintetica", "descargado": pd.Timestamp("2025-01-01", tz="UTC")})
    d["disponible_utc"] = pd.to_datetime(d["disponible_utc"], utc=True)
    if futuro == "cortado":
        d = d[~despues]
    return contrato.validar_precios(d) if len(d) else d


def _fx(futuro: str) -> pd.DataFrame:
    dias = pd.bdate_range("2017-01-02", "2024-12-31")
    partes = []
    for divisa, nivel in (("USD", 1.1), ("JPY", 130.0)):
        valor = nivel * (1.0 + 0.05 * np.sin(np.arange(len(dias)) / 50.0))
        if futuro == "otro":
            valor = np.where(dias > pd.Timestamp(F), valor * 2, valor)
        partes.append(pd.DataFrame({
            "serie": f"ecb:EXR.D.{divisa}.EUR", "fecha_referencia": dias, "fecha_publicacion": dias,
            "disponible_utc": pd.NaT, "vintage": "unico", "valor": valor, "unidad": f"{divisa} por EUR",
            "divisa": divisa, "fuente": "sintetica", "metodo_publicacion": "calendario", "nota": None}))
    d = pd.concat(partes, ignore_index=True)
    d["disponible_utc"] = pd.to_datetime(d["disponible_utc"], utc=True)
    return d[d["fecha_publicacion"] <= pd.Timestamp(F)] if futuro == "cortado" else d


def _constituyentes(futuro: str) -> pd.DataFrame:
    d = pd.DataFrame(SP500, columns=["ticker", "alta", "baja", "fecha_publicacion", "fecha_publicacion_baja"])
    for c in d.columns[1:]:
        d[c] = pd.to_datetime(d[c])
    f = pd.Timestamp(F)
    if futuro != "igual":
        d.loc[d["fecha_publicacion_baja"] > f, ["baja", "fecha_publicacion_baja"]] = pd.NaT
        d = d[d["fecha_publicacion"] <= f]
    if futuro == "otro":
        d.loc[d["ticker"] == "AAPL", ["baja", "fecha_publicacion_baja"]] = pd.Timestamp("2023-06-16")
    return d.assign(indice="sp500", nota=None)


def _escribir_mundo(raiz: Path, futuro: str = "igual") -> Path:
    base = raiz / almacen.TEMA
    precios = base / almacen.CARPETA_PRECIOS_CURADOS / "yahoo"
    for carpeta in (precios, base / "series", base / "constituyentes"):
        carpeta.mkdir(parents=True, exist_ok=True)
    for tk in UNIVERSO:
        if len(d := _precios(tk, futuro=futuro)):
            d.to_parquet(precios / f"{almacen.nombre_fichero_ticker(tk)}.parquet", index=False)
    contrato.validar_series(_fx(futuro)).to_parquet(base / "series" / almacen.FICHERO_SERIES_CURADA, index=False)
    _constituyentes(futuro).to_parquet(base / "constituyentes" / "sp500.parquet", index=False)
    foto = pd.DataFrame({"indice": "dax", "ticker": ["SAP.DE", "SIE.DE"], "nombre": ["Uno", "Dos"],
                         "fecha_publicacion": pd.Timestamp("2026-10-13")})
    foto.to_parquet(base / "constituyentes" / "dax.parquet", index=False)
    return raiz


@pytest.fixture(scope="module")
def mundos(tmp_path_factory) -> dict[str, Path]:
    return {f: _escribir_mundo(tmp_path_factory.mktemp(f), f) for f in ("igual", "cortado", "otro")}


def _apuntar(monkeypatch, raiz: Path) -> None:
    def corpus_dir(tema=None):
        p = raiz / tema if tema else raiz
        p.mkdir(parents=True, exist_ok=True)
        return p
    monkeypatch.setattr(almacen, "corpus_dir", corpus_dir)


@pytest.fixture(autouse=True)
def corpus(request, monkeypatch) -> None:
    """El almacén apunta al corpus sintético salvo en los tests ``datos``."""
    if not request.node.get_closest_marker("datos"):
        _apuntar(monkeypatch, request.getfixturevalue("mundos")["igual"])


def _cierre_total(ticker: str, futuro: str = "igual", hasta: date = F) -> pd.Series:
    """Rentabilidad total acumulada, calculada aparte: C_t · split_t / (C_{t-1} − D_t)."""
    d = _precios(ticker, futuro=futuro)
    d = d[d["fecha_publicacion"] <= pd.Timestamp(hasta)].reset_index(drop=True)
    paso = d["close"] * d["split"] / (d["close"].shift(1) - d["dividendo"] * d["split"])
    return pd.Series(paso.fillna(1.0).cumprod().to_numpy(), index=pd.DatetimeIndex(d["sesion"]))


def _contenido(salida) -> dict:
    """Lo que ve el LLM (las huellas ya no salen al volcar) sin la traza, que identifica el fichero leído."""
    return salida.model_dump(mode="json", exclude={"traza"})


# --- Registro, esquema y tablas declaradas ------------------------------------------------------
def test_tools_registradas_con_sus_agentes() -> None:
    por_nombre = {t.nombre: set(t.agentes) for t in catalogo()}
    assert {n: por_nombre.get(n) for n in TOOLS} == TOOLS


@pytest.mark.parametrize("nombre", TOOLS)
def test_esquema_sin_fecha_y_descripcion_util(nombre: str) -> None:
    esquema = json_schema(nombre)
    assert "fecha" not in esquema["parameters"].get("properties", {})
    json.dumps(esquema)
    assert "Úsala" in esquema["description"] and "No la uses" in esquema["description"]
    assert len(esquema["description"]) < 1000


def test_tickers_declarados_en_el_catalogo() -> None:
    raiz = Path(__file__).resolve().parents[2]
    tabla = pd.read_csv(raiz / "results/ingesta/mercados_series/tablas/catalogo_agentes.csv", usecols=["id", "tipo"])
    assert m.tickers_declarados() <= set(tabla.loc[tabla["tipo"] == "precio", "id"])


def test_conjuntos_declarados_coherentes_con_el_tema_1() -> None:
    from ingesta.mercados_series import catalogo_agentes
    from ingesta.mercados_series.cartera import baselines

    assert set(m.GRUPOS["sectores"]) == set(baselines.SPDR_SECTORES)
    assert set(m.INDICES) == set(catalogo_agentes.cargar_config()["constituyentes"])
    assert set(m.Grupo.__args__) == set(m.GRUPOS) and set(m.Indice.__args__) == set(m.INDICES)


# --- Reglas comunes -----------------------------------------------------------------------------
@pytest.mark.parametrize("futuro", ["cortado", "otro"])
@pytest.mark.parametrize("nombre", TOOLS)
def test_sin_look_ahead(nombre: str, futuro: str, mundos, monkeypatch) -> None:
    """Quitar o cambiar todo lo publicado después de la fecha (precios, splits, dividendos, FX, miembros) no cambia
    nada de la respuesta."""
    base = _contenido(invocar(nombre, LLAMADAS[nombre], fecha=F))
    _apuntar(monkeypatch, mundos[futuro])
    assert _contenido(invocar(nombre, LLAMADAS[nombre], fecha=F)) == base


@pytest.mark.parametrize("nombre", TOOLS)
def test_los_mundos_si_difieren_despues(nombre: str, mundos, monkeypatch) -> None:
    """Control del test anterior: en una fecha posterior, los datos cambiados sí se notan."""
    luego = date(2024, 3, 15)
    base = _contenido(invocar(nombre, LLAMADAS[nombre], fecha=luego))
    _apuntar(monkeypatch, mundos["otro"])
    assert _contenido(invocar(nombre, LLAMADAS[nombre], fecha=luego)) != base


@pytest.mark.parametrize("nombre", TOOLS)
def test_respuesta_normal_compacta_y_con_citas(nombre: str) -> None:
    s = invocar(nombre, LLAMADAS[nombre], fecha=F)
    assert not isinstance(s, SalidaError), s
    assert len(s.model_dump_json()) <= 12_000 and s.citas
    assert all(c.fecha_publicacion is None or c.fecha_publicacion <= F for c in s.citas)


@pytest.mark.parametrize("nombre", TOOLS)
def test_fecha_antigua_sin_datos(nombre: str) -> None:
    s = invocar(nombre, LLAMADAS[nombre], fecha=ANTES_DE_TODO)
    assert not isinstance(s, SalidaError) and s.avisos
    vacio = {"get_resumen_mercado": lambda: s.activos == [], "get_correlaciones": lambda: s.matriz == [],
             "get_riesgo": lambda: not any(t.encontrado for t in s.tickers), "get_momentum": lambda: s.filas == [],
             "get_constituyentes": lambda: not s.encontrado and s.miembros == [],
             "get_amplitud": lambda: not s.encontrado and s.pct_sobre_media_200 is None,
             "comparar_acciones": lambda: not s.encontrado and s.acciones == [],
             "simular_cartera": lambda: not s.simulada and s.cartera is None}
    assert vacio[nombre]()


@pytest.mark.parametrize(("tool", "args", "pista"), [
    ("get_resumen_mercado", {"divisa": "EUR"}, "no existe"),
    ("get_riesgo", {"tickers": []}, "mínimo 1"),
    ("get_riesgo", {"tickers": ["SPY"], "ventana": "2a"}, "valores válidos"),
    ("get_riesgo", {"tickers": ["SPY"], "fecha": "2030-01-01"}, "la pone el sistema"),
    ("get_correlaciones", {"tickers": ["SPY"]}, "mínimo 2"),
    ("get_momentum", {}, "uno de los dos"),
    ("get_momentum", {"grupo": "sectores", "tickers": ["SPY", "TLT"]}, "uno de los dos"),
    ("get_momentum", {"grupo": "paises"}, "'sectores'"),
    ("get_constituyentes", {"indice": "nasdaq"}, "'sp500'"),
    ("get_amplitud", {"indice": "nasdaq"}, "'sp500'"),
    ("simular_cartera", {}, "obligatorio"),
    ("simular_cartera", {"pesos": {"SPY": 60, "TLT": 30}}, "suman 90"),
    ("simular_cartera", {"pesos": {"SPY": 0.6, "TLT": 0.4}}, "van en %"),
    ("simular_cartera", {"pesos": {"SPY": 130, "TLT": -30}}, "mayor que 0"),
    ("simular_cartera", {"pesos": {"SPY": float("nan"), "TLT": 50}}, "mayor que 0"),
    ("simular_cartera", {"pesos": {"SPY": 100}, "broker": "otro"}, "'degiro'"),
])
def test_argumentos_no_validos(tool: str, args: dict, pista: str) -> None:
    s = invocar(tool, args, fecha=F)
    assert isinstance(s, SalidaError) and s.error == "entrada_no_valida" and pista in s.mensaje


# --- get_resumen_mercado ------------------------------------------------------------------------
def test_resumen_valores_y_puntos_del_vix() -> None:
    s = invocar("get_resumen_mercado", {}, fecha=F)
    filas = {f.ticker: f for f in s.activos}
    assert set(filas) == {"SPY", "TLT", "GLD", "^VIX"}   # los demás no están en el corpus sintético
    c = _cierre_total("SPY")
    assert filas["SPY"].rentabilidad == "total" and filas["SPY"].ultima_sesion == F
    assert filas["SPY"].cambio_1d == pytest.approx(100 * (c.iloc[-1] / c.iloc[-2] - 1), rel=1e-3)
    assert filas["SPY"].cambio_12m == pytest.approx(100 * (c.iloc[-1] / c[:"2022-06-15"].iloc[-1] - 1), rel=1e-3)
    assert filas["SPY"].distancia_maximo_historico == pytest.approx(100 * (c.iloc[-1] / c.max() - 1), rel=1e-3)
    vix = _cierre_total("^VIX") * 20
    vix *= filas["^VIX"].ultimo_cierre / vix.iloc[-1]
    assert filas["^VIX"].unidad_cambio == "puntos" and filas["^VIX"].rentabilidad == "nivel"
    assert filas["^VIX"].cambio_1d == pytest.approx(vix.iloc[-1] - vix.iloc[-2], abs=0.02)


def test_resumen_no_nombra_lo_que_aun_no_cotiza() -> None:
    s = invocar("get_resumen_mercado", {}, fecha=F)
    texto = s.model_dump_json()
    assert "HYG" not in texto and "EEM" not in texto   # conjunto declarado sin datos: ni ticker ni aviso
    assert any("petroleo" in a and "dolar" in a for a in s.avisos)


# --- get_riesgo ---------------------------------------------------------------------------------
def test_riesgo_frente_a_un_calculo_aparte() -> None:
    s = invocar("get_riesgo", {"tickers": ["TLT", "NOEXISTE"], "ventana": "1a", "indice": "SPY"}, fecha=F)
    t, falta = s.tickers
    c, i = _cierre_total("TLT"), _cierre_total("SPY")
    c, i = c["2022-06-15":], i["2022-06-15":]
    r, ri = c.pct_change().dropna(), i.pct_change().dropna()
    assert t.n_rentabilidades == len(r) and s.frecuencia_beta == "diaria"
    assert t.volatilidad_anual == pytest.approx(100 * np.log1p(r).std() * 252 ** 0.5, rel=1e-3)
    assert t.beta == pytest.approx(np.polyfit(ri, r, 1)[0], abs=1e-3)
    peor = (c / c.cummax() - 1)
    assert t.peor_caida == pytest.approx(100 * peor.min(), rel=1e-3)
    assert t.peor_caida_minimo == peor.idxmin().date() and t.peor_caida_maximo == c[:peor.idxmin()].idxmax().date()
    q = np.quantile(r, 0.05)
    assert t.var_95_1d == pytest.approx(100 * q, rel=1e-3)
    assert t.perdida_media_cola_95_1d == pytest.approx(100 * r[r <= q].mean(), rel=1e-3)
    assert not falta.encontrado and any("NOEXISTE" in a for a in s.avisos)


def test_riesgo_pocos_datos_en_la_cola_y_ventana_incompleta() -> None:
    s = invocar("get_riesgo", {"tickers": ["XLRE"], "ventana": "1a"}, fecha=F)
    assert s.tickers[0].var_99_1d is None and s.tickers[0].var_95_1d is not None
    assert any("no cubre toda la ventana" in a for a in s.avisos)


def test_riesgo_husos_distintos_va_en_semanal_y_en_usd() -> None:
    s = invocar("get_riesgo", {"tickers": ["^N225"]}, fecha=F)
    assert s.frecuencia_beta == "semanal" and s.tickers[0].divisa == "USD" and s.tickers[0].rentabilidad == "precio"
    s = invocar("get_riesgo", {"tickers": ["^N225"], "divisa": "original"}, fecha=F)
    assert s.tickers[0].divisa == "JPY" and any("divisas distintas" in a for a in s.avisos)


def test_riesgo_no_distingue_mayusculas_y_sin_indice() -> None:
    s = invocar("get_riesgo", {"tickers": ["spy", "SPY"], "indice": None}, fecha=F)
    a, b = s.tickers
    assert (a.ticker, b.ticker) == ("spy", "SPY") and a.volatilidad_anual == b.volatilidad_anual
    assert a.beta is None and s.indice is None and s.frecuencia_beta is None


def _mundo_con(monkeypatch, raiz: Path, ticker: str, **cambios) -> pd.DataFrame:
    """Mundo sintético con un ticker más, copiado de AAPL. ``cierre``: {posición desde F: cierre}."""
    d = _precios("AAPL", futuro="igual").assign(ticker=ticker, **{c: v for c, v in cambios.items() if c != "cierre"})
    ultima = int(np.flatnonzero(d["fecha_publicacion"] <= pd.Timestamp(F))[-1])
    for atras, valor in cambios.get("cierre", {}).items():
        d.loc[ultima - atras, ["open", "high", "low", "close"]] = valor
    _escribir_mundo(raiz)
    carpeta = raiz / almacen.TEMA / almacen.CARPETA_PRECIOS_CURADOS / "yahoo"
    d.to_parquet(carpeta / f"{almacen.nombre_fichero_ticker(ticker)}.parquet", index=False)
    _apuntar(monkeypatch, raiz)
    return d.iloc[:ultima + 1]


@pytest.mark.parametrize(("atras", "sin_cambio"), [(0, True), (1, True), (2, False)])
def test_resumen_con_un_cierre_negativo(atras: int, sin_cambio: bool, tmp_path, monkeypatch) -> None:
    d = _mundo_con(monkeypatch, tmp_path, "CL=F", cierre={atras: -12.5})
    dia = d["sesion"].iloc[-1 - atras].date().isoformat()
    s = invocar("get_resumen_mercado", {}, fecha=F)
    fila = next(f for f in s.activos if f.ticker == "CL=F")
    assert (fila.cambio_1d is None) == sin_cambio and fila.cambio_1m is not None
    assert any("CL=F: 1 sesión" in a and dia in a and "-12.50" in a for a in s.avisos)
    assert any("no recoge ese movimiento" in a for a in s.avisos) == (atras == 0)
    assert not any("festivo" in a and "CL=F" in a for a in s.avisos)


def test_riesgo_explica_la_beta_que_falta() -> None:
    s = invocar("get_riesgo", {"tickers": ["^N225"], "ventana": "3m"}, fecha=F)
    t = s.tickers[0]
    assert t.beta is None and t.correlacion_indice is None and t.volatilidad_anual is not None
    assert any("^N225: sin beta ni correlación" in a and "semanales" in a for a in s.avisos)


@pytest.mark.parametrize(("ticker", "tipo"), [("^GDAXI", "total"), ("^BVSP", "total"), ("^SP500TR", "total"),
                                              ("^GSPC", "precio"), ("^STOXX50E", "precio")])
def test_indices_que_ya_llevan_dividendos(ticker: str, tipo: str) -> None:
    assert m._tipo_rentabilidad(ticker, m._fichas([ticker])[ticker]) == tipo


def test_avisos_del_catalogo_sin_jerga() -> None:
    avisos = m._avisos_catalogo(["MNST"], F)
    assert sum("pueden tener errores" in a for a in avisos) == 1
    assert not any("EDA" in a or "F3" in a for a in avisos)


# --- get_correlaciones --------------------------------------------------------------------------
def test_correlaciones_frente_a_un_calculo_aparte() -> None:
    s = invocar("get_correlaciones", {"tickers": ["SPY", "TLT", "GLD"]}, fecha=F)
    r = pd.DataFrame({t: _cierre_total(t) for t in s.orden}).pct_change()
    ahora = r["2022-06-16":"2023-06-15"].corr().to_numpy()
    antes = r["2021-06-16":"2022-06-15"].corr().to_numpy()
    assert np.allclose(np.array(s.matriz, float), ahora, atol=0.006)
    assert np.allclose(np.array(s.cambio, float), ahora - antes, atol=0.011)
    assert s.frecuencia == "diaria" and s.media == pytest.approx(ahora[np.triu_indices(3, 1)].mean(), abs=0.006)


def test_correlaciones_husos_divisas_y_faltantes() -> None:
    s = invocar("get_correlaciones", {"tickers": ["SPY", "^N225", "NOEXISTE"], "divisa": "original"}, fecha=F)
    assert s.frecuencia == "semanal" and s.orden == ["SPY", "^N225"]
    assert any("horas distintas" in a for a in s.avisos) and any("divisas distintas" in a for a in s.avisos)
    s = invocar("get_correlaciones", {"tickers": ["SPY", "NOEXISTE"]}, fecha=F)
    assert s.matriz == [] and "al menos 2" in s.avisos[0]


# --- get_momentum -------------------------------------------------------------------------------
def test_momentum_ordena_y_no_nombra_lo_futuro() -> None:
    s = invocar("get_momentum", {"grupo": "sectores"}, fecha=F)
    assert [f.ticker for f in s.filas] == ["XLK", "XLF", "XLE", "XLRE"]
    assert [f.puesto for f in s.filas] == [1, 2, 3, None]   # XLRE no tiene 12 meses
    assert "XLC" not in s.model_dump_json()                 # cotiza desde 2024
    c = _cierre_total("XLK")
    esperado = 100 * (c[:"2023-05-15"].iloc[-1] / c[:"2022-06-15"].iloc[-1] - 1)
    assert s.filas[0].momentum_12_1 == pytest.approx(esperado, rel=1e-3)


def test_momentum_con_lista_propia_y_otra_ventana() -> None:
    s = invocar("get_momentum", {"tickers": ["XLRE", "XLE", "XLK"], "orden": "3m"}, fecha=F)
    valores = [f.rentabilidad_3m for f in s.filas]
    assert None not in valores and valores == sorted(valores, reverse=True) and s.grupo is None


# --- get_constituyentes -------------------------------------------------------------------------
def test_constituyentes_de_la_fecha() -> None:
    s = invocar("get_constituyentes", {"indice": "sp500"}, fecha=F)
    assert s.miembros == ["AAPL", "JPM", "MSFT", "XOM"] and s.n_miembros == 5 and s.miembros_sin_ticker == 1
    assert [(c.fecha, c.altas, c.bajas) for c in s.cambios] == [(date(2022, 9, 1), ["XOM"], ["KO"])]
    texto = s.model_dump_json()
    assert all(x not in texto for x in ("ZZZQ", "NVDA", "2024-02-01", "GE\""))
    antes = invocar("get_constituyentes", {"indice": "sp500"}, fecha=date(2022, 8, 31))
    assert "KO" in antes.miembros and "XOM" not in antes.miembros and antes.cambios == []
    # El alta de GE es del 12 de junio, pero no se publicó hasta el 20.
    assert "GE" in invocar("get_constituyentes", {"indice": "sp500"}, fecha=date(2023, 6, 20)).miembros


def test_constituyentes_foto_no_visible_antes() -> None:
    s = invocar("get_constituyentes", {"indice": "dax"}, fecha=date(2026, 10, 12))
    assert not s.encontrado and s.miembros == [] and "S&P 500" in s.avisos[0]
    s = invocar("get_constituyentes", {"indice": "dax"}, fecha=date(2026, 10, 13))
    assert s.n_miembros == 2 and any("única foto" in a for a in s.avisos)


def test_aviso_de_cambios_que_no_trae_la_fuente() -> None:
    from ingesta.mercados_series import estado_3b as e

    primero = date.fromisoformat(min(d for d, _, _ in e.CAMBIOS_SP500_POSTERIORES))
    assert any("no recoge los cambios" in a for a in m._avisos_composicion("sp500", primero))
    assert not any("no recoge" in a for a in m._avisos_composicion("sp500", primero - pd.Timedelta(days=1)))


def test_sin_aviso_si_la_fuente_ya_trae_los_cambios(tmp_path, monkeypatch) -> None:
    from ingesta.mercados_series import estado_3b as e

    monkeypatch.setattr(m, "_ruta_constituyentes", lambda _i: tmp_path / "sp500.parquet")
    (tmp_path / "sp500.parquet").touch()
    ultimo = pd.Timestamp(max(d for d, _, _ in e.CAMBIOS_SP500_POSTERIORES))
    monkeypatch.setattr(m, "_tramos_visibles", lambda *_: [m.Tramo("NUEVA", ultimo, None)])
    assert not any("no recoge" in a for a in m._avisos_composicion("sp500", ultimo.date()))


def test_sin_fichero_de_constituyentes(tmp_path, monkeypatch) -> None:
    _apuntar(monkeypatch, tmp_path)
    s = invocar("get_constituyentes", {"indice": "sp500"}, fecha=F)
    assert isinstance(s, SalidaError) and s.error == "datos_no_disponibles"


# --- get_amplitud -------------------------------------------------------------------------------
def test_amplitud_y_cobertura() -> None:
    s = invocar("get_amplitud", {}, fecha=F)
    c = s.cobertura
    assert (c.miembros, c.con_precio, c.pct_con_precio) == (5, 4, 80.0)
    assert "sesgo de supervivencia: 1 de 5" in s.avisos[0]
    encima, suben, maximos = [], [], []
    for t in ("AAPL", "JPM", "MSFT", "XOM"):
        d = _precios(t, futuro="cortado")["close"].to_numpy()
        encima.append(d[-1] > d[-200:].mean())
        suben.append(d[-1] > d[-2])
        maximos.append(d[-1] == d[-252:].max())
    assert s.pct_sobre_media_200 == 25.0 * sum(encima) and s.pct_suben_dia == 25.0 * sum(suben)
    assert s.nuevos_maximos_52s == sum(maximos) and s.ultima_sesion == F


def test_la_fuente_del_indice_se_cambia_en_dos_funciones(tmp_path, monkeypatch) -> None:
    """Con ``leer_miembros`` y ``leer_precios_miembros`` sustituidas, las dos tools no leen nada más del almacén."""
    alta = pd.Timestamp("2020-01-02")
    cita = m.Cita(fuente="otra", id="sp500", fecha_publicacion=date(2020, 1, 2))
    precios = {t: _precios(t, futuro="cortado") for t in ("AAPL", "JPM")}
    _apuntar(monkeypatch, tmp_path)   # almacén vacío
    monkeypatch.setattr(m, "leer_miembros", lambda i, f: (["AAPL", "JPM"], [
        m.Tramo("AAPL", alta, None), m.Tramo("JPM", alta, None)], cita))
    monkeypatch.setattr(m, "leer_precios_miembros", lambda ms, f: ((t, precios[t], "h") for t in ms))
    assert invocar("get_constituyentes", {"indice": "sp500"}, fecha=F).miembros == ["AAPL", "JPM"]
    s = invocar("get_amplitud", {}, fecha=F)
    assert s.cobertura.con_media_200 == 2 and s.pct_sobre_media_200 is not None


# --- simular_cartera ----------------------------------------------------------------------------
def test_simular_comprar_y_mantener_sin_costes() -> None:
    """Un activo sin rebalancear: la curva es su rentabilidad total desde la apertura siguiente al primer fin de mes."""
    s = invocar("simular_cartera", {"pesos": {"GLD": 100}, "rebalanceo": "nunca", "desde": "2020-01-15",
                                    "broker": "sin_costes"}, fecha=F)
    d = _precios("GLD", futuro="cortado").set_index("sesion")
    compra = d.loc[pd.Timestamp("2020-02-03"), "open"]   # decide el viernes 31 de enero, opera el lunes
    assert s.simulada and s.desde == date(2020, 1, 31) and s.hasta == F and s.cartera.n_operaciones == 1
    assert s.cartera.rentabilidad_acumulada == pytest.approx(100 * (d["close"].iloc[-1] / compra - 1), rel=2e-3)
    assert s.cartera.coste_total_usd == 0 and any("sin costes" in a for a in s.avisos)
    acumulado = np.prod([1 + a.cartera / 100 for a in s.por_anio]) - 1
    assert 100 * acumulado == pytest.approx(s.cartera.rentabilidad_acumulada, rel=2e-3)


def test_simular_costes_rebalanceo_y_comparacion() -> None:
    args = {"pesos": {"SPY": 60, "AGG": 40}, "desde": "2020-01-15"}
    con = invocar("simular_cartera", args, fecha=F)
    sin = invocar("simular_cartera", {**args, "broker": "sin_costes"}, fecha=F)
    mensual = invocar("simular_cartera", {**args, "rebalanceo": "mensual"}, fecha=F)
    assert con.cartera == con.comparacion_60_40   # es la propia 60/40 anual
    assert con.cartera.coste_total_usd > 0 and con.cartera.rentabilidad_anual < sin.cartera.rentabilidad_anual
    assert mensual.cartera.n_operaciones > con.cartera.n_operaciones == 4
    assert "no una predicción" in con.avisos[0]


def test_simular_empieza_cuando_hay_precio_de_todos() -> None:
    s = invocar("simular_cartera", {"pesos": {"SPY": 50, "XLRE": 50}, "desde": "2018-01-01"}, fecha=F)
    assert s.simulada and s.desde == date(2023, 2, 28) and any("XLRE no tiene precio hasta" in a for a in s.avisos)


@pytest.mark.parametrize(("args", "pista"), [
    ({"pesos": {"^N225": 100}}, "no se puede comprar"),
    ({"pesos": {"SPY": 50, "NOEXISTE": 50}}, "NOEXISTE"),
    ({"pesos": {"SPY": 50, "XLC": 50}}, "sin sesiones publicadas"),   # cotizará en 2024: mismo aviso que el que no existe
    ({"pesos": {"SPY": 100}, "desde": "2023-06-01"}, "al menos"),
    ({"pesos": {"SPY": 100}, "desde": "2024-06-01"}, "al menos"),
])
def test_simular_no_inventa(args: dict, pista: str) -> None:
    s = invocar("simular_cartera", args, fecha=F)
    assert not s.simulada and s.cartera is None and pista in " ".join(s.avisos)


@pytest.fixture
def en_euros(mundos, monkeypatch, tmp_path):
    """``SIE.DE``, en euros, cotiza desde 2017; ``fx(d)`` cambia el EUR/USD guardado."""
    raiz = tmp_path / "c"
    shutil.copytree(mundos["igual"], raiz)
    _apuntar(monkeypatch, raiz)
    base = raiz / almacen.TEMA
    _precios("KO", futuro="igual").assign(ticker="SIE.DE", mercado="XETR", divisa="EUR").to_parquet(
        base / almacen.CARPETA_PRECIOS_CURADOS / "yahoo" / "SIE.DE.parquet", index=False)

    def fx(quedan):
        d = _fx("igual")
        contrato.validar_series(d[quedan(d["fecha_publicacion"])]).to_parquet(
            base / "series" / almacen.FICHERO_SERIES_CURADA, index=False)
    return fx


def _simular_euros(desde: str | None, fecha: date = F, **pesos):
    return invocar("simular_cartera", {"pesos": pesos or {"SIE.DE": 100}, "desde": desde, "broker": "sin_costes"}, fecha=fecha)


def test_simular_sin_tipo_de_cambio_al_empezar(en_euros) -> None:
    en_euros(lambda p: p >= "2019-01-04")
    for pesos in ({"SIE.DE": 100}, {"SIE.DE": 50, "SPY": 50}):
        s = _simular_euros("2018-02-01", **pesos)
        assert not s.simulada and s.cartera is None and "falta el tipo de cambio" in s.avisos[0]
        assert "SIE.DE cotiza en EUR" in s.avisos[1] and "2019-01-04" in s.avisos[1]
    s = _simular_euros("2019-01-04")
    assert s.simulada and s.desde == date(2019, 1, 31) and None not in [a.cartera for a in s.por_anio]
    assert _simular_euros("2018-02-01", SPY=100).simulada
    antes = _simular_euros("2018-02-01", date(2018, 12, 31))   # aún no se sabe cuándo empezará: no se dice
    assert not antes.simulada and "no hay tipo de cambio publicado" in antes.avisos[1] and "2019" not in str(antes.avisos)


def test_simular_sin_desde_empieza_con_el_tipo_de_cambio(en_euros) -> None:
    en_euros(lambda p: p >= "2019-01-04")
    s, pedido = _simular_euros(None), _simular_euros("2019-01-04")
    assert s.simulada and s.desde == date(2019, 1, 31) and s.cartera == pedido.cartera and s.por_anio == pedido.por_anio
    assert any("SIE.DE cotiza en EUR" in a and "2019-01-04" in a and "empieza después" in a for a in s.avisos)
    assert not any("tipo de cambio desde" in a for a in pedido.avisos)
    mezcla = _simular_euros(None, **{"SIE.DE": 50, "SPY": 50})
    assert mezcla.simulada and mezcla.desde == date(2019, 1, 31)
    antes = _simular_euros(None, date(2018, 12, 31))           # aún no hay: ni resultado ni pista de cuándo
    assert not antes.simulada and "no hay tipo de cambio publicado" in antes.avisos[1] and "2019" not in str(antes.avisos)
    pronto = _simular_euros(None, date(2019, 3, 1))
    assert not pronto.simulada and "menos de 90 días" in pronto.avisos[-1]


def test_simular_con_un_hueco_en_el_tipo_de_cambio(en_euros) -> None:
    en_euros(lambda p: (p < "2019-02-15") | (p >= "2020-06-08"))
    s = _simular_euros("2018-02-01")
    assert not s.simulada and "2020-06-08" in s.avisos[0] and "SIE.DE (EUR)" in s.avisos[0]
    assert _simular_euros("2020-06-08").simulada
    dentro = _simular_euros("2018-02-01", date(2020, 5, 29))
    assert not dentro.simulada and "2020-06" not in str(dentro.avisos)


def test_simular_tope_de_calculo(monkeypatch) -> None:
    monkeypatch.setattr(m, "MAX_CONTROLES", 10)
    s = invocar("simular_cartera", {"pesos": {"SPY": 100}, "rebalanceo": "mensual", "desde": "2020-01-01"}, fecha=F)
    assert not s.simulada and "demasiado cálculo" in s.avisos[0]


@pytest.mark.parametrize("rebalanceo", ["trimestral", "anual"])
def test_controles_solo_en_los_rebalanceos_dan_la_misma_curva(rebalanceo: str) -> None:
    from ingesta.mercados_series.cartera import baselines as b

    precios = {t: _precios(t, futuro="cortado") for t in ("SPY", "GLD")}
    inicio, fin = pd.Timestamp("2020-01-31"), pd.Timestamp(F)
    meses = {"trimestral": {1, 4, 7, 10}, "anual": {1}}[rebalanceo]

    pesos = {"SPY": 0.5, "GLD": 0.5}
    rapida = b.simular(b.cartera_fija("x", pesos, mes_rebalanceo=None), precios, inicio, fin,
                       frecuencia=m._frecuencia(rebalanceo, inicio))
    fechas = b.fechas_control(inicio, fin, m._frecuencia(rebalanceo, inicio))
    assert fechas[0] == inicio and {f.month for f in fechas[:-1]} == meses   # la última es el final
    if rebalanceo == "anual":
        lenta = b.simular(b.cartera_fija("x", pesos, mes_rebalanceo=1), precios, inicio, fin, frecuencia="BME")
        pd.testing.assert_series_equal(rapida.curva, lenta.curva, rtol=1e-12)


# --- Corpus real --------------------------------------------------------------------------------
_CORPUS = Path(rutas.corpus_dir("mercados_series")) / "precios_curados" / "yahoo" / "SPY.parquet"
sin_corpus = pytest.mark.skipif(not _CORPUS.is_file(), reason=f"sin {_CORPUS}")
FECHAS = (date(2008, 10, 6), date(2020, 3, 16), date(2022, 6, 15))


def _crudo(ticker: str, fecha: date) -> pd.Series:
    """Rentabilidad total acumulada desde el parquet, sin pasar por ``timegate`` ni ``tools``."""
    d = pd.read_parquet(almacen.ruta_precios("yahoo", ticker, curada=True))
    d = d[d["fecha_publicacion"] <= pd.Timestamp(fecha)].sort_values("sesion").reset_index(drop=True)
    paso = d["close"] * d["split"] / (d["close"].shift(1) - d["dividendo"] * d["split"])
    return pd.Series(paso.fillna(1.0).cumprod().to_numpy(), index=pd.DatetimeIndex(d["sesion"]))


@pytest.mark.datos
@sin_corpus
@pytest.mark.parametrize("fecha", FECHAS)
def test_datos_mercado_frente_a_calculo_aparte(fecha: date) -> None:
    f = pd.Timestamp(fecha)
    spy, tlt = _crudo("SPY", fecha), _crudo("TLT", fecha)
    fila = next(x for x in invocar("get_resumen_mercado", {}, fecha=fecha).activos if x.ticker == "SPY")
    hace = {k: spy[:f - pd.DateOffset(months=k)].iloc[-1] for k in (1, 3, 12)}
    assert (fila.cambio_1m, fila.cambio_3m, fila.cambio_12m) == pytest.approx(
        tuple(100 * (spy.iloc[-1] / hace[k] - 1) for k in (1, 3, 12)), rel=1e-3)
    ini = f - pd.DateOffset(months=12)
    r = pd.DataFrame({"s": spy, "t": tlt}).pct_change()[ini + pd.Timedelta(days=1):]
    x = invocar("get_riesgo", {"tickers": ["TLT"]}, fecha=fecha).tickers[0]
    assert x.beta == pytest.approx(r["t"].cov(r["s"]) / r["s"].var(), abs=2e-3)
    assert x.volatilidad_anual == pytest.approx(100 * np.log1p(r["t"]).std() * 252 ** 0.5, rel=1e-3)
    c = invocar("get_correlaciones", {"tickers": ["SPY", "TLT"]}, fecha=fecha)
    assert c.matriz[0][1] == pytest.approx(r.corr().iloc[0, 1], abs=0.006)
    mom = invocar("get_momentum", {"grupo": "sectores"}, fecha=fecha).filas
    esperado = {}
    for t in (z.ticker for z in mom):
        s = _crudo(t, fecha)
        esperado[t] = 100 * (s[:f - pd.DateOffset(months=1)].iloc[-1] / s[:f - pd.DateOffset(months=12)].iloc[-1] - 1)
    assert [z.ticker for z in mom] == sorted(esperado, key=esperado.get, reverse=True)


@pytest.mark.datos
@sin_corpus
@pytest.mark.parametrize("fecha", FECHAS)
def test_datos_miembros_y_amplitud(fecha: date, monkeypatch) -> None:
    monkeypatch.setenv("SP500_FUENTE", "fja")   # aunque estén las tablas locales de sp500_master
    from ingesta.mercados_series import supervivencia
    from ingesta.mercados_series.fuentes import constituyentes as fc

    ruta = almacen.ruta_series(curada=True).parent.parent / "constituyentes" / "sp500.parquet"
    esperados = {supervivencia.ticker_yahoo(t) for t in fc.miembros_en(pd.read_parquet(ruta), fecha)}
    s = invocar("get_constituyentes", {"indice": "sp500"}, fecha=fecha)
    assert set(s.miembros) <= esperados and s.n_miembros == len(esperados)
    a = invocar("get_amplitud", {}, fecha=fecha)
    guardados, f = set(almacen.tickers_guardados("yahoo", curada=True)), pd.Timestamp(fecha)
    encima = []
    for t in sorted(esperados & guardados):
        d = pd.read_parquet(almacen.ruta_precios("yahoo", t, curada=True),
                            columns=["sesion", "close", "split", "fecha_publicacion"])
        d = d[d["fecha_publicacion"] <= f].sort_values("sesion")
        if len(d) < 200 or (f - d["fecha_publicacion"].iloc[-1]).days >= supervivencia.DIAS_VIVO:
            continue
        c = (d["close"] * d["split"].cumprod())[-200:]
        encima.append(c.iloc[-1] > c.mean())
    assert abs(len(encima) - a.cobertura.con_media_200) <= 5   # la tool quita además las series dudosas
    assert a.pct_sobre_media_200 == pytest.approx(100 * np.mean(encima), abs=1.0)


@pytest.mark.datos
@sin_corpus
@pytest.mark.parametrize("fecha", FECHAS)
def test_datos_simular_comprar_y_mantener(fecha: date) -> None:
    s = invocar("simular_cartera", {"pesos": {"SPY": 100}, "rebalanceo": "nunca", "desde": "2004-01-05",
                                    "broker": "sin_costes"}, fecha=fecha)
    d = pd.read_parquet(almacen.ruta_precios("yahoo", "SPY", curada=True)).set_index("sesion").sort_index()
    curva = _crudo("SPY", fecha)
    dia = d.index[d.index > pd.Timestamp("2004-01-30")][0]
    esperado = curva.iloc[-1] / curva[dia] * d.loc[dia, "close"] / d.loc[dia, "open"] - 1
    assert s.cartera.rentabilidad_acumulada == pytest.approx(100 * esperado, rel=2e-3)


@pytest.mark.datos
@sin_corpus
def test_datos_ajuste_por_splits_solo_con_lo_visible() -> None:
    """La lectura filtrada de ``get_amplitud`` da los mismos cierres que la lectura normal."""
    f = date(2020, 3, 16)
    d = m._leer_ventana("AAPL", f)
    a = timegate.cierres_a_fecha(d, f).close_aj_splits
    b = timegate.ajustar_a_fecha(almacen.leer_precios("AAPL", curada=True), f, avisar=False)["close_aj_splits"].to_numpy()
    assert np.allclose(a, b[-len(a):], rtol=1e-12) and d["fecha_publicacion"].max() <= pd.Timestamp(f)


@pytest.mark.datos
@sin_corpus
@pytest.mark.parametrize("indice", list(m.INDICES))
def test_datos_todos_los_indices_responden(indice: str) -> None:
    """Las dos tools con ``indice``, en 11 fechas: antes de la foto no hay composición; desde ella, hay cifras."""
    for dia in ("1995-06-15", "2003-03-12", "2008-10-10", "2012-06-29", "2020-03-16", "2024-07-03", "2026-10-12",
                "2026-10-13", "2026-10-20", "2026-11-06", "2026-11-13"):
        fecha = date.fromisoformat(dia)
        c, a = (invocar(t, {"indice": indice}, fecha=fecha) for t in ("get_constituyentes", "get_amplitud"))
        assert a.encontrado == c.encontrado == (indice == "sp500" or fecha >= date(2026, 10, 13)), dia
        if a.encontrado:
            assert a.cobertura.miembros == c.n_miembros and a.cobertura.pct_con_precio >= 90, dia
            assert None not in (a.pct_sobre_media_200, a.pct_sobre_media_50, a.pct_suben_dia) and a.ultima_sesion <= fecha
        else:
            assert a.avisos and a.pct_sobre_media_200 is None


@pytest.mark.datos
@sin_corpus
@pytest.mark.parametrize("indice", ["dax", "cac40", "ibex35"])
def test_datos_amplitud_de_otro_indice_frente_a_calculo_aparte(indice: str) -> None:
    fecha = date(2026, 11, 13)
    encima, suben = [], []
    for t in invocar("get_constituyentes", {"indice": indice}, fecha=fecha).miembros:
        c = _crudo_precio(t, fecha)
        encima += [c.iloc[-1] > c[-200:].mean()] if len(c) >= 200 else []
        suben.append(c.iloc[-1] > c.iloc[-2])
    s = invocar("get_amplitud", {"indice": indice}, fecha=fecha)
    assert (s.pct_sobre_media_200, s.pct_suben_dia) == (round(100 * np.mean(encima), 1), round(100 * np.mean(suben), 1))


def _crudo_precio(ticker: str, fecha: date) -> pd.Series:
    """Cierres ajustados solo por splits, con pandas y directo del fichero."""
    d = pd.read_parquet(almacen.ruta_precios("yahoo", ticker, curada=True)).sort_values("sesion")
    d = d[(d["fecha_publicacion"] <= pd.Timestamp(fecha)) & (d["close"] > 0)]
    return d["close"] * d["split"].cumprod()
