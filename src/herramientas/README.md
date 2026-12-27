# `herramientas` · contrato de tools para los agentes

Puente entre los datos (Fase 1 [`regimenes`](../regimenes/README.md) y Fase 2 [`ingesta`](../ingesta))
y los agentes de las fases 3–5. Los agentes importan **solo** de este paquete. Así el detector de régimen o
una fuente pueden cambiar sin romperlos. La decisión está en
[ADR-012](../../docs/decisions/ADR-012-estructura-repo.md) y el catálogo previsto en
[`docs/tfm/arquitectura.md`](../../docs/tfm/arquitectura.md).

| Módulo | Qué hace |
|---|---|
| `contrato.py` | Modelos pydantic comunes: `Cita`, `EntradaTool` (lo que elige el LLM), `SalidaTool` (respuesta con citas y avisos), `SalidaError` (la llamada no se pudo hacer) y `Traza` (auditoría; no la ve el LLM) |
| `registro.py` | `registrar` (decorador), `catalogo(agente)`, `json_schema(nombre)` (lo que ve el LLM) e `invocar(nombre, args, fecha=...)` |
| `regimen.py` | `get_regimen`: envoltorio tipado de `regimenes.regimen.get_regimen` |
| `series.py` | `get_serie`, `get_precios`, `get_proyeccion` y `buscar_series`: envoltorios tipados de [`ingesta.mercados_series.tools`](../ingesta/mercados_series/tools.py) y del catálogo de agentes del Tema 1 |
| `publicaciones.py` | `buscar_publicaciones` consulta el catálogo documental del Tema 2 |
| [`skills/consultar_datos.md`](skills/consultar_datos.md) | Skill para el agente: cómo buscar, leer y citar datos numéricos. Vive junto a las tools que explica; `src/agentes/` se creará con el grafo (ADR-012) |

## Tools

| Tool | Qué devuelve al LLM | Agentes |
|---|---|---|
| `get_regimen` | Régimen de mercado publicado hasta la fecha y el consenso de detectores | macro, risk, portfolio, cio |
| `get_serie` | Serie macro o de mercado de la base curada: resumen (último dato, cambio frente al periodo anterior y a hace un año, percentil histórico, días desde su publicación, mínimo y máximo de la ventana) y las últimas `max_filas` (24) filas | todos |
| `get_precios` | Hasta 10 tickers (Yahoo, o Coinbase con `cb:`): por ticker, último cierre, rentabilidad a 1, 3 y 12 meses, volatilidad a 3 meses, caída desde el máximo de 12 meses, días desde su publicación y las últimas `max_filas` (20) sesiones OHLCV | todos |
| `get_proyeccion` | Proyecciones de la Fed (SEP del FOMC; el WEO del FMI salió de la curada en el saneado P16): por periodo, la última edición visible, con su horizonte | macro, portfolio, cio |
| `buscar_series` | Fichas del catálogo de datos del Tema 1 que encajan con un texto o unos filtros (tema, zona, agente, tipo), con su `puntuacion` | todos |
| `buscar_publicaciones` | Fichas por título, carpeta y entidad emisora, con pasajes opcionales | todos |

Las tools de datos devuelven un **resumen más las últimas N filas**, nunca la ventana entera, para no saturar al
modelo. Las reglas del resumen (cuándo el cambio es una diferencia y cuándo un %, el percentil, la volatilidad) están
en el docstring de [`series.py`](series.py). Un id o ticker desconocido, o sin nada publicado a la fecha, no lanza:
devuelve `encontrado=False` y un aviso neutro con el id pedido (no revela si existirá ni a qué canónico
apunta un alias) que remite a `buscar_series`. Los avisos y el `desde` de las fichas de `buscar_series` también
pasan el TimeGate (ver el catálogo de agentes en el [README del tema](../ingesta/mercados_series/README.md)).
El esquema de `buscar_series` lleva el vocabulario real: `tipo` cerrado (`serie`, `precio`, `proyeccion`) y los
temas y las zonas de `config/catalogo_agentes.yaml` en la descripción de `tema` y `zona`. Si ninguna ficha recoge
todas las palabras de la búsqueda, un aviso dice cuáles faltan.

- **Tamaño:** una respuesta de estas cuatro tools no pasa de 12.000 caracteres (`series.TOPE_CARACTERES`). Si no cabe,
  se quitan las filas más antiguas o las peores fichas, y un aviso dice cómo pedir el resto. `desde` y `hasta` acotan la
  ventana de filas.
- **Frescura:** `dias_desde_publicacion` cuenta desde la publicación visible del último dato con valor hasta la consulta.
  La respuesta no dice hasta cuándo llega la base.

`buscar_publicaciones` aplica el corte histórico acreditado de las 16:30 de Nueva York antes de buscar.
Los filtros `entidad`, `carpeta`, `desde` y `hasta` acotan el catálogo antes de puntuar. Con `lectura="si_falta"`,
puede abrir hasta tres TXT cuando ninguna ficha cubre todos los términos. Con `lectura="confirmar"`, busca
pasajes en los primeros resultados. El pasaje muestra las coincidencias para que el agente interprete su sentido.

## Reglas

1. **La fecha la pone el sistema, nunca el LLM.** `registrar` rechaza un modelo de entrada con campo
   `fecha`, e `invocar` la recibe aparte. Así ninguna tool puede mirar el futuro (TimeGate).
2. **Toda salida lleva citas.** Cada `SalidaTool` dice de qué fichero o serie sale y cuándo se publicó. Esas
   citas son las que usa el memo final.
3. **Solo se envuelve.** La lógica vive en su paquete (`regimenes`, `ingesta/<tema>/tools.py`). Aquí solo se
   tipa y se registra.
4. **El docstring de la tool es lo que lee el LLM.** `registrar` lo usa entero: qué hace, cuándo usarla y cuándo no.
5. **`invocar` no lanza por culpa del LLM.** Una tool inexistente, unos argumentos no válidos o la falta de los datos
   locales (`FileNotFoundError`) devuelven `SalidaError`, con `error` y un `mensaje` corregible. Un fallo del código sí
   se propaga.
6. **La traza es para auditar, no para el LLM.** `salida.traza` guarda los argumentos, el sha256 de cada fichero y la
   versión local de los datos (`<corpus>/mercados_series/version_instalada.json`, si existe). No sale en
   `model_dump_json()`, porque cambia al añadir datos posteriores a la fecha.

```python
from datetime import date
from herramientas import catalogo, invocar, json_schema

[t.nombre for t in catalogo("macro")]                          # tools del agente macro
json_schema("get_serie")                                       # esquema para el LLM (sin fecha)
invocar("get_regimen", {}, fecha=date(2020, 3, 16)).estado     # 'crisis'

f = date(2020, 3, 16)                                          # la pone el sistema, no el LLM
invocar("buscar_series", {"texto": "bono 10 años", "agente": "macro"}, fecha=f).fichas
s = invocar("get_serie", {"id": "fred:DGS10", "max_filas": 5}, fecha=f)
s.resumen.ultimo_valor, s.resumen.cambio_anual, s.citas        # resumen, sin la historia entera
p = invocar("get_precios", {"tickers": ["SPY", "cb:BTC-USD"]}, fecha=f)
p.tickers[0].resumen.rentabilidad_12m
salida = s.model_dump_json()                                   # lo que se pasa al LLM
s.traza.model_dump()                                           # lo que se guarda para auditoría
```
