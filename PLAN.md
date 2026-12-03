# VoltRoute — Plan de implementación

Este plan describe el corredor interprovincial inicial. El [README](README.md) documenta la red urbana de Quito que ejecuta el repositorio actualmente.

> Planificación y replanificación de rutas para vehículos eléctricos en un corredor montañoso simulado.
> Equipo: Harolt Farinango · Mateo Pilaquinga

---

## 0. Principio de diseño

**El LLM interpreta y explica; el código determinista decide.**
El modelo de lenguaje solo (1) extrae la intención y los datos del viaje y (2) redacta la respuesta a partir de resultados ya calculados. Rutas, consumo de batería, paradas de carga y factibilidad se calculan en Python puro, testeable sin LLM.

No hay entrenamiento ni fine-tuning: el "ajuste" del sistema consiste en (a) prompts few-shot iterados contra el set de evaluación y (b) calibración de los parámetros físicos del vehículo.

---

## 1. Stack

| Capa | Tecnología | Uso |
|---|---|---|
| Runtime LLM | **Ollama** | Servir el modelo localmente en CPU |
| Modelo principal | **Gemma 4 E4B** (`gemma4:e4b`, Apache 2.0) | Extracción estructurada y explicación |
| Modelo contendiente | **Qwen3.5 4B** (modo *thinking* desactivado) | Comparación en la evaluación |
| Respaldo por RAM/latencia | Gemma 4 E2B / Llama 3.2 3B | Solo si los anteriores no caben o son lentos |
| Orquestación | **LangGraph** + `SqliteSaver` | Grafo de estados, enrutamiento, ramas paralelas, memoria de sesión |
| Integración LLM | `langchain-ollama`, `ChatPromptTemplate` few-shot | Llamadas al modelo con salida JSON schema |
| Validación | **Pydantic v2** | Schemas de extracción y de resultados |
| Grafo vial | **NetworkX** | Rutas candidatas (`shortest_simple_paths`) |
| Catálogo de estaciones | **SQLite** (`sqlite3`) | Conectores, estado simulado, tiempos de carga |
| Datos del corredor | CSV + YAML | Nodos, tramos, perfil del vehículo, escenarios |
| UI | **Streamlit** + **pydeck** + **Plotly** | Chat, mapa, perfil de elevación/SoC, controles del entorno |
| Pruebas / evaluación | **pytest**, `pyyaml` | Tests unitarios y 15 escenarios de referencia |
| Entorno | Python 3.11+, **uv** | Dependencias reproducibles |

El modelo se define en `config.yaml` (`llm.model`) para poder cambiarlo sin tocar código.

---

## 2. Arquitectura

```
┌──────────────────────── Streamlit (app.py) ────────────────────────┐
│  Chat  │  Mapa pydeck  │  Perfil elevación + SoC  │  Controles env │
└───────────────┬────────────────────────────────────────┬───────────┘
                │ thread_id = sesión                     │ eventos (estación caída, avanzar)
                ▼                                        ▼
┌──────────────────────── LangGraph (agent/) ────────────────────────┐
│ extract ─► router ─┬─► clarify ─────────────────────────► respond  │
│                    ├─► plan ───┬─► branch_min_time ─┐              │
│                    ├─► compare ┘─► branch_max_soc ──┴─► select     │
│                    │                                     │         │
│                    └─► replan ─► plan            explain ◄┘         │
│ checkpointer: SqliteSaver (memoria del viaje por sesión)           │
└───────────────┬────────────────────────────────────────────────────┘
                ▼
┌──────────────── Núcleo determinista (core/) ───────────────────────┐
│ energy.py · planner.py · stations.py · simulator.py · oracle.py    │
└───────────────┬────────────────────────────────────────────────────┘
                ▼
        data/ nodes.csv · segments.csv · stations.db · vehicle.yaml
```

---

## 3. Estructura del repositorio

