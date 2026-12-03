"""Evaluador de escenarios de referencia contra oracle.py y modelos Ollama."""

from __future__ import annotations

import argparse
import csv
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.graph import build_graph, default_env_state
from agent.llm import VoltRouteLLM, is_thinking_model, list_installed_ollama_models
from agent.prompts import PROMPT_VERSION
from core.corridor import graph_nodes, load_corridor
from core.models import EnvState, PlanResult, Trip, load_config, resolve_path
from core.oracle import oracle_best


def _apply_env_spec(base_env: EnvState, spec: dict[str, Any] | None) -> EnvState:
    env = base_env.clone()
    for sid, val in ((spec or {}).get("stations") or {}).items():
        if isinstance(val, dict):
            env = env.with_station_update(
                sid,
                val.get("status", "available"),
                est_wait_min=val.get("est_wait_min"),
            )
        else:
            env = env.with_station_update(sid, val)
    for road in (spec or {}).get("traffic", []):
        env = env.with_traffic_delay(road["from"], road["to"], road["delay_min"])
    return env


def _collect_reference_numbers(
    trip: Trip | None,
    result_time: PlanResult | None,
    result_soc: PlanResult | None,
    selected: PlanResult | None,
    env: EnvState,
) -> list[float]:
    nums: list[float] = [float(env.vehicle.battery_kwh), float(env.vehicle.charge_target_pct)]
    if trip is not None:
        if trip.soc_pct is not None:
            nums.append(float(trip.soc_pct))
        if trip.reserve_pct is not None:
            nums.append(float(trip.reserve_pct))

    for res in (result_time, result_soc, selected):
        if res is None or res.option is None:
            continue
        opt = res.option
        nums.extend(
            [
                opt.total_distance_km,
                opt.drive_time_min,
                opt.charge_time_min,
                opt.wait_time_min,
                opt.total_time_min,
                opt.total_energy_kwh,
                opt.arrival_soc_pct,
                opt.min_soc_pct,
            ]
        )
        for leg in opt.legs:
            nums.extend(
                [
                    leg.distance_km,
                    leg.time_min,
                    leg.climb_m,
                    leg.descent_m,
                    leg.energy_kwh,
                    leg.soc_start_pct,
                    leg.soc_end_pct,
                ]
            )
        if opt.charging_stop is not None:
            st = opt.charging_stop
            nums.extend(
                [
                    st.power_kw,
                    st.soc_arrival_pct,
                    st.soc_departure_pct,
                    st.energy_added_kwh,
                    st.charge_time_min,
                    st.wait_time_min,
                    st.total_stop_min,
                ]
            )
    for st in env.stations.values():
        nums.extend([st.power_kw, st.est_wait_min])
    if result_time and result_time.option and result_soc and result_soc.option:
        fastest, highest_charge = result_time.option, result_soc.option
        nums.extend((highest_charge.total_time_min - fastest.total_time_min,
                     highest_charge.arrival_soc_pct - fastest.arrival_soc_pct))
    return nums


def _explanation_fidelity(
    answer: str,
    ref_numbers: list[float],
) -> tuple[int, int]:
    """Cuenta cuántos números en la respuesta coinciden con las cifras calculadas."""
    # Ignore station identifiers and ordered-list numbering in the prose.
    cleaned = re.sub(r"\b[A-Z]{3}-\d{2}\b", " ", answer, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?m)^\s*\d+[\.\)]\s+", " ", cleaned)
    # También ignorar menciones tipo CCS2
    cleaned = re.sub(r"\bCCS2\b", " ", cleaned, flags=re.IGNORECASE)

    found = [float(x.replace(",", ".")) for x in re.findall(r"(?<![A-Za-z])\d+(?:[.,]\d+)?", cleaned)]
    if not found:
        return 0, 0
    matched = sum(1 for val in found if any(abs(val - ref) <= 0.6 for ref in ref_numbers))
    return matched, len(found)


