"""Pruebas del grafo LangGraph, memoria SqliteSaver, ramas paralelas y escenarios."""

from __future__ import annotations

from pathlib import Path

import yaml

from agent.graph import build_graph, default_env_state
from agent.llm import VoltRouteLLM, resolve_model_info
from core.corridor import graph_nodes, load_corridor
from core.models import Trip, resolve_path
from core.oracle import oracle_best


def test_three_turn_conversation_with_sqlite_memory(tmp_path: Path) -> None:
    """Turno 1 clarify -> Turno 2 plan (ramas paralelas) -> Turno 3 replan con estación caída."""
    chk_path = tmp_path / "checkpoints.db"
    agent = build_graph(checkpoint_path=chk_path, mock_llm=True)
    env = default_env_state()
    thread_id = "test-session-3turns"

    try:
        # Turno 1: datos faltantes
        s1 = agent.invoke("Quiero ir de Quitumbe a Bicentenario.", thread_id=thread_id, env_state=env)
        assert s1["intent"] == "clarify"
        assert set(s1["missing_fields"]) == {"soc_pct", "reserve_pct"}
        assert "batería" in (s1["answer"] or "").lower()

        # Turno 2: completa datos usando memoria
        s2 = agent.invoke(
            "Tengo 85% de batería y quiero llegar con al menos 15%.",
            thread_id=thread_id,
            env_state=env,
        )
        assert s2["intent"] == "plan"
        assert s2["selected"] is not None
        assert s2["selected"].feasible is True
        trace_nodes = [t["node"] for t in s2["trace"]]
        assert "branch_min_time" in trace_nodes
        assert "branch_max_soc" in trace_nodes
        assert "explain" in trace_nodes

        # Turno 3: replanificación con estación caída
        s3 = agent.invoke(
            "Estoy en El Recreo con 17%, CEN-01 está fuera de servicio.",
            thread_id=thread_id,
            env_state=env,
        )
        assert s3["intent"] == "replan"
        assert s3["selected"] is not None
        assert s3["selected"].feasible is True
        assert s3["env_snapshot"]["stations"]["CEN-01"]["status"] == "out_of_service"
        assert s3["selected"].option is not None
        assert s3["selected"].option.charging_stop is not None
        assert s3["selected"].option.charging_stop.station_id == "REC-01"
    finally:
        agent.close()


def test_compare_intent_uses_memory_and_returns_two_branches() -> None:
    """El turno compare conserva el viaje en memoria y devuelve ambas ramas distintas."""
    agent = build_graph(checkpoint_path=":memory:", mock_llm=True)
    env = default_env_state()
    thread_id = "test-compare"
    try:
        s1 = agent.invoke(
            "Voy de Quitumbe a Bicentenario con 90% de batería y 15% de reserva.",
            thread_id=thread_id,
            env_state=env,
        )
        assert s1["selected"].feasible is True

        s2 = agent.invoke(
            "¿Y si quiero llegar con más batería?",
            thread_id=thread_id,
            env_state=env,
        )
        assert s2["intent"] == "compare"
        assert s2["result_time"].feasible is True
        assert s2["result_soc"].feasible is True
        assert s2["result_time"].option != s2["result_soc"].option
        assert "Menor tiempo total" in s2["answer"]
        assert "Mayor batería al llegar" in s2["answer"]
        assert "puntos porcentuales" in s2["answer"]
    finally:
        agent.close()


def test_llm_extract_retry_and_regex_fallback(caplog) -> None:
    """Si el JSON falla en intento + reintento, cae de forma segura y explícita a regex_fallback."""
    graph = load_corridor()
    llm = VoltRouteLLM(mock=False, force_extract_error=True, nodes=graph_nodes(graph))
    with caplog.at_level("WARNING"):
        parsed, meta = llm.extract(
            "Quiero ir de Quitumbe a Bicentenario con 80% de batería y reserva del 15%."
        )
    assert meta["method"] == "regex_fallback"
    assert meta["method_category"] == "regex_fallback"
    assert meta["used_fallback"] is True
    assert meta["retries"] == 1
    assert parsed.origin == "quitumbe"
    assert parsed.destination == "bicentenario"
    assert parsed.soc_pct == 80.0
    assert parsed.reserve_pct == 15.0
    assert any("regex_fallback" in rec.message for rec in caplog.records)


