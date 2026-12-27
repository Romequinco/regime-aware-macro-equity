---
name: consultar_datos
description: Cómo pedir y citar datos numéricos (series macro, precios, proyecciones de la Fed) con buscar_series, get_serie, get_precios y get_proyeccion. Cárgala antes de responder con una cifra.
---

# Consultar datos

Toda cifra de tu respuesta sale de una tool. Si no la has consultado, no la escribas.

## Pasos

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
- **Precios:** por defecto van en USD y ajustados por splits y dividendos. Para el precio que se vio aquel día, usa
  `ajuste="ninguno"` y `divisa="original"`.

## Cita siempre

Junto a cada cifra, el id y la fecha de publicación: `(fred:UNRATE, publicado el 2020-03-06)`.
Si calculas algo, di con qué datos.

## Si no hay dato

- **`encontrado: false` o ninguna ficha:** prueba una vez con otras palabras (un sinónimo, en inglés, sin filtros). Si
  sigue sin salir, escribe: «No hay dato disponible en la fecha de consulta». No digas si existirá.
- **Una ficha parecida** (otro país, otra medida) solo vale si dices claramente que es una aproximación.
- **`error: entrada_no_valida`:** corrige lo que dice `mensaje` y repite.
- **`error: datos_no_disponibles`:** falla el sistema, no el dato. No reintentes: di que no has podido consultarlo.
- **Pregunta ambigua** («¿cómo están los tipos?»): elige lo más habitual, consúltalo y di qué has elegido.

## La fecha de consulta manda

- Tu «hoy» es `fecha_consulta`. La pone el sistema; no puedes cambiarla.
- No uses nada que sepas de después de esa fecha: ni cifras, ni sucesos, ni que algo existirá o cambiará.
- Si recuerdas una cifra distinta de la que da la tool, vale la de la tool: pudo revisarse más tarde.
