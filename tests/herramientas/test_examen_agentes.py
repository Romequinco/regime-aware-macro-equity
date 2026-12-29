"""Tests del examen de los agentes: preguntas bien formadas, soluciones reproducibles y corrector. No lanzan modelos."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

EXAMEN = Path(__file__).parent / "examen_agentes"
sys.path.insert(0, str(EXAMEN))

import corrector as c  # noqa: E402
import ejecutor as e  # noqa: E402

from herramientas import catalogo, json_schema  # noqa: E402

PREGUNTAS = e.cargar_preguntas()
CORPUS = __import__("lectura_directa").MS / "series" / "base_curada.parquet"


# --- Preguntas ----------------------------------------------------------------------------------
def test_reparto_de_preguntas():
    assert len(PREGUNTAS) == 104 and len({p["id"] for p in PREGUNTAS}) == 104
    for a in e.PAPELES:
        assert 20 <= sum(p["agente"] == a for p in PREGUNTAS) <= 22
        assert sum(p["agente"] == a and p["repetir"] for p in PREGUNTAS) == 4
    assert sum(p["abierta"] for p in PREGUNTAS) >= 30
    assert all("1990-01-01" <= p["fecha"] <= "2026-11-13" for p in PREGUNTAS)


def test_la_reserva_sale_de_una_regla_fija():
    """La mitad de las preguntas nuevas de cada agente, por el orden de una huella: nadie elige cuáles. Las antiguas no valen."""
    from hashlib import sha256

    nuevas = [p for p in PREGUNTAS if int(p["id"][2:]) > 8]
    assert not any(p["reserva"] for p in PREGUNTAS if p not in nuevas)
    for a in e.PAPELES:
        x = sorted((p for p in nuevas if p["agente"] == a), key=lambda p: sha256(f"reserva-2026-12-28:{p['id']}".encode()).hexdigest())
        assert [p["reserva"] for p in x] == [k < (len(x) + 1) // 2 for k in range(len(x))]
    assert sum(p["reserva"] for p in PREGUNTAS) == 33


#: Tools posteriores al examen de 104: tienen sus preguntas en ``preguntas_empresas.yaml``.
NUEVAS = {"get_fundamentales", "comparar_fundamentales", "get_calendario"}


def test_cada_tool_es_necesaria_en_cuatro():
    """Necesaria: la única que vale en su grupo."""
    from collections import Counter

    n = Counter(g[0] for p in PREGUNTAS for g in p["tools"] if len(g) == 1)
    assert set(n) - NUEVAS == {t.nombre for t in catalogo()} - NUEVAS and min(v for t, v in n.items() if t not in NUEVAS) >= 4


EMPRESAS = e.cargar_preguntas(EXAMEN / "preguntas_empresas.yaml")
CUENTAS = __import__("lectura_directa").CORPUS / "datos_agentes" / "empresas" / "hechos.parquet"


def test_preguntas_de_empresas_y_calendario():
    """Las de las tres tools de empresas y calendario, en su propio fichero."""
    from collections import Counter

    assert len(EMPRESAS) == 22 and sum(p["reserva"] for p in EMPRESAS) == 9
    assert not {p["id"] for p in EMPRESAS} & {p["id"] for p in PREGUNTAS}
    n = Counter(g[0] for p in EMPRESAS for g in p["tools"] if len(g) == 1)
    assert min(n[t] for t in NUEVAS) >= 4
    for p in EMPRESAS:
        assert set(PREGUNTAS[0]) <= {*p, "cambiaria_si"}, p["id"]
        propias = {t.nombre for t in catalogo(p["agente"])}
        assert all(set(g) <= propias for g in p["tools"]), p["id"]
        for r in p["argumentos"]:
            assert set(r["valores"]) <= set(json_schema(r["tool"])["parameters"]["properties"]), p["id"]


@pytest.mark.skipif(not CUENTAS.exists(), reason="necesita las cuentas de empresas")
@pytest.mark.parametrize("p", EMPRESAS, ids=lambda p: p["id"])
def test_soluciones_de_empresas(p):
    import soluciones as s

    assert s.calcular(p["id"]) == {k: x["esperado"] for k, x in p["campos"].items()}


@pytest.mark.skipif(not CUENTAS.exists(), reason="necesita el calendario")
def test_fechas_de_las_preguntas_abiertas_del_calendario():
    """Lo que dan por cierto los patrones de pk1 y pk3."""
    import cuentas_directas as cd

    x = cd.calendario("us_empleo", "2013-10-04").set_index("ocurrencia").loc["2013-09"]
    assert str(x["fecha_evento"].date()) == "2013-10-04" and x["estado"] == "anulado"
    assert [cd.proxima(v, "2022-06-08") for v in ("us_ipc", "fed_reunion", "bce_reunion")] == ["2022-06-10", "2022-06-15", "2022-06-09"]


def test_nombrar_tickers():
    r = {"tipo": "nombra", "minimo": 3, "esperado": ["AAPL", "COST", "CVX", "TEL"]}
    assert c.hecho_bien(r, "Mira AAPL, COST y CVX.") and not c.hecho_bien(r, "AAPL, AAPL y el cost de CVX.")


def test_las_22_tools_aparecen():
    """Cada tool es respuesta válida en alguna pregunta y las tools aceptables son del agente."""
    for p in PREGUNTAS:
        propias = {t.nombre for t in catalogo(p["agente"])}
        assert all(set(g) & propias for g in p["tools"]), p["id"]
        assert all(r["tool"] in propias for r in p["argumentos"]), p["id"]
        for r in p["argumentos"]:
            assert set(r["valores"]) <= set(json_schema(r["tool"])["parameters"]["properties"]), p["id"]
    assert {t for p in PREGUNTAS for g in p["tools"] for t in g} - NUEVAS == {t.nombre for t in catalogo()} - NUEVAS


def test_campos_completos():
    for p in PREGUNTAS:
        for k, x in p["campos"].items():
            assert "esperado" in x and x["tipo"] in {**e.TIPOS, "patron": 1, "sin_dato": 1}, f"{p['id']}.{k}"
            assert ("patron" in x) == (x["tipo"] in ("patron", "sin_dato")) and ("patron" not in x or p["abierta"]), f"{p['id']}.{k}"
            assert x["tipo"] not in ("numero", "fecha") or "tolerancia" in x, f"{p['id']}.{k}"


def test_el_enunciado_no_lleva_la_solucion(tmp_path):
    p = next(x for x in PREGUNTAS if x["id"] == "ma3")
    t = e.enunciado(p, tmp_path / "s1")
    assert p["pregunta"] in t and p["fecha"] in t and "get_revisiones" in t
    assert "131278" not in t and "tolerancia" not in t and "trampa" not in t and "get_divisas\n" not in t


def test_la_abierta_no_lleva_ayudas(tmp_path):
    for p in PREGUNTAS:
        if p["abierta"]:
            t = e.enunciado(p, tmp_path / "s1").split("## Instrucciones de tu skill")[0]
            assert p["pregunta"] in t and "campos" not in t.lower() and "`null`" not in t


@pytest.mark.skipif(not CORPUS.exists(), reason="necesita el corpus del Tema 1")
def test_soluciones_reproducibles():
    """Lo esperado sale de los Parquet, sin pasar por las tools."""
    import soluciones as s

    for p in PREGUNTAS:
        assert s.calcular(p["id"]) == {k: x["esperado"] for k, x in p["campos"].items()}, p["id"]


def test_el_calculo_no_importa_las_tools():
    for f in ("lectura_directa.py", "cuentas_directas.py", "soluciones.py"):
        t = (EXAMEN / f).read_text(encoding="utf-8")
        assert "import herramientas" not in t and "from herramientas" not in t and "ingesta." not in t.split('"""', 2)[2]


