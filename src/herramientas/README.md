# `herramientas` · contrato de tools para los agentes

Puente entre los datos (Fase 1 [`regimenes`](../regimenes/README.md) y Fase 2 [`ingesta`](../ingesta))
y los agentes de las fases 3–5. Los agentes importan **solo** de este paquete. Así el detector de régimen o
una fuente pueden cambiar sin romperlos. La decisión está en
[ADR-012](../../docs/decisions/ADR-012-estructura-repo.md) y el catálogo previsto en
[`docs/tfm/arquitectura.md`](../../docs/tfm/arquitectura.md).

| Módulo | Qué hace |
|---|---|
| `contrato.py` | Modelos pydantic comunes: `Cita`, `EntradaTool` (lo que elige el LLM), `SalidaTool` (respuesta con citas y avisos), `SalidaError` (la llamada no se pudo hacer), `ConsultaFallida` (la excepción con la que una tool la pide) y `Traza` (auditoría; no la ve el LLM) |
| `registro.py` | `registrar` (decorador), `catalogo(agente)`, `json_schema(nombre)` (lo que ve el LLM) e `invocar(nombre, args, fecha=...)` |
| `regimen.py` | `get_regimen`: envoltorio tipado de `regimenes.regimen.get_regimen` |
| `series.py` | `get_serie`, `get_precios`, `get_proyeccion` y `buscar_series`: envoltorios tipados de [`ingesta.mercados_series.tools`](../ingesta/mercados_series/tools.py) y del catálogo de agentes del Tema 1 |
| `macro.py` | `get_panel_macro`, `get_curva_tipos`, `get_condiciones_financieras`, `get_volatilidad` y `get_divisas` |
| `macro_calculo.py` | `get_revisiones`, `calcular_serie` y `comparar_episodios` |
| `mercado.py` | `get_resumen_mercado`, `get_riesgo`, `get_correlaciones`, `get_momentum`, `get_constituyentes`, `get_amplitud`, `comparar_acciones` y `simular_cartera` (con el motor de `cartera/baselines.py`) |
| `empresas.py` | `get_fundamentales` y `comparar_fundamentales`: cuentas de las empresas del S&P 500 con [`ingesta.empresas.estados`](../ingesta/empresas/README.md) |
| `calendario.py` | `get_calendario`: publicaciones macro y reuniones de bancos centrales conocidas en la fecha |
| `publicaciones.py` | `buscar_publicaciones` consulta el catálogo documental del Tema 2 |
| [`skills/consultar_datos.md`](skills/consultar_datos.md) | Skill para el agente: cómo buscar, leer y citar datos numéricos. Vive junto a las tools que explica; `src/agentes/` se creará con el grafo (ADR-012) |

## Tools

Son 25. Para elegir: si una tool de «foto» o de «cálculo» ya responde, úsala; `get_serie` y `get_precios` quedan para el
dato suelto o su historia. `buscar_series` va antes si no sabes el id o el ticker.

### Buscar y leer un dato

| Tool | Qué devuelve al LLM | Agentes |
|---|---|---|
| `buscar_series` | Fichas del catálogo de datos del Tema 1 que encajan con un texto o unos filtros (tema, zona, agente, tipo), con su `puntuacion` | todos |
| `get_serie` | Serie macro o de mercado de la base curada: resumen (último dato, cambio frente al periodo anterior y a hace un año, percentil histórico, días desde su publicación, mínimo y máximo de la ventana) y las últimas `max_filas` (24) filas | todos |
| `get_precios` | Hasta 10 tickers (Yahoo, o Coinbase con `cb:`): por ticker, último cierre, rentabilidad a 1, 3 y 12 meses, volatilidad a 3 meses, caída desde el máximo de 12 meses, días desde su publicación y las últimas `max_filas` (20) sesiones OHLCV | todos |
| `get_proyeccion` | Proyecciones de la Fed (SEP del FOMC; el WEO del FMI salió de la curada en el saneado P16): por periodo, la última edición visible, con su horizonte | macro, portfolio, cio |
| `buscar_publicaciones` | Fichas por título, carpeta y entidad emisora, con pasajes opcionales | todos |

