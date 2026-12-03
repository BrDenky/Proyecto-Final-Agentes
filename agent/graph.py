"""Construcción y compilación del grafo LangGraph con memoria SqliteSaver."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import networkx as nx
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from agent.llm import VoltRouteLLM, resolve_model_info
from agent.nodes import make_nodes, route_after_extract
from agent.state import AgentState
from core.corridor import graph_nodes, load_corridor
from core.models import EnvState, load_config, load_vehicle, resolve_path
from core.stations import load_stations


class VoltRouteAgent:
    """Fachada conveniente sobre el grafo compilado y su checkpointer SQLite."""

    def __init__(
        self,
        compiled_graph: Any,
        conn: sqlite3.Connection,
        graph: nx.DiGraph,
        llm: VoltRouteLLM,
    ) -> None:
        self.compiled = compiled_graph
        self.conn = conn
        self.graph = graph
        self.llm = llm

    def invoke(
        self,
        user_message: str,
        thread_id: str,
        env_state: EnvState,
    ) -> dict[str, Any]:
        """Ejecuta un turno de conversación manteniendo memoria por ``thread_id``."""
        config = {"configurable": {"thread_id": thread_id}}
        payload = {
            "messages": [HumanMessage(content=user_message)],
            "env_snapshot": env_state.to_snapshot(),
        }
        return self.compiled.invoke(payload, config=config)

    def get_state(self, thread_id: str) -> dict[str, Any] | None:
        """Devuelve el estado almacenado en el checkpointer para ``thread_id``."""
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = self.compiled.get_state(config)
        return snapshot.values if snapshot else None

    def close(self) -> None:
        """Cierra la conexión SQLite del checkpointer."""
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass


def build_graph(
    graph: nx.DiGraph | None = None,
    llm: VoltRouteLLM | None = None,
    checkpoint_path: str | Path | None = ":memory:",
    k_routes: int | None = None,
    mock_llm: bool = False,
    model_name: str | None = None,
) -> VoltRouteAgent:
    """Construye y compila el grafo de estados de VoltRoute."""
    cfg = load_config()
    paths_cfg = cfg.get("paths", {})
    planner_cfg = cfg.get("planner", {})

    if graph is None:
        graph = load_corridor(
            nodes_path=paths_cfg.get("nodes_csv", "data/nodes.csv"),
            segments_path=paths_cfg.get("segments_csv", "data/segments.csv"),
        )

    if k_routes is None:
        k_routes = int(planner_cfg.get("k_routes", 12))

    if llm is None and mock_llm:
        llm = VoltRouteLLM(mock=True, nodes=graph_nodes(graph))
    if llm is None:
        info = resolve_model_info(cfg, preferred_model=model_name)
        llm_cfg = cfg.get("llm", {})
        llm = VoltRouteLLM(
            model=info["model"],
            requested_model=info["requested_model"],
            model_fallback_warning=info["warning"],
            base_url=llm_cfg.get("base_url", "http://localhost:11434"),
            temperature=float(llm_cfg.get("temperature", 0.0)),
            sampling=llm_cfg.get("sampling"),
            timeout_s=float(llm_cfg.get("timeout_s", 90)),
            num_ctx=int(llm_cfg.get("num_ctx", 2048)),
            keep_alive=str(llm_cfg.get("keep_alive", "10m")),
            reasoning=info["reasoning"],
            mock=mock_llm,
            nodes=graph_nodes(graph),
        )

    nodes_map = make_nodes(graph=graph, llm=llm, k_routes=k_routes)

    builder = StateGraph(AgentState)
    for name, fn in nodes_map.items():
        builder.add_node(name, fn)

    builder.add_edge(START, "extract")
    builder.add_conditional_edges(
        "extract",
        route_after_extract,
        {
            "clarify": "clarify",
            "replan": "replan",
            "plan": "plan",
            "compare": "compare",
        },
    )
    builder.add_edge("clarify", END)
    builder.add_edge("replan", "plan")

    builder.add_edge("plan", "evaluate_options")
    builder.add_edge("compare", "evaluate_options")
    builder.add_edge("evaluate_options", "check_reserve")
    builder.add_conditional_edges(
        "check_reserve", lambda state: state["reserve_feedback"] is not None
        and state["planning_attempt"] < 2, {True: "plan", False: "explain"}
    )
    builder.add_edge("explain", END)

    if checkpoint_path is None or str(checkpoint_path) == ":memory:":
        conn_str = ":memory:"
    else:
        resolved = resolve_path(checkpoint_path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        conn_str = str(resolved)

    conn = sqlite3.connect(conn_str, check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()

    compiled = builder.compile(checkpointer=checkpointer)
    return VoltRouteAgent(compiled_graph=compiled, conn=conn, graph=graph, llm=llm)


def default_env_state(cfg: dict[str, Any] | None = None) -> EnvState:
    """Carga el estado inicial del entorno desde config.yaml y data/."""
    cfg = cfg or load_config()
    paths_cfg = cfg.get("paths", {})
    stations = load_stations(
        db_path=paths_cfg.get("stations_db", "data/stations_quito.db"),
        sql_path=paths_cfg.get("stations_sql", "data/stations.sql"),
    )
    vehicle = load_vehicle(paths_cfg.get("vehicle_yaml", "data/vehicle.yaml"))
    return EnvState(stations=stations, vehicle=vehicle)
