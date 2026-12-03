"""Capas pydeck para visualizar el corredor vial, SoC, estaciones y vehículo."""

from __future__ import annotations

from typing import Any

import networkx as nx
import pydeck as pdk

from core.corridor import graph_nodes
from core.models import EnvState, PlanOption
from core.road_geometry import segment_path


def _soc_to_rgb(soc_pct: float, reserve_pct: float) -> list[int]:
    """Asigna color verde -> amarillo -> rojo según margen sobre la reserva."""
    margin = soc_pct - reserve_pct
    if margin >= 25.0:
        return [46, 204, 113]
    if margin >= 10.0:
        return [241, 196, 15]
    return [231, 76, 60]


def _station_color(status: str) -> list[int]:
    if status == "available":
        return [39, 174, 96]
    if status == "busy":
        return [243, 156, 18]
    return [192, 57, 43]


def _status_label(status: str) -> str:
    return {
        "available": "Disponible",
        "busy": "Ocupada",
        "out_of_service": "Fuera de servicio",
    }.get(status, status)


def build_route_deck(
    graph: nx.DiGraph,
    env_state: EnvState,
    plan_option: PlanOption | None = None,
    sim_pos: tuple[float, float, float] | None = None,
    reserve_pct: float = 15.0,
) -> pdk.Deck:
    """Construye el mapa pydeck con red base, ruta por SoC, estaciones y vehículo."""
    nodes = graph_nodes(graph)

    # 1. Red vial base (sin duplicar pares no dirigidos)
    seen_pairs: set[tuple[str, str]] = set()
    base_edges: list[dict[str, Any]] = []
    for u, v, data in graph.edges(data=True):
        pair = tuple(sorted((u, v)))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        nu, nv = nodes[u], nodes[v]
        seg = data["segment"]
        delay = env_state.traffic_delay(u, v)
        base_edges.append(
            {
                "path": segment_path(u, v, [nu.lon, nu.lat], [nv.lon, nv.lat]),
                "tooltip": f"{nu.name} ↔ {nv.name} ({seg.distance_km:.1f} km, {seg.time_min + delay:.0f} min)",
                "color": [225, 116, 24, 230] if delay else [150, 160, 175, 130],
            }
        )

    layers: list[pdk.Layer] = [
        pdk.Layer(
            "PathLayer",
            data=base_edges,
            get_path="path",
            get_color="color",
            width_scale=20,
            width_min_pixels=2,
            joint_rounded=True,
            cap_rounded=True,
            pickable=True,
        )
    ]

    # 2. Ruta activa coloreada por SoC
    if plan_option is not None and plan_option.legs:
        route_legs = []
        for leg in plan_option.legs:
            nu, nv = nodes[leg.origin], nodes[leg.destination]
            route_legs.append(
                {
                    "path": segment_path(
                        leg.origin, leg.destination, [nu.lon, nu.lat], [nv.lon, nv.lat]
                    ),
                    "color": _soc_to_rgb(leg.soc_end_pct, reserve_pct),
                    "tooltip": (
                        f"{nu.name} → {nv.name} | "
                        f"{leg.distance_km:.1f} km, {leg.time_min:.0f} min | "
                        f"SoC: {leg.soc_start_pct:.1f}% → {leg.soc_end_pct:.1f}%"
                    ),
                }
            )
        layers.append(
            pdk.Layer(
                "PathLayer",
                data=route_legs,
                get_path="path",
                get_color="color",
                width_scale=30,
                width_min_pixels=5,
                joint_rounded=True,
                cap_rounded=True,
                pickable=True,
            )
        )

    # 3. Sectores y etiquetas
    city_rows = [
        {
            "position": [n.lon, n.lat],
            "name": n.name,
            "tooltip": f"{n.name} ({n.altitude_m:.0f} m s. n. m.)",
        }
        for n in nodes.values()
    ]
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            data=city_rows,
            get_position="position",
            get_fill_color=[52, 73, 94, 210],
            get_radius=75,
            radius_min_pixels=4,
            radius_max_pixels=7,
            pickable=True,
        )
    )
    layers.append(
        pdk.Layer(
            "TextLayer",
            data=city_rows,
            get_position="position",
            get_text="name",
            character_set="'auto'",
            get_size=12,
            get_color=[30, 39, 46, 230],
            get_pixel_offset=[10, -10],
        )
    )

    # 4. Estaciones de carga
    station_rows = []
    for st in env_state.stations.values():
        node = nodes.get(st.node_id)
        if node is None:
            continue
        compat = "Compatible" if st.connector == env_state.vehicle.connector else "Incompatible"
        station_rows.append(
            {
                "position": [node.lon + 0.003, node.lat],
                "color": _station_color(st.status),
                "tooltip": (
                    f"{st.id} · {st.name} | {st.connector} ({compat}) | "
                    f"{st.power_kw:.0f} kW | {_status_label(st.status)} "
                    f"(espera {st.est_wait_min:.0f} min)"
                ),
            }
        )
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            data=station_rows,
            get_position="position",
            get_fill_color="color",
            get_line_color=[255, 255, 255],
            line_width_min_pixels=2,
            stroked=True,
            get_radius=95,
            radius_min_pixels=7,
            radius_max_pixels=12,
            pickable=True,
        )
    )

    # 5. Marcador del vehículo en simulación
    if sim_pos is not None:
        lat, lon, soc_pct = sim_pos
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=[
                    {
                        "position": [lon, lat],
                        "tooltip": f"Vehículo VoltRoute · SoC actual: {soc_pct:.1f}%",
                    }
                ],
                get_position="position",
                get_fill_color=[0, 176, 255],
                get_line_color=[15, 23, 42],
                line_width_min_pixels=2,
                stroked=True,
                get_radius=105,
                radius_min_pixels=9,
                radius_max_pixels=14,
                pickable=True,
            )
        )

    latitudes = [node.lat for node in nodes.values()]
    longitudes = [node.lon for node in nodes.values()]
    view_state = pdk.ViewState(
        latitude=(min(latitudes) + max(latitudes)) / 2,
        longitude=(min(longitudes) + max(longitudes)) / 2,
        zoom=10.8,
        pitch=0,
    )

    return pdk.Deck(
        layers=layers,
        initial_view_state=view_state,
        map_style="https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
        tooltip={"text": "{tooltip}"},
    )