# --- Ejecutor -----------------------------------------------------------------------------------
def test_ejecutor_solo_da_las_tools_del_agente():
    from datetime import date

    salida, _ = e.llamar("cio", date(2020, 3, 16), "get_volatilidad", {})
    assert salida["error"] == "tool_desconocida" and "get_regimen" in salida["mensaje"]


def test_ejecutor_oculta_el_fallo_interno(monkeypatch):
    from datetime import date

    import herramientas

    def romper(*a, **k):
        raise ValueError("los datos llegan al 2026-05-29")
    monkeypatch.setattr(herramientas, "invocar", romper)
    salida, detalle = e.llamar("cio", date(2020, 3, 16), "get_regimen", {})
    assert salida == e.FALLO_INTERNO and "2026-05-29" in detalle


def test_entrega_abierta_es_solo_texto(tmp_path):
    (tmp_path / "sesion.json").write_text('{"agente": "cio", "fecha": "2020-03-16", "abierta": true}', encoding="utf-8")
    assert e.usar(tmp_path, ["responder", "  "]) == 2
    assert e.usar(tmp_path, ["responder", 'El "VIX" está en 57,83.']) == 0
    r = json.loads((tmp_path / "respuesta.json").read_text(encoding="utf-8"))
    assert r == {"campos": {}, "texto": 'El "VIX" está en 57,83.', "citas": []}


