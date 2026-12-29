"""Contrato de tools para los agentes del TFM (ADR-012).

Las fases 3–5 (agentes, cartera, evaluación) importan solo de aquí, nunca de ``regimenes.*`` ni de
``ingesta.*`` directamente. Cada tool es tipada (pydantic), declara qué agentes la usan y recibe la
fecha de la decisión del sistema, no del LLM.

- ``contrato``  modelos comunes: ``Cita``, ``EntradaTool``, ``SalidaTool``, ``SalidaError``, ``Traza``.
- ``skills/``   instrucciones para los agentes (``consultar_datos.md``).
- ``registro``  ``registrar``, ``catalogo``, ``json_schema``, ``invocar``.
- ``regimen``   ``get_regimen`` (Fase 1).
- ``series``    ``get_serie``, ``get_precios``, ``get_proyeccion`` y ``buscar_series`` (Fase 2, Tema 1): resumen
  más las últimas N filas, nunca la ventana entera.
- ``macro`` y ``macro_calculo``  8 tools numéricas de macro (Fase 2, Tema 1).
- ``mercado``   8 tools de mercado y cartera (Fase 2, Tema 1).
- ``empresas``  ``get_fundamentales`` y ``comparar_fundamentales`` (cuentas de la SEC); ``calendario``  ``get_calendario``.
- ``publicaciones``  ``buscar_publicaciones`` (Fase 2, Tema 2): fichas y pasajes opcionales.

Las 25 tools, por uso (qué devuelve cada una, qué agentes la tienen y cuál elegir, en ``README.md``):

- **Buscar y leer un dato:** ``buscar_series``, ``get_serie``, ``get_precios``, ``get_proyeccion``,
  ``buscar_publicaciones``.
- **Foto de la situación:** ``get_regimen``, ``get_panel_macro``, ``get_curva_tipos``, ``get_condiciones_financieras``,
  ``get_volatilidad``, ``get_divisas``, ``get_resumen_mercado``, ``get_constituyentes``, ``get_amplitud``,
  ``get_fundamentales``, ``get_calendario``.
- **Cálculo y comparación:** ``calcular_serie``, ``get_revisiones``, ``comparar_episodios``, ``get_riesgo``,
  ``get_correlaciones``, ``get_momentum``, ``comparar_acciones``, ``comparar_fundamentales``,
  ``simular_cartera``.

Uso::

    from datetime import date
    from herramientas import catalogo, invocar, json_schema

    json_schema("get_serie")                                   # lo que ve el LLM (sin fecha)
    s = invocar("get_serie", {"id": "fred:DGS10"}, fecha=date(2020, 3, 16))
    s.resumen.ultimo_valor, s.filas[-1], s.citas
"""

from herramientas import calendario, empresas  # noqa: F401  (registran las 3 tools de cuentas y calendario)
from herramientas import macro, macro_calculo  # noqa: F401  (registran las 8 tools numéricas de macro)
from herramientas import mercado  # noqa: F401  (registra las 8 tools de mercado y cartera)
from herramientas import publicaciones  # noqa: F401  (registra buscar_publicaciones)
from herramientas import regimen  # noqa: F401  (registra get_regimen en el catálogo)
from herramientas import series  # noqa: F401  (registra get_serie, get_precios, get_proyeccion y buscar_series)
from herramientas.registro import catalogo, invocar, json_schema

__all__ = ["catalogo", "invocar", "json_schema"]
