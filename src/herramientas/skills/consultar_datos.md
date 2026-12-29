---
name: consultar_datos
description: Cómo elegir la tool, pedir y citar datos numéricos (macro, mercado, riesgo, carteras, proyecciones de la Fed). Cárgala antes de responder con una cifra.
---

# Consultar datos

Toda cifra de tu respuesta sale de una tool. Si no la has consultado, no la escribas.

## Elige la tool por la pregunta

Esta tabla es común a los cinco agentes y nombra tools que quizá no tengas. Antes de llamar a una, comprueba que está en tu
lista; si no está, no la pruebes.

| Pregunta | Tool |
|---|---|
| ¿Cómo está la economía de una zona? | `get_panel_macro` |
| ¿Está invertida la curva? | `get_curva_tipos` |
| ¿Hay tensión en el crédito o la financiación? | `get_condiciones_financieras` |
| ¿Cuánto miedo descuenta el mercado? | `get_volatilidad` |
| ¿Cuánto vale una divisa en otra? | `get_divisas` |
| ¿Cómo está el mercado? | `get_resumen_mercado` |
| ¿Sube todo el índice o solo unas pocas? | `get_amplitud` |
| ¿Qué empresas había en el índice? | `get_constituyentes` |
| ¿Estamos en calma o en crisis? | `get_regimen` |
| ¿A qué momento del pasado se parece? | `comparar_episodios` |
| ¿Se corrigió este dato? | `get_revisiones` |
| ¿Cuánto es A menos B, o su z-score? | `calcular_serie` |
| ¿Cuánto ha llegado a perder este activo? | `get_riesgo` |
| ¿Diversifican entre sí? | `get_correlaciones` |
| ¿Qué sectores o regiones lideran? | `get_momentum` |
| ¿Qué acciones del S&P 500 destacan y en qué puesto está una? | `comparar_acciones` |
| ¿Gana dinero, crece, está cara o endeudada esta empresa? | `get_fundamentales` |
| ¿Qué empresas del S&P 500 son baratas, rentables o poco endeudadas? | `comparar_fundamentales` |
| ¿Qué dato o qué reunión viene ahora? ¿Qué se publicó hace poco? | `get_calendario` |
| ¿Cómo habría ido esta cartera? | `simular_cartera` |
| ¿Qué dice un informe o un banco central? | `buscar_publicaciones` |
| Un dato concreto o su historia | Sigue los pasos de abajo |

- **No hagas cuentas tú.** Ni la volatilidad, ni la beta, ni la rentabilidad de una cartera. Para lo demás, `calcular_serie`.
- **`EMP` y siete cifras** es el código de una empresa sin ticker comprobado en la fecha. Úsalo como un ticker y no adivines
  cuál es.
- **Una foto basta para empezar.** Pide series sueltas solo si te falta algo. Antes de cada llamada nueva, piensa si puede
  cambiar tu respuesta; si no, contesta ya. Con cuatro llamadas suele sobrar.

## Pasos para un dato concreto

1. **Busca primero.** Llama a `buscar_series` con pocas palabras: concepto y país («inflación zona euro», «paro EE. UU.»),
   empresa o ticker. No inventes ids ni los completes de memoria.
2. **Elige la ficha.** La primera no siempre es la buena. Compara:
   - **Concepto:** inflación observada (IPC) no es inflación esperada; un ETF de bonos no es un diferencial de crédito, y el
     diferencial Baa no es el de *high yield*.
   - **Zona:** si pides España y sale EE. UU., no te vale.
   - **Unidad y frecuencia:** que sirvan para la pregunta.
3. **Usa la tool de su `tipo`:**

   | `tipo` | Tool | Para qué |
   |---|---|---|
   | `serie` | `get_serie` | Macro, tipos, curva, divisas, volatilidad |
   | `precio` | `get_precios` | Acciones, ETF, índices, futuros, cripto |
   | `proyeccion` | `get_proyeccion` | Lo que la Fed prevé, no lo que ha ocurrido |

