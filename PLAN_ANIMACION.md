# Plan de implementación — Mapa animado con vehículo en ruta

> Estado: **implementado** (2026-12-03). Ver §11 para lo verificado, los ajustes respecto al plan y lo pendiente.
> Objetivo: que el mapa muestre un carro que recorre la ruta por las calles reales, con estela coloreada
> por SoC, parada de carga animada y replanificación visible, sin cambiar la lógica del agente ni del simulador.

---

## 1. Principios (no negociables)

1. **El simulador en Python es la única fuente de verdad.** `core/simulator.py` decide posición, SoC,
   carga, eventos e invalidación del plan. El navegador **sólo interpola visualmente** entre dos estados
   que Python ya calculó. Ninguna decisión se toma en JavaScript.
2. **No se toca el agente ni la evaluación.** Quedan fuera de alcance `agent/`, `core/planner.py`,
   `core/energy.py`, `core/oracle.py`, `eval/` y `scenarios/`. R1–R12 y las tablas E1–E3 siguen igual.
3. **Se sigue en Streamlit** (R13 y propuesta aprobada). El mapa pasa a ser un componente HTML/JS
   incrustado, sin `npm` ni paso de compilación (el README sigue en < 5 comandos).
4. **Se conserva lo comprometido en `Propuesta.md`:** ruta visible, nivel de batería por tramo (color por
   SoC) y parada de carga.
5. **Siempre hay respaldo:** el mapa pydeck actual (`app/map_view.py`) se mantiene como modo "clásico"
   y para los tests existentes.

---

## 2. Decisión de arquitectura

### 2.1 Opciones evaluadas

| Opción | Cómo funciona | Problema |
|---|---|---|
| A. `st.pydeck_chart` + reruns más rápidos | Python mueve el punto cada 0,2 s | Recarga toda la app, parpadeo, CPU alta. Descartada. |
| B. `components.v1.html` | HTML incrustado por `srcdoc` | Cada cambio de datos **recrea el iframe** → el mapa se recarga. Descartada. |
| C. Reproducción 100 % en el navegador | Python manda toda la trayectoria y JS la reproduce | El reloj vive en JS; los eventos manuales y la replanificación quedan desincronizados. Descartada. |
| **D. Componente v2 + interpolación (elegida)** | Python avanza la simulación por ticks (como hoy); el componente recibe el nuevo estado **sin recargarse** y anima de forma continua desde la posición anterior a la nueva | Hay un pequeño retraso visual (≤ 1 tick). Aceptable. |

Se verificó que la versión instalada (Streamlit 1.67) incluye `streamlit.components.v2.component(name, html=, css=, js=)`,
que actualiza datos sin volver a montar el componente. Ese es el pilar de la opción D.
**Plan B** si v2 da problemas: `components.v1.declare_component(path=...)` con un `index.html` estático
y el protocolo de mensajes `streamlit:render` escrito a mano (también sin `npm`).

### 2.2 Flujo de datos

```
RouteSimulator.step(dt)  ──►  StepResult  ──►  build_map_payload(...)  ──►  componente JS
      (Python, como hoy)                         (Python puro, testeable)      (sólo dibuja e interpola)
```

- **"Posición de ruta"** = `leg_index + leg_progress` (número real entre 0 y `n_tramos`). Es el valor que
  el componente interpola. Como cada tramo tiene su polilínea real, interpolar ese número hace que el carro
  siga las calles. No se interpola lat/lon directamente, porque cortaría esquinas.
- **Identificador de plan** (`plan_id`, un hash de `route` + `charging_stop`): si cambia, el componente
  sabe que hubo replanificación y vuelve a dibujar la ruta en lugar de seguir interpolando.
- **Identificador de tick** (`tick`, contador creciente): si un rerun no relacionado (p. ej. tocar un
  control del sidebar) manda el mismo `tick`, el componente no reinicia la animación.

---

## 3. Experiencia visual objetivo

