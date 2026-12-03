"""Oráculo exhaustivo para validar las respuestas del planificador."""

from __future__ import annotations

import networkx as nx

from core.corridor import graph_with_traffic, load_corridor
from core.models import EnvState, PlanOption, PlanResult, Trip
from core.planner import (
    diagnose_infeasibility,
    evaluate_path_options,
    select_max_soc,
    select_min_time,
)


def oracle_plan_route(
    trip: Trip,
    env: EnvState,
    graph: nx.DiGraph | None = None,
) -> list[PlanOption]:
    """Enumera todas las rutas simples posibles y todas las paradas válidas."""
    if graph is None:
        graph = load_corridor()
    graph = graph_with_traffic(graph, env)

    origin = trip.current_node or trip.origin
    destination = trip.destination
    if not origin or not destination or trip.soc_pct is None or trip.reserve_pct is None:
        return []
    if origin not in graph or destination not in graph:
        return []

    if origin == destination:
        return evaluate_path_options(graph, [origin], trip, env)

    options: list[PlanOption] = []
    for path in nx.all_simple_paths(graph, origin, destination):
        options.extend(evaluate_path_options(graph, path, trip, env))
    return options


def oracle_best(
    trip: Trip,
    env: EnvState,
    graph: nx.DiGraph | None = None,
) -> tuple[PlanResult, PlanResult]:
    """Devuelve las soluciones óptimas (min_time, max_soc) sobre todas las rutas simples."""
    if graph is None:
        graph = load_corridor()

    options = oracle_plan_route(trip, env, graph=graph)
    reason = None if options else diagnose_infeasibility(graph, trip, env, k_routes=50)
    return select_min_time(options, reason=reason), select_max_soc(options, reason=reason)
