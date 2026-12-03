# Resultados de Evaluación — VoltRoute (22 escenarios, Prompt v1.3)

| Modelo | Modo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad explicación (%) | Fallback (%) | Latencia prom. (s/turno) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| mock-deterministic | mock | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | N/A (mock) | 0.217 |

## Detalle por escenario

| Modelo | Escenario | Categoría | Intención | Campos | Factibilidad | Método extract | Método explain | Diagnóstico |
|---|---|---|---|---|---|---|---|---|
| mock-deterministic | s01_plan_quitumbe_centro | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s02_plan_floresta_carolina | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s03_plan_quitumbe_bicentenario_charge | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s04_plan_typos | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s05_low_battery_from_recreo | low_battery | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s06_low_battery_from_floresta | low_battery | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s07_incompatible_mariscal | incompatible_connector | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s08_incompatible_no_alternative | incompatible_connector | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s09_replan_centro_outage | replan | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic | s10_replan_from_centro | replan | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic | s11_replan_charger_queue | replan | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic | s12_clarify_missing_charge_reserve | clarify | OK | OK | OK | mock_regex, mock_regex | mock_template | - |
| mock-deterministic | s13_clarify_missing_origin | clarify | OK | OK | OK | mock_regex | - | - |
| mock-deterministic | s14_infeasible_chargers_down | infeasible | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s15_compare_followup | compare | OK | OK | OK | mock_regex, mock_regex | mock_template, mock_template | - |
| mock-deterministic | s16_compare_short_urban | compare | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s17_compare_charging | compare | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s18_clarify_ambiguous_destination | clarify | OK | OK | OK | mock_regex | - | - |
| mock-deterministic | s19_clarify_ambiguous_origin | clarify | OK | OK | OK | mock_regex | - | - |
| mock-deterministic | s20_replan_location_change | replan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s21_plan_road_congestion | normal_plan | OK | OK | OK | mock_regex | mock_template | - |
| mock-deterministic | s22_plan_reserve_above_initial | infeasible | OK | OK | OK | mock_regex | mock_template | - |
