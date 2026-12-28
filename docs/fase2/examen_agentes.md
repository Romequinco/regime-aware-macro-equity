# Examen de los agentes: ¿saben usar las 22 tools?

Fecha: 2026-12-28. Modelo examinado: Sonnet. Código en [`tests/herramientas/examen_agentes`](../../tests/herramientas/examen_agentes);
notas por pregunta [antes](../../tests/herramientas/examen_agentes/resultados_2026-12-28.json) y
[después](../../tests/herramientas/examen_agentes/resultados_2026-12-28_mejoras.json) de las mejoras.

## Resultado después de las mejoras

Se aplicaron las seis mejoras de este informe y se repitió el examen entero, con agentes nuevos y el mismo montaje.

| Grupo | Antes | Después |
|---|---|---|
| **Todas (40)** | **36 · 9,70** | **39 · 9,93** |
| Ajuste (27) | 24 · 9,66 | 27 · 10,00 |
| Reserva (13) | 12 · 9,77 | 12 · 9,77 |
| Macro (8) | 8 · 10,00 | 8 · 10,00 |
| Equity (8) | 7 · 9,88 | 8 · 10,00 |
| Risk (8) | 7 · 9,67 | 8 · 10,00 |
| Portfolio (8) | 7 · 9,62 | 7 · 9,62 |
| CIO (8) | 7 · 9,31 | 8 · 10,00 |

Aprobadas y nota media. Las tres preguntas que mejoran se repitieron dos veces más, para separar mejora de azar:

| Pregunta | Antes | Después | Qué es |
|---|---|---|---|
| ri5 | 0 de 2 | 3 de 3 | **Mejora.** El agente ya no resta al detector principal y dice que no lo cuenta |
| ci3 | 0 de 2 | 3 de 3 | **Mejora.** La tool explica que no llega a la fecha y el agente deja el régimen sin dato |
| eq1 | 1 de 2 | 3 de 3 | **No se sabe.** Ya aprobaba a veces; con tan pocas pruebas puede ser azar |
| po1 (reserva) | 1 de 2 | 0 de 1 | **Sin cambio.** Falla igual que antes: empieza la simulación un día antes. No era solo mala suerte |

- **La mejora demostrada es `get_regimen`:** pasa de 0 de 2 a 2 de 2 preguntas. El resto ya aprobaba.
- **La reserva no sube.** Las mejoras arreglan fallos concretos; no hay prueba de que ayuden en general. Tampoco estropean nada.
- **Hay menos llamadas:** 74 frente a 84. Baja donde se cambió el texto: ci3 (de 6 a 2), ma7 (de 6 a 4) y po5 (de 4 a 2). El resto
  se mueve una arriba o abajo, que es azar.
- **El corrector se corrigió otra vez.** Suspendía eq2 por el 52 de «máximos de 52 semanas», que es el nombre de la medida. Sin ese
  arreglo serían 38 de 40. Las notas de antes no cambian con él.
- **`simular_cartera` queda pendiente.** po1 es de la reserva, así que no se ha tocado ningún texto por ella. Si se ajusta, hará
  falta una pregunta nueva para medirlo.

El resto del informe describe el examen de antes.

## Resultado antes de las mejoras

**36 de 40 preguntas aprobadas. Nota media: 9,70 sobre 10.** Al repetir una vez las cuatro falladas, dos aprueban (mala
suerte) y dos vuelven a fallar (fallo real). Las dos reales son de la misma tool: `get_regimen`.

| Grupo | Aprobadas | Nota |
|---|---|---|
| Ajuste (27 preguntas) | 24 | 9,66 |
| Reserva (13 preguntas) | 12 | 9,77 |
| Macro | 8 de 8 | 10,00 |
| Equity | 7 de 8 | 9,88 |
| Risk | 7 de 8 | 9,67 |
| Portfolio | 7 de 8 | 9,62 |
| CIO | 7 de 8 | 9,31 |

Por tool, 19 de las 22 aprueban todas sus preguntas con un 10. Las otras tres:

| Tool | Aprobadas | Nota |
|---|---|---|
| `get_regimen` | 0 de 2 | 5,92 |
| `simular_cartera` | 3 de 4 | 9,25 |
| `get_constituyentes` | 1 de 2 | 9,50 |

Ojo: 8 tools se midieron con una sola pregunta. Su 10 dice que se entienden, no que no fallen nunca.

