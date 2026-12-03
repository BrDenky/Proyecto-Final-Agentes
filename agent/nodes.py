"""Nodos del grafo LangGraph de VoltRoute."""

from __future__ import annotations

import time
from typing import Any, Callable, Literal

import networkx as nx
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda, RunnableParallel

from agent.llm import ExtractedRequest, VoltRouteLLM
from agent.state import AgentState
from core.corridor import graph_nodes, normalize_node_name
from agent.tools import make_route_tools
from core.models import EnvState, Node, PlanOption, PlanResult, Trip
from core.planner import select_max_soc, select_min_time
from core.stations import find_station

_FIELD_LABELS = {
    "origin": "sector de origen",
    "destination": "sector de destino",
    "soc_pct": "porcentaje actual de batería (%)",
    "reserve_pct": "reserva mínima deseada al llegar (%)",
}


def _apply_station_events(
    env: EnvState,
    events: list[dict[str, Any]],
) -> tuple[EnvState, list[str]]:
    applied: list[str] = []
    updated = env
    for ev in events:
        st = find_station(
            updated.stations,
            station_id=ev.get("station_id"),
            node_name=ev.get("node_name"),
        )
        if st is None:
            continue
        status = ev.get("status", "out_of_service")
        wait_min = ev.get("wait_min")
        if status == "busy" and wait_min is None:
            wait_min = 20.0
        updated = updated.with_station_update(st.id, status, est_wait_min=wait_min)
        applied.append(f"{st.id}->{status}")
    return updated, applied


def _merge_trip(
    prev_trip: Trip | None,
    extracted: ExtractedRequest,
    nodes: dict[str, Node],
) -> Trip:
    prev = prev_trip.model_copy() if prev_trip is not None else Trip()

    ext_origin = normalize_node_name(extracted.origin, nodes=nodes)
    ext_dest = normalize_node_name(extracted.destination, nodes=nodes)
    ext_curr = normalize_node_name(extracted.current_node, nodes=nodes)

    if extracted.intent == "replan":
        current_node = ext_curr or ext_origin or prev.current_node or prev.origin
        origin = current_node or prev.origin
        destination = ext_dest or prev.destination
        soc_pct = extracted.soc_pct if extracted.soc_pct is not None else prev.soc_pct
        reserve_pct = (
            extracted.reserve_pct if extracted.reserve_pct is not None else prev.reserve_pct
        )
        return Trip(
            origin=origin,
            destination=destination,
            soc_pct=soc_pct,
            reserve_pct=reserve_pct,
            current_node=current_node,
        )

    origin = ext_origin or prev.origin
    destination = ext_dest or prev.destination
    current_node = ext_curr
    if ext_origin or ext_dest:
        # Nueva planificación explícita: limpia current_node previo salvo que se indique
        current_node = ext_curr
    else:
        current_node = prev.current_node

    soc_pct = extracted.soc_pct if extracted.soc_pct is not None else prev.soc_pct
    reserve_pct = extracted.reserve_pct if extracted.reserve_pct is not None else prev.reserve_pct

    return Trip(
        origin=origin,
        destination=destination,
        soc_pct=soc_pct,
        reserve_pct=reserve_pct,
        current_node=current_node,
    )


def route_after_extract(
    state: AgentState,
) -> Literal["clarify", "replan", "plan", "compare"]:
    """Arista condicional determinista tras la extracción."""
    if state.get("missing_fields"):
        return "clarify"
    intent = state.get("intent")
    if intent == "clarify":
        return "clarify"
    if intent == "replan":
        return "replan"
    if intent == "compare":
        return "compare"
    return "plan"


def violates_reserve(option: PlanOption, reserve: float) -> bool:
    """Check every battery estimate, including arrival at the charger and destination."""
    levels = [option.arrival_soc_pct, option.min_soc_pct]
    for leg in option.legs:
        levels.extend((leg.soc_start_pct, leg.soc_end_pct))
    if stop := option.charging_stop:
        levels.extend((stop.soc_arrival_pct, stop.soc_departure_pct))
    return min(levels) + 1e-6 < reserve


