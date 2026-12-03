"""Pruebas unitarias del modelo físico de energía y Plan B (kwh_preset)."""

from __future__ import annotations

import pytest

from core.corridor import load_corridor
from core.energy import kwh_to_soc_pct, segment_energy_kwh, soc_pct_to_kwh
from core.models import Segment, load_vehicle


def test_climb_energy_matches_reference() -> None:
    """Subir 1000 m con 1850 kg y 10 km debe sumar base + componente potencial (~5.60 kWh)."""
    vehicle = load_vehicle()
    seg = Segment(
        origin="a",
        destination="b",
        distance_km=10.0,
        time_min=15.0,
        climb_m=1000.0,
        descent_m=0.0,
    )
    e = segment_energy_kwh(seg, vehicle)
    base = 10.0 * vehicle.base_kwh_per_km
    climb = (vehicle.mass_kg * 9.81 * 1000.0) / (vehicle.eta_motor * 3.6e6)
    assert e == pytest.approx(base + climb, rel=1e-6)
    assert climb == pytest.approx(5.60, abs=0.05)


def test_regen_reduces_consumption() -> None:
    """Un tramo con bajada consume menos energía que uno plano de la misma distancia."""
    vehicle = load_vehicle()
    flat = Segment(origin="a", destination="b", distance_km=40.0, time_min=45.0, climb_m=0.0, descent_m=0.0)
    downhill = Segment(origin="a", destination="b", distance_km=40.0, time_min=45.0, climb_m=0.0, descent_m=920.0)
    assert segment_energy_kwh(downhill, vehicle) < segment_energy_kwh(flat, vehicle)


def test_mariscal_floresta_asymmetry() -> None:
    """La subida de La Mariscal a La Floresta consume más que el regreso."""
    vehicle = load_vehicle()
    graph = load_corridor()
    seg_down = graph["floresta"]["mariscal"]["segment"]
    seg_up = graph["mariscal"]["floresta"]["segment"]
    e_down = segment_energy_kwh(seg_down, vehicle)
    e_up = segment_energy_kwh(seg_up, vehicle)
    assert e_down < e_up
    assert e_up - e_down > 0.3


def test_kwh_preset_plan_b() -> None:
    """Si kwh_preset está definido, ignora el cálculo físico y usa el valor preestablecido."""
    vehicle = load_vehicle()
    seg = Segment(
        origin="a",
        destination="b",
        distance_km=50.0,
        time_min=50.0,
        climb_m=1500.0,
        descent_m=100.0,
        kwh_preset=12.34,
    )
    assert segment_energy_kwh(seg, vehicle) == pytest.approx(12.34, abs=1e-6)
    assert soc_pct_to_kwh(kwh_to_soc_pct(12.34, vehicle), vehicle) == pytest.approx(12.34, abs=1e-6)