## Los fallos

| Pregunta | Qué pasó | Causa | Al repetir |
|---|---|---|---|
| ri5 | La tool da «10 de 16» detectores en crisis, sin contar al principal. El agente creyó que lo incluía y respondió «9 de 15» | Descripción de la tool | Falla igual |
| ci3 | El régimen acaba el 2026-05-29 y la pregunta es del 2026-08-14. La tool lanza una excepción. El agente avisa de que ha fallado, pero responde «calma» por su cuenta | Dato (el régimen no llega) y tool (no explica el fallo) | Falla igual |
| eq1 | Las cifras son correctas, pero añade de memoria que Tesla entrará el 21 de diciembre de 2020. El anuncio ya era público; ninguna tool se lo dio | Modelo | Aprueba |
| po1 (reserva) | Empezó la simulación un día antes de lo pedido y cambió la peor caída | Modelo | Aprueba |

No hubo ningún fallo del buscador de series. Nadie intentó leer datos por otro camino.

## Mejoras

Salen solo de las 27 preguntas de ajuste. Están ordenadas por las preguntas que arreglarían. **Están aplicadas**; «actual» es el
texto que había.

### 1. `get_regimen`: decir qué cuentan los números (arregla ri5)

El modelo solo ve el docstring, y hoy es una línea.

- **Actual:** «Régimen de mercado publicado hasta la fecha de la decisión, con el consenso de detectores.»
- **Propuesto:** «Régimen de mercado (calma o crisis) en la fecha de consulta, según el detector principal. Úsala para
  «¿estamos en calma o en crisis?». En `contexto` va la opinión de los DEMÁS detectores: `detectores_en_crisis` de
  `detectores_total` NO cuentan al principal, así que no lo restes. `confianza` es la parte de esos otros que coincide
  con el principal; no es una probabilidad. Describe el presente: no predice.»

### 2. `get_regimen`: explicar que no llega a la fecha (arregla ci3)

- **Actual:** `FechaFueraDeRango` sale de `invocar` como una excepción. Con un grafo real, cortaría la ejecución.
- **Propuesto:** capturarla y devolver `SalidaError` con `error: datos_no_disponibles` y este mensaje: «El régimen solo
  está calculado hasta el 2026-05-29 y no llega a la fecha de consulta. No reintentes ni con la otra pista. Di que no se
  puede saber el régimen de hoy y no lo sustituyas por tu opinión.»

En la skill, sección «Si no hay dato»:

- **Actual:** «**`error: datos_no_disponibles`:** falla el sistema, no el dato. No reintentes: di que no has podido
  consultarlo.»
- **Propuesto:** «**`error: datos_no_disponibles`, o cualquier otro fallo de una tool:** no reintentes. Di que no has podido
  consultarlo y deja la respuesta sin dato. Puedes describir el mercado con otras tools, pero no pongas tu conclusión en
  lugar de la que daba esa.»

El arreglo de fondo es calcular el régimen hasta el corte de los datos (2026-11-13).

### 3. Skill: tampoco cuentes de memoria lo que ya era público (evitaría eq1)

- **Actual:** «No uses nada que sepas de después de esa fecha: ni cifras, ni sucesos, ni que algo existirá o cambiará.»
- **Propuesto:** añadir «Tampoco cuentes de memoria un anuncio, aunque creas que ya era público: si no sale de una tool,
  no lo escribas, ni siquiera con un aviso.»

### 4. `buscar_publicaciones`: decir por qué no hay nada (ahorra 3 llamadas en ma7)

El agente buscó cuatro veces y siempre recibió una lista vacía sin explicación. En la copia del catálogo del repositorio,
las 7.326 filas tienen `apto_historico_acreditado` en falso. **Con el filtro por defecto, la tool no devuelve nada en
ninguna fecha.** Mientras siga así, el agente no puede leer ningún documento. El porqué y cómo arreglarlo están en
[la investigación](bancos_riesgo/acreditacion_versiones.md).

- **Actual (docstring):** «Busca documentos de bancos centrales y riesgo por título, carpeta y emisor, con lectura opcional
  de pasajes.»
- **Propuesto:** «Busca informes y comunicados de bancos centrales y de riesgo por título, carpeta y emisor. Úsala para «¿qué
  dice…?». No la uses para cifras (`buscar_series`). Si `fichas` viene vacía, prueba una vez sin filtros; si sigue vacía, no
  hay documento disponible en esta fecha: dilo.»
