# Registro de iteración de prompts few-shot — VoltRoute

## Versión `v1.0` (evaluación inicial con LLMs reales)

- **Fecha:** 25/11/2026
- **Prompt:** 11 ejemplos few-shot de extracción (`plan`, `clarify` por `soc_pct`/`reserve_pct`, `clarify` por `origin` ausente, continuación con memoria, `compare`, `replan` por estación caída y ocupada, typos, porcentajes en texto, caída de SoC) + 7 reglas de explicación fiel.

### Métricas `v1.0` (15 escenarios, 20 turnos)

| Modelo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad (%) | Fallback (%) | Latencia prom. (s/turno) | RAM (`ollama ps`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemma4:e4b` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 24.030 | 1.9 GB |
| `qwen3.5:4b` | 100.0 | 100.0 | 100.0 | 100.0 | 98.2 | 0.0 | 43.754 | 3.1 GB |
| `mock-deterministic` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | N/A | 0.012 | - |

### Diagnóstico de `v1.0`
- Ambos modelos alcanzaron **0.0% fallback** (`ollama_json_schema` y `ollama_explain` exitosos en los 20 turnos) y **100.0%** en intención, campos, factibilidad y replanificación.
- Único desvío detectado: en `s09_outage_midroute_alausi` (turno 2), `qwen3.5:4b` convirtió `222 min` a `"3 horas y 42 minutos"` (`fidelidad 7/9`, total `109/111 = 98.2%`), lo que dificulta la verificación automática directa contra las cifras del JSON.

---

## Versión `v1.1` (ajuste de preservación de unidades en `explain`)

- **Cambio en `agent/prompts.py`:** actualización de la regla 6 en `EXPLANATION_SYSTEM_PROMPT` para prohibir conversiones de unidades (p. ej. minutos a horas y minutos) y exigir las cifras y unidades exactas del JSON.
- **Resultado verificado (`eval/results.md`, `eval/results.csv`):**

| Modelo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad (%) | Fallback (%) | Latencia prom. (s/turno) | RAM (`ollama ps`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemma4:e4b` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 24.641 | 1.9 GB |
| `qwen3.5:4b` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 42.666 | 3.1 GB |
| `mock-deterministic` | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | N/A | 0.013 | - |

- **Comparación antes/después (`v1.0` → `v1.1`):**
  - `qwen3.5:4b` subió su fidelidad de **98.2% (`109/111`)** a **100.0% (`118/118`)** al eliminar la conversión `222 min -> 3 h 42 min` en `s09`.
  - `gemma4:e4b` mantuvo **100.0%** en todas las métricas (`78/78` en fidelidad, `0/20` fallback).
  - **Modelo ganador fijado en `config.yaml`:** `gemma4:e4b` (igual precisión `100.0%`, `0.0%` fallback, `1.73×` más rápido en CPU y `1.9 GB` vs `3.1 GB` de huella en `ollama ps`).
