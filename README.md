# VoltRoute Quito

Agente local de planificación y replanificación de viajes eléctricos en una red urbana simulada de Quito. Calcula el consumo por tramo, verifica la reserva de batería y permite una parada de carga compatible. La interfaz muestra el mapa, el perfil de elevación y batería y el estado de la simulación. Una congestión vial puede cambiar la ruta más rápida aunque el origen y el destino se mantengan.

## Inicio rápido en Windows

Con Python 3.11 o posterior y Ollama abierto, ejecuta desde la carpeta del repositorio:

```powershell
ollama pull gemma4:e4b
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m streamlit run app/app.py
```

El segundo comando usa Python 3.12. Si instalaste otra versión compatible, selecciona esa versión con `py`. Abre `http://localhost:8501` y escribe «Quiero ir de Quitumbe a Bicentenario con 18% de batería y reserva mínima del 15%». Si el plan incluye una estación, confirma la parada en el panel lateral para iniciar la simulación. El selector también ofrece el modo determinista.

## Requisitos y evidencia

| Requisito | Evidencia |
| --- | --- |
| R1–R3 | [Tres ChatPromptTemplates](agent/prompts.py), ejemplos few-shot y [cadena LCEL de extracción con validación Pydantic](agent/llm.py). |
| R4–R5 | [RunnableParallel](agent/nodes.py) para mínimo tiempo y máxima batería al llegar. El [router](agent/graph.py) dirige la consulta a `plan`, `compare`, `replan` o `clarify`. |
| R6–R8 | Memoria conversacional por `thread_id` en SQLite, `StateGraph` tipado, retorno explícito de `check_reserve` a `plan` y [herramienta Python](core/planner.py) que consulta el corredor y las estaciones locales. |
| R9–R11 | `ExtractedRequest` valida origen, destino, batería y reserva. Inferencia por Ollama y [parámetros de muestreo por nodo](config.yaml). |
| R12 | **Human-in-the-loop.** El [simulador](app/app.py) espera confirmación o rechazo de la parada propuesta. El control también aplica cuando una incidencia obliga a elegir otra estación. |
| R13 | [Streamlit](app/app.py) con chat, mapa, simulador y trazas. |

## Evaluación reproducible

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m eval.run_eval --mock --out-md eval/results_urbano_mock.md --out-csv eval/results_urbano_mock.csv
.\.venv\Scripts\python.exe -m eval.run_eval --models gemma4:e4b --out-md eval/results_urbano_gemma.md --out-csv eval/results_urbano_gemma.csv
.\.venv\Scripts\python.exe -m eval.experiments
```

La batería fija tiene [22 escenarios](scenarios), incluidos casos ambiguos, incidencias y una reserva inviable. El modo determinista permite comprobar el flujo sin inferencia. Los resultados `v1.1` y `v1.2` pertenecen a la versión interprovincial. Los archivos `*_urbano*` corresponden al nuevo escenario. E1 compara tres perfiles de muestreo en tres repeticiones, E2 compara tres estrategias de prompting y E3 mide el efecto de la memoria con el mismo modelo de extracción.

Las [mediciones de E1–E3](eval/experiments_urbano.json) y la [evaluación determinista](eval/results_urbano_mock.md) respaldan el [informe IEEE](output/pdf/voltroute-quito.pdf). El [video de demostración](report/VoltRoute-Quito-demo.mp4) cubre las cuatro rutas del agente.

## Fallo documentado y regresión

El caso `s22` pide salir de Quitumbe con 10 % y mantener 20 %. La versión inicial descartaba rutas dentro del cálculo y concluía sin pasar por una arista de reintento. En la versión actual, la [traza ejecutada](eval/reserve_trace_urbano.json) registra `extract → plan → branch_min_time / branch_max_soc → check_reserve → plan → branch_min_time / branch_max_soc → check_reserve → explain`. La segunda búsqueda recibe la restricción de 20 % y amplía la búsqueda. Agotados los dos intentos, el agente informa que el viaje es inviable. La prueba `test_reserve_violation_is_replanned_once_with_constraint_feedback` verifica la traza y el límite.

## Alcance

El modelo usa 10 sectores reconocibles de Quito, 18 tramos bidireccionales y cuatro estaciones simuladas. El [mapa municipal de centralidades](https://zonales.quito.gob.ec/wp-content/uploads/PMDOT-2021-2033-1.pdf#page=113) sirve de referencia para los sectores. Las conexiones, coordenadas aproximadas, tiempos de viaje y estaciones se diseñaron para el experimento. El botón **Tráfico Centro–El Ejido (+15 min)** hace visible un desvío vía La Floresta. Para probarlo, inicia un recorrido Centro Histórico → Bicentenario con 90 % y reserva de 15 %, y activa el evento antes de avanzar. Las bases de datos de Quito se crean por separado en `data/`. Se usa un perfil fijo de vehículo de 60 kWh con conector CCS2 y carga objetivo del 80 %. La batería estimada sirve para el prototipo académico.
