"""Cambio del corpus de una pasada por el de siempre, con carpetas de juguete."""
from __future__ import annotations

import json
import os
import shutil

import pandas as pd
import pytest

from ingesta.mercados_series import cambiar_corpus as cc


def _f(p, texto, dia="2026-12-20"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto, encoding="utf-8")
    t = pd.Timestamp(dia).timestamp()
    os.utime(p, (t, t))


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    actual, nuevo = tmp_path / "corpus", tmp_path / "corpus_pasada"
    for raiz, corte, dia in ((actual, "2026-11-13", "2026-12-20"), (nuevo, "2026-12-24", "2026-12-28")):
        _f(raiz / "mercados_series/series/curada_manifiesto.json", json.dumps({"corte_g2": corte}), dia)
        for p in cc.PIEZAS:
            _f(raiz / p / "dato.txt", f"{p} {corte}", dia)
            _f(raiz / p / "igual.txt", "igual")
        _f(raiz / "datos_agentes/a.txt", f"agentes {corte}")
    _f(actual / "noticias_alt/n.txt", "otro tema")
    monkeypatch.setattr(cc.corte_mod, "corte_config", lambda *_a: pd.Timestamp("2026-12-24"))
    return actual, nuevo


def _foto(*raices):
    return {str(p): p.read_text(encoding="utf-8") for r in raices for p in sorted(r.rglob("*")) if p.is_file()}


def _cambiar(actual, nuevo, verde=True, **kw):
    dicho = []
    codigo = cc.cambiar(actual, nuevo, verde=lambda *_a: verde, registro=dicho.append, **kw)
    return codigo, "\n".join(map(str, dicho))


def test_el_simulacro_no_toca_nada(corpus):
    actual, nuevo = corpus
    antes = _foto(actual.parent)
    codigo, dicho = _cambiar(actual, nuevo)
    assert codigo == 0 and "Simulacro" in dicho and "noticias_alt" in dicho and _foto(actual.parent) == antes


def test_cambia_conserva_lo_anterior_y_lo_de_los_demas(corpus):
    actual, nuevo = corpus
    antes = _foto(actual.parent)
    assert _cambiar(actual, nuevo, ejecutar=True)[0] == 0
    anterior = actual.with_name("corpus_anterior_2026-11-13")
    for p in cc.PIEZAS:
        assert (actual / p / "dato.txt").read_text(encoding="utf-8") == f"{p} 2026-12-24"
        assert (anterior / p / "dato.txt").read_text(encoding="utf-8") == f"{p} 2026-11-13"
    assert (actual / "datos_agentes/a.txt").read_text(encoding="utf-8") == "agentes 2026-11-13"          # no el de la copia
    assert (actual / "noticias_alt/n.txt").exists() and (nuevo / "datos_agentes/a.txt").exists()
    # terminado, y se puede volver atrás
    assert cc._leer_diario(actual)["estado"] == "terminado"
    assert _cambiar(actual, None, deshacer=True)[0] == 0 and anterior.exists()                         # simulacro
    assert _cambiar(actual, None, deshacer=True, ejecutar=True)[0] == 0
    assert _foto(actual.parent) == antes and not anterior.exists()


