"""Las referencias del examen se renuevan con el corte y se cuenta lo que no pueden juzgar. Sin red ni corpus."""
from __future__ import annotations

import importlib
import io
import os
import sys
import zipfile

import pandas as pd
import pytest

from ingesta.comun.rutas import ROOT

sys.path.insert(0, str(ROOT / "notebooks" / "fase2" / "revision_mercados"))
caducidad, conocidos, motivos, muestra_eeuu, fred_medidas, oficiales_fuentes = (importlib.import_module(f"examen.{m}") for m in (
    "caducidad", "conocidos", "motivos", "muestra_eeuu", "familias.fred_medidas", "familias.oficiales_fuentes"))

T = pd.Timestamp


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("REVISION_CACHE", str(tmp_path))
    yield tmp_path
    caducidad.fijar(None)


def _zip(filas):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", "period_start_date,X,realtime_start_date,realtime_end_date\n" + "".join(",".join(f) + "\n" for f in filas))
    return b.getvalue()


class Alfred:
    """ALFRED de mentira: ``historia`` = ``{vintage: {periodo: valor}}``. Da los periodos de validez reales."""

    def __init__(self, historia):
        self.historia, self.pedidas, self.falla = historia, [], None

    def filas(self, vintages):
        vs, abiertas, out = sorted(self.historia), {}, []
        for v in vs:
            for p, x in self.historia[v].items():
                if p in abiertas and abiertas[p][1] != x:
                    ini, viejo = abiertas.pop(p)
                    out.append((p, viejo, ini, str((T(v) - pd.Timedelta(days=1)).date())))
                abiertas.setdefault(p, (v, x))
        out += [(p, x, ini, "") for p, (ini, x) in abiertas.items()]
        return [f for f in out if any(f[2] <= v and (not f[3] or v <= f[3]) for v in vintages)]

    def __call__(self, url, datos=None, **_k):
        if self.falla:
            raise self.falla
        if datos is None:
            return ('<select id="form_selected_vintage_dates">' + "".join(
                f'<option value="{v}">' for v in sorted(self.historia)) + "</select>").encode()
        vs = [v for k, v in datos if "vintage_dates][]" in k]
        self.pedidas.append(vs)
        return _zip(self.filas(vs))


def _filas(aid):
    d = muestra_eeuu._csv_formulario(aid, muestra_eeuu.TIPO_TIEMPO_REAL)
    return sorted(map(tuple, d.to_numpy()))


@pytest.fixture
def alfred(cache, monkeypatch):
    a = Alfred({"2026-11-02": {"2026-09-01": "1", "2026-10-01": "2"}, "2026-12-02": {"2026-10-01": "2.5", "2026-11-01": "3"}})
    monkeypatch.setattr(muestra_eeuu, "_peticion", a)
    muestra_eeuu._zip_formulario("X", muestra_eeuu.TIPO_TIEMPO_REAL)
    muestra_eeuu._guardar_meta("X", descargado="2026-12-03T10:00:00+00:00")
    a.pedidas.clear()
    return a


def test_renovar_solo_pide_lo_nuevo_y_queda_igual_que_entera(alfred):
    alfred.historia |= {"2026-12-20": {"2026-11-01": "3.3"}, "2026-12-27": {"2026-12-01": "4"}}
    assert muestra_eeuu.renovar("X") == "" and alfred.pedidas == []                  # sin límite no se renueva nada
    caducidad.fijar("2026-12-24")
    assert muestra_eeuu.renovar("X") == ""
    assert alfred.pedidas == [["2026-12-02", "2026-12-20", "2026-12-27"]]              # la última que había, para cerrar
    assert _filas("X") == sorted(alfred.filas(sorted(alfred.historia)))
    assert muestra_eeuu.descargada("X") > T("2026-12-24")
    muestra_eeuu.renovar("X")
    assert len(alfred.pedidas) == 1                                                  # ya está al día


def test_renovar_sin_vintages_nuevas_solo_cambia_la_fecha(alfred):
    antes = _filas("X")
    caducidad.fijar("2026-12-24")
    assert muestra_eeuu.renovar("X") == "" and alfred.pedidas == [] and _filas("X") == antes
    assert muestra_eeuu.descargada("X") > T("2026-12-24")


def test_renovar_baja_todo_si_alfred_cambia_las_vintages_viejas(alfred):
    alfred.historia["2026-11-15"] = {"2026-10-01": "2.2"}
    caducidad.fijar("2026-12-24")
    assert muestra_eeuu.renovar("X") == "" and alfred.pedidas == [sorted(alfred.historia)]
    assert _filas("X") == sorted(alfred.filas(sorted(alfred.historia)))


