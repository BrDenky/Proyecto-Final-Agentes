"""Planificador determinista de rutas factibles con 0 o 1 parada de carga."""

from __future__ import annotations

import itertools

import networkx as nx

from core.corridor import graph_nodes, graph_with_traffic, load_corridor
from core.energy import kwh_to_soc_pct, segment_energy_kwh
from core.models import (
    ChargingStop,
    EnvState,
    Leg,
    PlanOption,
    PlanResult,
    Segment,
    Station,
    Trip,
)
from core.stations import stations_at_node


def _simulate_legs(
    graph: nx.DiGraph,
    sub_path: list[str],
    start_soc_pct: float,
    env: EnvState,
) -> tuple[list[Leg], float, float]:
    """Simula el consumo tramo a tramo a lo largo de una sub-ruta."""
    legs: list[Leg] = []
    soc = start_soc_pct
    min_soc = start_soc_pct

    for u, v in zip(sub_path[:-1], sub_path[1:]):
        seg: Segment = graph[u][v]["segment"]
        energy_kwh = segment_energy_kwh(seg, env.vehicle)
        delta_soc = kwh_to_soc_pct(energy_kwh, env.vehicle)
        soc_end = min(100.0, soc - delta_soc)
        legs.append(
            Leg(
                origin=u,
                destination=v,
                distance_km=seg.distance_km,
                time_min=seg.time_min,
                climb_m=seg.climb_m,
                descent_m=seg.descent_m,
                energy_kwh=energy_kwh,
                soc_start_pct=soc,
                soc_end_pct=soc_end,
            )
        )
        soc = soc_end
        if soc_end < min_soc:
            min_soc = soc_end

    return legs, soc, min_soc


def _build_charging_stop(
    station: Station,
    soc_arrival_pct: float,
    env: EnvState,
) -> ChargingStop:
    """Construye el detalle de la parada de carga hasta el objetivo del vehículo."""
    target = env.vehicle.charge_target_pct
    soc_departure = max(soc_arrival_pct, target)
    delta_pct = max(0.0, soc_departure - soc_arrival_pct)
    energy_added_kwh = (delta_pct / 100.0) * env.vehicle.battery_kwh
    charge_time_min = (energy_added_kwh / station.power_kw) * 60.0 if energy_added_kwh > 0 else 0.0
    wait_time_min = station.est_wait_min if station.status == "busy" or station.est_wait_min > 0 else 0.0
    return ChargingStop(
        station_id=station.id,
        station_name=station.name,
        node_id=station.node_id,
        connector=station.connector,
        power_kw=station.power_kw,
        status=station.status,
        soc_arrival_pct=soc_arrival_pct,
        soc_departure_pct=soc_departure,
        energy_added_kwh=energy_added_kwh,
        charge_time_min=charge_time_min,
        wait_time_min=wait_time_min,
        total_stop_min=charge_time_min + wait_time_min,
    )


def _assemble_option(
    route: list[str],
    legs: list[Leg],
    charging_stop: ChargingStop | None,
    arrival_soc_pct: float,
    min_soc_pct: float,
) -> PlanOption:
    total_distance = sum(leg.distance_km for leg in legs)
    drive_time = sum(leg.time_min for leg in legs)
    charge_time = charging_stop.charge_time_min if charging_stop else 0.0
    wait_time = charging_stop.wait_time_min if charging_stop else 0.0
    total_energy = sum(leg.energy_kwh for leg in legs)
    return PlanOption(
        route=route,
        legs=legs,
        charging_stop=charging_stop,
        total_distance_km=total_distance,
        drive_time_min=drive_time,
        charge_time_min=charge_time,
        wait_time_min=wait_time,
        total_time_min=drive_time + charge_time + wait_time,
        total_energy_kwh=total_energy,
        arrival_soc_pct=arrival_soc_pct,
        min_soc_pct=min_soc_pct,
    )


