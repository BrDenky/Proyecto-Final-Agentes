"""Datos del mapa animado (Python → componente JS).

Funciones puras, sin Streamlit, para poder probarlas. El componente JS sólo
dibuja e interpola lo que se arma aquí: la posición, el SoC, la carga y los
eventos los decide ``core.simulator.RouteSimulator``.
"""

from __future__ import annotations

import hashlib
from typing import Any

import networkx as nx

from app.map_view import _soc_to_rgb, _status_label
from core.corridor import graph_nodes
from core.models import EnvState, PlanOption
from core.road_geometry import segment_path
from core.simulator import RouteSimulator

DEFAULT_TICK_MS = 1000


def _r6(path: list[list[float]]) -> list[list[float]]:
    return [[round(x, 6), round(y, 6)] for x, y in path]


def build_network(graph: nx.DiGraph, env: EnvState) -> list[dict[str, Any]]:
    """Red vial base con geometría real, un registro por par no dirigido."""
    nodes = graph_nodes(graph)
    seen: set[tuple[str, str]] = set()
    rows: list[dict[str, Any]] = []
    for u, v, data in graph.edges(data=True):
        pair = tuple(sorted((u, v)))
        if pair in seen:
            continue
        seen.add(pair)
        nu, nv = nodes[u], nodes[v]
        seg = data["segment"]
        delay = env.traffic_delay(u, v)
        rows.append(
            {
                "path": _r6(segment_path(u, v, [nu.lon, nu.lat], [nv.lon, nv.lat])),
                "delayed": bool(delay),
                "tooltip": f"{nu.name} ↔ {nv.name} ({seg.distance_km:.1f} km, {seg.time_min + delay:.0f} min)",
            }
        )
    return rows


def build_sectors(graph: nx.DiGraph) -> list[dict[str, Any]]:
    return [
        {
            "id": n.id,
            "name": n.name,
            "position": [round(n.lon, 6), round(n.lat, 6)],
            "tooltip": f"{n.name} ({n.altitude_m:.0f} m s. n. m.)",
        }
        for n in graph_nodes(graph).values()
    ]


def build_stations(graph: nx.DiGraph, env: EnvState) -> list[dict[str, Any]]:
    nodes = graph_nodes(graph)
    rows = []
    for st in env.stations.values():
        node = nodes.get(st.node_id)
        if node is None:
            continue
        compat = "Compatible" if st.connector == env.vehicle.connector else "Incompatible"
        rows.append(
            {
                "id": st.id,
                "node_id": st.node_id,
                "position": [round(node.lon + 0.003, 6), round(node.lat, 6)],
                "status": st.status,
                "tooltip": (
                    f"{st.id} · {st.name} | {st.connector} ({compat}) | {st.power_kw:.0f} kW | "
                    f"{_status_label(st.status)} (espera {st.est_wait_min:.0f} min)"
                ),
            }
        )
    return rows


def plan_id(plan_option: PlanOption | None) -> str | None:
    """Hash corto y estable del plan: cambia si cambia la ruta o la parada."""
    if plan_option is None or not plan_option.legs:
        return None
    stop = plan_option.charging_stop.station_id if plan_option.charging_stop else "-"
    raw = "|".join(plan_option.route) + "#" + stop
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def build_route(
    graph: nx.DiGraph, plan_option: PlanOption | None, reserve_pct: float
) -> dict[str, Any] | None:
    """Polilínea real por tramo, coloreada por SoC al final del tramo, y la parada de carga."""
    if plan_option is None or not plan_option.legs:
        return None
    nodes = graph_nodes(graph)
    legs = []
    for leg in plan_option.legs:
        nu, nv = nodes[leg.origin], nodes[leg.destination]
        legs.append(
            {
                "origin": leg.origin,
                "destination": leg.destination,
                "path": _r6(
                    segment_path(leg.origin, leg.destination, [nu.lon, nu.lat], [nv.lon, nv.lat])
                ),
                "soc_start": round(leg.soc_start_pct, 2),
                "soc_end": round(leg.soc_end_pct, 2),
                "color": _soc_to_rgb(leg.soc_end_pct, reserve_pct),
                "tooltip": (
                    f"{nu.name} → {nv.name} | {leg.distance_km:.1f} km, {leg.time_min:.0f} min | "
                    f"SoC: {leg.soc_start_pct:.1f}% → {leg.soc_end_pct:.1f}%"
                ),
            }
        )
    stop_payload = None
    stop = plan_option.charging_stop
    if stop is not None and stop.node_id in plan_option.route:
        node = nodes[stop.node_id]
        stop_payload = {
            "station_id": stop.station_id,
            "node_index": plan_option.route.index(stop.node_id),
            "soc_from": round(stop.soc_arrival_pct, 2),
            "soc_to": round(stop.soc_departure_pct, 2),
            "position": [round(node.lon, 6), round(node.lat, 6)],
        }
    dest = nodes[plan_option.route[-1]]
    return {
        "legs": legs,
        "charging_stop": stop_payload,
        "destination": {"name": dest.name, "position": [round(dest.lon, 6), round(dest.lat, 6)]},
        "reserve_pct": round(reserve_pct, 2),
    }


