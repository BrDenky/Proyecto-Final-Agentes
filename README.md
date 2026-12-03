# VoltRoute Quito

Agente local de planificación y replanificación de viajes eléctricos en una red urbana simulada de Quito. Calcula el consumo por tramo, verifica la reserva de batería y permite una parada de carga compatible. La interfaz muestra el mapa, el perfil de elevación y batería y el estado de la simulación. Una congestión vial puede cambiar la ruta más rápida aunque el origen y el destino se mantengan.

## Inicio rápido en Windows

Con Python 3.12 (o 3.11+, cambiando la versión en `py -3.12`) y Ollama abierto, ejecuta desde la carpeta del repositorio:

```powershell
ollama pull gemma4:e4b
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m streamlit run app/app.py
```

Como alternativa a `pip install -e`, `pip install -r requirements.txt` instala las mismas dependencias. Abre `http://localhost:8501` y escribe «Quiero ir de Quitumbe a Bicentenario con 18% de batería y reserva mínima del 15%». Si el plan incluye una estación, confirma la parada en el panel lateral para iniciar la simulación. El selector también ofrece el modo determinista.

### Mapa animado

Las rutas siguen las calles reales (geometría de OpenStreetMap precalculada con OSRM en `data/road_geometry.json`). Con **Modo animado** activado, un vehículo recorre la ruta, deja una estela coloreada con la batería real, se detiene a cargar en la estación y muestra la replanificación cuando ocurre un evento. **Seguir vehículo** acerca la cámara y **Mapa clásico (estático)** vuelve al mapa pydeck anterior. El simulador en Python decide posición, batería, carga y eventos; el [componente del mapa](app/route_map/map.js) solo interpola entre los estados que recibe. deck.gl y MapLibre se sirven desde `app/static/vendor/`, así que el mapa funciona sin CDN; sin internet solo falta el fondo cartográfico.

Si cambias `data/nodes.csv` o `data/segments.csv`, regenera la geometría con `.\.venv\Scripts\python.exe scripts/fetch_road_geometry.py`. Un tramo sin geometría se dibuja en línea recta.

## Requisitos y evidencia

| Requisito | Evidencia |
| --- | --- |
| R1–R3 | [Tres ChatPromptTemplates](agent/prompts.py) y 11 ejemplos few-shot. [Cadenas LCEL secuenciales](agent/llm.py): `prompt \| ChatOllama \| PydanticOutputParser \| RunnableLambda` (extracción) y `prompt \| ChatOllama \| StrOutputParser \| limpieza \| verificación` (explicación). |
| R4–R5 | [RunnableParallel](agent/nodes.py) para mínimo tiempo y máxima batería al llegar. El [router](agent/graph.py) dirige la consulta a `plan`, `compare`, `replan` o `clarify`. |
| R6–R8 | Memoria conversacional por `thread_id` en SQLite, `StateGraph` tipado, retorno explícito de `check_reserve` a `plan` y [herramientas LangChain](agent/tools.py) `search_ev_routes` y `diagnose_route` (`StructuredTool` con argumentos Pydantic) que consultan la red y las estaciones en SQLite. |
| R9–R11 | `ExtractedRequest` valida origen, destino, batería y reserva. Inferencia por Ollama y [parámetros de muestreo por nodo](config.yaml). |
| R12 | **Human-in-the-loop.** El [simulador](app/app.py) espera confirmación o rechazo de la parada propuesta. El control también aplica cuando una incidencia obliga a elegir otra estación. |
| R13 | [Streamlit](app/app.py) con chat, mapa animado sobre calles reales, simulador y trazas. |

## Evaluación reproducible

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m eval.run_eval --mock --out-md eval/results_urbano_mock.md --out-csv eval/results_urbano_mock.csv
.\.venv\Scripts\python.exe -m eval.run_eval --models gemma4:e4b --out-md eval/results_urbano_gemma.md --out-csv eval/results_urbano_gemma.csv
.\.venv\Scripts\python.exe -m eval.experiments
```

La batería fija tiene [22 escenarios](scenarios), incluidos casos ambiguos, incidencias y una reserva inviable. El modo determinista comprueba el flujo sin inferencia y [results_urbano_gemma.md](eval/results_urbano_gemma.md) evalúa el agente completo con `gemma4:e4b`. Los archivos `results.md`/`results.csv` pertenecen a la versión interprovincial anterior y `experiments_urbano_piloto.json` a un piloto de cuatro casos. E1 ejecuta el nodo `extract` real con tres perfiles de muestreo sobre los 22 escenarios y tres repeticiones; E2 compara zero-shot, few-shot y CoT con el mismo esquema; E3 mide el efecto de la memoria en las cinco conversaciones de varios turnos. `python report/tables.py --urban` regenera las tablas del informe.

Las [mediciones de E1–E3](eval/experiments_urbano.json) y la [evaluación determinista](eval/results_urbano_mock.md) respaldan el [informe IEEE](output/pdf/voltroute-quito.pdf). El [video de demostración](report/VoltRoute-Quito-demo.mp4) cubre las cuatro rutas del agente.

## Fallo documentado y regresión

El caso `s22` pide salir de Quitumbe con 10 % y mantener 20 %. La versión inicial descartaba rutas dentro del cálculo y concluía sin pasar por una arista de reintento. En la versión actual, la [traza ejecutada](eval/reserve_trace_urbano.json) registra `extract → plan → branch_min_time / branch_max_soc → check_reserve → plan → branch_min_time / branch_max_soc → check_reserve → explain`. La segunda búsqueda recibe la restricción de 20 % y amplía la búsqueda. Agotados los dos intentos, el agente informa que el viaje es inviable. La prueba `test_reserve_violation_is_replanned_once_with_constraint_feedback` verifica la traza y el límite.

## Alcance

El modelo usa 10 sectores reconocibles de Quito, 18 tramos bidireccionales y cuatro estaciones simuladas. El [mapa municipal de centralidades](https://zonales.quito.gob.ec/wp-content/uploads/PMDOT-2021-2033-1.pdf#page=113) sirve de referencia para los sectores. Las conexiones, coordenadas aproximadas, tiempos de viaje y estaciones se diseñaron para el experimento. El botón **Tráfico Centro–El Ejido (+15 min)** hace visible un desvío vía La Floresta. Para probarlo, inicia un recorrido Centro Histórico → Bicentenario con 90 % y reserva de 15 %, y activa el evento antes de avanzar. Las bases de datos de Quito se crean por separado en `data/`. Se usa un perfil fijo de vehículo de 60 kWh con conector CCS2 y carga objetivo del 80 %. La batería estimada sirve para el prototipo académico.