| Elemento | Comportamiento |
|---|---|
| Red base | Calles reales en gris tenue; los tramos con tráfico se ven en naranja (como hoy). |
| Ruta planificada | Al llegar un plan nuevo, la ruta se **dibuja progresivamente** (~1,2 s) desde el origen hasta el destino. Delante del carro se ve semitransparente. |
| Estela recorrida | Detrás del carro, la ruta queda opaca y coloreada por SoC (verde → amarillo → rojo, la misma regla de `_soc_to_rgb`), con un brillo suave cerca del carro. |
| Carro | Ícono SVG propio (vista cenital) que **gira según el rumbo** de la calle y avanza de forma continua (~60 fps). |
| Parada de carga | Al llegar a la estación, el carro se detiene; aparece un **pulso** en la estación y una etiqueta "Cargando 15 % → 80 %" que sube con el SoC. |
| Estaciones | Círculos por estado (disponible / ocupada / fuera de servicio). Si una cae durante el viaje, parpadea en rojo al cambiar de estado. |
| Replanificación | La ruta vieja se desvanece (~0,4 s) y la nueva se dibuja desde la posición actual del carro. |
| Llegada | Al terminar, un anillo en el destino y la etiqueta "Llegó · SoC 76 %". |
| Cámara | Interruptor "Seguir vehículo": la cámara acompaña al carro con suavizado. Apagado: vista fija de la ciudad (como hoy). |
| Tooltips | Se mantienen los actuales (tramo, km, min, SoC; estación, conector, potencia, estado). |

---

## 4. Archivos

### Nuevos
| Archivo | Contenido |
|---|---|
| `app/map_payload.py` | Funciones **puras** (sin Streamlit) que arman el JSON del mapa: red base, polilíneas por tramo del plan, colores por SoC, estaciones, estado del vehículo, `plan_id`, `tick`. |
| `app/route_map/__init__.py` | Envoltorio Python: registra el componente v2 una vez y expone `route_map(payload, *, key, height)`. |
| `app/route_map/map.js` | Lógica del mapa: creación de deck.gl + MapLibre, capas, interpolación, cámara. |
| `app/route_map/map.css` | Estilos de etiquetas y leyenda dentro del mapa. |
| `app/route_map/car.svg` | Ícono del vehículo (diseño propio, sin marcas). |
| `app/route_map/vendor/` | Copias locales de `deck.gl` y `maplibre-gl` (versión fijada) para que la demo funcione sin CDN. Licencias MIT/BSD incluidas. |
| `tests/test_map_payload.py` | Tests del armado del payload (ver §7). |

### Modificados
| Archivo | Cambio |
|---|---|
| `core/road_geometry.py` | Agregar `cumulative_lengths(path)` y `bearing_at(path, frac)` (para rumbo inicial y tests). Sin cambiar las funciones actuales. |
| `app/app.py` | Sustituir `st.pydeck_chart` por `route_map(...)`; controles nuevos (velocidad, seguir vehículo, mapa clásico); ajustar el tick de la animación. |
| `README.md` | Mencionar el mapa animado y el modo clásico. |
| `report/voltroute-quito.tex` | Una frase en la sección III: "la interfaz anima la posición que reporta el simulador; no toma decisiones". |
| `docs/screenshots/` | Capturas nuevas. |

### Sin cambios
`agent/`, `core/planner.py`, `core/simulator.py` (salvo que la Fase 0 pida exponer algún dato), `core/energy.py`, `eval/`, `scenarios/`, `data/` (salvo los `vendor`).

---

## 5. Contrato de datos (Python → JS)

```jsonc
{
  "tick": 42,                      // sube en cada step/evento; igual en reruns ajenos
  "plan_id": "a1b2c3",             // null si no hay plan activo
  "view": { "lat": -0.22, "lon": -78.51, "zoom": 11.6 },
  "follow_vehicle": false,
  "tick_ms": 1000,                 // duración de la interpolación = periodo del tick
  "network": [ { "path": [[lon,lat],...], "delayed": false, "tooltip": "..." } ],
  "route": {
    "legs": [
      { "path": [[lon,lat],...], "soc_start": 18.0, "soc_end": 15.4,
        "color": [241,196,15], "tooltip": "Quitumbe → El Recreo | 6.0 km ..." }
    ],
    "charging_stop": { "node_index": 2, "station_id": "CEN-01",
                       "soc_from": 15.4, "soc_to": 80.0, "lon": -78.51, "lat": -0.22 }
  },
  "stations": [ { "id": "CEN-01", "lon": ..., "lat": ..., "status": "available", "tooltip": "..." } ],
  "vehicle": {                     // null si no hay simulación
    "route_pos": 1.37,             // leg_index + leg_progress
    "soc": 16.2,
    "charging": false,
    "finished": false,
    "clock_min": 34.0
  }
}
```

Reglas:
- Todo número se redondea (6 decimales en coordenadas, 2 en SoC) para que el payload sea estable y no
  provoque re-renders por ruido de flotantes.
- `route_pos` es la única magnitud que se interpola. El SoC mostrado en la etiqueta también se interpola
  linealmente entre ticks.

---

## 6. Fases de implementación