def test_trace_logs_model_method_and_no_silent_model_swap(monkeypatch) -> None:
    """Sin auto_fallback_installed, no cambia silenciosamente de modelo y el trace registra modelo+método."""
    monkeypatch.setattr(
        "agent.llm.list_installed_ollama_models",
        lambda base_url="http://localhost:11434", exclude_embeddings=True: ["gemma3:latest"],
    )
    cfg = {
        "llm": {
            "model": "gemma4:e4b",
            "fallback_models": ["gemma3:latest"],
            "auto_fallback_installed": False,
            "reasoning": False,
        }
    }
    info = resolve_model_info(cfg)
    assert info["requested_model"] == "gemma4:e4b"
    assert info["model"] == "gemma4:e4b"
    assert info["model_fallback"] is False
    assert info["warning"] is not None
    assert "ollama pull gemma4:e4b" in info["warning"]

    agent = build_graph(checkpoint_path=":memory:", mock_llm=True)
    env = default_env_state()
    try:
        res = agent.invoke(
            "Quiero ir de Quitumbe a Centro Histórico con 80% de batería y 15% de reserva.",
            thread_id="trace-meta-test",
            env_state=env,
        )
        extract_tr = [t for t in res["trace"] if t.get("node") == "extract"][0]
        explain_tr = [t for t in res["trace"] if t.get("node") == "explain"][0]
        assert extract_tr["llm"]["model"] == "deterministic"
        assert extract_tr["llm"]["method"] == "mock_regex"
        assert extract_tr["llm"]["method_category"] == "mock"
        assert "prompt_version" in extract_tr["llm"]
        assert explain_tr["llm"]["method"] == "mock_template"
        assert explain_tr["llm"]["method_category"] == "mock"
    finally:
        agent.close()


def test_scenario_coverage_and_oracle() -> None:
    """Check the minimum scenario count for every route and oracle consistency."""
    scenarios_dir = resolve_path("scenarios")
    files = sorted(scenarios_dir.glob("s*.yaml"))
    assert 20 <= len(files) <= 25
    counts = {route: 0 for route in ("plan", "compare", "replan", "clarify")}

    graph = load_corridor()
    base_env = default_env_state()

    for path in files:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "id" in data and "messages" in data and "expected" in data
        exp = data["expected"]
        for route in set(exp["intents"]):
            counts[route] += 1
        if exp.get("feasible") is None:
            continue

        # Construir el entorno de referencia del oráculo
        env_spec = data.get("oracle_env") or data.get("env") or {}
        env = base_env.clone()
        for sid, val in (env_spec.get("stations") or {}).items():
            if isinstance(val, dict):
                env = env.with_station_update(
                    sid, val.get("status", "available"), est_wait_min=val.get("est_wait_min")
                )
            else:
                env = env.with_station_update(sid, val)

        t_data = exp["trip"]
        trip = Trip(**t_data)
        if trip.is_complete():
            o_time, _ = oracle_best(trip, env, graph=graph)
            assert o_time.feasible is exp["feasible"], f"Oracle mismatch en {path.name}"
    assert min(counts.values()) >= 3, counts


def test_reserve_violation_is_replanned_once_with_constraint_feedback() -> None:
    agent = build_graph(mock_llm=True)
    try:
        state = agent.invoke("Voy de Quitumbe a Centro Histórico con 10% de bateria y reserva del 20%.",
                             thread_id="reserve-check", env_state=default_env_state())
    finally:
        agent.close()
    checks = [item for item in state["trace"] if item["node"] == "check_reserve"]
    assert [entry["attempt"] for entry in checks] == [1, 2]
    assert not state["selected"].feasible
    retry = [item for item in state["trace"] if item["node"] == "plan"][-1]
    assert "20%" in retry["constraint_feedback"]


def test_check_reserve_rejects_a_candidate_and_recovers(monkeypatch) -> None:
    from agent import tools as agent_nodes

    original_plan = agent_nodes.plan_route
    limits = []

    def plan_with_bad_first_candidate(trip, env, graph, k_routes):
        limits.append(k_routes)
        options = original_plan(trip, env, graph=graph, k_routes=k_routes)
        if len(limits) == 1:
            return [option.model_copy(update={"min_soc_pct": 1.0}) for option in options]
        return options

    monkeypatch.setattr(agent_nodes, "plan_route", plan_with_bad_first_candidate)
    agent = build_graph(mock_llm=True)
    try:
        state = agent.invoke("Voy de Quitumbe a Bicentenario con 100% de bateria y reserva del 15%.",
                             thread_id="reserve-recovery", env_state=default_env_state())
    finally:
        agent.close()
    assert len(limits) == 2 and limits[1] == 2 * limits[0]
    assert state["selected"].feasible
    assert state["selected"].option.min_soc_pct >= 15.0


def test_route_tool_is_a_langchain_tool_and_matches_planner() -> None:
    from langchain_core.tools import BaseTool

    from agent.tools import make_route_tools
    from core.planner import plan_route

    graph = load_corridor()
    env = default_env_state()
    trip = Trip(origin="quitumbe", destination="centro", soc_pct=80, reserve_pct=20)
    tool = make_route_tools(graph)["search_ev_routes"]
    assert isinstance(tool, BaseTool)
    options = tool.invoke({"trip": trip.model_dump(), "env_snapshot": env.to_snapshot(), "k_routes": 12})
    assert options == plan_route(trip, env, graph=graph, k_routes=12)


def test_explanation_chain_is_multistep_lcel() -> None:
    llm = VoltRouteLLM(mock=True)
    chain = llm.explanation_chain(llm._explain_prompt)
    names = [type(step).__name__ for step in chain.steps]
    assert names[0] == "ChatPromptTemplate" and "StrOutputParser" in names and len(names) >= 4
