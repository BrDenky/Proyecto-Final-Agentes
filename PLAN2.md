# VoltRoute — Plan 2: lo que falta

Plan de trabajo archivado de la versión interprovincial. Los comandos y requisitos vigentes para la aplicación urbana están en el [README](README.md).

> Continuación de [PLAN.md](PLAN.md). Estado al 24/11/2026: el código de las fases 1–5 está escrito y los 16 tests pasan (`pytest`), pero el sistema **no ha sido validado con un LLM real**.

---

## Estado actual

| Área | Estado |
|---|---|
| Núcleo (`core/`), datos (`data/`) | Implementado, con tests |
| Agente (`agent/`) con fallback regex/plantilla | Implementado, con tests |
| UI Streamlit (`app/`) | Implementado, **sin prueba manual de la demo completa** |
| 15 escenarios + `eval/run_eval.py` | Implementado |
| `eval/results.md` | Generado solo con `--mock` (regex, sin LLM): **no vale para el informe** |
| Modelos en Ollama | Solo `gemma3:latest`; faltan `gemma4:e4b` y `qwen3.5:4b` |
| Control de versiones | La carpeta no es un repositorio git |

---

## Tareas pendientes

### 1. Instalar los modelos
```powershell
ollama pull gemma4:e4b
```
```powershell
ollama pull qwen3.5:4b
```
- Verificar tamaño y contexto con `ollama show <modelo>`.
- Confirmar que caben en 12 GB de RAM junto con Streamlit (Administrador de tareas durante una consulta).
- **Hecho cuando:** ambos aparecen en `ollama list` y responden a una consulta de prueba.

### 2. Evitar el fallback silencioso
- Hoy, si `gemma4:e4b` no está instalado, `agent/llm.py` cae a `gemma3:latest` sin avisar.
- Mostrar en la UI (panel de trazas) y en los logs qué modelo respondió realmente y qué método se usó (`llm`, `regex_fallback`, `template_fallback`).
- **Hecho cuando:** cada turno deja registrado modelo + método.

### 3. Evaluación real con LLM
```powershell
.venv\Scripts\python.exe eval/run_eval.py --models gemma4:e4b qwen3.5:4b
```
- Registrar por modelo: intención, campos, factibilidad, replanificación, fidelidad de la explicación y latencia por turno.
- Añadir una columna con el **% de turnos que cayeron al fallback regex/plantilla**: si es alto, las métricas reflejan las reglas y no el LLM.
- Conservar el resultado `--mock` solo como línea base.
- **Hecho cuando:** `eval/results.md` tiene filas reales para ambos modelos.

### 4. Ajuste de prompts few-shot
- Revisar los escenarios que fallen en la evaluación real.
- Añadir o corregir ejemplos en `agent/prompts.py` (errores ortográficos, porcentajes en texto, replanificación con estación caída).
- Volver a correr la evaluación después de cada cambio; anotar versión del prompt y resultado.
- **Hecho cuando:** las métricas dejan de mejorar o se alcanza un nivel aceptable acordado por el equipo.

### 5. Elegir el modelo final
- Comparar exactitud vs. latencia en la laptop (CPU, 12 GB).
- Fijar el ganador en `config.yaml` (`llm.model`) y justificar la elección en el informe.

### 6. Prueba de la demo en Streamlit
```powershell
.venv\Scripts\streamlit.exe run app/app.py
```
Recorrer el guion completo:
1. Planificar un viaje Quito → Cuenca.
2. Simular el avance del vehículo en el mapa.
3. Poner una estación fuera de servicio a mitad de ruta.
4. Ver la replanificación en el mapa y en el perfil de SoC.
5. Pedir una comparación (menor tiempo vs. mayor batería).
- Revisar: colores del SoC, estado de estaciones, panel de trazas, tiempos de respuesta.
- **Hecho cuando:** el guion corre de principio a fin sin errores; guardar capturas para el informe.

### 7. Control de versiones
```powershell
git init
```
- Revisar `.gitignore`: excluir `.venv/`, `__pycache__/`, `.pytest_cache/`, `*.egg-info/`, `data/checkpoints.db`.
- Decidir si `data/stations.db` se versiona o se regenera desde `stations.sql`.
- Primer commit y repositorio remoto compartido entre los dos integrantes.

### 8. Informe y entrega
- Tabla de métricas reales (tarea 3) y comparación de modelos (tarea 5).
- Capturas de la demo (tarea 6).
- Limitaciones: modelo de energía simplificado, estaciones simuladas, perfil fijo de vehículo, datos del corredor aproximados.
- Avisar al docente del cambio de Gemma 3 4B a Gemma 4 E4B (ver PLAN.md, sección 11).

---

## Orden sugerido y reparto

| Orden | Tarea | Responsable sugerido |
|---|---|---|
| 1 | Instalar modelos (1) + git (7) | Cualquiera |
| 2 | Fallback visible (2) | Integrante B (agente) |
| 3 | Evaluación real (3) → ajuste de prompts (4) → elección de modelo (5) | Integrante B |
| 3 | Prueba de la demo (6), en paralelo | Integrante A (núcleo/UI) |
| 4 | Informe (8) | Ambos |