def evaluate_path_options(
    graph: nx.DiGraph,
    path: list[str],
    trip: Trip,
    env: EnvState,
) -> list[PlanOption]:
    """Evalúa una ruta simple con 0 paradas o 1 parada de carga compatible."""
    if trip.soc_pct is None or trip.reserve_pct is None:
        return []

    start_soc = float(trip.soc_pct)
    reserve = float(trip.reserve_pct)
    options: list[PlanOption] = []

    if len(path) == 1:
        if start_soc >= reserve:
            options.append(
                PlanOption(
                    route=list(path),
                    legs=[],
                    charging_stop=None,
                    total_distance_km=0.0,
                    drive_time_min=0.0,
                    charge_time_min=0.0,
                    wait_time_min=0.0,
                    total_time_min=0.0,
                    total_energy_kwh=0.0,
                    arrival_soc_pct=start_soc,
                    min_soc_pct=start_soc,
                )
            )
        return options

    # Caso 1: 0 paradas
    legs_direct, arrival_direct, min_soc_direct = _simulate_legs(graph, path, start_soc, env)
    if start_soc >= reserve and min_soc_direct >= reserve:
        options.append(
            _assemble_option(
                route=list(path),
                legs=legs_direct,
                charging_stop=None,
                arrival_soc_pct=arrival_direct,
                min_soc_pct=min_soc_direct,
            )
        )

    # Caso 2: 1 parada en alguna estación del origen o nodos intermedios (nunca destino)
    for idx, node_id in enumerate(path[:-1]):
        node_stations = stations_at_node(env.stations, node_id)
        if not node_stations:
            continue

        if idx == 0:
            prefix_legs: list[Leg] = []
            soc_at_station = start_soc
            prefix_min_soc = start_soc
            if soc_at_station < 0.0:
                continue
        else:
            prefix_legs, soc_at_station, prefix_min_soc = _simulate_legs(
                graph, path[: idx + 1], start_soc, env
            )
            if start_soc < reserve or prefix_min_soc < reserve:
                continue

        if soc_at_station >= env.vehicle.charge_target_pct:
            # Ya tiene carga igual o superior al objetivo en este nodo
            continue

        for station in node_stations:
            if station.connector != env.vehicle.connector:
                continue
            if station.status == "out_of_service":
                continue

            stop = _build_charging_stop(station, soc_at_station, env)
            suffix_legs, arrival_soc, suffix_min_soc = _simulate_legs(
                graph, path[idx:], stop.soc_departure_pct, env
            )
            if suffix_min_soc < reserve:
                continue

            overall_min_soc = min(prefix_min_soc, suffix_min_soc)
            options.append(
                _assemble_option(
                    route=list(path),
                    legs=prefix_legs + suffix_legs,
                    charging_stop=stop,
                    arrival_soc_pct=arrival_soc,
                    min_soc_pct=overall_min_soc,
                )
            )

    return options


def plan_route(
    trip: Trip,
    env: EnvState,
    graph: nx.DiGraph | None = None,
    k_routes: int = 12,
) -> list[PlanOption]:
    """Calcula todas las opciones factibles entre las K rutas simples más cortas."""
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

    try:
        candidate_paths = list(
            itertools.islice(
                nx.shortest_simple_paths(graph, origin, destination, weight="time_min"),
                k_routes,
            )
        )
    except nx.NetworkXNoPath:
        return []

    options: list[PlanOption] = []
    for path in candidate_paths:
        options.extend(evaluate_path_options(graph, path, trip, env))
    return options


def select_min_time(
    options: list[PlanOption],
    reason: str | None = None,
) -> PlanResult:
    """Selecciona la opción con menor tiempo total (conducción + espera + carga)."""
    if not options:
        return PlanResult(
            feasible=False,
            strategy="min_time",
            option=None,
            reason=reason or "No existe una ruta factible con la batería y estaciones actuales.",
        )

    best = min(
        options,
        key=lambda o: (
            round(o.total_time_min, 4),
            -round(o.arrival_soc_pct, 4),
            len(o.route),
            o.route,
        ),
    )
    return PlanResult(feasible=True, strategy="min_time", option=best, reason=None)