def make_nodes(
    graph: nx.DiGraph,
    llm: VoltRouteLLM,
    k_routes: int = 12,
) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
    """Crea todas las funciones de nodo del grafo VoltRoute."""
    nodes = graph_nodes(graph)
    tools = make_route_tools(graph)

    def extract_node(state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        messages = state.get("messages") or []
        last_msg = messages[-1].content if messages else ""
        user_text = last_msg if isinstance(last_msg, str) else str(last_msg)

        prev_trip = state.get("trip")
        extracted, meta = llm.extract(user_text, prev_trip)

        merged_trip = _merge_trip(prev_trip, extracted, nodes)
        ambiguous = set(extracted.ambiguous_fields)
        if ambiguous:
            updates = dict.fromkeys(ambiguous)
            if "origin" in ambiguous:
                updates["current_node"] = None
            merged_trip = merged_trip.model_copy(update=updates)
        missing = list(dict.fromkeys(merged_trip.missing_fields() + extracted.ambiguous_fields))

        intent = extracted.intent
        if missing:
            intent = "clarify"
        elif intent == "clarify":
            intent = "plan"

        env = EnvState.from_snapshot(state["env_snapshot"])
        events_dump = [ev.model_dump() for ev in extracted.station_events]
        env, applied_events = _apply_station_events(env, events_dump)

        trace_entry = {
            "node": "extract",
            "intent": intent,
            "missing_fields": missing,
            "trip": merged_trip.model_dump(),
            "station_events_applied": applied_events,
            "llm": meta,
            "duration_s": round(time.perf_counter() - t0, 4),
        }

        return {
            "trip": merged_trip,
            "intent": intent,
            "missing_fields": missing,
            "env_snapshot": env.to_snapshot(),
            "extracted": extracted.model_dump(),
            "candidate_options": [],
            "planning_attempt": 0,
            "reserve_feedback": None,
            "result_time": None,
            "result_soc": None,
            "selected": None,
            "answer": None,
            "trace": {"__reset__": True, "items": [trace_entry]},
        }

    def clarify_node(state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        missing = state.get("missing_fields") or []
        if not missing:
            question = "Indícame origen, destino, porcentaje de batería actual y reserva mínima para planificar tu ruta."
        else:
            labels = [_FIELD_LABELS.get(f, f) for f in missing]
            if len(labels) == 1:
                items_txt = labels[0]
            else:
                items_txt = ", ".join(labels[:-1]) + f" y {labels[-1]}"
            question = f"Para calcular la ruta me falta que indiques: {items_txt}."

        return {
            "answer": question,
            "messages": [AIMessage(content=question)],
            "trace": [
                {
                    "node": "clarify",
                    "missing_fields": missing,
                    "duration_s": round(time.perf_counter() - t0, 4),
                }
            ],
        }

    def replan_node(state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        trip = state["trip"] or Trip()
        updated_trip = trip.model_copy()
        if updated_trip.current_node:
            updated_trip.origin = updated_trip.current_node

        return {
            "trip": updated_trip,
            "trace": [
                {
                    "node": "replan",
                    "origin": updated_trip.origin,
                    "destination": updated_trip.destination,
                    "soc_pct": updated_trip.soc_pct,
                    "duration_s": round(time.perf_counter() - t0, 4),
                }
            ],
        }

    def _compute_options(node_name: str, state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        trip = state["trip"]
        attempt = state.get("planning_attempt", 0) + 1
        feedback = state.get("reserve_feedback")
        search_limit = k_routes * attempt
        options = tools["search_ev_routes"].invoke(
            {"trip": trip.model_dump(), "env_snapshot": state["env_snapshot"], "k_routes": search_limit}
        ) if trip else []
        if feedback and trip and trip.reserve_pct is not None:
            options = [option for option in options if not violates_reserve(option, trip.reserve_pct)]
        return {
            "candidate_options": options,
            "planning_attempt": attempt,
            "trace": [
                {
                    "node": node_name,
                    "tool": "search_ev_routes",
                    "options_count": len(options),
                    "attempt": attempt,
                    "constraint_feedback": feedback,
                    "duration_s": round(time.perf_counter() - t0, 4),
                }
            ],
        }

    def plan_node(state: AgentState) -> dict[str, Any]:
        return _compute_options("plan", state)

    def compare_node(state: AgentState) -> dict[str, Any]:
        return _compute_options("compare", state)

    def branch_min_time_node(state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        options = state.get("candidate_options") or []
        reason = None
        if not options and state.get("trip"):
            reason = tools["diagnose_route"].invoke({
                "trip": state["trip"].model_dump(), "env_snapshot": state["env_snapshot"],
                "k_routes": k_routes * state["planning_attempt"],
            })
        res: PlanResult = select_min_time(options, reason=reason)
        return {
            "result_time": res,
            "trace": [
                {
                    "node": "branch_min_time",
                    "feasible": res.feasible,
                    "total_time_min": round(res.option.total_time_min, 2) if res.option else None,
                    "duration_s": round(time.perf_counter() - t0, 4),
                }
            ],
        }

    def branch_max_soc_node(state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        options = state.get("candidate_options") or []
        reason = None
        if not options and state.get("trip"):
            reason = tools["diagnose_route"].invoke({
                "trip": state["trip"].model_dump(), "env_snapshot": state["env_snapshot"],
                "k_routes": k_routes * state["planning_attempt"],
            })
        res: PlanResult = select_max_soc(options, reason=reason)
        return {
            "result_soc": res,
            "trace": [
                {
                    "node": "branch_max_soc",
                    "feasible": res.feasible,
                    "arrival_soc_pct": round(res.option.arrival_soc_pct, 2) if res.option else None,
                    "duration_s": round(time.perf_counter() - t0, 4),
                }
            ],
        }

    parallel = RunnableParallel(
        fastest=RunnableLambda(branch_min_time_node),
        highest_charge=RunnableLambda(branch_max_soc_node),
    )

    def evaluate_options(state: AgentState) -> dict[str, Any]:
        branches = parallel.invoke(state)
        return {**branches["fastest"], **branches["highest_charge"],
                "trace": branches["fastest"]["trace"] + branches["highest_charge"]["trace"]}

    def check_reserve(state: AgentState) -> dict[str, Any]:
        fastest = state["result_time"]
        highest_charge = state["result_soc"]
        trip = state.get("trip")
        reserve = trip.reserve_pct if trip else None
        feedback = None
        if reserve is not None:
            invalid = any(
                result.option is not None and violates_reserve(result.option, reserve)
                for result in (fastest, highest_charge)
            )
            exhausted_with_reserve = not fastest.feasible and "reserva" in (fastest.reason or "").lower()
            if invalid or exhausted_with_reserve:
                feedback = f"Mantener una reserva de {reserve:g}% en todos los tramos y al llegar."
            if invalid:
                reason = f"La ruta propuesta viola la reserva. {feedback}"
                fastest = select_min_time([], reason=reason)
                highest_charge = select_max_soc([], reason=reason)
        return {
            "result_time": fastest,
            "result_soc": highest_charge,
            "selected": fastest,
            "reserve_feedback": feedback,
            "trace": [{
                "node": "check_reserve", "attempt": state["planning_attempt"],
                "constraint_feedback": feedback, "feasible": fastest.feasible,
            }],
        }

    def explain_node(state: AgentState) -> dict[str, Any]:
        t0 = time.perf_counter()
        answer, meta = llm.explain(
            intent=state.get("intent"),
            trip=state.get("trip"),
            result_time=state.get("result_time"),
            result_soc=state.get("result_soc"),
            selected=state.get("selected"),
        )
        return {
            "answer": answer,
            "messages": [AIMessage(content=answer)],
            "trace": [
                {
                    "node": "explain",
                    "llm": meta,
                    "duration_s": round(time.perf_counter() - t0, 4),
                }
            ],
        }

    return {
        "extract": extract_node,
        "clarify": clarify_node,
        "replan": replan_node,
        "plan": plan_node,
        "compare": compare_node,
        "evaluate_options": evaluate_options,
        "check_reserve": check_reserve,
        "explain": explain_node,
    }