### Fase 0 — Prueba de concepto del componente (riesgo técnico primero)
1. Crear un componente v2 mínimo con un `<div>` y un contador que reciba `tick` desde Python.
2. Confirmar en el navegador que:
   - al cambiar los datos **no** se recrea el DOM (el contador interno de JS no se reinicia);
   - un rerun con los mismos datos no dispara nada;
   - carga JS/CSS locales (`vendor/`) desde el paquete.
3. Si algo falla → pasar al plan B (`declare_component` con `index.html`).

**Criterio de salida:** un mapa MapLibre vacío dentro de Streamlit que no parpadea al hacer reruns.

### Fase 1 — Payload en Python (`app/map_payload.py`)
1. `build_network(graph, env)` → tramos base con geometría real (reusar `segment_path`), sin duplicar pares.
2. `build_route(plan_option, reserve_pct)` → polilínea por tramo, color por SoC (mover `_soc_to_rgb` aquí
   o importarlo de `map_view.py`), datos de la parada de carga y su `node_index`.
3. `build_vehicle(sim)` → `route_pos`, `soc`, `charging`, `finished`, `clock_min`.
4. `plan_id(plan_option)` → hash corto y estable.
5. `build_map_payload(...)` que junta todo + `tick`, `view`, `follow_vehicle`, `tick_ms`.
6. Tests (§7).

**Criterio de salida:** `pytest` en verde; el JSON de un plan Quitumbe → Bicentenario pesa < 200 KB.

### Fase 2 — Mapa estático equivalente al actual
1. En `map.js`: deck.gl `MapboxOverlay` sobre MapLibre con el estilo Carto Positron (el mismo de hoy).
2. Capas: red base (`PathLayer`), ruta (`PathLayer` por tramo con color SoC), sectores (`ScatterplotLayer`
   + `TextLayer`), estaciones (`ScatterplotLayer`), tooltips.
3. En `app.py`: sustituir `st.pydeck_chart` por `route_map(payload)` y agregar el toggle "Mapa clásico"
   que vuelve a `build_route_deck`.

**Criterio de salida:** el mapa nuevo muestra lo mismo que el actual (comparar capturas) y los tooltips funcionan.

### Fase 3 — Vehículo animado e interpolación
1. Precalcular en JS, al recibir un `plan_id` nuevo, las longitudes acumuladas de cada polilínea.
2. Función `positionAt(route_pos)` → `{lon, lat, bearing}` usando el tramo `floor(route_pos)` y la
   fracción de longitud dentro de su polilínea.
3. Al recibir un `tick` nuevo: guardar `from = route_pos mostrado`, `to = route_pos recibido`,
   `t0 = now`; en cada `requestAnimationFrame` interpolar con *ease-in-out* durante `tick_ms`.
4. `IconLayer` con `car.svg`, `getAngle` = rumbo (suavizado para que no "tiemble" en curvas cerradas).
5. Estela: `PathLayer` recortada hasta la posición actual (o `TripsLayer` usando `route_pos` como "tiempo"
   en cada vértice) con opacidad completa; el resto de la ruta, semitransparente.
6. En `app.py`: el fragmento animado sigue llamando a `sim.step(dt)` cada `tick_ms`; agregar selector de
   velocidad (min simulados por tick: 1 / 2 / 5) en el sidebar, reemplazando el texto "avanza cada 1 s".

**Criterio de salida:** con "Modo animado", el carro recorre Quitumbe → Bicentenario sin saltos visibles,
girando en las curvas, y la posición coincide con la que reporta el simulador al final de cada tick.

### Fase 4 — Carga, eventos y replanificación
1. **Carga:** si `vehicle.charging`, fijar el carro en la estación, mostrar pulso (`ScatterplotLayer`
   con radio animado) y etiqueta con SoC interpolado hacia `soc_to`.
2. **Cambio de estado de estaciones:** comparar con el payload anterior; si una estación pasa a
   `out_of_service`, animarla en rojo ~1 s.
3. **Replanificación** (`plan_id` distinto): desvanecer la ruta vieja, dibujar la nueva desde el carro,
   `route_pos` vuelve a 0 sin interpolar desde el valor anterior (son planes distintos).
   Nota: `RouteSimulator.update_plan` reinicia el avance al nodo de origen del tramo actual; si la
   replanificación ocurre a mitad de un tramo, el carro "salta" a ese nodo. Se resolverá visualmente con un
   desplazamiento corto (~0,4 s) hacia el nodo, **sin** cambiar el simulador.
4. **Llegada:** anillo en el destino y etiqueta final.
5. **Dibujo inicial:** cuando llega un plan nuevo sin simulación activa, la ruta se dibuja progresivamente.

**Criterio de salida:** se ve completo el guion de la demo: planificar → confirmar parada → animar →
"Caída CEN-01" → el agente replanifica → el carro sigue la nueva ruta → carga → llega.