### Foto de la situación

| Tool | Qué devuelve al LLM | Agentes |
|---|---|---|
| `get_regimen` | Régimen de mercado publicado hasta la fecha y el consenso de detectores | macro, risk, portfolio, cio |
| `get_panel_macro` | Último dato visible de actividad, precios, empleo y tipo oficial de una zona, con el anterior, el de hace un año y los días desde su publicación. Zonas: US, EA, GB, JP, CA, CN, DE, FR, IT, AU, EM y WLD | macro, cio |
| `get_curva_tipos` | Tipos por plazo, pendientes en puntos básicos, su cambio a 1 y 3 meses y desde cuándo está invertida o no. Zonas: US, EA, GB, JP, CA, DE y AU | macro, portfolio |
| `get_condiciones_financieras` | Diferenciales de crédito Baa, SOFR-EFFR, NFCI y estrés, con percentil histórico y el sentido de cada uno | macro, risk |
| `get_volatilidad` | VIX y sus plazos, VVIX, SKEW, MOVE, volatilidad realizada, y las relaciones VIX/VIX3M y VIX - realizada | risk |
| `get_divisas` | Unidades de una divisa por 1 de la otra, con el cambio a 1, 3 y 12 meses | risk, portfolio |
| `get_resumen_mercado` | Conjunto fijo (bolsas, bonos, oro, petróleo, dólar, VIX): cambio a 1 día y a 1, 3 y 12 meses, y distancia a máximos | macro, equity, cio |
| `get_constituyentes` | Miembros de un índice en la fecha, con altas y bajas. Solo el S&P 500 tiene historia (1990); los demás son una foto del 2026-10-13, no visible antes | equity |
| `get_fundamentales` | Hasta 8 empresas: ventas, beneficios, EBITDA y flujo de caja de doce meses, balance, márgenes, crecimiento, PER, precio sobre valor en libros, deuda/EBITDA, últimos trimestres y cifras corregidas después. Desde 2009 | equity, risk |
| `get_calendario` | Próximas publicaciones macro y reuniones de bancos centrales cuya fecha ya se conocía, y las recientes | macro, risk, portfolio, cio |
| `get_amplitud` | % de miembros de un índice sobre su media de 200 y 50 sesiones, máximos y mínimos de 52 semanas, y cobertura de precios | equity, risk |

### Cálculo y comparación

| Tool | Qué devuelve al LLM | Agentes |
|---|---|---|
| `calcular_serie` | Una cuenta de una lista cerrada sobre una o dos series: variación interanual o mensual, diferencia, media móvil, z-score, percentil, resta o cociente | macro |
| `get_revisiones` | Primera cifra publicada de un periodo, última visible, corrección y ediciones | macro |
| `comparar_episodios` | Los meses pasados más parecidos al actual en 8 variables, vistas como se veían entonces | macro, risk, cio |
| `get_riesgo` | Hasta 10 activos: volatilidad anual, peor caída con fechas, beta y correlación con un índice, VaR y pérdida media en la cola (históricos, a un día) | equity, risk, portfolio |
| `get_correlaciones` | Matriz de 2 a 12 activos, cambio frente a la ventana anterior y pares extremos. Semanal si los mercados cierran a horas distintas | risk, portfolio |
| `get_momentum` | Orden por momentum 12-1 u otra ventana, de un grupo declarado (sectores, regiones, clases de activo, factores) o de una lista | equity, portfolio |
| `comparar_acciones` | Todas las acciones que formaban el S&P 500 ese día, ordenadas por momentum, rentabilidad, volatilidad, caída, distancia a su media o efectivo negociado, con filtros y el reparto del conjunto | equity, portfolio |
| `comparar_fundamentales` | Todas las empresas que formaban el S&P 500 ese día, ordenadas por PER, márgenes, crecimiento, rentabilidad, deuda/EBITDA o tamaño, con filtros, el reparto del conjunto y las dudas de cada fila | equity, portfolio |
| `simular_cartera` | Historia de una cartera de pesos fijos con costes y ejecución en la apertura siguiente, comparada con una 60/40 | risk, portfolio, cio |