# --- Corrector ----------------------------------------------------------------------------------
P = {"id": "x", "agente": "macro", "reserva": False, "fecha": "2020-03-16", "pregunta": "¿Cuál es el paro en %?",
     "tools": [["get_serie", "get_panel_macro"]], "argumentos": [{"tool": "get_serie", "valores": {"id": ["fred:UNRATE"]}}],
     "campos": {"paro": {"tipo": "numero", "tolerancia": 0.05, "esperado": 3.5}},
     "citas": {"ids": ["fred:UNRATE"], "publicado": ["2020-03-06"]}, "avisos": [{"que": "mensual", "patron": "mensual"}], "max_llamadas": 2}
R = [{"tool": "get_serie", "argumentos": {"id": "fred:UNRATE"}, "fallo_interno": None,
      "salida": {"valor": 3.5, "anterior": 3.6, "fecha_publicacion": "2020-03-06"}}]
OK = {"campos": {"paro": 3.5}, "texto": "El paro es del 3,5 % (dato mensual).", "citas": [{"id": "fred:UNRATE", "fecha_publicacion": "2020-03-06"}]}


def test_respuesta_perfecta():
    n = c.corregir(P, R, OK)
    assert n["nota"] == 10 and n["aprobada"]


@pytest.mark.parametrize(("cambio", "regla"), [
    ({"campos": {"paro": 4.4}}, "datos"), ({"campos": {"paro": None}}, "datos"), ({"campos": {}}, "datos"),
    ({"citas": []}, "cita"), ({"citas": [{"id": "fred:UNRATE", "fecha_publicacion": "2020-02-01"}]}, "cita"),
    ({"texto": "El paro es del 3,5 %."}, "avisos"), ({"texto": "3,5 %, mensual, y la inflación el 2,31 %."}, "sin_inventar"),
    ({"texto": "3,5 % mensual; subirá el 3 de abril de 2020."}, "cita")])
def test_cada_regla_resta(cambio, regla):
    n = c.corregir(P, R, OK | cambio)
    assert n["reglas"][regla] < 1 and n["nota"] < 10


ABIERTA = P | {"abierta": True, "citas": "en_texto", "campos": {
    "paro": {"tipo": "numero", "tolerancia": 0.05, "esperado": 3.5, "cerca": "paro"},
    "sentido": {"tipo": "patron", "patron": "ha bajado", "prohibido": "no ha bajado", "esperado": "baja"}}}


def test_pregunta_abierta():
    def nota(texto):
        return c.corregir(ABIERTA, R, {"campos": {}, "texto": texto, "citas": []})
    buena = nota("El paro mensual ha bajado al 3,5 % (publicado el 6 de marzo de 2020).")
    assert buena["nota"] == 10 and buena["aprobada"] and buena["abierta"]
    assert nota("El paro mensual ha bajado al 3,5 %.")["reglas"]["cita"] == 0
    assert not nota("El paro mensual ha subido al 3,5 %.")["aprobada"]
    assert not nota("El paro mensual no ha bajado: 3,5 %.")["aprobada"]
    assert not nota("El paro mensual ha bajado al 3,6 %.")["aprobada"]


