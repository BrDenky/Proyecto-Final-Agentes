"""Núcleo determinista de VoltRoute."""

from core.corridor import load_corridor, load_nodes, normalize_node_name
from core.energy import kwh_to_soc_pct, segment_energy_kwh, soc_pct_to_kwh
from core.models import (
    PROJECT_ROOT,
    ChargingStop,
    EnvState,
    Leg,
    Node,
    PlanOption,
    PlanResult,
    Segment,
    Station,
    Trip,
    VehicleProfile,
    load_config,
    load_vehicle,
)
from core.oracle import oracle_best, oracle_plan_route
from core.planner import (
    diagnose_infeasibility,
    evaluate_path_options,
    plan_route,
    select_max_soc,
    select_min_time,
)
from core.simulator import RouteSimulator, SimEvent, StepResult
from core.stations import find_station, init_db, load_stations, stations_at_node, update_station_status

__all__ = [
    "PROJECT_ROOT",
    "ChargingStop",
    "EnvState",
    "Leg",
    "Node",
    "PlanOption",
    "PlanResult",
    "RouteSimulator",
    "Segment",
    "SimEvent",
    "Station",
    "StepResult",
    "Trip",
    "VehicleProfile",
    "diagnose_infeasibility",
    "evaluate_path_options",
    "find_station",
    "init_db",
    "kwh_to_soc_pct",
    "load_config",
    "load_corridor",
    "load_nodes",
    "load_stations",
    "load_vehicle",
    "normalize_node_name",
    "oracle_best",
    "oracle_plan_route",
    "plan_route",
    "segment_energy_kwh",
    "select_max_soc",
    "select_min_time",
    "soc_pct_to_kwh",
    "stations_at_node",
    "update_station_status",
]