### Cuál elegir si dos se parecen

| Duda | Elige |
|---|---|
| VIX: `get_volatilidad` o `get_resumen_mercado` | La primera para sus plazos y lo que descuenta; la segunda para verlo junto a bolsas y bonos |
| Una divisa: `get_divisas` o `get_precios` | `get_divisas`: fixing oficial y sentido claro. `get_precios` solo si hace falta el precio de mercado |
| Percentil o cambio anual: `calcular_serie` o `get_serie` | `get_serie` ya los da. `calcular_serie` para otra ventana, otra cuenta o dos series |
| Riesgo: `get_riesgo` o `simular_cartera` | La primera para activos sueltos; la segunda para una cartera con pesos |
| Acciones: `comparar_acciones` o `get_momentum` | La primera ordena todo el S&P 500 de ese día; la segunda, sectores, países o tu lista |
| Empresas: `comparar_fundamentales` o `comparar_acciones` | La primera mira sus cuentas; la segunda, su precio |
| Pasado: `comparar_episodios` o `get_regimen` | La primera busca meses parecidos; la segunda dice el estado actual |

### Lo que comparten las tools de foto y cálculo

- **Calculan sobre lo visible en la fecha.** También los percentiles, los z-scores y las normalizaciones.
- **Los ids y tickers de sus conjuntos están en tablas** al principio de cada módulo, y un test comprueba que siguen en el
  catálogo. Lo que falta en la fecha se dice por concepto, sin nombrar una serie que aún no existe.
- **Un día de diferencia entre mercados.** El precio de una bolsa o un ETF se ve el mismo día de su sesión. Los cierres de
  Cboe (VIX y familia), el MOVE, los futuros y el DXY se ven al día siguiente. Así, a 2020-03-16, SPY es del 16 y el VIX,
  del viernes 13: no es un error, y las respuestas llevan la fecha de cada dato. Las relaciones entre dos series usan
  días comunes.
- **Rentabilidad.** Las de `mercado.py` dicen siempre cuál usan: `total` (con dividendos), `precio` o `nivel` (el VIX o un
  tipo de interés no son activos).
- **Tiempo.** Con los datos ya cargados, `get_amplitud` y `comparar_acciones` tardan alrededor de medio segundo y casi
  todas las demás menos de 1 s; `get_curva_tipos` y `simular_cartera` pueden llegar a 2-3 s.
- **Memoria caché.** Guarda ficheros ya leídos, no respuestas: el filtro por fecha se aplica en cada consulta. Si el
  fichero cambia, se vuelve a leer. Lo vigila `tests/herramientas/test_rapidez_tools.py`.

### Detalle de las tools de lectura

Las tools de datos devuelven un **resumen más las últimas N filas**, nunca la ventana entera, para no saturar al
modelo. Las reglas del resumen (cuándo el cambio es una diferencia y cuándo un %, el percentil, la volatilidad) están
en el docstring de [`series.py`](series.py). Un id o ticker desconocido, o sin nada publicado a la fecha, no lanza:
devuelve `encontrado=False` y un aviso neutro con el id pedido (no revela si existirá ni a qué canónico
apunta un alias) que remite a `buscar_series`. Los avisos y el `desde` de las fichas de `buscar_series` también
pasan el TimeGate (ver el catálogo de agentes en el [README del tema](../ingesta/mercados_series/README.md)).
El esquema de `buscar_series` lleva el vocabulario real: `tipo` cerrado (`serie`, `precio`, `proyeccion`) y los
temas y las zonas de `config/catalogo_agentes.yaml` en la descripción de `tema` y `zona`. Si ninguna ficha recoge
todas las palabras de la búsqueda, un aviso dice cuáles faltan.