def evaluate_model(
    model_label: str,
    model_name: str | None,
    reasoning: bool | None,
    mock: bool,
    scenarios: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Ejecuta los escenarios para un modelo y devuelve métricas y detalles."""
    cfg = load_config()
    graph = load_corridor()
    nodes = graph_nodes(graph)
    base_env = default_env_state(cfg)
    llm_cfg = cfg.get("llm", {})

    llm = VoltRouteLLM(
        model=model_name or "deterministic",
        base_url=llm_cfg.get("base_url", "http://localhost:11434"),
        temperature=float(llm_cfg.get("temperature", 0.0)),
        sampling=llm_cfg.get("sampling"),
        timeout_s=float(llm_cfg.get("timeout_s", 90)),
        num_ctx=int(llm_cfg.get("num_ctx", 2048)),
        keep_alive=str(llm_cfg.get("keep_alive", "10m")),
        reasoning=reasoning,
        mock=mock,
        nodes=nodes,
    )
    agent = build_graph(
        graph=graph,
        llm=llm,
        checkpoint_path=":memory:",
        k_routes=int(cfg.get("planner", {}).get("k_routes", 12)),
    )

    intent_ok = 0
    intent_total = 0
    field_ok = 0
    field_total = 0
    feas_ok = 0
    feas_total = 0
    replan_ok = 0
    replan_total = 0
    fid_matched = 0
    fid_total = 0
    total_turns = 0
    extract_fallback_turns = 0
    explain_fallback_turns = 0
    any_fallback_turns = 0
    latencies: list[float] = []
    details: list[dict[str, Any]] = []

    try:
        for sc in scenarios:
            sc_id = sc["id"]
            cat = sc.get("category", "plan")
            messages: list[str] = sc["messages"]
            exp = sc["expected"]
            exp_intents: list[str] = exp["intents"]
            thread_id = f"eval-{model_label}-{sc_id}"

            env_turn = _apply_env_spec(base_env, sc.get("env"))
            last_state: dict[str, Any] = {}
            sc_turn_intents_ok = True
            sc_extract_methods: list[str] = []
            sc_explain_methods: list[str] = []
            sc_fail_reasons: list[str] = []

            for idx, msg in enumerate(messages):
                t0 = time.perf_counter()
                state = agent.invoke(msg, thread_id=thread_id, env_state=env_turn)
                lat = time.perf_counter() - t0
                latencies.append(lat)
                last_state = state
                total_turns += 1

                if state.get("env_snapshot"):
                    env_turn = EnvState.from_snapshot(state["env_snapshot"])

                trace_list = state.get("trace") or []
                turn_extract_fb = False
                turn_explain_fb = False
                for tr in trace_list:
                    node_name = tr.get("node")
                    meta = tr.get("llm")
                    if not isinstance(meta, dict):
                        continue
                    if node_name == "extract":
                        sc_extract_methods.append(str(meta.get("method")))
                        if meta.get("method_category") == "regex_fallback":
                            turn_extract_fb = True
                    elif node_name == "explain":
                        sc_explain_methods.append(str(meta.get("method")))
                        if meta.get("method_category") == "template_fallback":
                            turn_explain_fb = True
                if turn_extract_fb:
                    extract_fallback_turns += 1
                if turn_explain_fb:
                    explain_fallback_turns += 1
                if turn_extract_fb or turn_explain_fb:
                    any_fallback_turns += 1

                intent_total += 1
                got_intent = state.get("intent")
                if got_intent == exp_intents[idx]:
                    intent_ok += 1
                else:
                    sc_turn_intents_ok = False
                    sc_fail_reasons.append(f"T{idx+1} intent={got_intent}!={exp_intents[idx]}")

                if idx == 0 and "expected_missing_turn1" in exp:
                    field_total += 1
                    got_missing = set(state.get("missing_fields") or [])
                    exp_missing = set(exp["expected_missing_turn1"])
                    if got_missing == exp_missing:
                        field_ok += 1
                    else:
                        sc_fail_reasons.append(f"missing={sorted(got_missing)}!={sorted(exp_missing)}")

                # Fidelidad de explicación (solo en turnos con explain)
                trace_nodes = [t.get("node") for t in trace_list]
                if "explain" in trace_nodes and state.get("answer"):
                    ref_nums = _collect_reference_numbers(
                        state.get("trip"),
                        state.get("result_time"),
                        state.get("result_soc"),
                        state.get("selected"),
                        env_turn,
                    )
                    m_cnt, t_cnt = _explanation_fidelity(state["answer"], ref_nums)
                    fid_matched += m_cnt
                    fid_total += t_cnt
                    if m_cnt < t_cnt:
                        sc_fail_reasons.append(f"T{idx+1} fidelidad {m_cnt}/{t_cnt}")

            # Exactitud de campos extraídos finales
            exp_trip_dict: dict[str, Any] = exp.get("trip") or {}
            got_trip: Trip | None = last_state.get("trip")
            sc_fields_ok = True
            if "missing_fields" in exp:
                field_total += 1
                if set(last_state.get("missing_fields") or []) == set(exp["missing_fields"]):
                    field_ok += 1
                else:
                    sc_fields_ok = False
                    sc_fail_reasons.append(f"missing={last_state.get('missing_fields')}")
            for fname, fval in exp_trip_dict.items():
                field_total += 1
                got_val = getattr(got_trip, fname, None) if got_trip else None
                if isinstance(fval, (int, float)):
                    ok = got_val is not None and abs(float(got_val) - float(fval)) <= 0.5
                else:
                    ok = got_val == fval
                if ok:
                    field_ok += 1
                else:
                    sc_fields_ok = False
                    sc_fail_reasons.append(f"{fname}={got_val}!={fval}")

            # Validación contra oracle.py (si no termina en clarify)
            sc_feas_ok = True
            if "planning_attempts" in exp and last_state.get("planning_attempt") != exp["planning_attempts"]:
                sc_feas_ok = False
                sc_fail_reasons.append(f"planning_attempt={last_state.get('planning_attempt')}")
            if exp_intents[-1] != "clarify" and exp.get("feasible") is not None:
                oracle_env = _apply_env_spec(base_env, sc.get("oracle_env") or sc.get("env"))
                oracle_trip = Trip(**exp_trip_dict)
                o_time, o_soc = oracle_best(oracle_trip, oracle_env, graph=graph)

                sel: PlanResult | None = last_state.get("selected")
                r_time: PlanResult | None = last_state.get("result_time")
                r_soc: PlanResult | None = last_state.get("result_soc")

                feas_total += 1
                got_feas = bool(sel and sel.feasible)
                ok_feas = sc_feas_ok and got_feas == o_time.feasible and got_feas == bool(exp["feasible"])

                # Si es factible y la interpretación fue correcta, verificar ruta/parada/óptimo
                if ok_feas and o_time.feasible and o_time.option and sel and sel.option:
                    if exp_intents[-1] in ("plan", "replan"):
                        if abs(sel.option.total_time_min - o_time.option.total_time_min) > 0.1:
                            ok_feas = False
                    if "expected_station" in exp:
                        stop_id = sel.option.charging_stop.station_id if sel.option.charging_stop else None
                        if stop_id != exp["expected_station"]:
                            ok_feas = False
                    if "forbidden_station" in exp:
                        stop_id = sel.option.charging_stop.station_id if sel.option.charging_stop else None
                        if stop_id == exp["forbidden_station"]:
                            ok_feas = False
                    if "expected_route" in exp and sel.option.route != exp["expected_route"]:
                        ok_feas = False
                    if exp.get("expect_distinct_branches"):
                        if not (r_time and r_soc and r_time.option and r_soc.option and r_time.option != r_soc.option):
                            ok_feas = False

                if ok_feas:
                    feas_ok += 1
                else:
                    sc_feas_ok = False
                    sc_fail_reasons.append(f"feas={got_feas}")

                if cat == "replan" and o_time.feasible:
                    replan_total += 1
                    if ok_feas:
                        replan_ok += 1

            status_str = "OK" if (sc_turn_intents_ok and sc_fields_ok and sc_feas_ok) else "FAIL"
            print(
                f"[{model_label}] {sc_id}: {status_str} "
                f"(extract={sc_extract_methods}, explain={sc_explain_methods})",
                flush=True,
            )

            details.append(
                {
                    "model": model_label,
                    "scenario": sc_id,
                    "category": cat,
                    "intent_ok": sc_turn_intents_ok,
                    "fields_ok": sc_fields_ok,
                    "feas_ok": sc_feas_ok,
                    "extract_methods": ", ".join(sc_extract_methods) or "-",
                    "explain_methods": ", ".join(sc_explain_methods) or "-",
                    "fail_reason": "; ".join(sc_fail_reasons) or "-",
                    "got_intent": last_state.get("intent"),
                    "got_feasible": bool(last_state.get("selected") and last_state["selected"].feasible),
                }
            )
    finally:
        agent.close()
        if not mock and model_name:
            try:
                subprocess.run(
                    ["ollama", "stop", model_name],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
            except Exception:  # noqa: BLE001
                pass

    fallback_pct = round(100.0 * any_fallback_turns / total_turns, 1) if total_turns else 0.0
    summary = {
        "model": model_label,
        "mode": "mock" if mock else "llm",
        "prompt_version": PROMPT_VERSION,
        "intent_acc_pct": round(100.0 * intent_ok / intent_total, 1) if intent_total else 0.0,
        "field_acc_pct": round(100.0 * field_ok / field_total, 1) if field_total else 0.0,
        "feasibility_pct": round(100.0 * feas_ok / feas_total, 1) if feas_total else 0.0,
        "replan_pct": round(100.0 * replan_ok / replan_total, 1) if replan_total else 0.0,
        "fidelity_pct": round(100.0 * fid_matched / fid_total, 1) if fid_total else 100.0,
        "fallback_pct": fallback_pct,
        "extract_fallback_turns": extract_fallback_turns,
        "explain_fallback_turns": explain_fallback_turns,
        "total_turns": total_turns,
        "avg_latency_s": round(statistics.mean(latencies), 3) if latencies else 0.0,
        "median_latency_s": round(statistics.median(latencies), 3) if latencies else 0.0,
        "counts": (
            f"intent {intent_ok}/{intent_total}, campos {field_ok}/{field_total}, "
            f"fact {feas_ok}/{feas_total}, replan {replan_ok}/{replan_total}, "
            f"fidelidad {fid_matched}/{fid_total}, fallback {any_fallback_turns}/{total_turns}"
        ),
    }
    return summary, details


def _render_markdown(summaries: list[dict[str, Any]], details: list[dict[str, Any]]) -> str:
    scenario_count = len({detail["scenario"] for detail in details})
    lines = [
        f"# Resultados de Evaluación — VoltRoute ({scenario_count} escenarios, Prompt {PROMPT_VERSION})",
        "",
        "| Modelo | Modo | Intención (%) | Campos (%) | Factibilidad vs Oráculo (%) | Replanificación (%) | Fidelidad explicación (%) | Fallback (%) | Latencia prom. (s/turno) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summaries:
        fb_display = "N/A (mock)" if s["mode"] == "mock" else f"{s['fallback_pct']:.1f}"
        lines.append(
            f"| {s['model']} | {s['mode']} | {s['intent_acc_pct']:.1f} | {s['field_acc_pct']:.1f} | "
            f"{s['feasibility_pct']:.1f} | {s['replan_pct']:.1f} | {s['fidelity_pct']:.1f} | "
            f"{fb_display} | {s['avg_latency_s']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## Detalle por escenario",
            "",
            "| Modelo | Escenario | Categoría | Intención | Campos | Factibilidad | Método extract | Método explain | Diagnóstico |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for d in details:
        lines.append(
            f"| {d['model']} | {d['scenario']} | {d['category']} | "
            f"{'OK' if d['intent_ok'] else 'FAIL'} | "
            f"{'OK' if d['fields_ok'] else 'FAIL'} | "
            f"{'OK' if d['feas_ok'] else 'FAIL'} | "
            f"{d['extract_methods']} | {d['explain_methods']} | {d['fail_reason']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Evalúa VoltRoute sobre los escenarios de referencia.")
    parser.add_argument("--models", nargs="*", default=None, help="Modelos Ollama a evaluar.")
    parser.add_argument("--mock", action="store_true", help="Ejecuta solo en modo determinista sin Ollama.")
    parser.add_argument(
        "--include-mock",
        action="store_true",
        help="Incluye la línea base determinista (--mock) además de los modelos Ollama.",
    )
    parser.add_argument("--scenarios-dir", default="scenarios", help="Carpeta con los YAML.")
    parser.add_argument("--out-md", default="eval/results_urbano.md", help="Ruta salida Markdown.")
    parser.add_argument("--out-csv", default="eval/results_urbano.csv", help="Ruta salida CSV.")
    args = parser.parse_args()

    cfg = load_config()
    sc_dir = resolve_path(args.scenarios_dir)
    scenario_files = sorted(sc_dir.glob("s*.yaml"))
    scenarios = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in scenario_files]

    summaries: list[dict[str, Any]] = []
    all_details: list[dict[str, Any]] = []

    if args.mock:
        s, d = evaluate_model("mock-deterministic", None, None, True, scenarios)
        summaries.append(s)
        all_details.extend(d)
    else:
        base_url = cfg.get("llm", {}).get("base_url", "http://localhost:11434")
        installed = set(list_installed_ollama_models(base_url=base_url, exclude_embeddings=True))

        model_entries: list[tuple[str, bool | None]] = []
        if args.models:
            for m in args.models:
                model_entries.append((m, False if is_thinking_model(m) else None))
        else:
            for item in cfg.get("llm", {}).get("eval_models", []):
                if isinstance(item, dict):
                    name = item["name"]
                    r_flag = item.get("reasoning", False) if is_thinking_model(name) else None
                    model_entries.append((name, r_flag))
                else:
                    name = str(item)
                    model_entries.append((name, False if is_thinking_model(name) else None))

        for name, r_flag in model_entries:
            if installed and name not in installed:
                print(
                    f"[AVISO] Modelo '{name}' no encontrado en Ollama. "
                    f"Instálalo con: ollama pull {name}"
                )
                continue
            if not installed:
                print("[AVISO] No se pudo contactar Ollama en localhost:11434; omitiendo evaluación LLM.")
                break
            s, d = evaluate_model(name, name, r_flag, False, scenarios)
            summaries.append(s)
            all_details.extend(d)

        if args.include_mock:
            s, d = evaluate_model("mock-deterministic (línea base)", None, None, True, scenarios)
            summaries.append(s)
            all_details.extend(d)

    if not summaries:
        print("No se evaluó ningún modelo. Usa --mock para evaluación determinista.")
        return

    md_text = _render_markdown(summaries, all_details)
    print(md_text)

    out_md = resolve_path(args.out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(md_text, encoding="utf-8")

    out_csv = resolve_path(args.out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "model",
        "mode",
        "prompt_version",
        "intent_acc_pct",
        "field_acc_pct",
        "feasibility_pct",
        "replan_pct",
        "fidelity_pct",
        "fallback_pct",
        "extract_fallback_turns",
        "explain_fallback_turns",
        "total_turns",
        "avg_latency_s",
        "median_latency_s",
        "counts",
    ]
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(summaries)


if __name__ == "__main__":
    main()
