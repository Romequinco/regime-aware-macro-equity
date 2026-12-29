# Arquitectura del sistema

Contexto: [README del TFM](README.md). Decisión de encuadre: [ADR-005](../decisions/ADR-005-reencuadre-tfm-multiagente.md).

## 1. Flujo general

```
FUENTES -> DATOS INDEXADOS -> TOOLS -> AGENTES -> SALIDA
```

| Capa | Contenido |
|---|---|
| **Fuentes** | Macro y política (Fed, FOMC, BCE, FMI) · empresas (SEC 10-K, 10-Q, calls) · riesgo sistémico (BIS, FSR, papers) · noticias y alternativos (GDELT, Polymarket, RSS) · mercado y macro (precios, volatilidad, crédito, tipos) |
| **Datos indexados** | Cuatro índices vectoriales con troceado distinto según el tipo de documento: **Macro** (por párrafo), **Equity** (por sección), **Risk** (trozos largos), **News** (trozos cortos); más una **base de series** con fecha de publicación |
| **Tools** | Caja de herramientas (§4): el RAG es una tool más, junto a datos y cálculos deterministas |
| **Agentes** | Macro, Equity, Risk, Portfolio y CIO, orquestados con LangGraph; deciden qué consultar y pueden encadenar búsquedas |
| **Salida** | Cartera y memo de inversión con registro de cada llamada y su fuente |

El detector de régimen (Fase 1) es la pieza que alimenta la tool `get_regimen`.

## 2. TimeGate dentro de cada tool

Todas las tools reciben la fecha de decisión y **no devuelven nada posterior a ella**. El mismo código sirve para el
backtest (fecha simulada) y para el modo en vivo (hoy). Consecuencias:

- El TimeGate no es un filtro externo sino parte de cada tool: un agente no puede saltárselo.
- Para series de mercado ya está implementado y testeado en la Fase 1: retrasos de publicación por serie
  (`regimenes.features.lags.LAG_PUBLICACION`, [ADR-003](../decisions/ADR-003-causalidad-calendario-estado-ranking.md))
  aplicados a la serie cruda antes de transformar, y validación *walk-forward*.
