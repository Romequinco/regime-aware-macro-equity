"""Tools numéricas de macro (``herramientas.macro`` y ``herramientas.macro_calculo``).

Unitarios: una base curada inventada en ``tmp_path`` (parquet del contrato, leída por el camino real). Los
``@pytest.mark.datos`` contrastan con el corpus (``INGESTA_CORPUS_DIR``) sin escribir ningún valor en el test.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herramientas import catalogo, invocar, json_schema
from herramientas import macro as hm
from herramientas import macro_calculo as mc
from herramientas import series as hs
from herramientas.contrato import SalidaError
from ingesta.comun import rutas
from ingesta.mercados_series import almacen, contrato

TOOLS = {
    "get_panel_macro": {"macro", "cio"},
    "get_curva_tipos": {"macro", "portfolio"},
    "get_condiciones_financieras": {"macro", "risk"},
    "get_volatilidad": {"risk"},
    "get_divisas": {"risk", "portfolio"},
    "get_revisiones": {"macro"},
    "calcular_serie": {"macro"},
    "comparar_episodios": {"macro", "risk", "cio"},
}
F = date(2024, 6, 14)
ANTIGUA = date(1950, 1, 2)
# Una o más llamadas válidas por tool; se repiten en los tests de forma, de fecha antigua y de look-ahead.
LLAMADAS = [
    ("get_panel_macro", {"zona": "US"}),
    ("get_panel_macro", {"zona": "EA"}),
    ("get_curva_tipos", {"zona": "US"}),
    ("get_condiciones_financieras", {}),
    ("get_volatilidad", {}),
    ("get_divisas", {"base": "EUR", "cotizada": "USD"}),
    ("get_divisas", {"base": "GBP", "cotizada": "JPY"}),
    ("get_divisas", {"base": "USD", "cotizada": "TWD"}),
    ("get_revisiones", {"id": "fred:PAYEMS"}),
    ("get_revisiones", {"id": "fred:GDPC1", "periodo": "2023-T1"}),
    ("calcular_serie", {"id": "fred:CPIAUCSL", "operacion": "variacion_interanual"}),
    ("calcular_serie", {"id": "fred:VIXCLS", "operacion": "z_score"}),
    ("calcular_serie", {"id": "fred:DGS10", "operacion": "percentil", "ventana": 250}),
    ("calcular_serie", {"id": "fred:DGS10", "operacion": "resta", "id2": "fred:UNRATE"}),
    ("comparar_episodios", {"incluir_despues": True}),
]
ID_LLAMADAS = [f"{t}-{'-'.join(str(v) for v in a.values())}" for t, a in LLAMADAS]


# --- Base inventada ------------------------------------------------------------------------------
REVISADAS = ("fred:CPIAUCSL", "fred:UNRATE", "fred:PAYEMS", "fred:INDPRO", "fred:GDPC1", "fred:NFCI")


def _ficha(id: str) -> dict:
    return _CATALOGO.loc[id].to_dict()


_CATALOGO = pd.read_csv(rutas.ROOT / hs.FUENTE_CATALOGO).set_index("id")


def serie(id: str, refs, valores, *, retraso: int = 1, vintage: str = "unico", unidad: str | None = None,
          publicadas=None) -> pd.DataFrame:
    """Filas del contrato de una serie con la unidad y la divisa del catálogo (los valores son inventados)."""
    f = _ficha(id)
    refs = pd.DatetimeIndex(refs)
    pub = pd.DatetimeIndex(publicadas) if publicadas is not None else refs + pd.Timedelta(days=retraso)
    vint = [str(p.date()) for p in pub] if vintage == "fecha" else vintage
    return pd.DataFrame({
        "serie": id, "fecha_referencia": refs, "fecha_publicacion": pub,
        "disponible_utc": pd.Series(pd.NaT, index=range(len(refs)), dtype=contrato.UTC), "vintage": vint,
        "valor": np.asarray(valores, dtype=float), "unidad": unidad or f["unidad"],
        "divisa": f["divisa"] if isinstance(f["divisa"], str) else None, "fuente": "inventada",
        "metodo_publicacion": "vintage_exacto" if vintage == "fecha" else "calendario", "nota": None})


def _inventar(id: str) -> pd.DataFrame:
    """Serie completa de 2010 a 2024 con la frecuencia del catálogo; las ``REVISADAS`` se corrigen al mes siguiente."""
    rng = np.random.default_rng(sum(map(ord, id)))
    frecuencia = _ficha(id)["frecuencia"]
    freq, retraso = {"diaria": ("B", 1), "semanal": ("W-FRI", 5), "mensual": ("MS", 40), "trimestral": ("QS", 118),
                     "anual": ("YS", 500)}[frecuencia]
    refs = pd.date_range("2010-01-01", "2024-12-31", freq=freq)
    if id in hm.ESCALONES:
        refs, retraso = pd.DatetimeIndex(["2010-01-05", "2016-03-16", "2022-07-27", "2023-09-20", "2024-06-12", "2024-10-23"]), 0
    valores = 50.0 + np.cumsum(rng.normal(0, 0.4, len(refs))).clip(-40, 400)
    if id not in REVISADAS:
        return serie(id, refs, valores, retraso=retraso)
    primera = serie(id, refs, valores, retraso=retraso, vintage="fecha")
    segunda = serie(id, refs, valores * 1.01, retraso=retraso + 31, vintage="fecha")
    return pd.concat([primera, segunda])


def escribir_base(corpus: Path, tabla: pd.DataFrame) -> None:
    carpeta = corpus / "mercados_series" / "series"
    carpeta.mkdir(parents=True, exist_ok=True)
    almacen.escribir_series(tabla.reset_index(drop=True), carpeta / almacen.FICHERO_SERIES_CURADA, permitir_perdidas=True)
    contrato.vacio_series().to_parquet(carpeta / almacen.FICHERO_PROYECCIONES)


def _ids_base() -> list[str]:
    defs = [*hm.PANEL["US"], *hm.PANEL["EA"], *hm.CONDICIONES, *hm.VOLATILIDAD]
    ids = {i for d in defs for i, _ in d.candidatas} | set(hm.CURVAS["US"][1].values()) | {v.id for v in mc.EPISODIOS}
    return sorted(ids | {f"ecb:EXR.D.{d}.EUR" for d in ("USD", "GBP", "JPY")} | {"fred:DEXTAUS"})


@pytest.fixture(scope="module")
def tabla_completa() -> pd.DataFrame:
    return pd.concat([_inventar(i) for i in _ids_base()], ignore_index=True)


@pytest.fixture(scope="module")
def corpus_inventado(tmp_path_factory, tabla_completa) -> Path:
    corpus = tmp_path_factory.mktemp("corpus")
    escribir_base(corpus, tabla_completa)
    return corpus


def _apuntar(monkeypatch, corpus: Path) -> None:
    monkeypatch.setattr(almacen, "corpus_dir", lambda tema=None: corpus / tema if tema else corpus)


@pytest.fixture
def base(monkeypatch, corpus_inventado) -> Path:
    _apuntar(monkeypatch, corpus_inventado)
    return corpus_inventado


@pytest.fixture
def con_series(monkeypatch, tmp_path):
    """``con_series(tabla, ...)``: la base son solo esas series."""
    def poner(*tablas: pd.DataFrame) -> None:
        escribir_base(tmp_path, pd.concat(tablas))
        _apuntar(monkeypatch, tmp_path)
    return poner


# --- Catálogo, esquema y entradas ------------------------------------------------------------------
def test_registradas_con_sus_agentes() -> None:
    por_nombre = {t.nombre: set(t.agentes) for t in catalogo()}
    assert {n: por_nombre[n] for n in TOOLS} == TOOLS


@pytest.mark.parametrize("nombre", TOOLS)
def test_esquema_sin_fecha_y_descripcion_util(nombre: str) -> None:
    e = json_schema(nombre)
    assert "fecha" not in e["parameters"].get("properties", {})
    assert "Úsala" in e["description"] and "No la uses" in e["description"] and len(e["description"]) < 900
    json.dumps(e)


def test_todos_los_ids_estan_en_el_catalogo_de_agentes() -> None:
    declarados = hm.ids_declarados() | {v.id for v in mc.EPISODIOS} | {mc.BOLSA}
    series = set(_CATALOGO[_CATALOGO["tipo"] == "serie"].index)
    # ``divisas.series_fx`` pide siempre la serie del BCE; la del dólar taiwanés no existe y se usa la de la Fed.
    assert declarados - series == {"ecb:EXR.D.TWD.EUR"}
    assert all(hm._ids_fx(d) & series for d in hm.Divisa.__args__ if d != "USD")   # el dólar es la base


def test_las_tablas_cuadran_con_el_catalogo() -> None:
    assert set(hm.PANEL) == set(hm.Zona.__args__) and set(hm.CURVAS) == set(hm.ZonaCurva.__args__)
    assert {d.bloque for t in hm.PANEL.values() for d in t} == set(hm.BLOQUES)
    for v in mc.EPISODIOS:
        assert _ficha(v.id)["frecuencia"] == v.frecuencia
    for tabla in hm.PANEL.values():
        for d in tabla:   # 'interanual' solo sobre niveles: una tasa ya es una variación
            for i, medida in d.candidatas:
                if medida == "interanual":
                    assert hs.tipo_cambio(_ficha(i)["unidad"], pd.Series([1.0])) == "porcentaje", i


@pytest.mark.parametrize(("tool", "args", "pista"), [
    ("get_panel_macro", {}, "obligatorio"),
    ("get_panel_macro", {"zona": "ES"}, "'EA'"),
    ("get_panel_macro", {"zona": "US", "fecha": "2030-01-01"}, "la pone el sistema"),
    ("get_curva_tipos", {"zona": "CN"}, "'JP'"),
    ("get_condiciones_financieras", {"zona": "EA"}, "no existe"),
    ("get_volatilidad", {"ticker": "SPY"}, "no existe"),
    ("get_divisas", {"base": "GBp"}, "'GBP'"),
    ("get_divisas", {"base": "USD", "cotizada": "USD"}, "distintas"),
    ("get_revisiones", {"id": "fred:GDPC1", "periodo": "primer trimestre"}, "'periodo'"),
    ("get_revisiones", {"id": ""}, "vacío"),
    ("calcular_serie", {"id": "x", "operacion": "x*2+1"}, "'z_score'"),
    ("calcular_serie", {"id": "x", "operacion": "resta"}, "id2"),
    ("calcular_serie", {"id": "x", "operacion": "z_score", "id2": "y"}, "id2"),
    ("calcular_serie", {"id": "x", "operacion": "media_movil"}, "ventana"),
    ("calcular_serie", {"id": "x", "operacion": "diferencia", "ventana": 30}, "ventana"),
    ("calcular_serie", {"id": "x", "operacion": "z_score", "ventana": 5}, "24"),
    ("comparar_episodios", {"n": 9}, "máximo 8"),
])
def test_argumentos_no_validos(tool: str, args: dict, pista: str) -> None:
    s = invocar(tool, args, fecha=F)
    assert isinstance(s, SalidaError) and s.error == "entrada_no_valida" and pista in s.mensaje


# --- Todas las tools ---------------------------------------------------------------------------------
@pytest.mark.parametrize(("tool", "args"), LLAMADAS, ids=ID_LLAMADAS)
def test_forma_de_la_respuesta(base, tool: str, args: dict) -> None:
    s = invocar(tool, args, fecha=F)
    assert not isinstance(s, SalidaError) and s.fecha_consulta == F
    texto = s.model_dump_json()
    assert len(texto) <= hs.TOPE_CARACTERES
    assert s.citas and all(c.id and c.fecha_publicacion <= F for c in s.citas)
    assert getattr(s, "encontrado", True) and getattr(s, "calculado", True)
    d = json.loads(texto)
    for lista in ("indicadores", "puntos", "pendientes", "filas", "ediciones"):
        assert d.get(lista, True), lista
        for f in d.get(lista, []):
            assert f["fecha_publicacion"] <= F.isoformat()


@pytest.mark.parametrize(("tool", "args"), LLAMADAS, ids=ID_LLAMADAS)
def test_fecha_antigua_sin_datos(base, tool: str, args: dict) -> None:
    s = invocar(tool, args, fecha=ANTIGUA)
    assert not isinstance(s, SalidaError) and s.citas
    assert not getattr(s, "encontrado", False) and not getattr(s, "calculado", False)
    for lista in ("indicadores", "puntos", "pendientes", "relaciones", "filas", "ediciones", "episodios"):
        assert not getattr(s, lista, [])
    assert s.avisos or s.faltan
    texto = s.model_dump_json()
    for v in args.values():
        texto = texto.replace(str(v), "")
    assert not [i for i in _ids_base() if i in texto]   # no revela qué series existirán


@pytest.mark.parametrize(("tool", "args"), LLAMADAS, ids=ID_LLAMADAS)
def test_sin_base_es_datos_no_disponibles(monkeypatch, tmp_path, tool: str, args: dict) -> None:
    _apuntar(monkeypatch, tmp_path)
    s = invocar(tool, args, fecha=F)
    assert isinstance(s, SalidaError) and s.error == "datos_no_disponibles"


@pytest.fixture(scope="module")
def corpus_por_fecha(tmp_path_factory, tabla_completa) -> dict[date, tuple[Path, Path]]:
    """Por fecha: la base truncada en ella y otra con el futuro disparatado (valores cambiados y correcciones nuevas)."""
    out = {}
    for f in (F, date(2022, 9, 30)):
        futuro = tabla_completa["fecha_publicacion"] > pd.Timestamp(f)
        locura = tabla_completa.copy()
        locura.loc[futuro, "valor"] = locura.loc[futuro, "valor"] * -1000.0 + 7.0
        # Corrección, publicada después, de los periodos que ya se veían (también los de hace años).
        vistos = tabla_completa[~futuro & (tabla_completa["vintage"] != "unico")].drop_duplicates(
            ["serie", "fecha_referencia"], keep="last")
        dia = pd.Timestamp(f) + pd.Timedelta(days=1)
        correccion = vistos.assign(valor=-999.0, fecha_publicacion=dia, vintage=str(dia.date()))
        locura = pd.concat([locura, correccion]).drop_duplicates(["serie", "fecha_referencia", "vintage"], keep="last")
        rutas_f = []
        for nombre, tabla in (("truncada", tabla_completa[~futuro]), ("locura", locura)):
            corpus = tmp_path_factory.mktemp(f"{nombre}_{f:%Y%m%d}")
            escribir_base(corpus, tabla)
            rutas_f.append(corpus)
        out[f] = tuple(rutas_f)
    return out


@pytest.mark.parametrize("fecha", [F, date(2022, 9, 30)], ids=str)
@pytest.mark.parametrize(("tool", "args"), LLAMADAS, ids=ID_LLAMADAS)
def test_lo_publicado_despues_no_cambia_nada(monkeypatch, corpus_por_fecha, tool: str, args: dict, fecha: date) -> None:
    respuestas = []
    for corpus in corpus_por_fecha[fecha]:
        _apuntar(monkeypatch, corpus)
        respuestas.append(invocar(tool, args, fecha=fecha).model_dump_json())
    assert respuestas[0] == respuestas[1]


# --- Lectura y piezas comunes ------------------------------------------------------------------------
def _datos(refs, valores) -> pd.DataFrame:
    refs = pd.DatetimeIndex(refs)
    return pd.DataFrame({"fecha_referencia": refs, "fecha_publicacion": refs + pd.Timedelta(days=1),
                         "valor": np.asarray(valores, dtype=float)})


def test_hace_meses_no_sustituye_un_mes_que_falta() -> None:
    d = _datos(pd.date_range("2020-01-01", periods=14, freq="MS"), range(1, 15)).drop(index=1).reset_index(drop=True)
    antes = hm.hace_meses(d, 12)["valor"]
    assert antes.iloc[-2] == 1.0 and np.isnan(antes.iloc[-1])   # enero sí; febrero falta y no vale el de enero
    diaria = _datos(["2023-06-09", "2023-06-13", "2024-06-12"], [1, 2, 3])
    assert hm.hace_meses(diaria, 12)["valor"].iloc[-1] == 1.0   # el día no existe: el anterior, nunca el siguiente


def test_la_publicacion_de_un_cambio_es_la_mas_tardia() -> None:
    d = _datos(["2023-01-01", "2024-01-01"], [100, 110])
    d.loc[0, "fecha_publicacion"] = pd.Timestamp("2024-03-01")   # la base se corrigió después
    r = hm.transformar(d, "interanual")
    assert r["valor"].tolist() == pytest.approx([10.0]) and r["fecha_publicacion"].iloc[0] == pd.Timestamp("2024-03-01")


def test_percentil_pide_historia_suficiente() -> None:
    v = pd.Series(np.arange(1.0, 101.0))
    assert hm.percentil(v, 25.0) == 25.0 and hm.percentil(v, 100.0) == 100.0
    assert hm.percentil(v.head(hm.MIN_PERCENTIL - 1), 1.0) is None


def test_las_notas_se_agrupan_y_se_recortan() -> None:
    comun = hm.Visible("a", None, None, "diaria", None, _datos(["2024-01-01"], [1]), ("escala en 12 periodos", "a: propia"))
    otra = hm.Visible("b", None, None, "diaria", None, comun.datos, ("escala en 99 periodos", "x " * 300))
    n = hm.notas([comun, otra, comun])
    assert n[:2] == ["a, b: escala en N periodos", "a: propia"] and len(n) == 3
    assert n[2].endswith("…") and len(n[2]) <= hm.MAX_NOTA + 5
    s = hm.ajustar(lambda a: hs.SalidaTool(tool="t", fecha_consulta=F, avisos=a), ["fijo"], ["y" * 160] * 200)
    assert len(s.model_dump_json()) <= hs.TOPE_CARACTERES
    assert s.avisos[0] == "fijo" and "omitidas" in s.avisos[-1]


# --- get_panel_macro ---------------------------------------------------------------------------------
def test_panel_calcula_sobre_la_foto_visible(con_series) -> None:
    refs = pd.date_range("2020-01-01", "2024-04-01", freq="MS")
    ipc = 100 * 1.02 ** (np.arange(len(refs)) / 12)
    con_series(serie("fred:CPIAUCSL", refs, ipc, retraso=40),
               serie("fred:PAYEMS", refs, 1000 + 10.0 * np.arange(len(refs)), retraso=35))
    s = invocar("get_panel_macro", {"zona": "US"}, fecha=F)
    por_id = {i.id: i for i in s.indicadores}
    ipc_f, empleo = por_id["fred:CPIAUCSL"], por_id["fred:PAYEMS"]
    assert ipc_f.valor == pytest.approx(2.0, abs=1e-4) and ipc_f.unidad == "% interanual"
    assert ipc_f.fecha_referencia == date(2024, 4, 1) and ipc_f.dias_desde_publicacion == (F - date(2024, 5, 11)).days
    assert empleo.valor == empleo.valor_anterior == empleo.valor_hace_un_anio == 10.0
    assert empleo.unidad.startswith("miles de personas, cambio")
    assert any("tasa de paro: sin dato visible" in x for x in s.faltan) and "PMI" in s.faltan[-1]


def test_panel_usa_la_reserva_si_la_mensual_es_vieja(con_series) -> None:
    con_series(serie("oecd:CP.JPN", pd.date_range("2018-01-01", "2022-04-01", freq="MS"), np.arange(100, 152), retraso=60),
               serie("wb:JPN.FP.CPI.TOTL.ZG", pd.date_range("2000-01-01", "2023-01-01", freq="YS"), np.arange(24), retraso=500))
    s = invocar("get_panel_macro", {"zona": "JP"}, fecha=F)
    assert [(i.id, i.valor, i.frecuencia) for i in s.indicadores] == [("wb:JPN.FP.CPI.TOTL.ZG", 23.0, "anual")]
    assert any("dato anual" in a for a in s.avisos)
    vieja = invocar("get_panel_macro", {"zona": "JP"}, fecha=date(2022, 6, 14))
    assert vieja.indicadores[0].id == "oecd:CP.JPN" and vieja.indicadores[0].fecha_referencia == date(2022, 4, 1)


def test_tipo_oficial_del_bce_sigue_en_vigor(con_series) -> None:
    con_series(serie("ecb:DFR", ["2022-07-27", "2023-09-20"], [0.0, 4.0], retraso=0))
    i = invocar("get_panel_macro", {"zona": "FR"}, fecha=date(2024, 9, 1)).indicadores[0]
    assert (i.valor, i.valor_anterior, i.fecha_referencia) == (4.0, 0.0, date(2023, 9, 20))
    assert i.valor_hace_un_anio == 0.0   # el 2023-09-01 aún regía el tipo anterior


# --- get_curva_tipos ---------------------------------------------------------------------------------
def test_curva_invertida_y_desde_cuando(con_series) -> None:
    refs = pd.bdate_range("2023-01-02", "2024-06-12")
    corto = np.where(refs >= "2024-02-01", 5.0, 3.0)
    con_series(serie("fred:DGS10", refs, np.full(len(refs), 4.0)), serie("fred:DGS2", refs, corto))
    s = invocar("get_curva_tipos", {}, fecha=F)
    assert [p.nombre for p in s.pendientes] == ["10a-2a"]
    p = s.pendientes[0]
    assert p.invertida and p.valor_pb == -100.0 and p.desde == date(2024, 2, 1) and not p.desde_inicio_historia
    assert p.cambio_1m_pb == 0.0 and p.ultima_inversion == p.fecha_referencia == date(2024, 6, 12)
    assert {x.plazo for x in s.puntos} == {"2a", "10a"} and "pendiente 10a-3m: falta alguno de los dos plazos" in s.faltan
    antes = invocar("get_curva_tipos", {}, fecha=date(2024, 1, 15)).pendientes[0]
    assert not antes.invertida and antes.desde_inicio_historia and antes.ultima_inversion is None
    assert invocar("get_curva_tipos", {}, fecha=date(2024, 3, 15)).pendientes[0].cambio_3m_pb == -200.0


def test_curva_descarta_un_plazo_parado(con_series) -> None:
    refs = pd.bdate_range("2023-01-02", "2024-06-12")
    con_series(serie("fred:DGS10", refs, np.full(len(refs), 4.0)), serie("fred:DGS30", refs[:200], np.full(200, 5.0)))
    s = invocar("get_curva_tipos", {}, fecha=F)
    assert [p.plazo for p in s.puntos] == ["10a"] and any(x.startswith("plazo 30a") for x in s.faltan)


# --- get_condiciones_financieras y get_volatilidad ----------------------------------------------------
def test_condiciones_dicen_que_no_hay_oas(base) -> None:
    s = invocar("get_condiciones_financieras", {}, fecha=F)
    assert "ICE" in s.avisos[0] and "tensión" in s.sentido
    assert {i.bloque for i in s.indicadores} == {"credito", "financiacion", "condiciones", "estres"}
    assert all(i.valor_hace_un_mes is not None and i.percentil_historico is not None for i in s.indicadores)


def test_estructura_temporal_y_prima(con_series) -> None:
    refs = pd.bdate_range("2023-01-02", "2024-06-12")
    vix = np.r_[np.full(len(refs) - 1, 15.0), 30.0]
    con_series(serie("fred:VIXCLS", refs, vix), serie("yf:^VIX3M", refs, np.full(len(refs), 20.0)),
               serie("deriv:VOLREAL21_GSPC", refs, np.full(len(refs), 12.0)))
    s = invocar("get_volatilidad", {}, fecha=F)
    temporal, prima = s.relaciones
    assert temporal.valor == 1.5 and "invertida" in temporal.lectura and temporal.percentil_historico == 100.0
    assert prima.valor == 18.0 and prima.unidad == "puntos"
    ayer = invocar("get_volatilidad", {}, fecha=date(2024, 6, 12)).relaciones[0]
    assert ayer.valor == 0.75 and "normal" in ayer.lectura


# --- get_divisas -------------------------------------------------------------------------------------
def test_sentido_de_la_cotizacion(con_series) -> None:
    refs = pd.bdate_range("2023-01-02", "2024-06-13")
    usd = np.where(refs >= "2024-06-01", 1.25, 1.0)
    con_series(serie("ecb:EXR.D.USD.EUR", refs, usd), serie("ecb:EXR.D.GBP.EUR", refs, np.full(len(refs), 0.5)))
    eur = invocar("get_divisas", {"base": "EUR", "cotizada": "USD"}, fecha=F)
    assert (eur.valor, eur.unidad, eur.lectura) == (1.25, "USD por 1 EUR", "1 EUR = 1.25 USD")
    assert [c.cambio_pct for c in eur.cambios] == [25.0, 25.0, 25.0]   # el euro se ha apreciado
    usd_eur = invocar("get_divisas", {"base": "USD", "cotizada": "EUR"}, fecha=F)
    assert usd_eur.valor == 0.8 and usd_eur.cambios[0].cambio_pct == -20.0
    libra = invocar("get_divisas", {"base": "GBP", "cotizada": "EUR"}, fecha=F)
    assert libra.valor == 2.0 and libra.avisos == [] and libra.cambios[0].cambio_pct == 0.0
    assert libra.fecha_referencia == date(2024, 6, 13) and libra.fecha_publicacion == F
    assert invocar("get_divisas", {"base": "GBP"}, fecha=F).valor == 2.5


def test_divisa_que_dejo_de_publicarse_no_se_da_por_actual(con_series) -> None:
    refs = pd.bdate_range("2021-01-04", "2024-06-13")
    con_series(serie("ecb:EXR.D.USD.EUR", refs, np.ones(len(refs))), serie("ecb:EXR.D.RUB.EUR", refs[:300], np.full(300, 80.0)))
    s = invocar("get_divisas", {"base": "RUB"}, fecha=F)
    assert not s.encontrado and s.valor is None and "días hábiles" in s.avisos[0]
    assert invocar("get_divisas", {"base": "RUB"}, fecha=date(2022, 2, 25)).valor == pytest.approx(1 / 80)


def test_divisa_de_la_fed_avisa(base) -> None:
    s = invocar("get_divisas", {"base": "USD", "cotizada": "TWD"}, fecha=F)
    assert s.encontrado and "Fed" in s.avisos[0] and "fred:DEXTAUS" in [c.id for c in s.citas]
    assert invocar("get_divisas", {"base": "TWD", "cotizada": "USD"}, fecha=F).valor == pytest.approx(1 / s.valor, rel=1e-4)


# --- get_revisiones ----------------------------------------------------------------------------------
def _pib() -> pd.DataFrame:
    """T1 de 2022 y de 2023; en septiembre de 2023 cambia el año base (todo x 2) y sube el dato de 2023."""
    return pd.concat([
        serie("fred:GDPC1", ["2022-01-01", "2023-01-01"], [100, 102], vintage="fecha", publicadas=["2022-04-28", "2023-04-27"]),
        serie("fred:GDPC1", ["2023-01-01"], [103], vintage="fecha", publicadas=["2023-05-25"]),
        serie("fred:GDPC1", ["2022-01-01", "2023-01-01"], [200, 208], vintage="fecha", publicadas=["2023-09-28"] * 2)])


def test_revisiones_con_cambio_de_base(con_series) -> None:
    con_series(_pib())
    s = invocar("get_revisiones", {"id": "fred:GDPC1", "periodo": "2023-T1"}, fecha=F)
    assert s.guarda_versiones and s.n_ediciones == 3 and s.periodo == date(2023, 1, 1)
    assert [e.valor for e in s.ediciones] == [102, 103, 208] and [e.variacion_interanual for e in s.ediciones] == [2, 3, 4]
    assert s.correccion == pytest.approx(103.9, abs=0.05) and s.correccion_interanual_pp == 2.0
    assert any("año base" in a for a in s.avisos)
    antes = invocar("get_revisiones", {"id": "fred:GDPC1", "periodo": "2023-T1"}, fecha=date(2023, 6, 1))
    assert antes.n_ediciones == 2 and antes.ultima.valor == 103 and antes.correccion_interanual_pp == 1.0
    pocas = invocar("get_revisiones", {"id": "fred:GDPC1", "periodo": "2023-01", "max_ediciones": 1}, fecha=F)
    assert [e.valor for e in pocas.ediciones] == [208] and pocas.primera.valor == 102
    assert any("2 ediciones más antiguas" in a for a in pocas.avisos)


def test_revisiones_de_una_serie_sin_versiones(con_series) -> None:
    con_series(serie("yf:^MOVE", pd.bdate_range("2024-01-01", "2024-06-12"), np.arange(118.0)))
    s = invocar("get_revisiones", {"id": "yf:^MOVE", "periodo": "2024-06-12"}, fecha=F)
    assert s.encontrado and s.guarda_versiones is False and s.n_ediciones == 1 and "no guarda versiones" in s.avisos[0]


@pytest.mark.parametrize(("periodo", "pista"), [
    ("2019-01", "va de 2022-01-01 a 2023-01-01"), ("2024-02-31", "no es una fecha real"), ("2023-02", "no tiene dato")])
def test_revisiones_de_un_periodo_sin_dato(con_series, periodo: str, pista: str) -> None:
    con_series(_pib())
    s = invocar("get_revisiones", {"id": "fred:GDPC1", "periodo": periodo}, fecha=F)
    assert not s.encontrado and s.ediciones == [] and pista in s.avisos[0]


def test_revisiones_pide_concretar_si_hay_varios_datos(base) -> None:
    s = invocar("get_revisiones", {"id": "fred:UNRATE", "periodo": "2023-T1"}, fecha=F)
    assert not s.encontrado and "3 datos" in s.avisos[0] and "2023-03-01" in s.avisos[0]


# --- calcular_serie ----------------------------------------------------------------------------------
def _calcular(operacion: str, id: str, **k):
    return invocar("calcular_serie", {"id": id, "operacion": operacion, **k}, fecha=F)


def test_operaciones_de_una_serie(con_series) -> None:
    refs = pd.date_range("2020-01-01", "2024-04-01", freq="MS")
    n = np.arange(len(refs), dtype=float)
    con_series(serie("fred:CPIAUCSL", refs, 100 + n), serie("fred:UNRATE", refs, 4 + n / 10))
    ultimo = 100 + n[-1]
    ipc = _calcular("variacion_interanual", "fred:CPIAUCSL")
    assert ipc.valor == pytest.approx(100 * (ultimo / (ultimo - 12) - 1), rel=1e-5) and ipc.unidad == "%"
    assert _calcular("variacion_mensual", "fred:CPIAUCSL").valor == pytest.approx(100 / (ultimo - 1), rel=1e-5)
    paro = _calcular("variacion_interanual", "fred:UNRATE")   # un tipo: diferencia, no %
    assert paro.valor == pytest.approx(1.2) and paro.unidad.startswith("diferencia")
    assert _calcular("diferencia", "fred:UNRATE").valor == pytest.approx(0.1)
    assert _calcular("media_movil", "fred:CPIAUCSL", ventana=3).valor == pytest.approx(ultimo - 1)
    z = _calcular("z_score", "fred:CPIAUCSL", max_filas=2)
    v = pd.Series(100 + n)
    assert z.valor == pytest.approx((ultimo - v.mean()) / v.std(), rel=1e-5)
    assert z.filas[0].valor == pytest.approx((v.iloc[-2] - v[:-1].mean()) / v[:-1].std(), rel=1e-5)   # sin ver la última
    assert _calcular("percentil", "fred:CPIAUCSL").valor == 100.0
    assert len(ipc.filas) == 12 and ipc.n_resultados == len(refs) - 12 and ipc.filas[-1].valor == ipc.valor


def test_z_score_de_una_serie_constante_no_se_calcula(con_series) -> None:
    con_series(serie("fred:DGS10", pd.bdate_range("2023-01-02", "2024-06-12"), np.full(378, 0.1)))
    s = _calcular("z_score", "fred:DGS10")
    assert not s.calculado and s.valor is None and "bastantes datos" in s.avisos[0]


def test_resta_y_cociente_con_unidades(con_series) -> None:
    t = pd.date_range("2020-01-01", "2024-01-01", freq="QS")
    con_series(serie("fred:GFDEBTN", t, np.full(len(t), 30_000_000.0)), serie("fred:GDP", t, np.full(len(t), 25_000.0)),
               serie("fred:GDPC1", t, np.full(len(t), 20_000.0)), serie("fred:UNRATE", t, np.full(len(t), 4.0)))
    r = _calcular("cociente", "fred:GFDEBTN", id2="fred:GDP")   # millones entre miles de millones
    assert r.valor == pytest.approx(1.2) and r.unidad == "ratio (sin unidad)" and "se ha pasado" in " ".join(r.avisos)
    assert _calcular("resta", "fred:GFDEBTN", id2="fred:GDP").valor == pytest.approx(5_000_000.0)
    mal = _calcular("resta", "fred:GDP", id2="fred:UNRATE")
    assert not mal.calculado and "unidades distintas" in mal.avisos[0] and len(mal.operandos) == 2
    real = _calcular("cociente", "fred:GDP", id2="fred:GDPC1")
    assert real.valor == 1.25 and any("nominales y reales" in a for a in real.avisos)


@pytest.mark.parametrize("ids", [("fred:CPIAUCSL", "fred:INDPRO"), ("fred:INDPRO", "fred:CPIAUCSL")])
def test_avisa_de_los_indices_con_bases_distintas(con_series, ids) -> None:
    t = pd.date_range("2020-01-01", "2024-01-01", freq="MS")
    con_series(*(serie(i, t, np.full(len(t), 100.0)) for i in ids))
    assert any("año base" in a for a in _calcular("cociente", ids[0], id2=ids[1]).avisos)


def test_no_mezcla_divisas(con_series) -> None:
    t = pd.date_range("2020-01-01", "2024-01-01", freq="QS")
    europa = serie("ecbrtd:Q.S0.S.G_GDPM_TO_C.E", t, np.full(len(t), 3e6))
    con_series(europa, serie("fred:GDP", t, np.full(len(t), 25_000.0)))
    s = _calcular("cociente", "ecbrtd:Q.S0.S.G_GDPM_TO_C.E", id2="fred:GDP")
    assert not s.calculado and "divisas distintas" in s.avisos[0]


def test_frecuencias_distintas_media_de_periodos_completos(con_series) -> None:
    dias = pd.bdate_range("2024-01-01", "2024-05-15")
    meses = pd.date_range("2024-01-01", "2024-05-01", freq="MS")
    con_series(serie("fred:DGS10", dias, dias.month.astype(float)), serie("fred:UNRATE", meses, np.zeros(5)))
    s = _calcular("resta", "fred:DGS10", id2="fred:UNRATE")
    assert s.frecuencia == "mensual" and "frecuencias distintas" in " ".join(s.avisos)
    assert [f.valor for f in s.filas] == [1, 2, 3, 4]   # mayo no ha terminado: fuera
    assert s.fecha_publicacion == date(2024, 5, 1)   # la del último día de abril, no la del paro
    inversa = _calcular("resta", "fred:UNRATE", id2="fred:DGS10")
    assert [f.valor for f in inversa.filas] == [-1, -2, -3, -4]


def test_un_mes_sin_acabar_no_cuenta_aunque_la_mensual_ya_haya_salido(con_series) -> None:
    """La mensual puede publicarse antes de fin de mes: la media de la diaria aún sería parcial."""
    dias = pd.bdate_range("2024-01-01", "2024-07-31")
    meses = pd.date_range("2024-01-01", "2024-06-01", freq="MS")
    con_series(serie("fred:DGS10", dias, dias.day.astype(float)), serie("fred:UMCSENT", meses, np.ones(6), retraso=20))
    args = {"id": "fred:DGS10", "operacion": "cociente", "id2": "fred:UMCSENT"}
    antes, despues = (invocar("calcular_serie", args, fecha=f) for f in (date(2024, 6, 28), date(2024, 7, 2)))   # el 28 falta ese día
    assert antes.fecha_referencia == date(2024, 5, 1) and despues.fecha_referencia == date(2024, 6, 1)
    junio = dias[(dias >= "2024-06-01") & (dias <= "2024-06-30")]
    assert despues.valor == pytest.approx(junio.day.to_numpy().mean(), rel=1e-5)


def test_agregar_exige_todos_los_meses() -> None:
    meses = _datos(pd.date_range("2023-01-01", periods=8, freq="MS"), range(8)).drop(index=4)
    t = pd.Series(pd.date_range("2023-01-01", periods=3, freq="QS"))
    out = mc.agregar(meses, "mensual", t, "trimestral", F)
    assert out["valor"].tolist() == [1.0]   # al segundo trimestre le falta mayo y el tercero no ha acabado


def test_calcular_sin_dato_no_distingue_futura_de_desconocida(base) -> None:
    futura = invocar("calcular_serie", {"id": "fred:NFCI", "operacion": "z_score"}, fecha=ANTIGUA)
    nada = invocar("calcular_serie", {"id": "zz:NADA", "operacion": "z_score"}, fecha=ANTIGUA)
    assert not futura.calculado
    assert futura.model_dump_json().replace("fred:NFCI", "X") == nada.model_dump_json().replace("zz:NADA", "X")


# --- comparar_episodios ------------------------------------------------------------------------------
def test_como_se_veia_usa_la_edicion_de_cada_mes() -> None:
    filas = pd.concat([
        serie("fred:UNRATE", ["2023-01-01", "2023-02-01"], [5, 6], vintage="fecha", publicadas=["2023-02-03", "2023-03-10"]),
        serie("fred:UNRATE", ["2023-01-01", "2023-02-01"], [50, 60], vintage="fecha", publicadas=["2023-06-01"] * 2)])
    cortes = [pd.Timestamp(d) for d in ("2023-01-31", "2023-02-28", "2023-03-31", "2023-06-30", "2024-06-30")]
    out = mc.como_se_veia(filas, cortes, "nivel", "mensual")
    assert np.isnan(out[0]) and out[1:4].tolist() == [5, 6, 60] and np.isnan(out[4])   # sin publicar; viejo


def test_como_se_veia_interanual_y_dato_retirado() -> None:
    filas = pd.concat([
        serie("fred:CPIAUCSL", ["2022-01-01", "2023-01-01"], [100, 110], vintage="fecha", publicadas=["2022-02-10", "2023-02-10"]),
        serie("fred:CPIAUCSL", ["2022-01-01"], [50], vintage="fecha", publicadas=["2023-03-10"]),
        serie("fred:CPIAUCSL", ["2023-01-01"], [np.nan], vintage="fecha", publicadas=["2023-04-10"]).assign(nota="retirado")])
    cortes = [pd.Timestamp(d) for d in ("2022-02-28", "2023-02-28", "2023-03-31", "2023-04-30")]
    out = mc.como_se_veia(filas, cortes, "interanual", "mensual")
    assert np.isnan(out[0]) and out[1:3] == pytest.approx([10.0, 120.0]) and np.isnan(out[3])


def test_episodios_separados_y_ordenados(base) -> None:
    s = invocar("comparar_episodios", {"n": 4}, fecha=F)
    assert s.encontrado and len(s.actual) == len(mc.EPISODIOS) and len(s.episodios) == 4
    fechas = [e.fecha for e in s.episodios]
    assert max(fechas) <= date(2023, 6, 14) and [e.distancia for e in s.episodios] == sorted(e.distancia for e in s.episodios)
    meses = sorted(f.year * 12 + f.month for f in fechas)
    assert min(np.diff(meses)) >= mc.MESES_SEPARACION
    assert all(set(e.valores) == {v.clave for v in mc.EPISODIOS} and e.despues is None for e in s.episodios)
    assert any("no es una predicción" in a for a in s.avisos)
    assert "sin dividendos" in next(v.nombre for v in s.actual if v.clave == "bolsa")
    con = invocar("comparar_episodios", {"incluir_despues": True}, fecha=F)
    assert any("sin dividendos" in a for a in con.avisos)


def test_episodios_encuentra_un_mes_calcado(monkeypatch, base) -> None:
    tabla, bolsa, publicadas = mc.fotos(F)
    copia = tabla.copy()
    copia.loc["2015-06-30"] = copia.iloc[-1]
    monkeypatch.setattr(mc, "fotos", lambda f: (copia, bolsa, publicadas))
    s = invocar("comparar_episodios", {"n": 1}, fecha=F)
    assert s.episodios[0].fecha == date(2015, 6, 30) and s.episodios[0].distancia == 0.0
    assert {v.clave: v.valor for v in s.actual} == s.episodios[0].valores


def test_despues_solo_tramos_terminados() -> None:
    refs = pd.bdate_range("2023-01-02", "2024-06-13")
    bolsa = serie("yf:^GSPC", refs, np.where(refs > "2023-06-30", 110.0, 100.0))
    d = mc._despues(bolsa, pd.Timestamp("2023-06-30"), F)
    assert d.sp500_3m_pct == pytest.approx(10.0) and d.sp500_12m_pct is None   # los 12 meses acaban el 30 de junio


def test_episodios_necesita_historia(monkeypatch, base) -> None:
    s = invocar("comparar_episodios", {}, fecha=date(2016, 6, 1))
    assert not s.encontrado and s.episodios == [] and "menos de 120 meses" in s.avisos[0]


# --- Corpus real ---------------------------------------------------------------------------------------
_BASE = (Path(rutas.env("INGESTA_CORPUS_DIR", str(rutas.ROOT / "corpus"))) / "mercados_series" / "series"
         / "base_curada.parquet")
sin_base = pytest.mark.skipif(not _BASE.is_file(), reason=f"sin base curada en {_BASE}")
CONOCIDAS = [date(2008, 10, 6), date(2020, 3, 16), date(2022, 6, 15)]


def _original(id: str, fecha: date) -> pd.Series:
    """El dato original leído directo del parquet: última edición publicada hasta ``fecha`` de cada periodo."""
    import pyarrow.parquet as pq

    d = pq.read_table(_BASE, columns=["fecha_referencia", "fecha_publicacion", "vintage", "valor"],
                      filters=[("serie", "==", id), ("fecha_publicacion", "<=", pd.Timestamp(fecha).to_datetime64())]).to_pandas()
    d = d.sort_values(["fecha_publicacion", "vintage"]).drop_duplicates("fecha_referencia", keep="last")
    return d.set_index("fecha_referencia")["valor"].sort_index().dropna()


@pytest.mark.datos
@sin_base
@pytest.mark.parametrize("fecha", CONOCIDAS, ids=str)
def test_datos_panel_curva_y_volatilidad_contra_el_original(fecha: date) -> None:
    panel = {i.id: i for i in invocar("get_panel_macro", {"zona": "US"}, fecha=fecha).indicadores}
    ipc, paro = _original("fred:CPIAUCSL", fecha), _original("fred:UNRATE", fecha)
    assert panel["fred:CPIAUCSL"].valor == pytest.approx(100 * (ipc.iloc[-1] / ipc.iloc[-13] - 1), rel=1e-5)
    assert (panel["fred:UNRATE"].valor, panel["fred:UNRATE"].valor_hace_un_anio) == (paro.iloc[-1], paro.iloc[-13])
    d10, d2 = _original("fred:DGS10", fecha), _original("fred:DGS2", fecha)
    pendiente = 100 * (d10 - d2).dropna()
    p = next(x for x in invocar("get_curva_tipos", {}, fecha=fecha).pendientes if x.nombre == "10a-2a")
    assert p.valor_pb == pytest.approx(pendiente.iloc[-1], abs=0.05) and p.invertida == (pendiente.iloc[-1] < -1e-9)
    vix = _original("fred:VIXCLS", fecha)
    v = next(x for x in invocar("get_volatilidad", {}, fecha=fecha).indicadores if x.id == "fred:VIXCLS")
    assert v.valor == vix.iloc[-1] and v.percentil_historico == pytest.approx(100 * (vix <= vix.iloc[-1]).mean(), rel=1e-3)


@pytest.mark.datos
@sin_base
@pytest.mark.parametrize("fecha", CONOCIDAS, ids=str)
def test_datos_credito_divisas_y_calculo_contra_el_original(fecha: date) -> None:
    baa = _original("deriv:DBAA-DAAA", fecha)
    c = next(x for x in invocar("get_condiciones_financieras", {}, fecha=fecha).indicadores if x.id == "deriv:DBAA-DAAA")
    assert c.valor == pytest.approx(baa.iloc[-1], rel=1e-5)
    usd, jpy = _original("ecb:EXR.D.USD.EUR", fecha), _original("ecb:EXR.D.JPY.EUR", fecha)
    assert invocar("get_divisas", {"base": "EUR"}, fecha=fecha).valor == pytest.approx(usd.iloc[-1], rel=1e-5)
    assert invocar("get_divisas", {"base": "USD", "cotizada": "JPY"}, fecha=fecha).valor == pytest.approx(
        (jpy / usd).dropna().iloc[-1], rel=1e-5)
    corto = _original("fred:DGS10", fecha)
    z = invocar("calcular_serie", {"id": "fred:DGS10", "operacion": "z_score", "ventana": 250}, fecha=fecha)
    v = corto.tail(250)
    assert z.valor == pytest.approx((v.iloc[-1] - v.mean()) / v.std(), rel=1e-4)


@pytest.mark.datos
@sin_base
@pytest.mark.parametrize("fecha", CONOCIDAS, ids=str)
def test_datos_revisiones_y_episodios_contra_el_original(fecha: date) -> None:
    r = invocar("get_revisiones", {"id": "fred:PAYEMS", "max_ediciones": 120}, fecha=fecha)
    assert r.ultima.valor == _original("fred:PAYEMS", fecha)[pd.Timestamp(r.periodo)]
    for e in r.ediciones:
        assert _original("fred:PAYEMS", e.fecha_publicacion)[pd.Timestamp(r.periodo)] == e.valor
    s = invocar("comparar_episodios", {"n": 3}, fecha=fecha)
    assert s.encontrado and all(e.fecha < fecha for e in s.episodios)
    for e in s.episodios:   # lo que se veía entonces, no lo revisado después
        assert e.valores["paro"] == _original("fred:UNRATE", e.fecha).iloc[-1]
        ipc = _original("fred:CPIAUCSL", e.fecha)
        assert e.valores["inflacion"] == pytest.approx(100 * (ipc.iloc[-1] / ipc.iloc[-13] - 1), rel=1e-3)


@pytest.mark.datos
@sin_base
@pytest.mark.parametrize("fecha", [date(2003, 5, 1), *CONOCIDAS, date(2026, 11, 13)], ids=str)
def test_datos_todas_las_zonas_caben_y_no_ven_el_futuro(fecha: date) -> None:
    llamadas = [("get_panel_macro", {"zona": z}) for z in hm.PANEL] + [("get_curva_tipos", {"zona": z}) for z in hm.CURVAS]
    for tool, args in [*llamadas, *LLAMADAS]:
        s = invocar(tool, args, fecha=fecha)
        assert not isinstance(s, SalidaError) and len(s.model_dump_json()) <= hs.TOPE_CARACTERES, (tool, args)
        assert all(c.fecha_publicacion is None or c.fecha_publicacion <= fecha for c in s.citas), (tool, args)