@pytest.mark.parametrize("corte_en", range(6))
@pytest.mark.parametrize("salida", ["terminar", "deshacer"])
def test_cortado_en_cualquier_punto_se_termina_o_se_deshace(corpus, tmp_path_factory, monkeypatch, corte_en, salida):
    """Como si se fuera la luz tras ``corte_en`` de los 6 cambios de nombre: sin tiempo de deshacer nada."""
    actual, nuevo = corpus
    antes = _foto(actual.parent)
    referencia = tmp_path_factory.mktemp("ref") / "x"
    shutil.copytree(actual.parent, referencia)
    assert _cambiar(referencia / "corpus", referencia / "corpus_pasada", ejecutar=True)[0] == 0
    bien = {k.replace(str(referencia), ""): v for k, v in _foto(referencia).items() if cc.DIARIO not in k}

    class Apagon(BaseException):
        pass
    mover, hechos = cc._mover, []

    def corta(a, b):
        if len(hechos) == corte_en:
            raise Apagon
        hechos.append(a)
        mover(a, b)
    monkeypatch.setattr(cc, "_mover", corta)
    with pytest.raises(Apagon):
        _cambiar(actual, nuevo, ejecutar=True)
    monkeypatch.setattr(cc, "_mover", mover)
    with pytest.raises(cc.ErrorCambio, match="a medias"):
        _cambiar(actual, actual.parent, ejecutar=True)                                    # con otra carpeta, no
    if salida == "terminar":
        assert _cambiar(actual, nuevo)[0] == 0                                            # el simulacro no termina nada
        assert _cambiar(actual, nuevo, ejecutar=True)[0] == 0
        assert {k.replace(str(actual.parent), ""): v for k, v in _foto(actual.parent).items() if cc.DIARIO not in k} == bien
    else:
        assert _cambiar(actual, None, deshacer=True, ejecutar=True)[0] == 0
        assert _foto(actual.parent) == antes


def test_un_fichero_abierto_lo_deja_como_estaba(corpus, monkeypatch):
    actual, nuevo = corpus
    antes = _foto(actual.parent)
    mover = cc._mover

    def falla(a, b):
        if a == actual / "sp500_master" and "anterior" in str(b):
            raise cc.ErrorCambio("otro programa")
        mover(a, b)
    monkeypatch.setattr(cc, "_mover", falla)
    with pytest.raises(cc.ErrorCambio):
        _cambiar(actual, nuevo, ejecutar=True)
    assert _foto(actual.parent) == antes


def test_no_cambia_si_se_perderia_algo_o_no_esta_en_verde(corpus, monkeypatch):
    actual, nuevo = corpus
    antes = _foto(actual.parent)

    def para(texto, **kw):
        codigo, dicho = _cambiar(actual, nuevo, ejecutar=True, **kw)
        assert codigo == 1 and texto in dicho
    para("verde", verde=False)
    monkeypatch.setattr(cc.corte_mod, "corte_config", lambda *_a: pd.Timestamp("2026-11-13"))
    para("config/corte.yaml")
    monkeypatch.setattr(cc.corte_mod, "corte_config", lambda *_a: pd.Timestamp("2026-12-24"))
    assert _foto(actual.parent) == antes

    _f(actual / "mercados_series/crudo/nuevo.json", "solo aquí")
    para("crudo/nuevo.json: no está en la nueva")
    (actual / "mercados_series/crudo/nuevo.json").unlink()
    _f(actual / "sp500_master/igual.txt", "retocado", "2026-12-27")
    para("sp500_master/igual.txt: ha cambiado después")
    assert _cambiar(actual, nuevo, ejecutar=True, dejar_en_la_anterior=True)[0] == 0
    assert (actual.with_name("corpus_anterior_2026-11-13") / "sp500_master/igual.txt").read_text(encoding="utf-8") == "retocado"


def test_pasada_sin_alguna_carpeta(corpus):
    actual, nuevo = corpus
    shutil.rmtree(nuevo / "sp500_master")
    codigo, dicho = _cambiar(actual, nuevo, ejecutar=True)
    assert codigo == 1 and "faltan ['sp500_master']" in dicho