### Fase 5 — Cámara, controles y pulido
1. Toggle "Seguir vehículo" (cámara con suavizado; sin `flyTo` en cada tick para no marear).
2. Leyenda compacta dentro del mapa (colores de SoC y estado de estaciones).
3. Respetar `prefers-reduced-motion`: sin estela ni dibujo progresivo, sólo saltos suaves.
4. Rendimiento: ≤ 5 capas activas, `updateTriggers` sólo en lo que cambia, nada de recrear capas por frame
   salvo el carro y la estela.

### Fase 6 — Documentación y entrega
1. README: una línea sobre el mapa animado y el modo clásico.
2. Informe (sección III): una frase sobre la separación simulador / visualización. Sin cambiar resultados.
3. Capturas nuevas en `docs/screenshots/` y regrabar el video de la demo (3–5 min) mostrando los 3 casos.
4. Ensayo de la defensa: comprobar que "agregar una ruta" en vivo sigue funcionando (nuevo tramo en
   `segments.csv` → `python scripts/fetch_road_geometry.py` → aparece en el mapa; si no hay internet, se
   ve en línea recta gracias al respaldo de `segment_path`).

---

## 7. Pruebas

### Automáticas (`tests/test_map_payload.py`)
- La red base no duplica pares y usa geometría real (más de 2 puntos por tramo).
- Cada tramo del plan empieza en su nodo origen y termina en su nodo destino.
- El color de cada tramo coincide con la regla de `_soc_to_rgb`.
- `route_pos` = `leg_index + leg_progress` y queda en `[0, n_tramos]`.
- `plan_id` es estable para el mismo plan y cambia si cambia la ruta o la parada.
- El payload es serializable a JSON y su tamaño está acotado.
- `tests/test_map_view.py` (mapa clásico) sigue pasando sin cambios.

### Manuales (navegador)
| Caso | Qué verificar |
|---|---|
| Plan sin carga (Floresta → Carolina) | Dibujo progresivo, recorrido suave, llegada. |
| Plan con carga (Quitumbe → Bicentenario) | Parada, pulso, SoC subiendo, continúa. |
| Caída CEN-01 durante el viaje | Estación en rojo, mensaje del agente, ruta nueva, el carro sigue. |
| Tráfico Centro–El Ejido | Tramo en naranja; el carro tarda más en ese tramo. |
| Caída de batería −15 % | La estela cambia de color desde ese punto. |
| Rerun ajeno (cambiar una estación en el sidebar sin simulación) | El mapa no parpadea ni reinicia la animación. |
| Sin internet | Mapa base ausente pero capas, carro y rutas visibles (JS local). |
| Modo clásico | Vuelve el mapa pydeck actual. |

---

## 8. Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| La API v2 de componentes es reciente y puede cambiar | Fijar `streamlit==1.67.*` en `requirements.txt`; plan B con `declare_component`. |
| El CDN no está disponible el día de la defensa | Librerías en `app/route_map/vendor/`. El mapa base (teselas Carto) sí necesita internet: el carro y las rutas se ven igual sobre fondo liso. |
| El tick de Streamlit tiene jitter (no exactamente 1 s) | Interpolar con la duración real entre ticks medida en JS, no con `tick_ms` fijo. |
| Rerun completo de la app en cada tick | Mantener la animación dentro del `@st.fragment` y rerun completo sólo cuando hay replanificación o cambia el plan. |
| Salto del carro al replanificar a mitad de tramo | Transición visual corta (§6 Fase 4.3), sin tocar el simulador. |
| Consumo de CPU en equipos de 12 GB con Ollama | Limitar a 30 fps si `document.hidden` o si el usuario no interactúa; pausar si la pestaña está oculta. |
| Se agrega lógica en JS por error | Revisión en cada PR: el JS sólo lee el payload; ninguna función JS calcula SoC, tiempos ni rutas. |

---

## 9. Impacto en la rúbrica

| Requisito | Impacto |
|---|---|
| R1–R12 | Ninguno: no se modifica `agent/`, el grafo, las cadenas, la memoria, las herramientas ni los modelos. |
| R13 (bonus) | Se refuerza: sigue siendo Streamlit, con una interfaz más rica. |
| Evaluación E1–E3 | Ninguno: `eval/` corre sin interfaz. |
| Entregables | Mejora el video y la defensa. README sigue en < 5 comandos. Informe: una frase en la sección III. |

---

## 10. Estimación

