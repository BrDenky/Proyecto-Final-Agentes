"""Modelos de datos Pydantic y utilidades de configuración para VoltRoute."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_path(path: str | Path) -> Path:
    """Resuelve rutas relativas respecto a la raíz del proyecto."""
    p = Path(path)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_config(path: str | Path = "config.yaml") -> dict[str, Any]:
    """Carga el archivo YAML de configuración global."""
    cfg_path = resolve_path(path)
    with cfg_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class Node(BaseModel):
    """Nodo del corredor vial (ciudad o punto de paso)."""

    id: str
    name: str
    lat: float
    lon: float
    altitude_m: float


class Segment(BaseModel):
    """Tramo dirigido entre dos nodos del corredor."""

    origin: str
    destination: str
    distance_km: float = Field(gt=0)
    time_min: float = Field(gt=0)
    climb_m: float = Field(ge=0)
    descent_m: float = Field(ge=0)
    kwh_preset: float | None = None


class VehicleProfile(BaseModel):
    """Perfil físico fijo del vehículo eléctrico."""

    battery_kwh: float = Field(gt=0)
    mass_kg: float = Field(gt=0)
    connector: str
    base_kwh_per_km: float = Field(gt=0)
    eta_motor: float = Field(gt=0, le=1.0)
    eta_regen: float = Field(ge=0, le=1.0)
    charge_target_pct: float = Field(gt=0, le=100.0)


def load_vehicle(path: str | Path = "data/vehicle.yaml") -> VehicleProfile:
    """Carga el perfil del vehículo desde YAML."""
    v_path = resolve_path(path)
    with v_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return VehicleProfile(**data)


class Station(BaseModel):
    """Estación de carga almacenada en SQLite."""

    id: str
    node_id: str
    name: str
    connector: str
    power_kw: float = Field(gt=0)
    status: Literal["available", "out_of_service", "busy"]
    est_wait_min: float = Field(default=0.0, ge=0.0)


class Trip(BaseModel):
    """Solicitud de viaje del conductor."""

    origin: str | None = None
    destination: str | None = None
    soc_pct: float | None = None
    reserve_pct: float | None = None
    current_node: str | None = None

    @field_validator("soc_pct", "reserve_pct")
    @classmethod
    def _validate_pct(cls, v: float | None) -> float | None:
        if v is None:
            return None
        if v < 0.0 or v > 100.0:
            raise ValueError("El porcentaje debe estar entre 0 y 100.")
        return float(v)

    def missing_fields(self) -> list[str]:
        """Devuelve la lista de campos obligatorios aún faltantes."""
        missing: list[str] = []
        effective_origin = self.current_node or self.origin
        if not effective_origin:
            missing.append("origin")
        if not self.destination:
            missing.append("destination")
        if self.soc_pct is None:
            missing.append("soc_pct")
        if self.reserve_pct is None:
            missing.append("reserve_pct")
        return missing

    def is_complete(self) -> bool:
        """Indica si el viaje tiene todos los campos necesarios para planificar."""
        return len(self.missing_fields()) == 0


class EnvState(BaseModel):
    """Estado del entorno: estaciones y perfil del vehículo."""

    stations: dict[str, Station]
    vehicle: VehicleProfile
    traffic_delays_min: dict[str, float] = Field(default_factory=dict)

    def clone(self) -> EnvState:
        """Crea una copia profunda del estado del entorno."""
        return EnvState(
            stations={k: v.model_copy() for k, v in self.stations.items()},
            vehicle=self.vehicle.model_copy(),
            traffic_delays_min=dict(self.traffic_delays_min),
        )

    def traffic_delay(self, origin: str, destination: str) -> float:
        return self.traffic_delays_min.get("/".join(sorted((origin, destination))), 0.0)

    def with_traffic_delay(self, origin: str, destination: str, minutes: float) -> EnvState:
        updated = self.clone()
        key = "/".join(sorted((origin, destination)))
        if minutes > 0:
            updated.traffic_delays_min[key] = minutes
        else:
            updated.traffic_delays_min.pop(key, None)
        return updated

    def with_station_update(
        self,
        station_id: str,
        status: Literal["available", "out_of_service", "busy"],
        est_wait_min: float | None = None,
    ) -> EnvState:
        """Devuelve una copia del entorno con el estado de una estación actualizado."""
        cloned = self.clone()
        if station_id in cloned.stations:
            st = cloned.stations[station_id]
            st.status = status
            if est_wait_min is not None:
                st.est_wait_min = max(0.0, float(est_wait_min))
            elif status == "available":
                st.est_wait_min = 0.0
        return cloned

    def to_snapshot(self) -> dict[str, Any]:
        """Serializa el entorno a un diccionario compatible con LangGraph."""
        return {
            "stations": {k: v.model_dump() for k, v in self.stations.items()},
            "vehicle": self.vehicle.model_dump(),
            "traffic_delays_min": dict(self.traffic_delays_min),
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any]) -> EnvState:
        """Reconstruye EnvState desde un snapshot serializado."""
        stations = {k: Station(**v) for k, v in (data.get("stations") or {}).items()}
        vehicle = VehicleProfile(**data["vehicle"])
        return cls(stations=stations, vehicle=vehicle, traffic_delays_min=data.get("traffic_delays_min", {}))


class Leg(BaseModel):
    """Tramo simulado dentro de una ruta candidata."""

    origin: str
    destination: str
    distance_km: float
    time_min: float
    climb_m: float
    descent_m: float
    energy_kwh: float
    soc_start_pct: float
    soc_end_pct: float


class ChargingStop(BaseModel):
    """Parada de carga única en una ruta factible."""

    station_id: str
    station_name: str
    node_id: str
    connector: str
    power_kw: float
    status: Literal["available", "out_of_service", "busy"]
    soc_arrival_pct: float
    soc_departure_pct: float
    energy_added_kwh: float
    charge_time_min: float
    wait_time_min: float
    total_stop_min: float


class PlanOption(BaseModel):
    """Opción de ruta completa y factible (0 o 1 parada de carga)."""

    route: list[str]
    legs: list[Leg]
    charging_stop: ChargingStop | None = None
    total_distance_km: float
    drive_time_min: float
    charge_time_min: float
    wait_time_min: float
    total_time_min: float
    total_energy_kwh: float
    arrival_soc_pct: float
    min_soc_pct: float


class PlanResult(BaseModel):
    """Resultado final de una estrategia de selección."""

    feasible: bool
    strategy: Literal["min_time", "max_soc"] | None = None
    option: PlanOption | None = None
    reason: str | None = None
