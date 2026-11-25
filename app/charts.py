"""Gráficos Plotly de elevación vs SoC y tabla comparativa de ramas."""

from __future__ import annotations

import networkx as nx
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from core.corridor import graph_nodes
from core.models import Node, PlanOption, PlanResult


def build_elevation_soc_chart(
    graph: nx.DiGraph,
    plan_option: PlanOption | None,
    reserve_pct: float = 15.0,
    sim_distance_km: float | None = None,
    sim_soc_pct: float | None = None,
) -> go.Figure:
    """Construye un gráfico de elevación (m) y SoC predicho (%) a lo largo de la ruta."""
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if plan_option is None or not plan_option.route:
        fig.update_layout(
            title="Perfil de elevación y SoC (planifica una ruta para visualizar)",
            height=340,
            margin=dict(l=20, r=20, t=45, b=20),
        )
        return fig

    nodes = graph_nodes(graph)
    stop = plan_option.charging_stop

    dist_x: list[float] = [0.0]
    elev_y: list[float] = [nodes[plan_option.route[0]].altitude_m]
    labels: list[str] = [nodes[plan_option.route[0]].name]

    soc_x: list[float] = [0.0]
    soc_y: list[float] = [
        plan_option.legs[0].soc_start_pct if plan_option.legs else plan_option.arrival_soc_pct
    ]

    if stop is not None and stop.node_id == plan_option.route[0]:
        soc_x.append(0.0)
        soc_y.append(stop.soc_departure_pct)

    cum_dist = 0.0
    for leg in plan_option.legs:
        cum_dist += leg.distance_km
        dest_node = nodes[leg.destination]
        dist_x.append(cum_dist)
        elev_y.append(dest_node.altitude_m)
        labels.append(dest_node.name)

        soc_x.append(cum_dist)
        soc_y.append(leg.soc_end_pct)

        if stop is not None and stop.node_id == leg.destination:
            soc_x.append(cum_dist)
            soc_y.append(stop.soc_departure_pct)

    fig.add_trace(
        go.Scatter(
            x=dist_x,
            y=elev_y,
            name="Altitud (m s. n. m.)",
            mode="lines+markers+text",
            text=labels,
            textposition="top center",
            fill="tozeroy",
            line=dict(color="rgba(100, 116, 139, 0.85)", width=2),
            fillcolor="rgba(148, 163, 184, 0.25)",
        ),
        secondary_y=False,
    )

    fig.add_trace(
        go.Scatter(
            x=soc_x,
            y=soc_y,
            name="SoC predicho (%)",
            mode="lines+markers",
            line=dict(color="#16a34a", width=3),
            marker=dict(size=7),
        ),
        secondary_y=True,
    )

    fig.add_trace(
        go.Scatter(
            x=[0.0, max(cum_dist, 1.0)],
            y=[reserve_pct, reserve_pct],
            name=f"Reserva mínima ({reserve_pct:.0f}%)",
            mode="lines",
            line=dict(color="#dc2626", width=2, dash="dash"),
        ),
        secondary_y=True,
    )

    if sim_distance_km is not None and sim_soc_pct is not None:
        fig.add_trace(
            go.Scatter(
                x=[sim_distance_km],
                y=[sim_soc_pct],
                name="Vehículo actual",
                mode="markers",
                marker=dict(color="#0284c7", size=13, symbol="diamond"),
            ),
            secondary_y=True,
        )

    fig.update_xaxes(title_text="Distancia acumulada (km)")
    fig.update_yaxes(title_text="Altitud (m)", secondary_y=False, range=[1400, 3400])
    fig.update_yaxes(title_text="Batería SoC (%)", secondary_y=True, range=[0, 105])
    fig.update_layout(
        title="Perfil de elevación y SoC estimado",
        height=360,
        margin=dict(l=20, r=20, t=45, b=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


def build_comparison_dataframe(
    result_time: PlanResult | None,
    result_soc: PlanResult | None,
    nodes: dict[str, Node],
) -> pd.DataFrame:
    """Construye la tabla comparativa entre la rama de menor tiempo y mayor SoC."""
    rows = []
    for label, res in [
        ("Menor tiempo total", result_time),
        ("Mayor SoC de llegada", result_soc),
    ]:
        if res is None:
            continue
        if not res.feasible or res.option is None:
            rows.append(
                {
                    "Estrategia": label,
                    "Factible": "No",
                    "Ruta": "-",
                    "Distancia (km)": "-",
                    "Parada carga": "-",
                    "Tiempo total (min)": "-",
                    "SoC llegada (%)": "-",
                    "Detalle": res.reason or "Sin ruta factible",
                }
            )
            continue

        opt = res.option
        ruta = " → ".join(nodes[n].name if n in nodes else n for n in opt.route)
        parada = (
            f"{opt.charging_stop.station_id} ({nodes[opt.charging_stop.node_id].name})"
            if opt.charging_stop
            else "Sin parada"
        )
        rows.append(
            {
                "Estrategia": label,
                "Factible": "Sí",
                "Ruta": ruta,
                "Distancia (km)": f"{opt.total_distance_km:.1f}",
                "Parada carga": parada,
                "Tiempo total (min)": f"{opt.total_time_min:.1f}",
                "SoC llegada (%)": f"{opt.arrival_soc_pct:.1f}%",
                "Detalle": f"Energía {opt.total_energy_kwh:.1f} kWh · Mín {opt.min_soc_pct:.1f}%",
            }
        )
    return pd.DataFrame(rows)