def route_position(sim: RouteSimulator) -> float:
    """Avance sobre la ruta: ``leg_index + leg_progress`` acotado a ``[0, n_tramos]``."""
    n = len(sim.plan.legs)
    if n == 0:
        return 0.0
    if sim.finished:
        return float(n)
    return max(0.0, min(float(n), sim.leg_index + sim.leg_progress))


def build_vehicle(sim: RouteSimulator | None, reserve_pct: float = 15.0) -> dict[str, Any] | None:
    if sim is None:
        return None
    lat, lon = sim.current_position()
    stop = sim.plan.charging_stop
    charging = sim.charging_remaining_min > 0.0
    # Avance de la carga sólo para la etiqueta (el SoC real lo fija el simulador al terminar).
    charge_progress = None
    if charging and stop is not None and stop.total_stop_min > 0:
        elapsed = max(0.0, stop.total_stop_min - sim.charging_remaining_min)
        charge_min = max(stop.charge_time_min, 1e-6)
        charge_progress = round(max(0.0, min(1.0, (elapsed - stop.wait_time_min) / charge_min)), 3)
    return {
        "route_pos": round(route_position(sim), 5),
        "soc": round(sim.current_soc_pct, 2),
        # Color del SoC real (misma regla que la ruta): la estela recorrida lo registra.
        "soc_color": _soc_to_rgb(sim.current_soc_pct, reserve_pct),
        "charging": charging,
        "charge_progress": charge_progress,
        "charge_target": round(stop.soc_departure_pct, 2) if stop else None,
        "finished": bool(sim.finished),
        "clock_min": round(sim.clock_min, 2),
        "position": [round(lon, 6), round(lat, 6)],
    }


def build_view(graph: nx.DiGraph) -> dict[str, float]:
    nodes = graph_nodes(graph).values()
    lats = [n.lat for n in nodes]
    lons = [n.lon for n in nodes]
    return {
        "latitude": round((min(lats) + max(lats)) / 2, 6),
        "longitude": round((min(lons) + max(lons)) / 2, 6),
        "zoom": 11.4,
    }


def build_map_payload(
    graph: nx.DiGraph,
    env: EnvState,
    plan_option: PlanOption | None,
    sim: RouteSimulator | None,
    *,
    reserve_pct: float = 15.0,
    tick: int = 0,
    follow_vehicle: bool = False,
    tick_ms: int = DEFAULT_TICK_MS,
) -> dict[str, Any]:
    """Arma el JSON completo que consume el componente ``route_map``.

    Si la simulación recorre el plan mostrado (o no hay otro plan), se dibuja
    el plan del simulador y el vehículo avanza sobre él. Si se muestra otro plan
    (p. ej. una propuesta pendiente de confirmar o la otra rama), el vehículo se
    queda quieto en su posición real (``route_pos = None``).
    """
    vehicle = build_vehicle(sim, reserve_pct)
    shown_plan = plan_option
    if sim is not None:
        if plan_option is None or plan_id(plan_option) == plan_id(sim.plan):
            shown_plan = sim.plan
        elif vehicle is not None:
            vehicle["route_pos"] = None
    return {
        "tick": int(tick),
        "plan_id": plan_id(shown_plan),
        "view": build_view(graph),
        "follow_vehicle": bool(follow_vehicle),
        "tick_ms": int(tick_ms),
        "network": build_network(graph, env),
        "sectors": build_sectors(graph),
        "stations": build_stations(graph, env),
        "route": build_route(graph, shown_plan, reserve_pct),
        "vehicle": vehicle,
    }
