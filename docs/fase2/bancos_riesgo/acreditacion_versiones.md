# Por qué `buscar_publicaciones` no devuelve ningún documento

Investigado el 2026-12-28, solo leyendo. **No se ha cambiado nada del Tema 2 ni se ha relajado ningún filtro.**

## En corto

- Los 7.518 documentos del catálogo de S3 (y los 7.326 de la copia del repositorio) tienen `apto_historico_acreditado` en falso.
- No es un fallo del filtro. Falta un dato: **ningún recolector de estos bancos rellena la evidencia de versión**.
- Con evidencia que ya está guardada dentro de los originales se podrían acreditar **unos 3.100 documentos**, de 6.795 con el
  texto completo y la fecha clara. Es una estimación: se ha leído una muestra, no todos.
- El filtro acierta al no fiarse de `fecha_publicacion`. Hay documentos fechados semanas antes de existir.

## Qué lo calcula

`disponibilidad()`, en `src/ingesta/bancos_riesgo/sonda/corpus.py`, exige todo esto:

1. Texto completo, sin OCR pendiente y con el original guardado. Lo cumplen 6.858.
2. `evidencia_version` con algún texto. **No lo cumple ninguno.**
3. `version_acreditada` verdadero y una fecha con día u hora y zona (`available_at()`, en `temporal.py`). **No lo cumple ninguno.**

`runner.py` pone `version_acreditada` en falso y `evidencia_version` vacía por defecto. En todo el código, solo el recolector de
arXiv pone la primera en verdadero, y tampoco escribe la segunda. Los documentos de los bancos se quedan con los valores por
defecto.

## Qué falta para acreditar una fecha

La pregunta es: ¿este texto, tal como lo bajamos en 2026, ya existía así el día que dice? La fecha impresa no lo demuestra,
porque una página se puede corregir después. Tampoco se guardó la cabecera `Last-Modified` al descargar.

La evidencia que sí está guardada es la **fecha de última modificación que lleva el propio original**:

| Dónde está | Documentos aprovechables | Muestra leída | Con fecha de modificación |
|---|---|---|---|
| Página de la Fed, «Last Update» | 1.523 | 45 | 45 |
| Metadatos del PDF (ocho emisores) | 1.413 | 322 | 319 |
| Página del Banco de Canadá, `last_modified_date` | 203 | 36 | 36 |
| **Total** | **3.139** | **403** | **400** |

La muestra de PDF incluye alguno sin texto completo o sin día exacto, que hoy no serían aprovechables.

En los otros 3.656 no he encontrado ninguna fecha de modificación: 2.161 discursos del BCE que vienen de un único CSV, 568 páginas
del Banco de Japón, 529 del BCE, 169 fichas del Banco Central de Brasil, 121 páginas del Banco de Inglaterra, 94 de la India y 14
de Suiza. Para esos haría falta otra fuente, como una copia archivada de la época.

## Por qué no basta con dar por buena `fecha_publicacion`

En la muestra, 76 originales se modificaron más de un día después de su `fecha_publicacion`:

- **Ruedas de prensa de la Fed:** la transcripción lleva la fecha del día de la rueda, pero en 10 de las 14 leídas el PDF es de entre 8 y 28 días
  después. Con esa fecha, un agente leería un texto que aún no existía.
- **Proyecciones del BCE:** el PDF es de 4 a 18 días después.
- **Informe de estabilidad financiera de la Fed de noviembre de 2024:** el PDF guardado es de marzo de 2026.
- **Banco de Canadá:** 23 de las 36 páginas se tocaron más de un mes después. Puede ser solo un cambio de diseño, pero no se sabe.

## Propuesta para el Tema 2

1. Al normalizar, leer la fecha de modificación del original y guardarla en `evidencia_version`, con su origen.
2. Disponible desde el día siguiente a la **más tardía** de las dos fechas: publicación o modificación. Así un documento puede
   verse tarde, nunca antes.
3. Lo que no tenga esa fecha sigue sin acreditar.
4. En las próximas descargas, guardar también `Last-Modified` y `ETag`.

No hace falta volver a descargar nada de las webs de los bancos para los puntos 1 a 3: los originales están en S3.

**Límite:** la fecha la escribe el propio emisor. Es una evidencia razonable, no una prueba. El dueño del tema decide si basta.

Aparte: cada llamada a `buscar_publicaciones` baja el catálogo entero (12 MB). Con la red cargada tardó entre 79 y 141 segundos.
Convendría guardarlo en memoria o en disco.
