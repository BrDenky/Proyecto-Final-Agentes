"""Pruebas del simulador dinámico de avance y eventos en ruta."""

from __future__ import annotations

import pytest

from agent.graph import default_env_state
from core.corridor import load_corridor
from core.models import Trip
from core.planner import plan_route, select_min_time
from core.simulator import RouteSimulator, SimEvent


def test_simulator_completes_direct_trip() -> None:
    """Avanzar paso a paso en ruta directa finaliza con el SoC esperado."""
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="centro", soc_pct=80.0, reserve_pct=15.0)
    plan = select_min_time(plan_route(trip, env, graph=graph)).option
    assert plan is not None

    sim = RouteSimulator(graph=graph, trip=trip, plan=plan, env=env)
    for _ in range(30):
        res = sim.step(10.0)
        if res.finished:
            break
    assert sim.finished is True
    assert sim.current_node == "centro"
    assert sim.current_soc_pct == pytest.approx(plan.arrival_soc_pct, abs=0.2)


def test_simulator_charges_at_planned_stop() -> None:
    """El simulador ejecuta la parada de carga y eleva el SoC al objetivo."""
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="bicentenario", soc_pct=18.0, reserve_pct=15.0)
    plan = select_min_time(plan_route(trip, env, graph=graph)).option
    assert plan is not None
    assert plan.charging_stop is not None

    sim = RouteSimulator(graph=graph, trip=trip, plan=plan, env=env)
    saw_charging = False
    for _ in range(60):
        res = sim.step(10.0)
        if res.charging:
            saw_charging = True
        if res.finished:
            break
    assert saw_charging is True
    assert sim.charged_at_stop is True
    assert sim.finished is True
    assert sim.current_soc_pct == pytest.approx(plan.arrival_soc_pct, abs=0.2)


def test_outage_midroute_triggers_valid_replan() -> None:
    """Un corte de estación en mitad de ruta invalida el plan y permite replanificar."""
    graph = load_corridor()
    env = default_env_state()
    # Quitumbe -> Bicentenario con 18%: CEN-01 es la parada más rápida.
    trip = Trip(origin="quitumbe", destination="bicentenario", soc_pct=18.0, reserve_pct=15.0)
    plan = select_min_time(plan_route(trip, env, graph=graph)).option
    assert plan is not None
    assert plan.charging_stop is not None
    assert plan.charging_stop.station_id == "CEN-01"

    sim = RouteSimulator(
        graph=graph,
        trip=trip,
        plan=plan,
        env=env,
        scheduled_events=[
            SimEvent(
                event_type="station_outage",
                station_id="CEN-01",
                trigger_node="recreo",
            )
        ],
    )

    invalidated_step = None
    for _ in range(40):
        step_res = sim.step(10.0)
        if step_res.plan_invalidated:
            invalidated_step = step_res
            break

    assert invalidated_step is not None
    assert invalidated_step.replan_message is not None
    assert "CEN-01" in invalidated_step.replan_message

    # Replanificar desde el estado actual
    new_trip = Trip(
        origin=invalidated_step.current_node,
        current_node=invalidated_step.current_node,
        destination="bicentenario",
        soc_pct=invalidated_step.current_soc_pct,
        reserve_pct=15.0,
    )
    new_res = select_min_time(plan_route(new_trip, sim.env, graph=graph))
    assert new_res.feasible is True
    assert new_res.option is not None
    assert new_res.option.charging_stop is not None
    assert new_res.option.charging_stop.station_id == "REC-01"

    sim.update_plan(new_res.option, new_trip=new_trip)
    for _ in range(60):
        res = sim.step(10.0)
        if res.finished:
            break
    assert sim.finished is True
    assert sim.current_node == "bicentenario"


def test_manual_soc_drop_and_busy_events() -> None:
    """Eventos manuales soc_drop y station_busy actualizan SoC/estación e invalidan cuando aplica."""
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="bicentenario", soc_pct=18.0, reserve_pct=15.0)
    plan = select_min_time(plan_route(trip, env, graph=graph)).option
    assert plan is not None
    stop_id = plan.charging_stop.station_id if plan.charging_stop else "CEN-01"

    sim = RouteSimulator(graph=graph, trip=trip, plan=plan, env=env)
    busy_res = sim.apply_event(
        SimEvent(event_type="station_busy", station_id=stop_id, wait_min=35.0)
    )
    assert sim.env.stations[stop_id].status == "busy"
    assert sim.env.stations[stop_id].est_wait_min == 35.0
    assert busy_res.plan_invalidated is True

    drop_res = sim.apply_event(SimEvent(event_type="soc_drop", soc_drop_pct=8.0))
    assert drop_res.current_soc_pct == pytest.approx(10.0, abs=1e-6)
    assert drop_res.plan_invalidated is True


def test_urban_traffic_changes_the_best_route_and_triggers_replanning() -> None:
    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="centro", destination="bicentenario", soc_pct=90, reserve_pct=15)
    before = select_min_time(plan_route(trip, env, graph=graph)).option
    assert before.route == ["centro", "ejido", "carolina", "bicentenario"]
    sim = RouteSimulator(graph=graph, trip=trip, plan=before, env=env)
    event = sim.apply_event(SimEvent(event_type="road_delay", road=("centro", "ejido"), wait_min=15))
    assert event.plan_invalidated and "Tráfico" in event.replan_message
    after = select_min_time(plan_route(trip, sim.env, graph=graph)).option
    assert after.route == ["centro", "floresta", "carolina", "bicentenario"]
    assert after.total_time_min == pytest.approx(34)
    assert env.traffic_delay("centro", "ejido") == 0
