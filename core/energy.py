"""Modelo determinista de consumo y regeneración energética por tramo."""

from __future__ import annotations

from core.models import Segment, VehicleProfile

GRAVITY = 9.81


def segment_energy_kwh(segment: Segment, vehicle: VehicleProfile) -> float:
    """Calcula la energía neta consumida (kWh) en un tramo montañoso.

    Usa ``kwh_preset`` si está definido en el CSV (Plan B); de lo contrario aplica
    consumo base por distancia más energía potencial de subida y menos
    regeneración en bajada.
    """
    if segment.kwh_preset is not None:
        return float(segment.kwh_preset)

    base = segment.distance_km * vehicle.base_kwh_per_km
    climb = (vehicle.mass_kg * GRAVITY * segment.climb_m) / (vehicle.eta_motor * 3.6e6)
    regen = vehicle.eta_regen * (vehicle.mass_kg * GRAVITY * segment.descent_m) / 3.6e6
    return base + climb - regen


def kwh_to_soc_pct(kwh: float, vehicle: VehicleProfile) -> float:
    """Convierte kWh a porcentaje de batería según la capacidad del vehículo."""
    return (kwh / vehicle.battery_kwh) * 100.0


def soc_pct_to_kwh(soc_pct: float, vehicle: VehicleProfile) -> float:
    """Convierte porcentaje de batería a kWh."""
    return (soc_pct / 100.0) * vehicle.battery_kwh