- Los documentos se indexan por su **fecha real de publicación** (p. ej. las actas del FOMC, unas tres semanas después de la reunión).
- **Limitación declarada de la Fase 1:** los lags fijos no equivalen a los *vintages* en tiempo real (ALFRED); las series
  macro revisadas pueden contener información posterior (ADR-003). En la Fase 2 ya está resuelto para los agentes:
  `get_serie` sirve los vintages exactos de ALFRED de las series revisables (Tema 1,
  [`src/ingesta/mercados_series`](../../src/ingesta/mercados_series/README.md)). Reevaluar el detector con vintages es
  una pregunta abierta del [plan de datos](../fase2/plan_datos.md#8-preguntas-abiertas).

## 3. Anatomía de un agente

| Pieza | Pregunta | Qué es | Analogía |
|---|---|---|---|
| **Conocimiento** (datos indexados) | ¿Qué puede consultar? | Documentos y series preparados offline: troceados, vectorizados y con fecha de publicación. No hace nada por sí mismo | La biblioteca y el archivo del analista |
| **Tools** | ¿Qué puede hacer? | Funciones que el agente decide llamar: buscar en un índice, leer una serie, optimizar una cartera. Todas reciben la fecha | El terminal y la calculadora |
| **Skills** | ¿Cómo debe hacerlo? | Instrucciones de experto escritas por nosotros, que el agente carga cuando las necesita: pasos, criterios y formato de salida | El oficio y los manuales internos |

Conocimiento offline no es lo mismo que skills. Las tres piezas se pueden versionar y evaluar por separado.
Ejemplo de skill: «leer un comunicado FOMC» (comparar con el anterior, detectar cambios de lenguaje, clasificar hawkish/dovish y citar).

## 4. Catálogo de tools

Cada tool aplica el TimeGate con `fecha`. Las marcadas **D** son deterministas (el LLM no calcula pesos).

| Tool | Fuente / qué devuelve | Macro | Equity | Risk | Portfolio | CIO |
|---|---|:---:|:---:|:---:|:---:|:---:|
| `buscar_macro(q, fecha)` | Fed, FOMC, BCE, FMI, Beige Book | x | | | | |
| `buscar_filings(tk, q, fecha)` | SEC EDGAR: 10-K, 10-Q, 8-K, earnings calls | | x | | | |
| `buscar_riesgo(q, fecha)` | BIS Quarterly, FSR Fed/BCE, papers de crisis | | | x | | |
| `buscar_noticias(q, fecha)` | GDELT, RSS Reuters/FT | x | x | | | |
| `get_serie(id, fecha)` | Base curada del Tema 1: VIX, spreads, curva, IPC, paro, factores, valoración... | x | x | x | x | x |
| `get_precios(tk, fecha)` | Precios curados (Yahoo y Coinbase): ETF, acciones, índices, futuros | x | x | x | x | x |
| `get_proyeccion(id, fecha)` | Proyecciones SEP del FOMC (última edición visible) | x | | | x | x |
| `buscar_series(q, fecha)` | Catálogo del Tema 1: qué series y tickers existen a la fecha (sin valores) | x | x | x | x | x |
| `get_fundamentales(tks, fecha)` | SEC XBRL: ventas, márgenes, deuda, PER; con las cifras de cada fecha | | x | x | | |
| `comparar_fundamentales(medida, fecha)` | Las cuentas de todos los miembros del S&P 500 de ese día, ordenadas | | x | | x | |
| `get_calendario(fecha)` | Publicaciones macro y reuniones de bancos centrales ya anunciadas | x | | x | x | x |
| `get_polymarket(evento, fecha)` | Probabilidad implícita de eventos de cola | | | x | | |
| `get_regimen(fecha)` | Detector de régimen (Fase 1): estado, probabilidad de crisis, días en el estado y consenso del resto de detectores (§5) | x | | x | x | x |
| `composite_score(bucket, fecha)` **D** | Ranking del bucket: fundamental 40 · momentum 35 · calidad 25 | | x | | | |
| `riesgo_cartera(pesos, fecha)` **D** | Vol ex-ante, VaR, estrés por escenarios | | | x | x | |
| `optimizar_cartera(motor, fecha)` **D** | Risk parity, mínima varianza, máxima diversificación | | | | x | |
| `comprobar_limites(pesos)` **D** | Límites institucionales y alertas | | | | x | x |
| `ajustar_pesos(Δ ≤ 5 pp)` | Desviación acotada y registrada | | | | | x |
| `verificar_citas(memo)` | Cada afirmación respaldada por una fuente recuperada | | | | | x |

Los parámetros del `composite_score` (40/35/25) vienen de la propuesta y su universo está **pendiente de análisis**
(ver [lineas_abiertas.md](lineas_abiertas.md)). Los datos alternativos candidatos a nuevas tools están en
[datos_alternativos.md](../fase2/datos_alternativos.md).

## 5. Contrato provisional de `get_regimen(fecha)`

Salida de la Fase 1. Ya está implementada y es **provisional**: la lógica está en
[`src/regimenes/regimen/tool.py`](../../src/regimenes/regimen/tool.py), el detector por pista en
[`configs/regimen.yaml`](../../configs/regimen.yaml) (hoy D06 en la pista A y D05 en la B) y la tool tipada que ven
los agentes en [`src/herramientas/regimen.py`](../../src/herramientas/regimen.py). Está registrada para los agentes
Macro, Risk, Portfolio y CIO. La regla definitiva se congela en el notebook `21_decision_final` (futura ADR-006) y se
valida en `22_pseudolive`.

Entrada: la `fecha` de la decisión, que pone el sistema y nunca el LLM, y una `pista` opcional (`A` o `B`); sin
`pista`, se usa la B desde el inicio de su OOS y la A antes.

Salida (`SalidaRegimen`):

| Campo | Contenido |
|---|---|
| `tool`, `fecha_consulta` | Comunes a todas las tools (`SalidaTool` de [`src/herramientas/contrato.py`](../../src/herramientas/contrato.py)) |
| `citas` | Panel OOS del detector con su SHA-256 y, si hay contexto, los dos ficheros del consenso |
| `avisos` | «régimen provisional hasta la ADR-006» mientras `provisional` sea verdadero |
| `fecha_dato` | Última sesión con dato visible (≤ `fecha`); fines de semana y festivos se resuelven al último día hábil |
| `pista`, `detector` | Pista y detector efectivos |
| `estado` | Hoy `calma` o `crisis`: `crisis` es el estado canónico de crisis del detector y cualquier otro se publica como `calma` |
| `estados_posibles` | Los estados expuestos, hoy `[calma, crisis]` |
| `prob_crisis` | Probabilidad de crisis del detector, o nulo si no la da. El estado no sale de umbralizarla: con histéresis se puede seguir en crisis con probabilidad baja |
| `dias_en_estado` | Sesiones consecutivas en el estado publicado, contando `fecha_dato` (mínimo 1) |
| `dias_en_estado_censurado` | Verdadero si la racha llega al inicio del panel (la cuenta real podría ser mayor) |
| `provisional` | Verdadero hasta la ADR-006 |
| `contexto` | Consenso del resto de detectores no supervisados en `fecha_dato` (fusión online del ADR-011): `prob_crisis_consenso`, `estado_consenso`, `detectores_en_crisis`, `detectores_total`, `confianza` (acuerdo con el principal, no una probabilidad calibrada), `coincide_consenso` y `lectura`; nulo si faltan sus ficheros |

- Solo usa información publicada hasta `fecha` (TimeGate): lee los paneles walk-forward OOS del benchmark, sin
  ajustar ni recalcular nada.
- **Convención de fecha.** La fila de `fecha` usa los datos al cierre de `fecha` (la rentabilidad y los niveles del
  propio día; ver el docstring de `regimenes.regimen.tool`), así que quien decida a ese mismo cierre o durante la
  sesión debe pedir `t − 1`.
- **Ejecución (decidido el 2026-11-17): se decide tras el cierre de `t` y se opera en `t + 1`.** Los agentes llaman a
  `get_regimen(t)` después del cierre (hora de decisión 16:30 ET del contrato de datos) y la orden se ejecuta en la
  sesión siguiente; **nunca** al mismo cierre de `t`, que sería usar un dato que a esa hora no existía. `get_regimen`
  no cambia: la regla vive en el motor de backtest de la Fase 4, con un test que la garantice.
  **Precio de ejecución (decidido el 2026-11-21, saneado P08 del Tema 1):**
  - **Apertura de `t + 1`**: en cada instrumento, la primera sesión con fecha posterior a `t`, a su apertura (la orden
    se deja puesta por la noche). Los precios curados del Tema 1 tienen apertura salvo donde no vale como precio
    ejecutable (velas planas de relleno anuladas, rellenos de huecos, fondos con valor liquidativo e índices).
  - **Reserva: si esa sesión no tiene apertura, su cierre (el de `t + 1`), con aviso. Nunca el cierre de `t`.**
  - Instrumentos de otro horario o divisa: su propia sesión siguiente a `t` y el FX visible en la fecha de valoración
    (`divisas`, BCE y Fed H.10). Mientras la vela de ejecución de algún instrumento no está publicada, la cartera se
    valora con la composición anterior.
  - **Sensibilidad:** repetir el backtest ejecutando al cierre de `t + 1` (más conservador y solo necesita cierres).
    La diferencia entre las dos mide el coste del salto de apertura.
  - Implementado en `ingesta.mercados_series.cartera.baselines` (`simular(ejecucion="apertura_t1" | "cierre_t1")`,
    función reutilizable `precio_ejecucion`, con tests); los *baselines* ya usan esta convención y la antigua (al
    cierre de `t` con señal `sesion < t`) queda solo para comparar (`ejecucion="cierre_t"`). El motor de la Fase 4
    debe usar la misma regla.
- **Lo que fijará la ADR-006:** el detector final, los estados definitivos (si se añade `alerta`; correspondencia de
  trabajo con la máquina de fusión `regimenes.fusion`: calma ≈ *normal*, alerta ≈ *vigilancia*, crisis ≈
  *confirmado*) y la definición exacta de la probabilidad que se publica. El contrato tipado de
  `src/herramientas/regimen.py` no debería cambiar con el detector.

## 6. Los cinco agentes

Los parámetros numéricos de este apartado (motores, vol objetivo, límites, ±5 pp, composite 40/35/25) proceden de la
presentación al tutor: son **diseño propuesto, sujeto a revisión**. Los ejemplos del 16-mar-2020 de la presentación son
**ilustrativos** (maqueta, no resultados).

### Macro Agent — el economista

*¿Qué están haciendo los bancos centrales y en qué punto del ciclo estamos?*

- **Tools:** `buscar_macro`, `get_serie`, `buscar_noticias`, `get_regimen`.
- **Skills:** leer un comunicado FOMC/BCE (cambios de lenguaje, hawkish/dovish), leer la curva de tipos y el ciclo, citar siempre la frase fuente.
- **Condicionado por el régimen:** calma → ciclo, inflación y sesgo de política; alerta → señales de giro (curva, crédito, empleo); crisis → respuesta de emergencia y liquidez.

### Equity Agent — el analista de empresas

*Dentro de lo que el régimen favorece, ¿qué empresas elegir y cuáles evitar?*

- **Tools:** `composite_score`, `buscar_filings`, `get_fundamentales`, `get_precios`, `buscar_noticias`.
- **Skills:** comparar «Risk Factors» entre dos 10-K consecutivos, detectar red flags contables (accruals, auditor, reexpresiones), escribir una tesis de 3 líneas con citas.
- **Condicionado por el régimen:** calma → más peso a momentum y crecimiento; alerta → calidad (balance y estabilidad); crisis → solo defensivas, liquidez y poca deuda.

### Risk Agent — el gestor de riesgos

*¿Qué puede salir mal, cuánto podría costar y a qué episodio se parece esto?*

- **Tools:** `get_regimen`, `get_serie` (VIX, spread HY-IG, correlación acciones-bonos), `buscar_riesgo`, `get_polymarket`, `riesgo_cartera`.
- **Skills:** buscar análogos históricos, test de estrés por escenarios, leer probabilidades de Polymarket con cautela (volumen).
- **Condicionado por el régimen:** calma → vigilar riesgos de cola infravalorados; alerta → buscar análogos y estresar la cartera; crisis → proponer de-risking y su intensidad.

### Portfolio Agent — el constructor de carteras

*Con el régimen y los tres informes, ¿qué pesos concretos ponemos?*

- **Tools:** `get_regimen`, `optimizar_cartera` (covarianza Ledoit-Wolf, ventana de 252 días en el diseño propuesto), `riesgo_cartera`, `comprobar_limites`, `get_precios`.
- **Skills:** traducir los informes a restricciones (excluir, limitar), elegir el motor por regla sin discrecionalidad, explicar el turnover y los costes.
- **Condicionado por el régimen (diseño propuesto):**

| Régimen | Motor | Vol objetivo |
|---|---|:---:|
| Calma | Risk parity | 15 % |
| Alerta | Máxima diversificación | 10 % |
| Crisis | Mínima varianza, más liquidez | 7 % |

- **Límites (diseño propuesto):** 5 % por acción, 15 % por ETF, 30 % por sector, 5 % mínimo de liquidez. En el producto final los límites los fija el perfil del cliente ([cliente_y_carteras.md](cliente_y_carteras.md)).

### CIO Agent — el comité de inversión

*¿Cuál es la decisión final y cómo se explica a un comité?*

- **Tools:** estado del grafo (informes estructurados de los otros cuatro), `get_regimen`, `ajustar_pesos` (Δ ≤ 5 pp, desviación registrada con su motivo), `comprobar_limites`, `verificar_citas`.
- **Skills:** redactar un memo institucional (plantilla fija), contrastar agentes que discrepan, no afirmar nada sin cita.
- **Condicionado por el régimen:** calma → memo breve que prioriza el coste; alerta → contrasta opiniones discrepantes; crisis → memo detallado con plan de reentrada.
- **Salvaguarda:** ningún ajuste puede saltarse un límite (comprobación determinista).
