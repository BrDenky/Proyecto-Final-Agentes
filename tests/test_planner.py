"""Pruebas del planificador y paridad exhaustiva contra el oráculo."""

from __future__ import annotations

import pytest

from agent.graph import default_env_state
from core.corridor import graph_nodes, load_corridor
from core.models import Trip, load_config
from core.oracle import oracle_best
from core.planner import (
    diagnose_infeasibility,
    plan_route,
    select_max_soc,
    select_min_time,
)


def test_planner_matches_oracle_all_od_pairs() -> None:
    """Todos los 90 pares origen-destino deben coincidir con el oráculo en factibilidad y óptimos."""
    cfg = load_config()
    k_routes = int(cfg["planner"]["k_routes"])
    graph = load_corridor()
    env = default_env_state(cfg)
    node_ids = sorted(graph_nodes(graph).keys())

    checked_pairs = 0
    for origin in node_ids:
        for dest in node_ids:
            if origin == dest:
                continue
            checked_pairs += 1
            for soc in (55.0, 80.0):
                trip = Trip(origin=origin, destination=dest, soc_pct=soc, reserve_pct=15.0)
                opts = plan_route(trip, env, graph=graph, k_routes=k_routes)
                p_time = select_min_time(opts)
                p_soc = select_max_soc(opts)

                o_time, o_soc = oracle_best(trip, env, graph=graph)
                assert p_time.feasible == o_time.feasible, f"Mismatch feasible {origin}->{dest}@{soc}"
                assert p_soc.feasible == o_soc.feasible
                if o_time.feasible and o_time.option and p_time.option:
                    assert p_time.option.total_time_min == pytest.approx(
                        o_time.option.total_time_min, abs=1e-4
                    )
                    assert p_time.option.arrival_soc_pct == pytest.approx(
                        o_time.option.arrival_soc_pct, abs=1e-4
                    )
                if o_soc.feasible and o_soc.option and p_soc.option:
                    assert p_soc.option.arrival_soc_pct == pytest.approx(
                        o_soc.option.arrival_soc_pct, abs=1e-4
                    )
                    assert p_soc.option.total_time_min == pytest.approx(
                        o_soc.option.total_time_min, abs=1e-4
                    )

    assert checked_pairs == 90


def test_incompatible_connector_skipped_and_infeasible() -> None:
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="mariscal", destination="bicentenario", soc_pct=16, reserve_pct=15)
    options = plan_route(trip, env, graph=graph)
    assert select_min_time(options).option.charging_stop.station_id == "CAR-01"
    assert all(o.charging_stop is None or o.charging_stop.station_id != "MAR-01" for o in options)
    for station in ("CAR-01", "CEN-01", "REC-01"):
        env = env.with_station_update(station, "out_of_service")
    assert not plan_route(trip, env, graph=graph)
    assert "MAR-01" in diagnose_infeasibility(graph, trip, env)


def test_outage_and_total_infeasibility() -> None:
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="bicentenario", soc_pct=18, reserve_pct=15)
    assert select_min_time(plan_route(trip, env, graph=graph)).option.charging_stop.station_id == "CEN-01"
    env = env.with_station_update("CEN-01", "out_of_service")
    assert select_min_time(plan_route(trip, env, graph=graph)).option.charging_stop.station_id == "REC-01"
    for station in ("CAR-01", "REC-01"):
        env = env.with_station_update(station, "out_of_service")
    assert not plan_route(trip, env, graph=graph)
    assert "fuera de servicio" in diagnose_infeasibility(graph, trip, env)


def test_busy_station_adds_wait_and_compare_branches_differ() -> None:
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="centro", soc_pct=90, reserve_pct=15)
    options = plan_route(trip, env, graph=graph)
    fastest = select_min_time(options).option
    highest_charge = select_max_soc(options).option
    assert fastest.route != highest_charge.route
    assert fastest.total_time_min < highest_charge.total_time_min
    assert highest_charge.arrival_soc_pct > fastest.arrival_soc_pct
    low_charge = Trip(origin="recreo", destination="bicentenario", soc_pct=17, reserve_pct=15)
    busy = env.with_station_update("CEN-01", "busy", est_wait_min=40)
    base_option = select_min_time(plan_route(low_charge, env, graph=graph)).option
    busy_option = select_min_time(plan_route(low_charge, busy, graph=graph)).option
    assert base_option.charging_stop.station_id == "CEN-01"
    assert busy_option.charging_stop.station_id == "REC-01"
    assert busy_option.total_time_min > base_option.total_time_min
