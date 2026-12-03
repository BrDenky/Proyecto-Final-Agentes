"""Herramientas LangChain que el grafo invoca para consultar la red y las estaciones."""

from __future__ import annotations

from typing import Any

import networkx as nx
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from core.models import EnvState, PlanOption, Trip
from core.planner import diagnose_infeasibility, plan_route


class RouteSearchInput(BaseModel):
    """Argumentos validados de la herramienta de búsqueda de rutas."""

    trip: dict[str, Any] = Field(description="Viaje: origin, destination, soc_pct, reserve_pct, current_node.")
    env_snapshot: dict[str, Any] = Field(description="Estado serializado de estaciones, vehículo y tráfico.")
    k_routes: int = Field(default=12, ge=1, description="Número máximo de caminos simples a evaluar.")


def make_route_tools(graph: nx.DiGraph) -> dict[str, BaseTool]:
    """Crea las herramientas ligadas a la red urbana cargada."""

    def search_ev_routes(trip: dict[str, Any], env_snapshot: dict[str, Any], k_routes: int = 12) -> list[PlanOption]:
        """Enumera caminos, simula energía por tramo y añade una parada CCS2 compatible si hace falta."""
        return plan_route(Trip(**trip), EnvState.from_snapshot(env_snapshot), graph=graph, k_routes=k_routes)

    def diagnose_route(trip: dict[str, Any], env_snapshot: dict[str, Any], k_routes: int = 12) -> str:
        """Explica por qué no existe una ruta que respete la reserva con las estaciones actuales."""
        return diagnose_infeasibility(graph, Trip(**trip), EnvState.from_snapshot(env_snapshot), k_routes=k_routes)

    return {
        "search_ev_routes": StructuredTool.from_function(
            search_ev_routes, name="search_ev_routes", args_schema=RouteSearchInput
        ),
        "diagnose_route": StructuredTool.from_function(
            diagnose_route, name="diagnose_route", args_schema=RouteSearchInput
        ),
    }