# --- Revisión de la PR 26 ---------------------------------------------------------------------------------------
def test_el_verde_es_el_de_la_pasada_aunque_el_env_apunte_al_corpus_de_siempre(corpus, tmp_path, monkeypatch):
    from ingesta.comun import rutas
    from ingesta.mercados_series import refrescar
    actual, nuevo = corpus
    _f(tmp_path / ".env", f"INGESTA_CORPUS_DIR={actual}\n")
    monkeypatch.setattr(rutas, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(refrescar, "version_codigo", lambda *_a, **_k: {"huella": "h"})

    def pasada(raiz, codigo):
        logs = raiz / "mercados_series" / "logs"
        _f(logs / refrescar.CARPETA_LOGS / "20261224_plan.json", '["examen", "pruebas"]')
        _f(logs / refrescar.FICHERO_ESTADO, "corte,paso,inicio,codigo,huella\n20261224,examen,2026-12-28T10:00:00+00:00,0,h\n"
           f"20261224,pruebas,2026-12-28T11:00:00+00:00,{codigo},h\n")
    pasada(actual, 0)
    pasada(nuevo, 1)
    assert not cc.en_verde(nuevo, "2026-12-24")
    pasada(actual, 1)
    pasada(nuevo, 0)
    assert cc.en_verde(nuevo, "2026-12-24")


@pytest.mark.parametrize("borradas", [cc.PIEZAS, cc.PIEZAS[1:2]])
@pytest.mark.parametrize("otra_pasada", [False, True])
def test_no_deshace_si_falta_la_version_anterior(corpus, borradas, otra_pasada):
    actual, nuevo = corpus
    assert _cambiar(actual, nuevo, ejecutar=True)[0] == 0
    for p in borradas:
        shutil.rmtree(actual.with_name("corpus_anterior_2026-11-13") / p)
        if otra_pasada:
            _f(nuevo / p / "dato.txt", "otra pasada")
    antes = _foto(actual.parent)
    for ejecutar in (False, True):
        with pytest.raises(cc.ErrorCambio, match="no se mueve nada"):
            _cambiar(actual, None, deshacer=True, ejecutar=ejecutar)
    assert _foto(actual.parent) == antes


def test_no_deshace_si_la_carpeta_de_la_pasada_tiene_otra(corpus):
    actual, nuevo = corpus
    assert _cambiar(actual, nuevo, ejecutar=True)[0] == 0
    _f(nuevo / "revision_mercados/dato.txt", "otra pasada")
    antes = _foto(actual.parent)
    with pytest.raises(cc.ErrorCambio, match="otra pasada"):
        _cambiar(actual, None, deshacer=True, ejecutar=True)
    assert _foto(actual.parent) == antes and cc._leer_diario(actual)["estado"] == "terminado"
    shutil.rmtree(nuevo / "revision_mercados")
    assert _cambiar(actual, None, deshacer=True, ejecutar=True)[0] == 0


@pytest.mark.parametrize("corte_en", [1, 3])
def test_con_rutas_relativas_se_reanuda_desde_otra_carpeta(corpus, tmp_path, monkeypatch, corte_en):
    actual, nuevo = corpus
    monkeypatch.setattr(cc, "en_verde", lambda *_a: True)
    monkeypatch.setitem(cc.cambiar.__kwdefaults__, "verde", lambda *_a: True)

    class Apagon(BaseException):
        pass
    mover, hechos = cc._mover, []

    def corta(a, b):
        if len(hechos) == corte_en:
            raise Apagon
        hechos.append(a)
        mover(a, b)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cc, "_mover", corta)
    with pytest.raises(Apagon):
        cc.main(["--actual", "corpus", "--nuevo", "corpus_pasada", "--ejecutar"])
    monkeypatch.setattr(cc, "_mover", mover)
    (tmp_path / "otra").mkdir()
    monkeypatch.chdir(tmp_path / "otra")
    assert cc.main(["--actual", str(actual), "--ejecutar"]) == 0
    for p in cc.PIEZAS:
        assert (actual / p / "dato.txt").read_text(encoding="utf-8") == f"{p} 2026-12-24"
        assert (actual.with_name("corpus_anterior_2026-11-13") / p / "dato.txt").exists()


@pytest.mark.parametrize("deshacer", [False, True])
def test_una_carpeta_que_no_esta_en_ningun_sitio_para_sin_mover_nada(corpus, monkeypatch, deshacer):
    actual, nuevo = corpus
    monkeypatch.setattr(cc, "_avanzar", lambda *_a: None)                          # apuntado, y nada movido todavía
    assert _cambiar(actual, nuevo, ejecutar=True)[0] == 0
    monkeypatch.undo()
    for raiz in (actual, nuevo):
        shutil.rmtree(raiz / "sp500_master")
    antes = _foto(actual.parent)
    with pytest.raises(cc.ErrorCambio, match="sp500_master"):
        _cambiar(actual, None if deshacer else nuevo, deshacer=deshacer, ejecutar=True)
    assert _foto(actual.parent) == antes