```
voltroute/
├── pyproject.toml
├── config.yaml                  # modelo LLM, objetivo de carga, K rutas, etc.
├── data/
│   ├── nodes.csv                # id, nombre, lat, lon, altitud_m
│   ├── segments.csv             # origen, destino, distancia_km, tiempo_min, subida_m, bajada_m, kwh_preset
│   ├── stations.sql             # script de creación + datos semilla
│   ├── stations.db              # generado
│   └── vehicle.yaml             # perfil fijo del vehículo
├── core/
│   ├── models.py                # Pydantic: Trip, Segment, Station, PlanResult, Leg
│   ├── corridor.py              # carga CSV → nx.Graph
│   ├── energy.py                # consumo por tramo
│   ├── stations.py              # acceso SQLite
│   ├── planner.py               # rutas factibles + 0/1 parada de carga
│   ├── oracle.py                # fuerza bruta para respuestas de referencia
│   └── simulator.py             # reloj, avance del vehículo, eventos
├── agent/
│   ├── state.py                 # AgentState (TypedDict)
│   ├── prompts.py               # few-shot de extracción y de explicación
│   ├── llm.py                   # ChatOllama + structured output + fallback regex
│   ├── nodes.py                 # funciones de cada nodo
│   └── graph.py                 # construcción y compilación del grafo
├── app/
│   ├── app.py                   # entrada Streamlit
│   ├── map_view.py              # capas pydeck
│   └── charts.py                # perfil elevación/SoC (Plotly)
├── scenarios/
│   └── s01_*.yaml … s15_*.yaml
├── eval/
│   └── run_eval.py              # métricas + tabla para el informe
└── tests/
    ├── test_energy.py
    ├── test_planner.py
    ├── test_simulator.py
    └── test_graph.py
```

---

## 4. Diseño de datos

### 4.1 Corredor (propuesta inicial, Sierra del Ecuador; altitudes aproximadas)

| Nodo | Altitud aprox. (m) |
|---|---|
| Quito | 2850 |
| Machachi | 2950 |
| Latacunga | 2750 |
| Ambato | 2580 |
| Baños | 1820 |
| Riobamba | 2750 |
| Guaranda | 2670 |
| Alausí | 2340 |
| Azogues | 2520 |
| Cuenca | 2560 |

~15 tramos incluyendo rutas alternativas (p. ej. Ambato→Riobamba directo vs. Ambato→Guaranda por el paso del Arenal, ~4300 m, para forzar alto consumo). Cada tramo guarda `subida_m` y `bajada_m` acumuladas, no solo la diferencia neta. Las cifras se definen en la Fase 1 y se documentan como **simuladas/aproximadas**.

### 4.2 Estaciones (SQLite)

```sql
CREATE TABLE stations (
  id            TEXT PRIMARY KEY,
  node_id       TEXT NOT NULL,
  name          TEXT,
  connector     TEXT NOT NULL,      -- 'CCS2' | 'Type2' | 'CHAdeMO'
  power_kw      REAL NOT NULL,
  status        TEXT NOT NULL,      -- 'available' | 'out_of_service' | 'busy'
  est_wait_min  REAL DEFAULT 0
);
```

4 estaciones, al menos una con conector incompatible con el vehículo (para el escenario "conector incompatible").

### 4.3 Vehículo (`vehicle.yaml`)

```yaml
battery_kwh: 60
mass_kg: 1850
connector: CCS2
base_kwh_per_km: 0.16
eta_motor: 0.90
eta_regen: 0.60
charge_target_pct: 80
```

---

## 5. Núcleo determinista

### 5.1 Modelo de energía (`energy.py`)

```
E_tramo [kWh] = d·c_base
              + (m·g·subida) / (η_motor · 3.6e6)
              − η_regen · (m·g·bajada) / 3.6e6
```

Referencia: subir 1000 m con 1850 kg ≈ 5 kWh. **Plan B:** si `kwh_preset` está definido en el CSV, se usa ese valor y se ignora la física (misma interfaz).

### 5.2 Planificador (`planner.py`)

Entrada: `Trip(origin, destination, soc_pct, reserve_pct, current_node?)`, estado del entorno.

1. Generar las K rutas simples más cortas por tiempo (`nx.shortest_simple_paths`, K≈10).
2. Simular el SoC tramo a tramo; la ruta es factible sin carga si el SoC nunca baja de la reserva.
3. Si no lo es, probar **una** parada en cada estación de la ruta que sea compatible y esté `available`: llegar a ella sobre la reserva, cargar hasta `charge_target_pct`, continuar.
4. Tiempo de carga = `(target − soc_llegada)·battery_kwh / power_kw` (+ `est_wait_min`).
5. Devolver todas las opciones factibles con: ruta, SoC por tramo, parada, tiempo total, SoC de llegada.