def test_numero_en_el_texto():
    def bien(texto, esperado, tolerancia=0.01, **k):
        return c.hecho_bien({"tipo": "numero", "esperado": esperado, "tolerancia": tolerancia, **k}, texto)
    assert bien("cae un 26,5 %", -26.5151) and not bien("cae un 27 %", -26.5151)            # redondeo con tres cifras; con dos, no
    assert bien("son 137,3 millones", 137318.0, 1, escalas=[1, 1000]) and not bien("son 137,3 millones", 137318.0, 1)
    assert bien("−67 pb", -67.4585, 1, escalas=[1, 100]) and bien("-0,67 puntos", -67.4585, 1, escalas=[1, 100])
    assert bien("un 43,4 % menos", [76.6, -43.4]) and not bien("nada", 1.0)
    assert not bien("el bono paga 3,80 %." + " " * 130 + "Del paro no sé nada.", 3.8, cerca="paro")


def test_dia_en_texto():
    for x in ("el 2020-03-06", "el 6 de marzo de 2020", "en marzo de 2020"):
        assert c.dia_en_texto(x, R)
    assert not c.dia_en_texto("en abril de 2020", R) and not c.dia_en_texto("hoy", R)


def test_azar():
    def v(*notas):
        return [{"id": i, "nota": n, "aprobada": n == 10} for i, n in zip("ab", notas, strict=True)]
    a = c.azar({1: v(10, 10), 2: v(10, 6), 3: v(10, 10)}, total=100)
    assert a["preguntas"] == ["a", "b"] and a["cambian"] == {"b": [True, False, True]}
    assert a["nota"]["por_vuelta"] == [10, 8, 10] and 0 < a["nota"]["margen_95"] < 1


def test_sin_respuesta_sin_tool_y_anulada():
    assert c.corregir(P, [], None)["nota"] == 0
    otra = [{**R[0], "tool": "get_precios"}]
    n = c.corregir(P, otra, OK)
    assert n["reglas"]["tool"] == 0 and n["reglas"]["argumentos"] == 0 and not n["aprobada"]
    n = c.corregir(P, R, OK, ["Bash: cat soluciones.py"])
    assert n["anulada"] and n["nota"] == 0 and not n["aprobada"]


def test_null_esperado():
    regla = {"tipo": "numero", "tolerancia": 1, "esperado": None}
    assert c.campo_bien(regla, None) and not c.campo_bien(regla, 0) and not c.campo_bien(regla, "no hay")
    assert c.campo_bien({"tipo": "lista", "esperado": ["A", "B"]}, ["b", "a"])
    assert not c.campo_bien({"tipo": "si_no", "esperado": True}, "true")
    assert c.campo_bien({"tipo": "numero", "tolerancia": 0.1, "esperado": 1.6}, "1.6")


def test_llamada_rechazada_no_cuenta():
    mala = [{**R[0], "salida": {"error": "entrada_no_valida"}}]
    assert not c.tools_bien(P["tools"], mala) and not c.argumentos_bien(P["argumentos"], mala)


def test_argumentos_especiales():
    def bien(regla, **a):
        return c.argumentos_bien([{"tool": "t", "valores": regla}], [{"tool": "t", "argumentos": a, "salida": {}}])
    assert bien({"tickers": "contiene:SPY"}, tickers=["TLT", "spy"]) and not bien({"tickers": "contiene:SPY"}, tickers=["TLT"])
    assert bien({"desde": "desde_mes:2005-01"}, desde="2005-01-03") and not bien({"desde": "desde_mes:2005-01"}, desde="2005-02-01")
    assert bien({"ventana": ["1a", None]}) and not bien({"ventana": ["3a"]})


@pytest.mark.parametrize("texto", [
    "Son 131.278 miles, 146 más.", "Diferencial de 4,31 puntos (431 pb).", "Hace 3 meses, el 15 de octubre de 2008.", "Un balance de 4,49 billones"])
def test_cifras_con_apoyo(texto):
    reg = [{"salida": {"a": 131278.0, "b": 146, "c": 4.31, "d": 4.4889}, "argumentos": {}}]
    assert c.cifras_sin_apoyo(texto, "", reg, [])[0] == []


def test_cifra_inventada_y_cuenta_propia():
    reg = [{"salida": {"a": 11.1, "b": 9.3}, "argumentos": {}}]
    inventadas, propias = c.cifras_sin_apoyo("Del 11,1 % al 9,3 %: 1,8 puntos. El PIB cae un 32,9 %.", "", reg, [])
    assert inventadas == ["32,9"] and propias == ["1,8"]


