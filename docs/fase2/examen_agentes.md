# Examen de los agentes: ¿saben usar las 25 tools?

Fechas: 2026-12-28 (22 tools) y 2026-12-29 (las tres de empresas y calendario). Modelo examinado: Sonnet. Código en [`tests/herramientas/examen_agentes`](../../tests/herramientas/examen_agentes).
Notas por pregunta: [examen ampliado](../../tests/herramientas/examen_agentes/resultados_2026-12-28_ampliado.json) y, del examen
de 40, [antes](../../tests/herramientas/examen_agentes/resultados_2026-12-28.json) y
[después](../../tests/herramientas/examen_agentes/resultados_2026-12-28_mejoras.json) de las mejoras.

## Tools de empresas y calendario: 21 preguntas

`get_fundamentales`, `comparar_fundamentales` y `get_calendario`, con los datos ya en `main`. Notas por pregunta:
[resultados](../../tests/herramientas/examen_agentes/resultados_2026-12-29_empresas.json).

**20 de 21 aprobadas. Nota media: 9,83 sobre 10.** Con las reglas tal como se escribieron serían 18 de 21 y 9,64: dos de los tres
suspensos eran errores del examen, no del agente.

| Grupo | Aprobadas | Nota | Con las reglas sin corregir |
|---|---|---|---|
| **Todas** | **20 de 21** | **9,83** | 18 · 9,64 |
| Conocidas | 11 de 12 | 9,71 | 10 · 9,54 |
| Reserva | 9 de 9 | 10,00 | 8 · 9,78 |

| Pregunta | Qué pasó | Causa |
|---|---|---|
| pf3 | «¿Tenía Lehman demasiada deuda?», en 2008. El agente dice bien que no lo sabe, pero no mira las cuentas ni explica que no las hay antes de 2009. Gasta cinco llamadas en otras tools | Texto de la skill, y algo de azar |
| pc3 | Respuesta correcta. Sacó el momentum con `get_momentum`; el examen solo admitía `comparar_acciones` | Error del examen, corregido |
| rf5 (reserva) | Dio 292.900 millones; la solución es 292.851. La tool redondea a cuatro cifras y el examen pedía ±5 millones | Error del examen, corregido después de abrir la reserva |

- **Las soluciones no salen de las tools.** Las de una empresa se calculan con los ficheros originales de la SEC; las de todo el
  índice, con las cifras sueltas de cada informe. Las del calendario leen la misma tabla que la tool.
- **Las 21 coinciden con lo que dan las tools** (`contrastar_empresas.py` lo repite con una orden).
- **Son pocas preguntas.** Con 20 de 21, el acierto real puede estar entre el 77 % y el 99 %.

### Un texto cambiado

En la skill `consultar_datos`, tras «No hay cuentas antes de 2009», se añade: «si te preguntan por una empresa en esas fechas, llama
a `get_fundamentales`, di que no hay cuentas anteriores a 2009 y no las busques en otras tools». Se midió con pf3 y con una pregunta
nueva, pf5 (General Motors en 2008):

| | Texto viejo | Texto nuevo |
|---|---|---|
| pf3 aprobadas | 2 de 3 | 3 de 3 |
| pf5 aprobadas | 2 de 2 | 3 de 3 |
| Explica que no hay cuentas antes de 2009 | 2 de 5 | 6 de 6 |
| Llamadas | de 3 a 7 | 1 |

La mejora clara es que lo explica y no da vueltas. En aprobadas, la diferencia puede ser azar.

### Las 104 preguntas anteriores

Con los datos hasta el 2026-12-24, sus soluciones salen iguales. Solo se ha rehecho **eq6** (PER de Microsoft): esperaba «sin dato»
y ahora hay cuentas. La solución es 25,03, y un agente nuevo la aprueba con un 10. Las otras 103 no se han vuelto a examinar.

## Examen ampliado: 104 preguntas

**102 de 104 aprobadas (98 %). Nota media: 9,90 sobre 10.** Ningún examen anulado. Las tools no han cambiado desde el examen de 40.

