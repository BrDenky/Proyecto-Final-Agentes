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
    """AMB-01 (CHAdeMO) nunca se usa para vehículo CCS2."""
    graph = load_corridor()
    env = default_env_state()

    # Quito -> Guaranda con 50% necesita carga y debe evitar AMB-01 usando LAT-01
    trip_ok = Trip(origin="quito", destination="guaranda", soc_pct=50.0, reserve_pct=15.0)
    opts_ok = plan_route(trip_ok, env, graph=graph)
    res_ok = select_min_time(opts_ok)
    assert res_ok.feasible is True
    assert res_ok.option is not None
    assert res_ok.option.charging_stop is not None
    assert res_ok.option.charging_stop.station_id == "LAT-01"
    for opt in opts_ok:
        if opt.charging_stop:
            assert opt.charging_stop.station_id != "AMB-01"

    # Ambato -> Riobamba con 25% y reserva 15%: necesita cargar, pero AMB-01 es CHAdeMO
    trip_bad = Trip(origin="ambato", destination="riobamba", soc_pct=25.0, reserve_pct=15.0)
    opts_bad = plan_route(trip_bad, env, graph=graph)
    assert opts_bad == []
    reason = diagnose_infeasibility(graph, trip_bad, env)
    assert "AMB-01" in reason or "CHAdeMO" in reason


def test_outage_and_total_infeasibility() -> None:
    """Caída de ALA-01 redirige a RIO-01; caída de ambas vuelve infactible Quito->Cuenca@65%."""
    graph = load_corridor()
    env = default_env_state()

    env_ala_down = env.with_station_update("ALA-01", "out_of_service")
    trip_rio = Trip(origin="riobamba", destination="cuenca", soc_pct=40.0, reserve_pct=15.0)
    res_rio = select_min_time(plan_route(trip_rio, env_ala_down, graph=graph))
    assert res_rio.feasible is True
    assert res_rio.option is not None
    assert res_rio.option.charging_stop is not None
    assert res_rio.option.charging_stop.station_id == "RIO-01"

    env_both_down = env_ala_down.with_station_update("RIO-01", "out_of_service")
    trip_inf = Trip(origin="quito", destination="cuenca", soc_pct=65.0, reserve_pct=15.0)
    opts_inf = plan_route(trip_inf, env_both_down, graph=graph)
    reason = diagnose_infeasibility(graph, trip_inf, env_both_down)
    res_inf = select_min_time(opts_inf, reason=reason)
    assert res_inf.feasible is False
    assert res_inf.reason is not None
    assert "ALA-01" in res_inf.reason or "RIO-01" in res_inf.reason


def test_busy_station_adds_wait_and_compare_branches_differ() -> None:
    """Estación ocupada suma espera; Latacunga->Cuenca@85% produce ramas distintas min_time vs max_soc."""
    graph = load_corridor()
    env = default_env_state()

    trip_cmp = Trip(origin="latacunga", destination="cuenca", soc_pct=85.0, reserve_pct=15.0)
    opts = plan_route(trip_cmp, env, graph=graph)
    r_time = select_min_time(opts)
    r_soc = select_max_soc(opts)
    assert r_time.feasible and r_soc.feasible
    assert r_time.option is not None and r_soc.option is not None
    assert r_time.option.total_time_min < r_soc.option.total_time_min
    assert r_soc.option.arrival_soc_pct > r_time.option.arrival_soc_pct

    # Si RIO-01 está muy congestionada, el tiempo total aumenta reflejando est_wait_min
    env_busy = env.with_station_update("RIO-01", "busy", est_wait_min=50.0)
    trip_lat_ala = Trip(origin="latacunga", destination="alausi", soc_pct=45.0, reserve_pct=15.0)
    base_res = select_min_time(plan_route(trip_lat_ala, env, graph=graph))
    busy_res = select_min_time(plan_route(trip_lat_ala, env_busy, graph=graph))
    assert base_res.feasible and busy_res.feasible
    assert base_res.option is not None and busy_res.option is not None
    assert busy_res.option.total_time_min >= base_res.option.total_time_min