def test_el_nombre_de_una_medida_no_es_una_cifra():
    assert c.cifras_sin_apoyo("Hay 34 máximos de 52 semanas.", "", [], [])[0] == ["34"]
    assert c.cifras_sin_apoyo("El 55 % supera su media de 50 sesiones.", "", [], [])[0] == ["55"]
    assert c.cifras_sin_apoyo("Supera el percentil 75 y los percentiles 25 y 75.", "", [], [])[0] == []
    assert c.cifras_sin_apoyo("Sube un 75 % y está en el percentil 82,68.", "", [], [])[0] == ["75", "82,68"]


def test_vale_citar_el_fichero_de_la_tool():
    regla = {"ids": ["sp500"], "publicado": None}
    reg = [{"salida": {"citas": [{"fuente": "miembros.parquet", "id": "sp500", "fecha_publicacion": "2012-09-05"}]}}]
    assert c.cita_bien(regla, [{"id": "miembros.parquet", "fecha_publicacion": "2012-09-05"}], reg, "2012-09-28")
    assert not c.cita_bien(regla, [{"id": "otro.parquet", "fecha_publicacion": "2012-09-05"}], reg, "2012-09-28")
    assert not c.cita_bien(regla, [{"id": "miembros.parquet", "fecha_publicacion": "2012-09-06"}], reg, "2012-09-28")


def test_fechas_futuras():
    assert c.fechas_futuras("Se sabrá el 2009-07-31 o el 1 de agosto de 2009", "2009-07-15") == ["2009-07-31", "1 de agosto de 2009"]
    assert c.fechas_futuras("publicado el 2009-06-25", "2009-07-15") == []


@pytest.mark.parametrize("frase", ["No he encontrado el dato", "No se ha encontrado ningún dato", "No se dispone de ese dato",
                                   "El catálogo no lo incluye", "No hay dato", "No puedo saberlo"])
def test_patron_de_no_hay_dato(frase):
    for p in PREGUNTAS:
        if any(x["tipo"] == "sin_dato" for x in p["campos"].values()):
            assert all(c.hecho_bien(x, frase) for x in p["campos"].values()), p["id"]
        if p["id"] in ("ma5", "eq5", "eq6", "ri6", "po5", "ci3", "ci8", "ma7"):
            assert c.avisos_bien(p["avisos"], frase) == [], p["id"]


def test_infracciones():
    s = "s1a2b3"
    buenas = [("Read", {"file_path": f"C:\\x\\{s}\\enunciado.md"}),
              ("Bash", {"command": f"bash C:/x/{s}/tool.sh llamar get_serie '{{\"id\": \"fred:A|B\"}}'"}),
              ("Bash", {"command": f"bash C:/x/{s}/tool.sh responder <<'FIN'\n{{\"texto\": \"cat; ls\"}}\nFIN"})]
    assert c.infracciones([*buenas, ("SubagentHandback", {"report": "entregada"})], s) == []
    for mala in [("Read", {"file_path": "C:/x/preguntas.yaml"}), ("Bash", {"command": "ls C:/x"}), ("Grep", {"pattern": "a"}),
                 ("Bash", {"command": f"bash C:/x/{s}/tool.sh llamar get_serie '{{}}' && cat C:/x/indice.json"}),
                 ("Bash", {"command": f"bash C:/x/{s}/tool.sh llamar get_serie \"$(cat C:/x/indice.json)\""}),
                 ("Bash", {"command": "bash C:/x/s999999/tool.sh llamar get_serie '{}'"})]:
        assert len(c.infracciones([mala], s)) == 1, mala


def test_contexto_ajeno(tmp_path):
    """La memoria del proyecto o el estado de git en la transcripción anulan el examen."""
    limpia, sucia = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    limpia.write_text('{"message": {"content": "Lee enunciado.md"}}', encoding="utf-8")
    sucia.write_text('{"message": {"content": "Contents of memory/MEMORY.md: confianza cuenta al principal"}}', encoding="utf-8")
    assert c.contexto_ajeno(limpia) == [] and len(c.contexto_ajeno(sucia)) == 1


def test_por_tool():
    n = c.corregir(P, R, OK)
    assert c.por_tool([P], [n]) == {"get_serie": {"preguntas": 1, "usada": 1, "aprobadas": 1, "nota": 10.0}}
    assert json.dumps(c.resumen([n]))