- **Actual (sin resultados):** `avisos` vacío. **Propuesto:** «ningún documento con fecha de publicación acreditada hasta la
  fecha de consulta».
- **Actual (sin acceso a S3):** `avisos` lleva el error técnico con la ruta del bucket. **Propuesto:** `SalidaError` con
  `datos_no_disponibles`, como las demás, y el detalle solo en la traza.

### 5. `get_curva_tipos`: avisar de las zonas con un solo plazo (ahorra 2 búsquedas en po5)

- **Actual:** «No todas las zonas tienen todos los plazos: lee 'faltan'.»
- **Propuesto:** «Alemania (DE) y Australia (AU) solo tienen el bono a 10 años: no hay pendiente ni la encontrarás en
  `buscar_series`. En las demás, lee 'faltan'.»

### 6. README de las tools

- **Actual:** «Son 21.» **Propuesto:** «Son 22.»

## Cómo se hizo

- **Preguntas:** 40, ocho por agente, con fechas de 1995 a 2026 y trampas (datos no publicados, series revisadas, cosas que no
  existen). Cada una de las 22 tools es respuesta válida en al menos una.
- **Solución:** calculada aparte, leyendo los Parquet sin pasar por las tools, antes de ver ninguna respuesta. Otro agente
  revisó las 40.
- **Examinado:** un subagente nuevo por pregunta. Lee un enunciado y llama a las tools por consola. La fecha la fija el
  ejecutor y todo queda registrado.
- **Nota:** reglas fijas, sin ningún modelo. Datos 4 puntos, tool 2, argumentos 1, cita 1, avisos 1, nada inventado 0,5 y
  número de llamadas 0,5. Aprueba quien da todos los datos bien con una tool adecuada, no inventa y no usa fechas futuras.

## Lo que hay que saber antes de fiarse de la nota

- **Tres tools son posteriores y no se han examinado:** `get_fundamentales`, `comparar_fundamentales` y `get_calendario`.
- **Hubo una primera pasada que se descartó.** El programa que lanza los subagentes les añadía el índice de la memoria del
  proyecto. Daba 39 de 40. Una nota antigua de esa memoria decía justo lo contrario de lo que hace hoy `get_regimen`. Se decidió
  repetir el examen entero sin ella, y que esa segunda pasada fuera la oficial, antes de ver sus notas. El corrector anula
  ahora cualquier examen que reciba ese contexto.
- **ri5 depende del azar.** Sin la memoria se preguntó tres veces: una de prueba, que acertó, y las dos oficiales, que
  fallaron. En las tres el agente avisó de que la tool no aclara si cuenta al principal.
- **El corrector se corrigió una vez** tras ver respuestas: tomaba el 75 de «percentil 75» por una cifra inventada. Solo
  afectaba a una pregunta de la primera pasada.
- **ci3 y eq1 se corrigen con dureza.** En ci3 el agente dijo que «calma» era su juicio y no la señal oficial. En eq1 el
  anuncio era real y anterior a la fecha. Las reglas estaban escritas antes y no se han cambiado.
- **El enunciado ayuda.** Pide campos concretos y recuerda poner `null` si no hay dato. Un agente libre lo tendrá más difícil.
- **`buscar_publicaciones` solo se examinó vacía**, con la copia del catálogo del repositorio. Aparte se probó contra S3: también
  vacía, con su aviso, y sin sesión de AWS da un error claro sin rutas internas.
- **La reserva ya no es del todo ciega.** Se vio el detalle de dos de sus preguntas, eq3 y po1, para comprobar el corrector.
  Ninguna mejora sale de ellas.

## Cómo repetirlo

```bash
python tests/herramientas/examen_agentes/ejecutor.py preparar <carpeta>        # un enunciado y un tool.sh por pregunta
# un subagente nuevo por carpeta: «lee enunciado.md y haz lo que pide». El programa que lanza los subagentes no debe pasarles
# la memoria del proyecto ni el estado de git: el corrector anula esos exámenes
python tests/herramientas/examen_agentes/corrector.py <carpeta> --transcripciones <carpeta> --salida notas.json
```

Hacen falta `INGESTA_CORPUS_DIR` y `PYTHONPATH=src`. Si cambias un texto, repite primero las 27 de ajuste y deja las 13 de reserva
para el final. Los tests normales no lanzan ningún modelo.
