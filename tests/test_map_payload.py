"""Pruebas del armado de datos del mapa animado (app/map_payload.py)."""

from __future__ import annotations

import json

import pytest

from agent.graph import default_env_state
from app.map_payload import build_map_payload, plan_id, route_position
from app.map_view import _soc_to_rgb
from core.corridor import graph_nodes, load_corridor
from core.models import Trip
from core.planner import plan_route, select_max_soc, select_min_time
from core.road_geometry import bearing_at
from core.simulator import RouteSimulator


@pytest.fixture(scope="module")
def setup():
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="bicentenario", soc_pct=18.0, reserve_pct=15.0)
    results = plan_route(trip, env, graph=graph)
    plan = select_min_time(results).option
    assert plan is not None and plan.charging_stop is not None
    return graph, env, trip, plan, results


def test_network_uses_real_geometry_without_duplicates(setup):
    graph, env, _, _, _ = setup
    payload = build_map_payload(graph, env, None, None)
    tooltips = [row["tooltip"] for row in payload["network"]]
    assert len(tooltips) == len(set(tooltips)) == graph.number_of_edges() // 2
    assert all(len(row["path"]) > 2 for row in payload["network"])
    assert payload["route"] is None and payload["vehicle"] is None and payload["plan_id"] is None


def test_route_legs_follow_nodes_and_soc_colors(setup):
    graph, env, _, plan, _ = setup
    nodes = graph_nodes(graph)
    route = build_map_payload(graph, env, plan, None, reserve_pct=15.0)["route"]
    assert len(route["legs"]) == len(plan.legs)
    for leg_payload, leg in zip(route["legs"], plan.legs):
        start, end = leg_payload["path"][0], leg_payload["path"][-1]
        assert start == [round(nodes[leg.origin].lon, 6), round(nodes[leg.origin].lat, 6)]
        assert end == [round(nodes[leg.destination].lon, 6), round(nodes[leg.destination].lat, 6)]
        assert leg_payload["color"] == _soc_to_rgb(leg.soc_end_pct, 15.0)
    stop = route["charging_stop"]
    assert plan.route[stop["node_index"]] == plan.charging_stop.node_id
    assert stop["soc_to"] == pytest.approx(plan.charging_stop.soc_departure_pct, abs=0.01)


def test_route_position_tracks_simulator(setup):
    graph, env, trip, plan, _ = setup
    sim = RouteSimulator(graph=graph, trip=trip, plan=plan, env=env)
    assert route_position(sim) == 0.0
    for _ in range(200):
        sim.step(1.0)
        pos = route_position(sim)
        assert 0.0 <= pos <= len(plan.legs)
        assert pos == pytest.approx(
            len(plan.legs) if sim.finished else sim.leg_index + sim.leg_progress
        )
        if sim.finished:
            break
    assert sim.finished
    vehicle = build_map_payload(graph, env, plan, sim, reserve_pct=15.0)["vehicle"]
    assert vehicle["finished"] and vehicle["route_pos"] == len(plan.legs)
    assert vehicle["soc_color"] == _soc_to_rgb(sim.current_soc_pct, 15.0)


def test_vehicle_parks_when_another_plan_is_shown(setup):
    graph, env, trip, plan, results = setup
    other = select_max_soc(results).option
    sim = RouteSimulator(graph=graph, trip=trip, plan=plan, env=env)
    sim.step(5.0)
    same = build_map_payload(graph, env, plan, sim)
    assert same["vehicle"]["route_pos"] is not None
    if other is not None and plan_id(other) != plan_id(plan):
        shown = build_map_payload(graph, env, other, sim)
        assert shown["plan_id"] == plan_id(other)
        assert shown["vehicle"]["route_pos"] is None


def test_plan_id_is_stable_and_sensitive(setup):
    _, _, _, plan, _ = setup
    assert plan_id(plan) == plan_id(plan.model_copy(deep=True))
    no_stop = plan.model_copy(update={"charging_stop": None})
    assert plan_id(no_stop) != plan_id(plan)
    shorter = plan.model_copy(update={"route": plan.route[:-1]})
    assert plan_id(shorter) != plan_id(plan)


def test_payload_is_json_and_compact(setup):
    graph, env, trip, plan, _ = setup
    sim = RouteSimulator(graph=graph, trip=trip, plan=plan, env=env)
    payload = build_map_payload(graph, env, plan, sim, tick=3, follow_vehicle=True)
    text = json.dumps(payload)
    assert len(text) < 200_000
    assert json.loads(text)["tick"] == 3


def test_bearing_points_north_and_east():
    assert bearing_at([[0.0, 0.0], [0.0, 1.0]], 0.5) == pytest.approx(0.0)
    assert bearing_at([[0.0, 0.0], [1.0, 0.0]], 0.5) == pytest.approx(90.0)
