"""Definición del estado del grafo LangGraph y reducers para ramas paralelas."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from core.models import PlanOption, PlanResult, Trip


def merge_traces(
    existing: list[dict[str, Any]] | None,
    update: list[dict[str, Any]] | dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Combina trazas de nodos (incluyendo ramas paralelas) o reinicia por turno."""
    if isinstance(update, dict) and update.get("__reset__"):
        return list(update.get("items") or [])
    if (
        isinstance(update, list)
        and len(update) == 1
        and isinstance(update[0], dict)
        and update[0].get("__reset__")
    ):
        return list(update[0].get("items") or [])
    return list(existing or []) + list(update or [])


class AgentState(TypedDict):
    """Estado compartido del agente VoltRoute en LangGraph."""

    messages: Annotated[list[AnyMessage], add_messages]
    trip: Trip | None
    intent: Literal["plan", "compare", "replan", "clarify"] | None
    missing_fields: list[str]
    env_snapshot: dict[str, Any]
    extracted: dict[str, Any] | None
    candidate_options: list[PlanOption]
    planning_attempt: int
    reserve_feedback: str | None
    result_time: PlanResult | None
    result_soc: PlanResult | None
    selected: PlanResult | None
    answer: str | None
    trace: Annotated[list[dict[str, Any]], merge_traces]