def select_max_soc(
    options: list[PlanOption],
    reason: str | None = None,
) -> PlanResult:
    """Selecciona la opción con mayor SoC estimado al llegar al destino."""
    if not options:
        return PlanResult(
            feasible=False,
            strategy="max_soc",
            option=None,
            reason=reason or "No existe una ruta factible con la batería y estaciones actuales.",
        )

    best = min(
        options,
        key=lambda o: (
            -round(o.arrival_soc_pct, 4),
            round(o.total_time_min, 4),
            len(o.route),
            o.route,
        ),
    )
    return PlanResult(feasible=True, strategy="max_soc", option=best, reason=None)


def diagnose_infeasibility(
    graph: nx.DiGraph,
    trip: Trip,
    env: EnvState,
    k_routes: int = 12,
) -> str:
    """Explica de forma determinista por qué no hubo ninguna ruta factible."""
    graph = graph_with_traffic(graph, env)
    origin = trip.current_node or trip.origin
    destination = trip.destination
    if not origin or not destination:
        return "Faltan el origen o el destino del viaje."
    if origin not in graph or destination not in graph:
        return f"No se encontró conexión en el corredor entre {origin} y {destination}."
    if trip.soc_pct is None or trip.reserve_pct is None:
        return "Faltan el nivel de batería actual o la reserva mínima."

    nodes = graph_nodes(graph)
    try:
        paths = list(
            itertools.islice(
                nx.shortest_simple_paths(graph, origin, destination, weight="time_min"),
                k_routes,
            )
        )
    except nx.NetworkXNoPath:
        return f"No existe camino vial entre {nodes[origin].name} y {nodes[destination].name}."

    out_of_service: list[str] = []
    incompatible: list[str] = []
    first_shortfall_node: str | None = None

    for path in paths:
        # Buscar dónde cae bajo la reserva sin carga
        soc = float(trip.soc_pct)
        for u, v in zip(path[:-1], path[1:]):
            seg: Segment = graph[u][v]["segment"]
            soc_end = min(100.0, soc - kwh_to_soc_pct(segment_energy_kwh(seg, env.vehicle), env.vehicle))
            if soc_end < float(trip.reserve_pct) and first_shortfall_node is None:
                first_shortfall_node = nodes[v].name if v in nodes else v
            soc = soc_end

        for nid in path[:-1]:
            for st in stations_at_node(env.stations, nid):
                city = nodes[nid].name if nid in nodes else nid
                if st.status == "out_of_service":
                    label = f"{st.id} ({city})"
                    if label not in out_of_service:
                        out_of_service.append(label)
                elif st.connector != env.vehicle.connector:
                    label = f"{st.id} ({city}, conector {st.connector})"
                    if label not in incompatible:
                        incompatible.append(label)

    parts: list[str] = []
    if out_of_service:
        parts.append(f"estaciones fuera de servicio: {', '.join(out_of_service)}")
    if incompatible:
        parts.append(
            f"estaciones con conector incompatible (el vehículo requiere {env.vehicle.connector}): "
            f"{', '.join(incompatible)}"
        )
    if first_shortfall_node:
        parts.append(
            f"la batería cae por debajo de la reserva ({trip.reserve_pct:.0f}%) antes de llegar a {first_shortfall_node}"
        )

    if parts:
        return "Ninguna estación compatible disponible permite completar el viaje: " + "; ".join(parts) + "."
    return (
        f"Ninguna ruta desde {nodes[origin].name} hasta {nodes[destination].name} "
        f"mantiene el SoC sobre la reserva mínima de {trip.reserve_pct:.0f}%."
    )
