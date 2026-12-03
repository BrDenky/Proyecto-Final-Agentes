# VoltRoute — Informe Técnico del Proyecto

Este documento registra la versión inicial, con 15 escenarios y prompts `v1.1`. La adaptación a Quito urbano se describe en el [informe IEEE](output/pdf/voltroute-quito.pdf) y el [README](README.md).

**Asignatura:** Agentes de Inteligencia Artificial  
**Equipo:** Harolt Farinango (`1722750310`) · Mateo Pilaquinga (`1727158923`)  
**Fecha:** 25/11/2026  

---

## 1. Resumen ejecutivo y principio de diseño

**VoltRoute** es un sistema multi-etapa de planificación y replanificación de rutas para vehículos eléctricos (EV) en un corredor montañoso simulado de la Sierra del Ecuador (Quito–Cuenca). Su principio arquitectónico central es:

> **El LLM interpreta y explica; el código determinista decide.**

- El modelo de lenguaje local (servido en CPU mediante **Ollama** y **LangChain** con salida estructurada `json_schema` y prompts *few-shot*) únicamente (1) extrae la intención del conductor, los parámetros del viaje y reportes de incidencias, y (2) redacta la explicación final en español a partir del JSON calculado.
- Toda la lógica de física energética, compatibilidad de conectores, cálculo de rutas candidatas, tiempos de carga/espera y factibilidad se ejecuta en Python puro determinista (`core/`), verificada exhaustivamente contra un oráculo de fuerza bruta (`core/oracle.py`).

---

## 2. Arquitectura e implementación

### 2.1 Grafo de estados (`agent/`)
La orquestación se implementa en **LangGraph** (`agent/graph.py`) con persistencia de sesión en SQLite (`SqliteSaver` sobre `data/checkpoints.db`, configurado con `check_same_thread=False`):

```text
START -> extract -> router -+-> clarify --------------------------> END
                            +-> replan -> plan -+-> branch_min_time -+-> select -> explain -> END
                            +-> plan -----------+-> branch_max_soc  -+
                            +-> compare --------+
```

- **Memoria de sesión:** permite conversaciones multi-turno (completar datos faltantes, cambiar a comparación o reportar un corte de estación a mitad de ruta manteniendo destino y reserva).
- **Ramas paralelas:** `branch_min_time` y `branch_max_soc` se ejecutan en paralelo sobre el mismo conjunto de opciones factibles (`candidate_options`) y convergen en `select`.
- **Trazabilidad sin fallback silencioso:** `config.yaml` fija `auto_fallback_installed: false`. Cada llamada en `agent/llm.py` registra y expone en logs, `trace` y la UI el modelo solicitado, el modelo real que respondió, la versión de prompt (`PROMPT_VERSION`), el método usado (`ollama_json_schema`, `ollama_json_retry`, `regex_fallback`, `ollama_explain`, `template_fallback`) y si hubo fallback (`used_fallback`).

### 2.2 Datos del corredor y catálogo de estaciones (`data/`)
- **Nodos (`data/nodes.csv`):** 10 localidades simuladas/aproximadas entre Quito (`2850 m`) y Cuenca (`2560 m`), incluyendo Machachi, Latacunga, Ambato, Baños, Riobamba, Guaranda, Alausí y Azogues.
- **Tramos (`data/segments.csv`):** 16 tramos bidireccionales con distancia, tiempo estimado, `subida_m` acumulada, `bajada_m` acumulada y soporte opcional de `kwh_preset` (Plan B).
- **Vehículo (`data/vehicle.yaml`):** batería de `60 kWh`, masa `1850 kg`, conector `CCS2`, consumo base `0.16 kWh/km`, `eta_motor = 0.90`, `eta_regen = 0.60`, objetivo de carga `80%`.
- **Estaciones (`data/stations.sql`):** 4 estaciones (`LAT-01` `CCS2` 50 kW, `AMB-01` `CHAdeMO` 50 kW incompatible, `RIO-01` `CCS2` 60 kW con 5 min de espera base, `ALA-01` `CCS2` 25 kW).
  - **Decisión de versionado:** `data/stations.db` y `data/checkpoints.db*` se excluyen en `.gitignore` porque `core/stations.py:ensure_db()` regenera automáticamente `data/stations.db` desde `data/stations.sql` en el primer arranque.

---

## 3. Evaluación comparativa con LLMs reales (`eval/`)

Se evaluaron los **15 escenarios de referencia** (`scenarios/s01_*.yaml` … `s15_*.yaml`, 20 turnos totales) usando [eval/run_eval.py](eval/run_eval.py) contra el oráculo determinista (`core/oracle.py`) con ambos modelos locales instalados en Ollama (`reasoning=False` para suprimir bloques *thinking* y garantizar JSON válido) más la línea base determinista (`--mock`).

### 3.1 Resultados finales (Prompt `v1.1`, `eval/results.md`)