Dos selectores:
- `select_min_time(options)` — menor tiempo total (manejo + carga).
- `select_max_soc(options)` — mayor SoC al llegar.

Si no hay opción factible, `PlanResult(feasible=False, reason=...)` con el motivo (p. ej. "ninguna estación compatible disponible antes de Alausí").

### 5.3 Oráculo (`oracle.py`)

Enumera **todas** las rutas simples × todas las estaciones posibles. Sirve como respuesta de referencia en los escenarios y como test de que el planificador con K rutas no se pierde la solución óptima.

### 5.4 Simulador dinámico (`simulator.py`)

- Estado: posición (tramo + fracción), SoC actual, reloj de simulación, estado de estaciones.
- `step(dt)`: avanza el vehículo por la ruta activa y descuenta energía.
- Eventos programados (desde el escenario) o manuales (desde la UI): `station_outage`, `station_busy`, `soc_drop`.
- Cuando un evento invalida el plan activo, genera un mensaje de replanificación hacia el grafo con la ubicación y SoC actuales.

---

## 6. Agente (LangGraph)

### 6.1 Estado

```python
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    trip: Trip | None                 # origen, destino, soc, reserva, nodo actual
    intent: Literal["plan", "compare", "replan", "clarify"] | None
    missing_fields: list[str]
    env_snapshot: dict                # estado de estaciones al momento del turno
    result_time: PlanResult | None
    result_soc: PlanResult | None
    selected: PlanResult | None
    answer: str | None
```

### 6.2 Nodos

| Nodo | Tipo | Función |
|---|---|---|
| `extract` | LLM | Salida estructurada (Pydantic → JSON schema) con intención + campos. Fusiona con `trip` previo de la memoria. Si el JSON falla: 1 reintento → fallback regex. |
| `router` | Determinista | Arista condicional: faltan campos → `clarify`; si no, según intención. |
| `clarify` | Determinista (plantilla) | Pregunta solo por los campos faltantes. |
| `replan` | Determinista | Actualiza origen = ubicación actual, SoC reportado, marca estación caída; continúa a `plan`. |
| `plan` / `compare` | Determinista | Calcula opciones factibles una vez y las pasa a ambas ramas. |
| `branch_min_time` ‖ `branch_max_soc` | Determinista, **en paralelo** | Cada una elige su mejor opción. |
| `select` | Determinista | `plan`/`replan` → elige por tiempo (por defecto); `compare` → conserva ambas. |
| `explain` | LLM | Redacta la respuesta en español **solo** con los datos del resultado. |

Máximo **2 llamadas al LLM por turno** (extract + explain).

### 6.3 Memoria

`SqliteSaver` con `thread_id` = id de sesión de Streamlit. Permite turnos como: "voy de Quito a Cuenca con 70 %" → "¿y si quiero llegar con más batería?" → "estoy en Riobamba con 35 %, la estación de Alausí no funciona".

### 6.4 Prompts few-shot

8–12 ejemplos que cubran: viaje completo, dato faltante, comparación, replanificación con estación caída, nombres de ciudades con errores ortográficos, porcentajes escritos en texto ("la mitad de batería"). Se versionan en `prompts.py` y se ajustan midiendo con `run_eval.py`.

---

## 7. Interfaz (Streamlit)

- **Chat** (`st.chat_input` / `st.chat_message`) conectado al grafo.
- **Mapa pydeck**: `PathLayer` de la ruta coloreado por SoC (verde → rojo), `ScatterplotLayer` de estaciones por estado (disponible / ocupada / fuera de servicio), marcador del vehículo.
- **Gráfico Plotly**: perfil de elevación vs. distancia con SoC predicho superpuesto y línea de reserva.
- **Tabla comparativa**: rama de menor tiempo vs. rama de mayor SoC.
- **Barra lateral del entorno**: cambiar el estado de cada estación, botón "avanzar" y modo animado (`st.fragment(run_every=1)`), inyectar eventos.
- **Panel de trazas** (expander): intención, campos extraídos, nodos recorridos, latencia de cada llamada LLM.

---

## 8. Evaluación

### 8.1 Escenarios (`scenarios/*.yaml`)

