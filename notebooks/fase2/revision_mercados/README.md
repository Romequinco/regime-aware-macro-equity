# Revisión externa del Tema 1 · PRUEBA, no es parte del pipeline

> **Esto es una prueba de revisión.** Ni `src/`, ni los tests, ni la CI, ni las tools de los agentes importan nada de
> esta carpeta, y esta carpeta **no escribe nunca** en el corpus (`INGESTA_CORPUS_DIR`) ni en `results/`. Se guarda
> para la memoria del TFM: es el examen visual de los datos numéricos del Tema 1, variable a variable, antes de
> darlos por cerrados y subirlos a AWS.

## Qué hay

| Fichero | Qué es |
|---|---|
| `01_boceto_10_variables.ipynb` | Boceto del examen con **10 variables**, una sección por variable. Sirve para validar el diseño antes de pasarlo a las 506 series |
| `examen/` | Código de la revisión, solo lectura. El notebook lo importa con `sys.path`; no es un paquete instalable |
| `examen/variables.py` | Las 10 variables, por qué está cada una (qué caso prueba) y los picos revisados a mano |
| `examen/contrato.py` | Columnas de la tabla larga, ventanas (historia completa frente a 2007–corte) y carpeta de caché |
| `examen/datos.py` | Qué se examina: la base curada si hay corpus; si no, la muestra pública |
| `examen/generico.py` | Medidas iguales para todas: cobertura, huecos, nulos por tipo, saltos (z robusto local, picos aislados), rachas planas, retraso, métodos de fecha, revisión de la variación, invariantes del TimeGate (con la tool real `get_serie`), doble ventana y semáforo |
| `examen/muestra_eeuu.py`, `examen/alfred.py` | Muestra pública de ALFRED (formulario de descarga, sin clave) y las medidas de ALFRED: calendario de vintages, patrón del publicador, cierres del Gobierno, calendario oficial del G.17, retraso, revisiones, abanicos, lo anterior a ALFRED, cambios de base, relleno de historia, horas, excepciones de las diarias y dobles cálculos (agente 1) |
| `examen/muestra_no_eeuu.py`, `examen/no_eeuu.py` | Muestra de Eurostat y la OCDE fechada con el código del repo, Real-Time Database del BCE y ALFRED como referencias de vintages, fuga de revisiones medida, exceso de prudencia, ediciones del CLI y metadatos del catálogo (agente 2). Desde el 2026-12-22, HICP_EA y PIB_EA se examinan con el cargador nuevo del pipeline (`fuentes.bce_rtd`, por vintage) y la serie de Eurostat de antes queda como contraste («ANTES»); la referencia del RTD sigue siendo el parseo propio de la revisión, sobre los mismos CSV crudos si ya están descargados |
| `examen/especificos.py` | Junta las medidas específicas de cada variable y lo que añaden al semáforo |
| `examen/precios.py` | Precios y sesgo de supervivencia en agregado, con las tablas de metadatos del Tema 1 |
| `examen/graficos.py`, `examen/ficha.py`, `examen/vista.py` | Ficha de 4 paneles, abanico de vintages, mapa de cobertura y cómo se enseña cada variable |

## De dónde salen los datos

1. **En el PC con el corpus** (`INGESTA_CORPUS_DIR` apunta a `D:/tfm_corpus`): el examen lee la **base curada**, que es
   lo que ven los agentes, y además la contrasta con una descarga pública independiente.
2. **Sin el corpus** (por ejemplo, en una sesión en la nube): el examen usa solo la **muestra pública**: las mismas
   variables bajadas de ALFRED, Eurostat, el BCE y la OCDE, fechadas con reglas sencillas y documentadas. Sirve para
   ver el diseño y para medir ALFRED y las revisiones; **no es la base curada**. El notebook dice en su cabecera qué
   origen ha usado.

La caché de las descargas va fuera del repositorio (`REVISION_CACHE`; por defecto `<corpus>/revision_mercados/` o
`~/.cache/revision_mercados/`).

## Cómo se hizo el boceto

Dos agentes en paralelo, cada uno con sus ficheros: el agente 1, EE. UU. y ALFRED; el agente 2, fuera de EE. UU. Las
medidas comunes, la ficha y el notebook los hizo el coordinador. El hallazgo principal de cada agente (DGS10 en
2005-2012 y el PIB de la zona euro) se comprobó además con una petición independiente o con una segunda referencia
(ALFRED frente a la RTD del BCE).

## Licencias

Las 10 variables del boceto se eligieron para que sus gráficos se puedan publicar: datos del Gobierno de EE. UU.
(BLS, BEA, Fed, DOL; dominio público) servidos por ALFRED, y Eurostat, BCE y OCDE (reutilización con cita). Las
series con copyright de terceros que hay en FRED (Cboe, ICE, Moody's, S&P) y los precios de Yahoo **no** deben salir
con valores en un notebook versionado: en la pasada final, sus fichas se generan solo en local.

## Cómo se ejecuta

```bash
python -m pip install -e ".[dev,ingesta-mercados]" -c constraints.txt
jupyter nbconvert --to notebook --execute --inplace notebooks/fase2/revision_mercados/01_boceto_10_variables.ipynb
```