| Grupo | Aprobadas | Nota |
|---|---|---|
| **Todas** | **102 de 104** | **9,90** |
| Ajuste | 70 de 71 | 9,91 |
| Reserva, no vista hasta el final | 32 de 33 | 9,87 |
| Con campos | 60 de 62 | 9,93 |
| Abiertas | 42 de 42 | 9,85 |
| Macro | 21 de 21 | 9,93 |
| Equity | 20 de 20 | 10,00 |
| Risk | 22 de 22 | 9,95 |
| Portfolio | 19 de 21 | 9,70 |
| CIO | 20 de 20 | 9,90 |

- **La reserva sale casi igual que el ajuste.** No hay señal de que los textos estén hechos a medida de las preguntas conocidas.
- **Quitar ayudas no baja los aciertos, pero sí gasta más:** 4,7 llamadas por pregunta abierta frente a 1,8 con campos.
- **Por tool, 19 de 22 aprueban todo.** Las otras: `simular_cartera` 5 de 6, `get_riesgo` 5 de 6 y `get_momentum` 3 de 4. Las dos
  últimas, por la misma pregunta (po14). Cada tool es necesaria en 4 preguntas o más.

### Cuánto hay de azar

Se repitió una muestra fija de 20 preguntas (4 por agente, elegidas por sorteo antes de examinar): tres vueltas en total, contando
la del examen.

| | Vuelta 1 | Vuelta 2 | Vuelta 3 |
|---|---|---|---|
| Aprobadas | 20 de 20 | 20 de 20 | 20 de 20 |
| Nota | 9,90 | 9,93 | 9,90 |

- **Por repetir las mismas preguntas, la nota apenas se mueve:** 9,90 ± 0,01. Ninguna pregunta cambió de aprobada a suspensa.
- **Por haber elegido estas 104 y no otras, el margen es mayor:** 9,90 ± 0,07, y entre el 93,3 % y el 99,5 % de aprobadas. Es el
  margen que hay que citar. En la reserva sola va del 84,7 % al 99,5 %.
- **La muestra no incluye las dos preguntas falladas,** así que no dice si esas dos son azar.

Son márgenes del 95 %.

### Los dos fallos

| Pregunta | Qué pasó | Causa |
|---|---|---|
| po1 | «Desde enero de 2010»: el agente invirtió el 2009-12-31; la solución, el 2010-01-29. La peor caída sale −10,06 % en vez de −10,43 % | La pregunta y el texto de la tool son ambiguos. Contar enero entero también es razonable |
| po14 (reserva) | Pedía la peor caída en cinco años de FXI, que solo tenía tres de historia. El agente dio la cifra correcta (−21,26 %) en el texto, avisando, pero dejó vacío el campo | Corrección estricta: el campo cuenta y el texto no |

Ninguno de los dos es un dato inventado ni una tool mal elegida. Se quedan como suspensos: las reglas estaban escritas antes.

En las otras 102 solo se pierden puntos por una cosa: **pasarse de llamadas** (13 preguntas).

### Tres textos cambiados después

Salen solo de las preguntas de ajuste. Se aplicaron el mismo día, tras el examen.

| Dónde | Antes | Ahora |
|---|---|---|
| `simular_cartera`, campo `desde` | «se invierte al primer fin de mes» | «se invierte al primer fin de mes desde ese día. Para «desde enero de 2010» pasa 2010-01-01: invierte el 2010-01-29. Di en la respuesta el `desde` que devuelve la tool» |
| Skill `consultar_datos`, gasto | «Pide series sueltas solo si te falta algo» | Añade: «Antes de cada llamada nueva, piensa si puede cambiar tu respuesta; si no, contesta ya. Con cuatro llamadas suele sobrar» |
| Skill `consultar_datos`, tools ajenas | «Usa solo las que te aparezcan: no todos los agentes las tienen todas» | «Esta tabla es común a los cinco agentes y nombra tools que quizá no tengas. Antes de llamar a una, comprueba que está en tu lista; si no está, no la pruebes» |

Después se repitieron 34 preguntas: la muestra fija de 20, las otras que más llamadas gastaban y todas las de `simular_cartera`. Son
36 sesiones, porque po1 se preguntó tres veces ([notas](../../tests/herramientas/examen_agentes/resultados_2026-12-28_textos.json)).