```yaml
id: s07_outage_midroute
messages:
  - "Quiero ir de Quito a Cuenca, tengo 85% y quiero llegar con al menos 15%"
  - "Estoy en Riobamba con 40%, la estación de Alausí está fuera de servicio"
env:
  stations: { ALA-01: out_of_service }
expected:
  intents: [plan, replan]
  trip: { origin: Riobamba, destination: Cuenca, soc_pct: 40, reserve_pct: 15 }
  feasible: true            # se valida contra oracle.py
```

Cobertura de los 15 escenarios (aprox.): 4 planificación normal, 2 batería baja, 2 conector incompatible, 3 estación caída / replanificación, 2 datos faltantes (clarify), 1 caso infactible, 1 comparación.

### 8.2 Métricas

| Métrica | Definición |
|---|---|
| Interpretación | Exactitud de intención + exactitud por campo extraído |
| Factibilidad | Coincide con el oráculo (factible/no factible y ruta) |
| Replanificación | % de éxito cuando el oráculo indica que existe ruta factible |
| Fidelidad de la explicación | Los números del texto coinciden con el `PlanResult` |
| Latencia | Segundos por turno en CPU |

`run_eval.py` ejecuta los 15 escenarios con **cada modelo** de `config.yaml` (Gemma 4 E4B vs. Qwen3.5 4B) y genera una tabla Markdown/CSV para el informe.

---

## 9. Fases

| Fase | Contenido | Entregable / criterio de "hecho" |
|---|---|---|
| **1. Datos y núcleo** | `nodes.csv`, `segments.csv`, `stations.sql`, `vehicle.yaml`; `energy.py`, `corridor.py`, `stations.py`, `planner.py`, `oracle.py` | `pytest tests/test_energy.py tests/test_planner.py` pasa; el planificador coincide con el oráculo en todos los pares origen–destino |
| **2. Simulador** | `simulator.py`, eventos, generación de mensaje de replanificación | Test: un `station_outage` en mitad de ruta produce un nuevo plan factible cuando existe |
| **3. Agente** | Selección de modelo en Ollama, `llm.py` con structured output, prompts few-shot, nodos, grafo, memoria | Conversación de 3 turnos funciona en consola; ramas paralelas visibles en la traza |
| **4. UI** | `app.py`, mapa, perfil, controles, panel de trazas | Demo completa: planificar → simular → caída de estación → replanificar en el mapa |
| **5. Evaluación e informe** | 15 escenarios, `run_eval.py`, ajuste de prompts, comparación de modelos | Tabla de métricas final y capturas para el informe |

### Reparto sugerido (trabajo en paralelo)

Acordar primero en la Fase 1 el contrato compartido en `core/models.py`:
`plan_route(trip: Trip, env: EnvState) -> list[PlanOption]`

- **Integrante A:** Fases 1–2 (datos, energía, planificador, oráculo, simulador).
- **Integrante B:** Fase 3 (agente, prompts, memoria) usando un *stub* de `plan_route` hasta que A termine.
- **Ambos:** Fase 4 (A: mapa y simulación; B: chat y trazas) y Fase 5.

---

## 10. Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| Latencia alta en CPU | Salidas cortas, `num_ctx` reducido, `keep_alive` para mantener el modelo cargado, modelo E2B/3B de respaldo |
| RAM insuficiente (12 GB) | Verificar tamaño con `ollama show`; Qwen3.5 4B Q4 (< 3 GB) como alternativa liviana |
| JSON inválido del LLM | JSON schema en Ollama + 1 reintento + fallback regex |
| El LLM inventa cifras | `explain` solo recibe datos calculados; métrica de fidelidad en la evaluación |
| Bugs de tool calling / *thinking* en Ollama | No depender de tool calling: se usa salida estructurada; desactivar *thinking* en Qwen |
| Modelado de terreno toma demasiado | Plan B: `kwh_preset` por tramo, misma interfaz y mismos tests |
| Precisión limitada del modelo de energía | Declararlo explícitamente como simulación con perfil fijo de vehículo |

---

## 11. Nota para el docente

La propuesta aprobada indica Gemma 3 4B. Se propone usar **Gemma 4 E4B** (misma familia, gratuito, Apache 2.0, más reciente) y comparar contra Qwen3.5 4B en la evaluación. El resto del stack (Ollama, LangChain, LangGraph, NetworkX, SQLite, Streamlit) se mantiene.
