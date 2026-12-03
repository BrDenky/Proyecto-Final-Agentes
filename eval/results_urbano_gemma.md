# Resultados de Evaluación — VoltRoute (22 escenarios, Prompt v1.3)

| Modelo | Modo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad explicación (%) | Fallback (%) | Latencia prom. (s/turno) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| gemma4:e4b | llm | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 16.900 |

## Detalle por escenario

| Modelo | Escenario | Categoría | Intención | Campos | Factibilidad | Método extract | Método explain | Diagnóstico |
|---|---|---|---|---|---|---|---|---|
| gemma4:e4b | s01_plan_quitumbe_centro | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s02_plan_floresta_carolina | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s03_plan_quitumbe_bicentenario_charge | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s04_plan_typos | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s05_low_battery_from_recreo | low_battery | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s06_low_battery_from_floresta | low_battery | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s07_incompatible_mariscal | incompatible_connector | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s08_incompatible_no_alternative | incompatible_connector | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s09_replan_centro_outage | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s10_replan_from_centro | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s11_replan_charger_queue | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s12_clarify_missing_charge_reserve | clarify | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s13_clarify_missing_origin | clarify | OK | OK | OK | ollama_json_schema | - | - |
| gemma4:e4b | s14_infeasible_chargers_down | infeasible | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s15_compare_followup | compare | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s16_compare_short_urban | compare | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s17_compare_charging | compare | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s18_clarify_ambiguous_destination | clarify | OK | OK | OK | ollama_json_schema | - | - |
| gemma4:e4b | s19_clarify_ambiguous_origin | clarify | OK | OK | OK | ollama_json_schema | - | - |
| gemma4:e4b | s20_replan_location_change | replan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s21_plan_road_congestion | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s22_plan_reserve_above_initial | infeasible | OK | OK | OK | ollama_json_schema | ollama_explain | - |