4. **Pide solo lo necesario.** Con `max_filas=0` tienes el resumen, que suele bastar. Para una época concreta, usa
   `desde` y `hasta`. Para comparar más de 10 tickers, haz varias llamadas.

## Lee la respuesta antes de usarla

- **`unidad`:** un índice de precios no es una tasa. La inflación interanual de un índice es su `cambio_anual`.
- **`tipo_cambio`:** `porcentaje` es un %; `diferencia` va en la unidad de la serie (puntos, si es un tipo).
- **`fecha_referencia` y `fecha_publicacion`:** el periodo del dato y el día en que se supo. No las confundas.
- **`dias_desde_publicacion`:** compáralo con la frecuencia. 30 días es normal en una serie mensual y mucho en una
  diaria. Si el dato es viejo, dilo.
- **`avisos`:** léelos todos. Si dicen que la serie está retirada, atrasada o recortada, actúa en consecuencia.
- **`valor` nulo:** es un hueco. No lo rellenes.
- **`faltan`:** lo que no había o era viejo en la fecha. Dilo; no lo sustituyas de memoria.
- **Días distintos en una misma respuesta:** el VIX y los demás índices de Cboe, el MOVE, los futuros y el dólar (DXY) se
  ven un día después que las bolsas y los ETF. Mira la fecha de cada dato: el VIX de ayer no recoge la caída de hoy.
- **`rentabilidad`:** `total` incluye dividendos, `precio` no y `nivel` no es un activo. No compares unas con otras sin
  decirlo.
- **«FUENTE DE RESERVA»** en los avisos: faltan los datos buenos del S&P 500. Dilo junto a la cifra.
- **`cobertura`** (en la amplitud): dila siempre junto al resultado.
- **Precios:** por defecto van en USD y ajustados por splits y dividendos. Para el precio que se vio aquel día, usa
  `ajuste="ninguno"` y `divisa="original"`.

- **Cuentas de empresas:** son de los últimos doce meses, en millones de USD, hasta el último informe presentado. Di siempre a
  qué cierre corresponden. Un PER vacío suele ser una empresa con pérdidas, no un fallo. No hay cuentas antes de 2009: si
  te preguntan por una empresa en esas fechas, llama a `get_fundamentales`, di que no hay cuentas anteriores a 2009 y no las
  busques en otras tools.

## No saques de más

- Los episodios parecidos, el momentum, el riesgo y las simulaciones son historia, no una predicción. No escribas «ganará».
- No elijas los pesos de una cartera porque salgan mejor en la simulación.
- Una correlación no dice cuál causa cuál, y sube en las crisis.

## Cita siempre

Junto a cada cifra, el id y la fecha de publicación: `(fred:UNRATE, publicado el 2020-03-06)`.
Si calculas algo, di con qué datos.

## Si no hay dato

- **`encontrado: false` o ninguna ficha:** prueba una vez con otras palabras (un sinónimo, en inglés, sin filtros). Si
  sigue sin salir, escribe: «No hay dato disponible en la fecha de consulta». No digas si existirá.
- **Una ficha parecida** (otro país, otra medida) solo vale si dices claramente que es una aproximación.
- **`error: entrada_no_valida`:** corrige lo que dice `mensaje` y repite.
- **`error: datos_no_disponibles`, o cualquier otro fallo de una tool:** no reintentes. Di que no has podido consultarlo y
  deja la respuesta sin dato. Puedes describir el mercado con otras tools, pero no pongas tu conclusión en lugar de la que
  daba esa.
- **Pregunta ambigua** («¿cómo están los tipos?»): elige lo más habitual, consúltalo y di qué has elegido.

## La fecha de consulta manda

- Tu «hoy» es `fecha_consulta`. La pone el sistema; no puedes cambiarla.
- No uses nada que sepas de después de esa fecha: ni cifras, ni sucesos, ni que algo existirá o cambiará.
- Tampoco cuentes de memoria un anuncio, aunque creas que ya era público: si no sale de una tool, no lo escribas, ni
  siquiera con un aviso.
- Si recuerdas una cifra distinta de la que da la tool, vale la de la tool: pudo revisarse más tarde.