| | Antes | Ahora |
|---|---|---|
| Aprobadas | 33 de 34 | 34 de 34 |
| po1 | falla 3 de 4 veces | aprueba 3 de 3 |
| Llamadas por pregunta, muestra fija de 20 | 4,0 · 3,6 · 3,5 (tres vueltas) | 3,1 |
| Sesiones que piden una tool ajena | 6 de 144 | 1 de 36 |

- **El arreglo de `desde` funciona:** las tres veces invierte el 2010-01-29 y lo dice.
- **Se gasta algo menos sin fallar más.** Es una sola vuelta: el ahorro real puede ser menor. En las preguntas abiertas el agente
  sigue pasando a menudo de cuatro llamadas.
- **El aviso de tools ajenas no se nota:** 1 de 36 es casi lo mismo que 6 de 144. No hace daño.
- **No es una prueba a ciegas.** Son preguntas ya vistas. Para medir otro cambio hacen falta preguntas nuevas.
- **Un falso fallo del corrector:** en ri12 no aceptaba la fecha escrita «24-09». Se ha arreglado el patrón; sin eso, la nota de
  las 34 sería 9,79 en vez de 9,82.

### Qué cambiaría con datos nuevos

La fecha de cada pregunta es fija, así que añadir meses no cambia las soluciones. Hay seis excepciones, marcadas con
`cambiaria_si` en el fichero de preguntas:

| Preguntas | Cambian si |
|---|---|
| ma7, ma19, ri20, ci19 | se acreditan las fechas de los documentos de bancos centrales. Hoy la respuesta buena es «no hay documento» |
| ci3 | se calcula el régimen más allá del 2026-05-29 |
| ma5 | se añade el PMI del ISM |

### Cómo se hizo y qué límites tiene

- **Preguntas:** las 40 de antes y 64 nuevas. Las nuevas traen más casos difíciles: encadenar tools, elegir entre parecidas,
  festivos, años noventa, quiebras, datos corregidos, preguntas sin respuesta y premisas falsas.
- **Abiertas (42):** como las haría una persona, sin campos y sin recordar que se puede dejar vacío.
- **Reserva (33):** la mitad de las preguntas nuevas de cada agente, por sorteo. Las 13 antiguas pasan a ajuste.
- **Soluciones:** calculadas leyendo los Parquet, sin las tools, antes de examinar. Otro agente revisó las 64 nuevas y coincidió en
  todas las cifras. También ajustó unos 30 patrones de texto.
- **El corrector se corrigió antes de abrir la reserva,** por tres falsos fallos vistos en ajuste: el 50 de «media de 50 sesiones»
  contaba como cifra inventada, no valía citar el fichero de la tool y «histórica» no casaba por la tilde. Sin ese arreglo, el
  ajuste daría 69 de 71 y 9,87. Después de abrir la reserva no se ha tocado nada.
- **Las abiertas se corrigen con más manga ancha.** Basta con que el texto contenga el dato y el aviso. El 42 de 42 dice que no hay
  errores de datos, no que las respuestas sean perfectas. Quien organiza el examen leyó la parte principal de las 42 y no vio
  ninguna aprobada con la conclusión equivocada.
- **ri19 es el caso más discutible.** La tool dice que abril de 2020 se parece a enero de 2016. El agente lo cuenta, pero en una
  de las vueltas aconseja no fiarse. Aprueba, y el consejo es sensato.
- **Solo se ha medido Sonnet, con una pregunta suelta cada vez.** No mide una conversación larga ni a los cinco agentes juntos.
- **El examen está cerca del techo.** Sirve para detectar si algo se estropea; para ver mejoras harían falta preguntas más duras.
- **Esta reserva ya está vista.** El próximo cambio de textos necesitará preguntas nuevas para medirlo a ciegas.

---

Lo que sigue es el examen anterior, de 40 preguntas.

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

Hacen falta `INGESTA_CORPUS_DIR` y `PYTHONPATH=src`. Si cambias un texto, repite primero las de ajuste y deja las de reserva
para el final. El corrector no enseña los fallos de la reserva si no se le pasa `--ver-reserva si`. Los tests normales no lanzan ningún modelo.