@pytest.mark.parametrize("falla", [RuntimeError("503"), "sin vintages"])
def test_si_no_se_puede_renovar_se_conserva_la_que_hay(alfred, monkeypatch, falla):
    antes = _filas("X")
    alfred.historia["2026-12-20"] = {"2026-11-01": "3.3"}
    if isinstance(falla, str):
        monkeypatch.setattr(muestra_eeuu, "_peticion", lambda *_a, **_k: b"<html>mantenimiento</html>")
    else:
        alfred.falla = falla
    caducidad.fijar("2026-12-24")
    assert "sin renovar" in muestra_eeuu.renovar("X") and "X" in caducidad.FALLOS
    assert _filas("X") == antes and muestra_eeuu.descargada("X") == T("2026-12-03")


def _envejecer(f, dia):
    s = T(dia).timestamp()
    os.utime(f, (s, s))


def test_las_demas_copias_tambien_se_renuevan(cache, monkeypatch):
    f, bajadas = cache / "h15.txt", []

    def bajar(b):
        bajadas.append(b)
        if isinstance(b, Exception):
            raise b
        return b
    caducidad.fichero(f, lambda: bajar(b"2026-12-01\n"))
    _envejecer(f, "2026-12-23")
    caducidad.fichero(f, lambda: bajar(b"no se pide"))
    caducidad.fijar("2026-12-24")
    caducidad.fichero(f, lambda: bajar(OSError("503")))
    assert f.read_bytes() == b"2026-12-01\n" and str(f) in caducidad.FALLOS
    caducidad.fijar("2026-12-24")
    caducidad.fichero(f, lambda: bajar(b"corto"))                                    # un fichero a medias no vale
    assert f.read_bytes() == b"2026-12-01\n"
    caducidad.fijar("2026-12-24")
    caducidad.fichero(f, lambda: bajar(b"2026-12-01\n2026-12-28\n"))
    assert b"12-28" in f.read_bytes() and len(bajadas) == 4

    # la caché por petición: igual, salvo las ediciones cerradas; y sin red siempre se lee lo que hay
    pedidas = []

    def pedir(_url, _params, destino, *_a):
        pedidas.append(destino.parent.name)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"nuevo")
        return b"nuevo"
    monkeypatch.setattr(oficiales_fuentes, "_pedir", pedir)
    for sub in ("bancos", "worldbank_archivo_red"):
        d = oficiales_fuentes.ruta_cache("https://x.test/a", None, sub)
        d.parent.mkdir(parents=True)
        d.write_bytes(b"viejo")
        _envejecer(d, "2026-12-23")
        assert oficiales_fuentes._get("https://x.test/a", sub=sub, solo_cache=True) == b"viejo"
        assert oficiales_fuentes._get("https://x.test/a", sub=sub) == (b"nuevo" if sub == "bancos" else b"viejo")
    assert pedidas == ["bancos"]


def test_se_cuenta_lo_que_no_se_puede_juzgar():
    t = pd.DataFrame({"fecha_referencia": pd.to_datetime(["2026-10-01", "2026-11-01", "2026-12-01", "2026-12-01", "2026-12-01"]),
                      "fecha_publicacion": pd.to_datetime(["2026-11-02", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-28"]),
                      "valor": [1.0, 2.0, 3.0, None, 5.0]})
    corte, bajada = T("2026-12-24"), T("2026-12-23")
    p = caducidad.sin_juzgar(t, bajada, corte)                      # ni el nulo ni lo publicado después del corte
    assert list(p) == [T("2026-12-01")]
    m = caducidad.metricas(p, bajada, (None, corte))
    assert m == {"x_ref_descargada": "2026-12-23", "x_fuga_sin_juzgar_n": 1}
    (x,) = caducidad.motivo(m)
    assert (x.codigo, x.gravedad) == ("REF_VIEJA", "ámbar") and x.codigo in motivos.CODIGOS
    assert not conocidos.clasificar(x, {"familia": 1, "avisos": "no medible; revisable sin vintages"}).conocido
    assert caducidad.motivo(caducidad.metricas(caducidad.sin_juzgar(t, T("2026-12-25"), corte), T("2026-12-25"), (None, corte))) == []
    assert caducidad.sin_juzgar(t, None, corte).empty


def test_fuga_y_recuento_no_se_solapan():
    """Cada valor o se juzga o se cuenta: nada se queda sin decir."""
    pub = pd.to_datetime(["2026-12-20", "2026-12-22", "2026-12-23", "2026-12-24"])
    t = pd.DataFrame({"fecha_referencia": pd.to_datetime(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"]),
                      "fecha_publicacion": pub, "vintage": "unico", "valor": [1.0, 2.0, 3.0, 4.0]})
    tr = pd.DataFrame({"date": t["fecha_referencia"], "value": t["valor"], "realtime_start": pub,
                       "realtime_end": pd.NaT, "ausente": False})
    for dia in ("2026-12-21", "2026-12-23", "2026-12-30"):
        juzgados = fred_medidas.fuga(tr, t, "dif", T(dia))
        assert len(juzgados) + len(caducidad.sin_juzgar(t, T(dia), "2026-12-24")) == 4