| Modelo | Modo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad explicación (%) | Fallback (%) | Latencia prom. (s/turno) | Mediana (s/turno) | RAM (`ollama ps`, `num_ctx=2048`) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemma4:e4b` | `llm` | **100.0** (`20/20`) | **100.0** (`61/61`) | **100.0** (`14/14`) | **100.0** (`3/3`) | **100.0** (`78/78`) | **0.0** (`0/20`) | **24.641** | **24.400** | **1.9 GB** |
| `qwen3.5:4b` | `llm` | **100.0** (`20/20`) | **100.0** (`61/61`) | **100.0** (`14/14`) | **100.0** (`3/3`) | **100.0** (`118/118`) | **0.0** (`0/20`) | 42.666 | 42.253 | 3.1 GB |
| `mock-deterministic` | `mock` | 100.0 (`20/20`) | 100.0 (`61/61`) | 100.0 (`14/14`) | 100.0 (`3/3`) | 100.0 (`138/138`) | N/A (mock) | 0.013 | 0.012 | - |

### 3.2 Iteración de prompts few-shot (`eval/prompt_log.md`)
- **`v1.0`:** ambos modelos obtuvieron `100.0%` en intención, campos, factibilidad, replanificación y `0.0%` fallback (`ollama_json_schema` y `ollama_explain` en el 100% de los turnos). Sin embargo, `qwen3.5:4b` obtuvo `98.2%` (`109/111`) en fidelidad porque en el escenario `s09` (turno 2) convirtió `222 min` a `"3 horas y 42 minutos"`.
- **`v1.1`:** se actualizó la regla 6 de `EXPLANATION_SYSTEM_PROMPT` en [agent/prompts.py](agent/prompts.py) prohibiendo conversiones de unidades. Tras re-evaluar, `qwen3.5:4b` subió a `100.0%` (`118/118`) y `gemma4:e4b` mantuvo `100.0%` (`78/78`).

### 3.3 Elección del modelo ganador (`gemma4:e4b`)
Se fijó **`gemma4:e4b`** en [config.yaml](config.yaml) (`llm.model`) porque iguala el `100.0%` en todas las métricas de calidad con `0.0%` de caída a fallback, pero es **1.73× más rápido en CPU** (`24.64 s` vs `42.67 s` por turno) y ocupa **1.9 GB** frente a **3.1 GB** en `ollama ps` (`num_ctx=2048`), manteniéndose cómodamente dentro del presupuesto de 12 GB de RAM junto con Streamlit.

---

## 4. Demostración completa en Streamlit (`app/`)

Se ejecutó el guion completo de principio a fin en `http://localhost:8501` con **`gemma4:e4b`** en vivo (`0%` fallback en todos los turnos):

1. **Planificación inicial Quito → Cuenca (`100%` SoC, `15%` reserva):** el modelo extrajo la solicitud vía `ollama_json_schema` y explicó la ruta óptima por tiempo (`399.5 min`, `376 km`, parada en `RIO-01` llegando con `40.8%` y saliendo con `80.0%`, llegada a Cuenca con `20.2%`, latencia LLM `29.32 s`).
   ![Paso 1: Planificación inicial Quito a Cuenca](docs/screenshots/01_plan_quito_cuenca.png)

2. **Simulación de avance en ruta:** tras avanzar 3 pasos de `+30 min` (`t = 90 min`), el vehículo alcanzó el nodo **Latacunga** con `68.2%` de SoC, visible mediante el marcador azul tanto en el mapa `pydeck` como en el perfil de elevación/SoC de Plotly.
   ![Paso 2: Simulación de avance hacia Latacunga](docs/screenshots/02_sim_avance.png)

3. **Caída de estación a mitad de ruta y replanificación automática:** al activar `"Caída RIO-01 (Riobamba)"`, `RIO-01` pasó a rojo (`out_of_service`), el simulador invalidó el plan activo y disparó la replanificación automática en LangGraph con `gemma4:e4b` (`34.70 s`, sin fallback), conmutando la parada a **`ALA-01`** (`290 km`, `397.7 min`, llegada a Alausí con `17.7%`, carga a `80.0%`, llegada a Cuenca con `42.0%`).
   ![Pasos 3-4: Replanificación automática tras caída de RIO-01](docs/screenshots/03_replan_estacion_caida.png)

4. **Comparación de estrategias paralelas y panel de trazas:** al consultar `"¿Y si quiero llegar con más batería? Compárame las opciones."`, las ramas paralelas `branch_min_time` y `branch_max_soc` calcularon dos rutas factibles distintas desde Latacunga (`397.7 min / 42.0%` vía Azogues vs `405.7 min / 44.3%` por la ruta directa Alausí–Cuenca). El panel de trazas confirmó `real_model: "gemma4:e4b"`, `extract_category: "llm"`, `explain_category: "llm"`, `used_fallback: false` y `prompt_version: "v1.1"`.
   ![Paso 5: Comparación de ramas paralelas y panel de trazas](docs/screenshots/04_comparacion_y_trazas.png)

---

## 5. Limitaciones del prototipo

- **Modelo energético simplificado:** considera consumo base lineal por kilómetro y energía potencial de subida/bajada con eficiencias constantes, sin modelar resistencia aerodinámica por velocidad, viento, temperatura ambiente ni climatización de cabina.
- **Datos aproximados del corredor:** las distancias, tiempos y desniveles acumulados de `data/nodes.csv` y `data/segments.csv` son aproximaciones simuladas con fines académicos.
- **Estaciones simuladas:** la disponibilidad, potencia y tiempos de espera en `data/stations.sql` son simulados localmente sin integración OCPP/OCPI en tiempo real.
- **Perfil fijo de vehículo y tope de 1 parada:** el planificador evalúa un único perfil (`60 kWh`, `CCS2`, carga hasta `80%`) y como máximo una parada de carga por trayecto.

---

## 6. Nota para el docente (cambio respecto a la propuesta inicial)

La propuesta inicial ([Propuesta.md](Propuesta.md)) mencionaba **Gemma 3 4B**. Tal como se anticipó en la sección 11 de [PLAN.md](PLAN.md), se actualizó el modelo principal a **Gemma 4 E4B** (`gemma4:e4b`, Apache 2.0, misma familia y abierto) y se lo comparó directamente contra **Qwen3.5 4B** (`qwen3.5:4b`, modo *thinking* desactivado) sobre el mismo conjunto de 15 escenarios y oráculo determinista. El resto del stack propuesto (Ollama, LangChain, LangGraph, NetworkX, SQLite y Streamlit) se mantuvo sin cambios.
