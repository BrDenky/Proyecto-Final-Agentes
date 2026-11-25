"""Aplicación Streamlit principal de VoltRoute."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.graph import build_graph, default_env_state
from agent.llm import list_installed_ollama_models
from agent.prompts import PROMPT_VERSION
from app.charts import build_comparison_dataframe, build_elevation_soc_chart
from app.map_view import build_route_deck
from core.corridor import graph_nodes, load_corridor
from core.models import EnvState, PlanOption, PlanResult, Trip, load_config
from core.simulator import RouteSimulator, SimEvent, StepResult

st.set_page_config(
    page_title="VoltRoute — Rutas EV en Corredor Montañoso",
    page_icon="⚡",
    layout="wide",
)


@st.cache_resource
def _load_corridor_cached():
    cfg = load_config()
    paths_cfg = cfg.get("paths", {})
    return load_corridor(
        nodes_path=paths_cfg.get("nodes_csv", "data/nodes.csv"),
        segments_path=paths_cfg.get("segments_csv", "data/segments.csv"),
    )


def _get_agent(model_choice: str):
    cfg = load_config()
    checkpoint_db = cfg.get("paths", {}).get("checkpoints_db", "data/checkpoints.db")
    mock = model_choice == "Modo determinista (sin LLM)"
    cached_key = f"{model_choice}"
    if (
        "agent_instance" not in st.session_state
        or st.session_state.get("agent_model_key") != cached_key
    ):
        old = st.session_state.get("agent_instance")
        if old is not None:
            old.close()
        st.session_state["agent_instance"] = build_graph(
            graph=_load_corridor_cached(),
            checkpoint_path=checkpoint_db,
            mock_llm=mock,
            model_name=None if mock else model_choice,
        )
        st.session_state["agent_model_key"] = cached_key
    return st.session_state["agent_instance"]


def _init_session_state() -> None:
    if "thread_id" not in st.session_state:
        st.session_state["thread_id"] = f"ui-{uuid.uuid4().hex[:8]}"
    if "env_state" not in st.session_state:
        st.session_state["env_state"] = default_env_state()
    if "chat_history" not in st.session_state:
        st.session_state["chat_history"] = []
    if "last_state" not in st.session_state:
        st.session_state["last_state"] = None
    if "simulator" not in st.session_state:
        st.session_state["simulator"] = None
    if "sim_step_result" not in st.session_state:
        st.session_state["sim_step_result"] = None
    if "sim_animating" not in st.session_state:
        st.session_state["sim_animating"] = False
    if "view_strategy" not in st.session_state:
        st.session_state["view_strategy"] = "min_time"
    if "_sync_stations_from_env" not in st.session_state:
        st.session_state["_sync_stations_from_env"] = False


def _active_option(state: dict[str, Any] | None) -> PlanOption | None:
    if not state:
        return None
    strat = st.session_state.get("view_strategy", "min_time")
    selected: PlanResult | None = (
        state.get("result_soc") if strat == "max_soc" else state.get("result_time")
    )
    if selected is None:
        selected = state.get("selected")
    if selected and selected.feasible and selected.option:
        return selected.option
    return None


def _extract_llm_summary(trace: list[dict[str, Any]] | None) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "requested_model": None,
        "model": None,
        "extract_method": None,
        "extract_category": None,
        "explain_method": None,
        "explain_category": None,
        "used_fallback": False,
        "model_fallback_warning": None,
        "prompt_version": None,
        "llm_latency_s": 0.0,
        "error": None,
    }
    for item in trace or []:
        node = item.get("node")
        meta = item.get("llm")
        if not isinstance(meta, dict):
            continue
        summary["requested_model"] = meta.get("requested_model") or summary["requested_model"]
        summary["model"] = meta.get("model") or summary["model"]
        summary["prompt_version"] = meta.get("prompt_version") or summary["prompt_version"]
        summary["model_fallback_warning"] = (
            meta.get("model_fallback_warning") or summary["model_fallback_warning"]
        )
        summary["used_fallback"] = summary["used_fallback"] or bool(meta.get("used_fallback"))
        summary["llm_latency_s"] = round(
            summary["llm_latency_s"] + float(meta.get("latency_s") or 0.0), 3
        )
        if meta.get("error"):
            summary["error"] = meta.get("error")
        if node == "extract":
            summary["extract_method"] = meta.get("method")
            summary["extract_category"] = meta.get("method_category")
        elif node == "explain":
            summary["explain_method"] = meta.get("method")
            summary["explain_category"] = meta.get("method_category")
    return summary


def _sim_covered_distance(sim: RouteSimulator) -> float:
    done_km = sum(leg.distance_km for leg in sim.plan.legs[: sim.leg_index])
    if not sim.finished and sim.leg_index < len(sim.plan.legs):
        done_km += sim.plan.legs[sim.leg_index].distance_km * sim.leg_progress
    return done_km


def _run_agent_turn(user_text: str, agent) -> None:
    st.session_state["chat_history"].append({"role": "user", "content": user_text})
    res = agent.invoke(
        user_message=user_text,
        thread_id=st.session_state["thread_id"],
        env_state=st.session_state["env_state"],
    )
    st.session_state["env_state"] = EnvState.from_snapshot(res["env_snapshot"])
    st.session_state["_sync_stations_from_env"] = True
    st.session_state["last_state"] = res
    answer = res.get("answer") or "Sin respuesta."
    llm_summary = _extract_llm_summary(res.get("trace"))
    st.session_state["chat_history"].append(
        {"role": "assistant", "content": answer, "llm_summary": llm_summary}
    )

    opt = _active_option(res)
    trip: Trip | None = res.get("trip")
    if opt is not None and trip is not None:
        sim: RouteSimulator | None = st.session_state.get("simulator")
        if res.get("intent") == "replan" and sim is not None:
            sim.update_plan(opt, new_trip=trip)
            lat, lon = sim.current_position()
            st.session_state["sim_step_result"] = StepResult(
                clock_min=sim.clock_min,
                current_node=sim.current_node,
                current_soc_pct=sim.current_soc_pct,
                lat=lat,
                lon=lon,
                finished=sim.finished,
                charging=sim.charging_remaining_min > 0,
            )
        else:
            st.session_state["simulator"] = RouteSimulator(
                graph=_load_corridor_cached(),
                trip=trip,
                plan=opt,
                env=st.session_state["env_state"],
            )
            lat, lon = st.session_state["simulator"].current_position()
            st.session_state["sim_step_result"] = StepResult(
                clock_min=0.0,
                current_node=st.session_state["simulator"].current_node,
                current_soc_pct=st.session_state["simulator"].current_soc_pct,
                lat=lat,
                lon=lon,
                finished=False,
                charging=False,
            )


def _handle_sim_step(step_res: StepResult, agent) -> None:
    st.session_state["sim_step_result"] = step_res
    sim: RouteSimulator = st.session_state["simulator"]
    st.session_state["env_state"] = sim.env.clone()
    st.session_state["_sync_stations_from_env"] = True
    if step_res.plan_invalidated and step_res.replan_message:
        st.session_state["sim_animating"] = False
        st.session_state["chat_history"].append(
            {
                "role": "assistant",
                "content": f"⚠️ Evento en ruta: {step_res.invalidation_reason}\nReplanificando automáticamente...",
            }
        )
        _run_agent_turn(step_res.replan_message, agent)


_init_session_state()
graph = _load_corridor_cached()
nodes = graph_nodes(graph)
cfg = load_config()
default_cfg_model = cfg.get("llm", {}).get("model", "gemma4:e4b")
installed_models = list_installed_ollama_models(
    cfg.get("llm", {}).get("base_url", "http://localhost:11434"),
    exclude_embeddings=True,
)
ordered_models = [default_cfg_model] + [m for m in installed_models if m != default_cfg_model]
model_options = list(dict.fromkeys(ordered_models + ["Modo determinista (sin LLM)"]))

st.title("⚡ VoltRoute — Planificación y Replanificación de Rutas EV")
st.caption("Corredor montañoso simulado · Sierra del Ecuador · Núcleo determinista + LangGraph")

with st.sidebar:
    st.header("Configuración del agente")
    selected_model = st.selectbox("Modelo LLM", model_options, index=0)
    agent = _get_agent(selected_model)
    if agent.llm.model_fallback_warning:
        st.warning(agent.llm.model_fallback_warning)
    elif selected_model == "Modo determinista (sin LLM)":
        st.info("Ejecutando en modo determinista (sin llamadas al LLM).")
    else:
        st.caption(f"Modelo activo: `{agent.llm.model}` · Prompt `{PROMPT_VERSION}`")

    st.divider()
    st.header("Estado de estaciones")
    env: EnvState = st.session_state["env_state"]
    if st.session_state.pop("_sync_stations_from_env", False):
        for sid, station in env.stations.items():
            st.session_state[f"st_status_{sid}"] = station.status
            st.session_state[f"st_wait_{sid}"] = float(station.est_wait_min)

    updated_env = env.clone()
    for sid, station in env.stations.items():
        city_name = nodes[station.node_id].name if station.node_id in nodes else station.node_id
        with st.expander(f"{sid} · {city_name} ({station.connector}, {station.power_kw:.0f} kW)"):
            statuses = ["available", "busy", "out_of_service"]
            new_status = st.selectbox(
                "Estado",
                statuses,
                index=statuses.index(station.status),
                key=f"st_status_{sid}",
            )
            new_wait = st.number_input(
                "Espera (min)",
                min_value=0.0,
                max_value=180.0,
                value=float(station.est_wait_min),
                step=5.0,
                key=f"st_wait_{sid}",
            )
            updated_env = updated_env.with_station_update(sid, new_status, est_wait_min=new_wait)
    st.session_state["env_state"] = updated_env

    st.divider()
    st.header("Simulador e inyección de eventos")
    sim: RouteSimulator | None = st.session_state.get("simulator")

    c1, c2 = st.columns(2)
    if c1.button("Avanzar +10m", disabled=sim is None or sim.finished, width="stretch"):
        if sim is not None:
            _handle_sim_step(sim.step(10.0), agent)
            st.rerun()
    if c2.button("Avanzar +30m", disabled=sim is None or sim.finished, width="stretch"):
        if sim is not None:
            _handle_sim_step(sim.step(30.0), agent)
            st.rerun()
    if st.button("Reiniciar sim", disabled=sim is None, width="stretch"):
        opt = _active_option(st.session_state.get("last_state"))
        trip = st.session_state["last_state"].get("trip") if st.session_state.get("last_state") else None
        if opt and trip:
            st.session_state["simulator"] = RouteSimulator(
                graph=graph, trip=trip, plan=opt, env=st.session_state["env_state"]
            )
            st.session_state["sim_step_result"] = None
            st.session_state["sim_animating"] = False
            st.rerun()

    st.session_state["sim_animating"] = st.toggle(
        "Modo animado (avanza cada 1 s)",
        value=st.session_state.get("sim_animating", False),
        disabled=sim is None or sim.finished,
    )

    if st.button("Caída ALA-01 (Alausí)", width="stretch"):
        st.session_state["env_state"] = st.session_state["env_state"].with_station_update(
            "ALA-01", "out_of_service"
        )
        st.session_state["_sync_stations_from_env"] = True
        if sim is not None:
            _handle_sim_step(sim.apply_event(SimEvent(event_type="station_outage", station_id="ALA-01")), agent)
        st.rerun()

    if st.button("Caída RIO-01 (Riobamba)", width="stretch"):
        st.session_state["env_state"] = st.session_state["env_state"].with_station_update(
            "RIO-01", "out_of_service"
        )
        st.session_state["_sync_stations_from_env"] = True
        if sim is not None:
            _handle_sim_step(sim.apply_event(SimEvent(event_type="station_outage", station_id="RIO-01")), agent)
        st.rerun()

    if st.button("Congestión RIO-01 (+35 min)", width="stretch"):
        st.session_state["env_state"] = st.session_state["env_state"].with_station_update(
            "RIO-01", "busy", est_wait_min=35.0
        )
        st.session_state["_sync_stations_from_env"] = True
        if sim is not None:
            _handle_sim_step(
                sim.apply_event(SimEvent(event_type="station_busy", station_id="RIO-01", wait_min=35.0)),
                agent,
            )
        st.rerun()

    if st.button("Caída de batería (-15%)", disabled=sim is None, width="stretch"):
        if sim is not None:
            _handle_sim_step(
                sim.apply_event(SimEvent(event_type="soc_drop", soc_drop_pct=15.0)),
                agent,
            )
            st.rerun()

    st.divider()
    if st.button("Nueva conversación / Resetear entorno", width="stretch"):
        st.session_state["thread_id"] = f"ui-{uuid.uuid4().hex[:8]}"
        st.session_state["env_state"] = default_env_state()
        st.session_state["_sync_stations_from_env"] = True
        st.session_state["chat_history"] = []
        st.session_state["last_state"] = None
        st.session_state["simulator"] = None
        st.session_state["sim_step_result"] = None
        st.session_state["sim_animating"] = False
        st.rerun()


@st.fragment(run_every=1 if st.session_state.get("sim_animating") else None)
def _render_animation_tick() -> None:
    sim_local: RouteSimulator | None = st.session_state.get("simulator")
    if st.session_state.get("sim_animating") and sim_local is not None and not sim_local.finished:
        res = sim_local.step(10.0)
        _handle_sim_step(res, agent)
        st.rerun()


_render_animation_tick()

col_chat, col_viz = st.columns([1.0, 1.35], gap="large")

with col_chat:
    st.subheader("Asistente de ruta")
    ex1, ex2, ex3 = st.columns(3)
    if ex1.button("Quito → Cuenca (100%)", width="stretch"):
        _run_agent_turn(
            "Quiero ir de Quito a Cuenca, tengo 100% de batería y quiero llegar con al menos 15%.",
            agent,
        )
        st.rerun()
    if ex2.button("¿Más batería?", width="stretch"):
        _run_agent_turn("¿Y si quiero llegar con más batería?", agent)
        st.rerun()
    if ex3.button("Replan Riobamba", width="stretch"):
        _run_agent_turn(
            "Estoy en Riobamba con 40%, la estación de Alausí está fuera de servicio.",
            agent,
        )
        st.rerun()

    chat_box = st.container(height=500)
    with chat_box:
        if not st.session_state["chat_history"]:
            st.info(
                "Escribe tu origen, destino, batería actual y reserva mínima. "
                "Ejemplo: *\"Quiero ir de Quito a Cuenca con 100% y al menos 15% de reserva\"*."
            )
        for msg in st.session_state["chat_history"]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                meta_sum = msg.get("llm_summary")
                if meta_sum:
                    ext_cat = meta_sum.get("extract_category") or "-"
                    exp_cat = meta_sum.get("explain_category") or "-"
                    fb_flag = " · ⚠️ Fallback activo" if meta_sum.get("used_fallback") else ""
                    st.caption(
                        f"Modelo: `{meta_sum.get('model')}` · "
                        f"Extracción: `{ext_cat}` ({meta_sum.get('extract_method') or '-'}) · "
                        f"Explicación: `{exp_cat}` ({meta_sum.get('explain_method') or '-'}) · "
                        f"Latencia LLM: {meta_sum.get('llm_latency_s', 0):.2f}s{fb_flag}"
                    )

    prompt_text = st.chat_input("Describe tu viaje o reporta un cambio en ruta...")
    if prompt_text:
        _run_agent_turn(prompt_text, agent)
        st.rerun()

with col_viz:
    last_state = st.session_state.get("last_state")
    active_opt = _active_option(last_state)
    trip_obj: Trip | None = last_state.get("trip") if last_state else None
    reserve_pct = float(trip_obj.reserve_pct) if trip_obj and trip_obj.reserve_pct is not None else 15.0

    m1, m2, m3, m4 = st.columns(4)
    if active_opt is not None:
        m1.metric("Tiempo total", f"{active_opt.total_time_min:.1f} min")
        m2.metric("Distancia", f"{active_opt.total_distance_km:.0f} km")
        m3.metric("SoC llegada", f"{active_opt.arrival_soc_pct:.1f}%")
        stop_label = (
            f"{active_opt.charging_stop.station_id}"
            if active_opt.charging_stop
            else "Directo (0)"
        )
        m4.metric("Parada de carga", stop_label)
    else:
        m1.metric("Tiempo total", "-")
        m2.metric("Distancia", "-")
        m3.metric("SoC llegada", "-")
        m4.metric("Parada de carga", "-")

    sim_now: RouteSimulator | None = st.session_state.get("simulator")
    sim_pos = None
    sim_dist = None
    sim_soc = None
    if sim_now is not None:
        lat, lon = sim_now.current_position()
        sim_pos = (lat, lon, sim_now.current_soc_pct)
        sim_dist = _sim_covered_distance(sim_now)
        sim_soc = sim_now.current_soc_pct
        city_curr = nodes[sim_now.current_node].name if sim_now.current_node in nodes else sim_now.current_node
        st.caption(
            f"Simulación t={sim_now.clock_min:.0f} min · Nodo: {city_curr} · "
            f"SoC actual: {sim_now.current_soc_pct:.1f}% · "
            f"{'Cargando...' if sim_now.charging_remaining_min > 0 else ('Llegó al destino' if sim_now.finished else 'En ruta')}"
        )
    else:
        st.caption("Simulación: planifica un viaje factible para iniciar la simulación en ruta.")

    deck = build_route_deck(
        graph=graph,
        env_state=st.session_state["env_state"],
        plan_option=active_opt,
        sim_pos=sim_pos,
        reserve_pct=reserve_pct,
    )
    st.pydeck_chart(deck, width="stretch", height=460, key="route_map")

    if last_state and last_state.get("result_time") and last_state.get("result_soc"):
        st.radio(
            "Rama visualizada en mapa y perfil",
            ["min_time", "max_soc"],
            format_func=lambda s: "⏱️ Menor tiempo total" if s == "min_time" else "🔋 Mayor SoC al llegar",
            horizontal=True,
            key="view_strategy",
        )

    if last_state:
        last_llm_sum = _extract_llm_summary(last_state.get("trace"))
        if last_llm_sum.get("used_fallback"):
            st.warning(
                f"⚠️ Este turno utilizó fallback ({last_llm_sum.get('extract_method')} / "
                f"{last_llm_sum.get('explain_method')}). "
                f"Motivo: {last_llm_sum.get('error') or last_llm_sum.get('model_fallback_warning')}"
            )

    fig = build_elevation_soc_chart(
        graph=graph,
        plan_option=active_opt,
        reserve_pct=reserve_pct,
        sim_distance_km=sim_dist,
        sim_soc_pct=sim_soc,
    )
    st.plotly_chart(fig, width="stretch", key="elevation_soc_chart")

    if last_state and (last_state.get("result_time") or last_state.get("result_soc")):
        df_cmp = build_comparison_dataframe(
            last_state.get("result_time"),
            last_state.get("result_soc"),
            nodes,
        )
        if not df_cmp.empty:
            st.subheader("Comparación de ramas paralelas")
            st.dataframe(df_cmp, width="stretch", hide_index=True)

    if last_state:
        llm_sum = _extract_llm_summary(last_state.get("trace"))
        with st.expander("Panel de trazas del agente", expanded=False):
            st.write(
                {
                    "intent": last_state.get("intent"),
                    "missing_fields": last_state.get("missing_fields"),
                    "requested_model": llm_sum.get("requested_model"),
                    "real_model": llm_sum.get("model"),
                    "extract_method": llm_sum.get("extract_method"),
                    "extract_category": llm_sum.get("extract_category"),
                    "explain_method": llm_sum.get("explain_method"),
                    "explain_category": llm_sum.get("explain_category"),
                    "used_fallback": llm_sum.get("used_fallback"),
                    "prompt_version": llm_sum.get("prompt_version"),
                    "llm_latency_s": llm_sum.get("llm_latency_s"),
                    "trip": last_state.get("trip").model_dump() if last_state.get("trip") else None,
                    "nodes_executed": [t.get("node") for t in (last_state.get("trace") or [])],
                }
            )
            st.json(last_state.get("trace") or [])
