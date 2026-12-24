"""¿Está ya declarado? Clasifica cada motivo del semáforo como «conocido» o NUEVO (PRUEBA).

Un motivo es **conocido** cuando la limitación ya está escrita en el pipeline: en las limitaciones L1–L17 del README del
tema (``src/ingesta/mercados_series/README.md``), en los ``avisos`` del catálogo de los agentes (que salen de la lista
curada y del catálogo) o en la ``nota``/``aviso_fecha``/``regla_conservadora`` de ``lista_curada.yaml``. Lo conocido se
ve en las tablas, con su etiqueta, pero no cuenta como hallazgo. Los motivos de look-ahead de FECHA (``LA_*``) nunca
son conocidos: si se ven, son hallazgo.

Reglas (una por código; la etiqueta dice qué limitación lo declara):

=================  ==========================================================================================
``NOTA_FUGA``      L9 si el catálogo avisa «posible fuga de revisiones» o «valor del primer vintage»
``ANTERIOR_REF``   L9 (lo anterior a ALFRED, a la RTD o a la primera edición lleva el valor de esa vintage)
``FUGA_VALOR``     L9 si es de una fuente que L9 nombra (French, Shiller, Goyal-Welch, OFR, Eurostat, BIS, Banco
                   Mundial, BCE) o si el catálogo avisa «posible fuga»; en las demás (FRED con calendario, OCDE) es nueva
``NOTA_NO_MEDIBLE``, ``REF_NO_MEDIBLE``, ``PRUDENCIA``: L10 si la lista curada fija ``aviso_fecha`` o
                   ``regla_conservadora`` (fecha por regla conservadora, declarada)
``HUECOS``/``NULOS``/``ESTANCADA``: «lista curada» si hay nota o aviso de hueco, retirada, parada o datos atrasados;
                   L12 si la fuente está bloqueada (Bundesbank, OFR, BoE IADB); L8 (HICP subyacente desde 2026)
``CAMBIO_BASE``    «catálogo» si el catálogo lo avisa (escala homogeneizada, unidad por vintage)
``PICO_AISLADO``   «lista curada» si el catálogo la marca «serie sospechosa» o avisa de un «día dudoso»
=================  ==========================================================================================
"""
from __future__ import annotations

import re

from .motivos import Motivo

_HUECO = re.compile(r"hueco|retirad|parad|no se refresca|dejó de publicar|atrasad|no trajo meses|historia recortada|"
                    r"solo se ve desde|sin historia previa|reconstruida", re.I)
L9_FUENTES = {"ken_french", "shiller", "goyal_welch", "ofr_fsi", "eurostat", "bis", "worldbank", "bce"}
_BLOQUEADA = re.compile(r"ofr|boe", re.I)


def clasificar(m: Motivo, meta: dict) -> Motivo:
    """Marca ``m.conocido`` y ``m.limitacion`` según los metadatos de la serie (``universo.meta``)."""
    if m.codigo == "LA_FIN_PERIODO" and str(meta.get("fuente")) == "bce_rtd" and m.gravedad == "ámbar":
        # el flash del HICP sale el último hábil del mes: el cargador del RTD admite hasta 3 días antes (README)
        m.conocido, m.limitacion = True, "README del RTD (flash)"
        return m
    if m.es_fecha():
        return m   # LA_FIN_PERIODO puede rebajarse en clasificar_todos si la referencia externa lo respalda
    avisos = str(meta.get("avisos") or "") + " " + str(meta.get("nota_curada") or "")
    fam = int(meta.get("familia") or 0)
    fuente = str(meta.get("fuente") or "")
    lim = ""
    c = m.codigo
    if c in ("NOTA_FUGA", "ANTERIOR_REF"):
        if re.search(r"posible fuga|valor del primer vintage|anterior al RTD|primera vintage|revisable sin vintages",
                     avisos, re.I) or c == "ANTERIOR_REF":
            lim = "L9"
    elif c == "FUGA_VALOR":
        # L9 nombra las fuentes sin vintages: French, Shiller, Goyal-Welch, OFR, Eurostat, BIS, Banco Mundial (y el BCE
        # del solo-añadir); en el resto (FRED con calendario, OCDE...) solo si el catálogo lo avisa
        if fuente in L9_FUENTES or re.search(r"revisable sin vintages|posible fuga", avisos, re.I):
            lim = "L9"
    elif c == "REF_NO_MEDIBLE" and "sin segunda fuente" in avisos:
        lim = "catálogo (sin segunda fuente)"
    elif c == "REF_NO_MEDIBLE" and fam == 6:
        lim = "L9"
    elif c == "REF_NO_MEDIBLE" and fam in (1, 2, 7):
        lim = "L10 (README: antes de la primera vintage de ALFRED no hay medición)"
    elif c in ("NOTA_NO_MEDIBLE", "REF_NO_MEDIBLE", "PRUDENCIA"):
        if meta.get("aviso_fecha") or meta.get("regla_conservadora") or meta.get("tramo_conservador_antes_de") \
                or re.search(r"no medible|no fiable|conservador", avisos, re.I):
            lim = "L10"
    elif c in ("HUECOS", "NULOS", "ESTANCADA"):
        if c == "ESTANCADA" and (meta.get("rol") == "historia_previa" or meta.get("completa_a")):
            lim = "lista curada (historia previa)"
        elif c == "ESTANCADA" and re.search(r"ANUAL", str(meta.get("regla_conservadora") or "") + str(meta.get("regla") or "")):
            lim = "L10"
        elif _HUECO.search(avisos):
            lim = "lista curada"
        elif fam in (5, 6) and _BLOQUEADA.search(fuente):
            lim = "L12"
        elif "HICP" in str(meta.get("id")) and "XEF" in str(meta.get("id")).upper():
            lim = "L8"
    elif c == "CAMBIO_BASE":
        if re.search(r"escala homogeneizada|unidad del vintage|unidad por vintage", avisos, re.I):
            lim = "catálogo"
    elif c == "DISTINTO_REF" and "difiere en 0,02 del diferencial de FRED" in avisos and m.texto.startswith("1 de "):
        lim = "catálogo (revisión del bono de 2020-07-21)"
    elif c == "PICO_AISLADO":
        if re.search(r"sospechosa|día dudoso", avisos):
            lim = "lista curada"
    if lim:
        m.conocido, m.limitacion = True, lim
    return m


def clasificar_todos(ms: list[Motivo], meta: dict, ref: dict | None = None) -> list[Motivo]:
    """``ref``: métricas de la referencia en esa ventana. Si la referencia externa ha medido las fechas y ningún
    periodo se ve antes que ella, «visible antes de acabar su periodo» es una encuesta, un avance o una previsión
    que se publica DURANTE su periodo (Michigan, encuestas de la Fed, GDPNow, SEP, CBO): no es fuga."""
    out = [clasificar(m, meta) for m in ms]
    ref = ref or {}
    neto = (ref.get("ref_n_antes") or 0) - (ref.get("ref_va_tarde_n") or 0)
    if (ref.get("ref_periodos") or 0) > 0 and neto <= 0:
        for m in out:
            if m.codigo == "LA_FIN_PERIODO" and not m.conocido:
                m.conocido, m.limitacion = True, "la referencia lo respalda (se publica durante su periodo)"
    return out