- **Tamaño:** una respuesta de cualquier tool del Tema 1 no pasa de 12.000 caracteres (`series.TOPE_CARACTERES`). Si no cabe,
  se quitan las filas más antiguas o las peores fichas, y un aviso dice cómo pedir el resto. `desde` y `hasta` acotan la
  ventana de filas.
- **Frescura:** `dias_desde_publicacion` cuenta desde la publicación visible del último dato con valor hasta la consulta.
  La respuesta no dice hasta cuándo llega la base.

`buscar_publicaciones` aplica el corte histórico acreditado de las 16:30 de Nueva York antes de buscar.
Lee S3 con la CLI de AWS (`AWS_PROFILE`). Hoy ningún documento del catálogo tiene acreditada su versión, así que no devuelve
ninguna ficha: un aviso lo dice (ver [la investigación](../../docs/fase2/bancos_riesgo/acreditacion_versiones.md)).
Los filtros `entidad`, `carpeta`, `desde` y `hasta` acotan el catálogo antes de puntuar. Con `lectura="si_falta"`,
puede abrir hasta tres TXT cuando ninguna ficha cubre todos los términos. Con `lectura="confirmar"`, busca
pasajes en los primeros resultados. El pasaje muestra las coincidencias para que el agente interprete su sentido.

**Acciones del S&P 500.** Salen del [S&P 500 histórico](../ingesta/mercados_series/README.md#sp-500-histórico). Un ticker es el de
la empresa que lo llevaba ese día. Si no se sabe cuál llevaba, la empresa sale con un código (`EMP` y siete cifras) que vale en
todas las tools. Van sin nombre, porque el catálogo solo tiene el de las que siguen cotizando. Si faltan esas tablas, un aviso
empieza por «FUENTE DE RESERVA». `simular_cartera` no compra ni rebalancea los días en que una acción de EE. UU. cierra por debajo
de 1 USD, mueve menos de 100.000 USD al día o está suspendida.

## Reglas

1. **La fecha la pone el sistema, nunca el LLM.** `registrar` rechaza un modelo de entrada con campo
   `fecha`, e `invocar` la recibe aparte. Así ninguna tool puede mirar el futuro (TimeGate).
2. **Toda salida lleva citas.** Cada `SalidaTool` dice de qué fichero o serie sale y cuándo se publicó. Esas
   citas son las que usa el memo final.
3. **No se duplica lógica.** La lectura, el TimeGate y los ajustes viven en su paquete (`regimenes`,
   `ingesta/<tema>/tools.py`). Aquí se tipa y se registra; `macro.py`, `macro_calculo.py` y `mercado.py` además
   calculan sobre lo que devuelven esas funciones.
4. **El docstring de la tool es lo que lee el LLM.** `registrar` lo usa entero: qué hace, cuándo usarla y cuándo no.
5. **`invocar` no lanza por culpa del LLM.** Una tool inexistente, unos argumentos no válidos o la falta de los datos
   locales (`FileNotFoundError`) devuelven `SalidaError`, con `error` y un `mensaje` corregible. También los fallos que la
   tool ya prevé (`ConsultaFallida`): el régimen no llega a la fecha o S3 no responde. Un fallo del código sí se propaga.
6. **La traza es para auditar, no para el LLM.** `salida.traza` guarda los argumentos, el sha256 de cada fichero y la
   versión local de los datos (`<corpus>/mercados_series/version_local.json`, si existe). No sale en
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
c = invocar("calcular_serie", {"id": "fred:DGS10", "operacion": "resta", "id2": "fred:DGS2"}, fecha=f)
c.valor, c.unidad, c.formula                                   # la cuenta la hace la tool
salida = s.model_dump_json()                                   # lo que se pasa al LLM
s.traza.model_dump()                                           # lo que se guarda para auditoría
```
