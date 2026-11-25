# Resultados de Evaluación — VoltRoute (15 escenarios, Prompt v1.1)

| Modelo | Modo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad explicación (%) | Fallback (%) | Latencia prom. (s/turno) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| gemma4:e4b | llm | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 24.641 |
| qwen3.5:4b | llm | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 | 42.666 |
| mock-deterministic (línea base) | mock | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | N/A (mock) | 0.013 |

## Detalle por escenario

| Modelo | Escenario | Categoría | Intención | Campos | Factibilidad | Método extract | Método explain | Diagnóstico |
|---|---|---|---|---|---|---|---|---|
| gemma4:e4b | s01_normal_quito_ambato | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s02_normal_ambato_banos_regen | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s03_normal_quito_cuenca_one_stop | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s04_normal_typos_latacunga_cuenca | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s05_low_battery_quito_riobamba | low_battery | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s06_low_battery_riobamba_cuenca | low_battery | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s07_incompatible_quito_guaranda | incompatible_connector | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s08_incompatible_ambato_riobamba | incompatible_connector | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s09_outage_midroute_alausi | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s10_outage_riobamba_replan | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s11_replan_soc_drop_busy | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| gemma4:e4b | s12_clarify_missing_soc_reserve | clarify | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s13_clarify_missing_origin | clarify | OK | OK | OK | ollama_json_schema | - | - |
| gemma4:e4b | s14_infeasible_chargers_down | infeasible | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| gemma4:e4b | s15_compare_latacunga_cuenca | compare | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| qwen3.5:4b | s01_normal_quito_ambato | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s02_normal_ambato_banos_regen | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s03_normal_quito_cuenca_one_stop | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s04_normal_typos_latacunga_cuenca | normal_plan | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s05_low_battery_quito_riobamba | low_battery | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s06_low_battery_riobamba_cuenca | low_battery | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s07_incompatible_quito_guaranda | incompatible_connector | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s08_incompatible_ambato_riobamba | incompatible_connector | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s09_outage_midroute_alausi | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| qwen3.5:4b | s10_outage_riobamba_replan | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| qwen3.5:4b | s11_replan_soc_drop_busy | replan | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| qwen3.5:4b | s12_clarify_missing_soc_reserve | clarify | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s13_clarify_missing_origin | clarify | OK | OK | OK | ollama_json_schema | - | - |
| qwen3.5:4b | s14_infeasible_chargers_down | infeasible | OK | OK | OK | ollama_json_schema | ollama_explain | - |
| qwen3.5:4b | s15_compare_latacunga_cuenca | compare | OK | OK | OK | ollama_json_schema, ollama_json_schema | ollama_explain, ollama_explain | - |
| mock-deterministic (línea base) | s01_normal_quito_ambato | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s02_normal_ambato_banos_regen | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s03_normal_quito_cuenca_one_stop | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s04_normal_typos_latacunga_cuenca | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s05_low_battery_quito_riobamba | low_battery | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s06_low_battery_riobamba_cuenca | low_battery | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s07_incompatible_quito_guaranda | incompatible_connector | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s08_incompatible_ambato_riobamba | incompatible_connector | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s09_outage_midroute_alausi | replan | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic (línea base) | s10_outage_riobamba_replan | replan | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic (línea base) | s11_replan_soc_drop_busy | replan | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic (línea base) | s12_clarify_missing_soc_reserve | clarify | OK | OK | OK | mock_regex, mock_regex | mock_template | - |
| mock-deterministic (línea base) | s13_clarify_missing_origin | clarify | OK | OK | OK | mock_regex | - | - |
| mock-deterministic (línea base) | s14_infeasible_chargers_down | infeasible | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic (línea base) | s15_compare_latacunga_cuenca | compare | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