| Fase | Esfuerzo aproximado |
|---|---|
| 0. Prueba de concepto | 0,5 día |
| 1. Payload + tests | 0,5 día |
| 2. Mapa estático equivalente | 0,5–1 día |
| 3. Vehículo e interpolación | 1 día |
| 4. Carga, eventos, replanificación | 1 día |
| 5. Pulido | 0,5 día |
| 6. Documentación, capturas, video | 0,5 día |
| **Total** | **≈ 4,5–5 días de trabajo** |

Orden sugerido: 0 → 1 → 2 → 3 (entregable mínimo ya vistoso) → 4 → 5 → 6. Si el tiempo aprieta, la
Fase 3 sola ya cumple el objetivo visual principal; las Fases 4–5 suman impacto pero son opcionales.

---

## 11. Estado de implementación

| Fase | Estado | Archivos |
|---|---|---|
| 0. Prueba de concepto | Hecha: el componente v2 conserva el DOM entre actualizaciones y no se re-ejecuta en reruns sin cambios; JS/CSS locales servidos desde `app/static/`. | `.streamlit/config.toml` (`enableStaticServing`) |
| 1. Payload | Hecha, con 7 tests. | `app/map_payload.py`, `tests/test_map_payload.py`, `core/road_geometry.py` |
| 2. Mapa equivalente | Hecha; "Mapa clásico (estático)" mantiene el pydeck anterior. | `app/route_map/`, `app/app.py` |
| 3. Vehículo e interpolación | Hecha; la animación vive en un `@st.fragment` y sólo ese bloque se vuelve a ejecutar cada segundo. | `app/route_map/map.js`, `app/static/route_map/car.svg` |
| 4. Carga, eventos, replanificación | Hecha. | `map.js` |
| 5. Cámara y pulido | Hecha (seguir vehículo, leyenda, chip de estado, `prefers-reduced-motion`, ~30 fps sin movimiento). | `map.js`, `map.css` |
| 6. Documentación | README, una frase en el informe (sección III), `streamlit>=1.67,<1.68`, capturas 05–07. | `README.md`, `report/voltroute-quito.tex`, `docs/screenshots/` |

### Ajustes respecto al plan
- **Conflicto de versiones de deck.gl.** Streamlit trae su propio deck.gl (9.4.1) para `st.pydeck_chart`. Cargar el nuestro (9.1.14) en la misma página rompía el "Mapa clásico" (`luma.gl - multiple versions detected`). Solución: `map.js` carga deck.gl con `globalThis.deck/luma` ocultos y lo guarda en `window.__vrDeck`. Verificado en ambos órdenes de carga.
- **Estela con SoC real.** El payload incluye `vehicle.soc_color` (misma regla `_soc_to_rgb` de Python); la estela recorrida guarda ese historial, así que una caída de batería cambia el color desde ese punto.
- **Etiqueta de carga.** El simulador sólo fija el SoC al terminar la carga; para la etiqueta "Cargando X % → 80 %", Python envía `charge_progress` (avance de la parada), y JS sólo lo muestra.
- **Plan pendiente.** Si el mapa muestra un plan distinto del que recorre el simulador (propuesta por confirmar u otra rama), el vehículo aparece "Detenido" en su posición real.
- **Vista inicial.** Encuadra todos los sectores (y la ruta cuando existe) en lugar de un zoom fijo.

### Verificado
- `pytest`: 30 pruebas en verde (23 anteriores + 7 nuevas).
- En el navegador: dibujo progresivo y encuadre de la ruta; avance encadenado de un tick al siguiente (~1 s por tick, sin saltos entre posiciones); carga en CEN-01 y en REC-01 con pulso y SoC subiendo; replanificación por "Espera CEN-01" → nueva parada en REC-01; caída de CEN-01 durante la carga (el agente la declara infactible y el mapa vuelve a la vista de la ciudad); tráfico Centro–El Ejido en naranja; caída de batería en la estela; seguir vehículo (zoom 14,2); reiniciar simulación; un rerun ajeno no recrea el mapa; mapa clásico ida y vuelta.

### Pendiente / no verificado
- **Fluidez a 60 fps no medida aquí:** el navegador de pruebas estaba en segundo plano y limitaba `requestAnimationFrame` a ~1,5 fps. Se verificó la lógica de interpolación, no la suavidad percibida en una ventana visible.
- Sin internet (fondo liso) y `prefers-reduced-motion`: implementados, no probados en vivo.
- Salto del carro al replanificar a mitad de tramo: es cómo `RouteSimulator.update_plan` reinicia el avance; se suaviza con un desplazamiento de 0,45 s, sin tocar el simulador.
- Recompilar el PDF del informe (no hay LaTeX en este equipo) y regrabar el video de la demo.
