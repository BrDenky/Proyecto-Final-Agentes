"""Aplicación Streamlit principal de VoltRoute."""

from __future__ import annotations

import html
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if sys.path[0] != str(PROJECT_ROOT):
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.graph import build_graph, default_env_state
from agent.llm import list_installed_ollama_models
from agent.prompts import PROMPT_VERSION
from app.charts import build_comparison_dataframe, build_elevation_soc_chart
from app.map_payload import build_map_payload
from app.map_view import build_route_deck
from app.route_map import route_map
from core.corridor import graph_nodes, load_corridor
from core.models import EnvState, PlanOption, PlanResult, Trip, load_config
from core.simulator import RouteSimulator, SimEvent, StepResult

st.set_page_config(
    page_title="VoltRoute — Rutas EV en Quito",
    page_icon="⚡",
    layout="wide",
)

# Estilo del chat: burbujas sobrias, entrada suave e indicador de "analizando".
CHAT_CSS = """
<style>
.st-key-chat_box {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 10px 6px;
  scroll-behavior: smooth;
}
.st-key-chat_box [data-testid="stChatMessage"] {
  background: transparent;
  padding: 4px 6px;
  gap: 10px;
  align-items: flex-start;
  animation: vr-enter .22s ease-out both;
}
.st-key-chat_box [data-testid="stChatMessage"]:has(> [aria-label="Chat message from user"]) {
  flex-direction: row-reverse;
}
.st-key-chat_box [data-testid^="stChatMessageAvatar"] {
  width: 30px; height: 30px; min-width: 30px;
  border-radius: 50%;
  background: #e2e8f0;
  color: #334155;
  display: flex; align-items: center; justify-content: center;
}
.st-key-chat_box [data-testid="stChatMessage"]:has(> [aria-label="Chat message from assistant"]) [data-testid^="stChatMessageAvatar"] {
  background: #0f172a; color: #ffffff;
}
.st-key-chat_box [data-testid="stChatMessageContent"] {
  flex: 0 1 auto;
  width: fit-content;
  max-width: 80%;
  margin: 0;
  padding: 9px 13px 7px;
  border-radius: 12px;
  border-top-left-radius: 4px;
  background: #f5f7fa;
  border: 1px solid #e5e9f0;
  color: #0f172a;
  font-size: .93rem;
  line-height: 1.5;
}
.st-key-chat_box [data-testid="stChatMessageContent"][aria-label="Chat message from user"] {
  margin-left: auto;
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
  border-top-left-radius: 12px;
  border-top-right-radius: 4px;
}
.st-key-chat_box [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] { gap: 4px; }
.st-key-chat_box [data-testid="stChatMessageContent"] [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
.st-key-chat_box [data-testid^="stChatMessageAvatar"] span { color: inherit !important; font-size: 18px; }
.st-key-chat_box [data-testid="stChatMessageContent"] p { margin: 0 0 .3rem; }
.st-key-chat_box [data-testid="stChatMessageContent"] p:last-child { margin-bottom: 0; }
.vr-foot {
  display: flex; justify-content: space-between; align-items: center; gap: 12px;
  font-size: .72rem; line-height: 1.2; color: #64748b;
}
.vr-foot .vr-time { margin-left: auto; font-variant-numeric: tabular-nums; }
[aria-label="Chat message from user"] .vr-foot { color: rgba(255,255,255,.75); }
.vr-typing {
  display: flex; align-items: center; gap: 8px;
  height: 22px; font-size: .82rem; color: #64748b;
}
.vr-dots { display: inline-flex; gap: 4px; }
.vr-dots span {
  width: 6px; height: 6px; border-radius: 50%; background: #94a3b8;
  animation: vr-pulse 1.2s infinite ease-in-out;
}
.vr-dots span:nth-child(2) { animation-delay: .2s; }
.vr-dots span:nth-child(3) { animation-delay: .4s; }
@keyframes vr-enter { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@keyframes vr-pulse { 0%, 80%, 100% { opacity: .3; } 40% { opacity: 1; } }
</style>
"""
st.markdown(CHAT_CSS, unsafe_allow_html=True)


def _now_hhmm() -> str:
    return datetime.now().strftime("%H:%M")


_AVATARS = {"assistant": ":material/bolt:", "user": ":material/person:"}


def _message_footer(msg: dict[str, Any]) -> str:
    """Pie de la burbuja: modelo y latencia (detalle en el tooltip) a la izquierda, hora a la derecha."""
    left, title = "", ""
    meta = msg.get("llm_summary")
    if meta:
        left = f"{html.escape(str(meta.get('model') or '-'))} · {meta.get('llm_latency_s', 0):.1f} s"
        if meta.get("used_fallback"):
            left += " · fallback"
        title = html.escape(
            f"Extracción: {meta.get('extract_category') or '-'} ({meta.get('extract_method') or '-'}) | "
            f"Explicación: {meta.get('explain_category') or '-'} ({meta.get('explain_method') or '-'})"
        )
    return (
        f'<div class="vr-foot" title="{title}"><span>{left}</span>'
        f'<span class="vr-time">{msg.get("time", "")}</span></div>'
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
    checkpoint_db = cfg.get("paths", {}).get("checkpoints_db", "data/checkpoints_quito.db")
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
    if "pending_user_text" not in st.session_state:
        st.session_state["pending_user_text"] = None
    if "last_state" not in st.session_state:
        st.session_state["last_state"] = None
    if "pending_charge_plan" not in st.session_state:
        st.session_state["pending_charge_plan"] = None
    if "simulator" not in st.session_state:
        st.session_state["simulator"] = None
    if "sim_step_result" not in st.session_state:
        st.session_state["sim_step_result"] = None
    if "sim_animating" not in st.session_state:
        st.session_state["sim_animating"] = False
    if "map_tick" not in st.session_state:
        st.session_state["map_tick"] = 0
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


def _queue_user_message(user_text: str | None) -> None:
    """Publica el mensaje del usuario al instante; el agente responde en el siguiente render."""
    text = (user_text or "").strip()
    if not text or st.session_state.get("pending_user_text"):
        return
    st.session_state["chat_history"].append({"role": "user", "content": text, "time": _now_hhmm()})
    st.session_state["pending_user_text"] = text


def _run_agent_turn(user_text: str, agent, *, record_user: bool = True) -> None:
    if record_user:
        st.session_state["chat_history"].append(
            {"role": "user", "content": user_text, "time": _now_hhmm()}
        )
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
        {"role": "assistant", "content": answer, "llm_summary": llm_summary, "time": _now_hhmm()}
    )

    if res.get("intent") == "compare" and st.session_state.get("simulator") is not None:
        return
    opt = _active_option(res)
    trip: Trip | None = res.get("trip")
    if opt is None or trip is None:
        if res.get("intent") == "replan":
            st.session_state["pending_charge_plan"] = None
            st.session_state["simulator"] = None
            st.session_state["sim_step_result"] = None
            st.session_state["sim_animating"] = False
        return
    if opt.charging_stop:
        st.session_state["pending_charge_plan"] = (opt, trip, res.get("intent"))
        st.session_state["sim_animating"] = False
    else:
        _activate_plan(opt, trip, res.get("intent"))


def _activate_plan(opt: PlanOption, trip: Trip, intent: str | None) -> None:
    st.session_state["pending_charge_plan"] = None
    _bump_map_tick()
    sim: RouteSimulator | None = st.session_state.get("simulator")
    if intent == "replan" and sim is not None:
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


def _bump_map_tick() -> None:
    st.session_state["map_tick"] = st.session_state.get("map_tick", 0) + 1


def _handle_sim_step(step_res: StepResult, agent) -> None:
    st.session_state["sim_step_result"] = step_res
    _bump_map_tick()
    sim: RouteSimulator = st.session_state["simulator"]
    st.session_state["env_state"] = sim.env.clone()
    st.session_state["_sync_stations_from_env"] = True
    if step_res.plan_invalidated and step_res.replan_message:
        st.session_state["sim_animating"] = False
        st.session_state["chat_history"].append(
            {
                "role": "assistant",
                "content": f"⚠️ Evento en ruta: {step_res.invalidation_reason}\nReplanificando automáticamente...",
                "time": _now_hhmm(),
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

st.title("⚡ VoltRoute — Rutas eléctricas en Quito")
st.caption("Red urbana simulada de Quito · Tráfico y estaciones simulados · LangGraph")

with st.sidebar:
    st.header("Configuración del agente")
    selected_model = st.selectbox("Modelo LLM", model_options, index=0)
    agent = _get_agent(selected_model)
    if selected_model == "Modo determinista (sin LLM)":
        st.info("Ejecutando en modo determinista (sin llamadas al LLM).")
    elif agent.llm.model_fallback_warning:
        st.warning(agent.llm.model_fallback_warning)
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
            # El valor vive en session_state (se sincroniza con el entorno arriba); pasar además
            # index/value provocaba la advertencia "created with a default value but also had its
            # value set via the Session State API".
            st.session_state.setdefault(f"st_status_{sid}", station.status)
            st.session_state.setdefault(f"st_wait_{sid}", float(station.est_wait_min))
            new_status = st.selectbox("Estado", statuses, key=f"st_status_{sid}")
            new_wait = st.number_input(
                "Espera (min)",
                min_value=0.0,
                max_value=180.0,
                step=5.0,
                key=f"st_wait_{sid}",
            )
            updated_env = updated_env.with_station_update(sid, new_status, est_wait_min=new_wait)
    st.session_state["env_state"] = updated_env

    st.divider()
    st.header("Simulador e inyección de eventos")
    sim: RouteSimulator | None = st.session_state.get("simulator")

    pending = st.session_state["pending_charge_plan"]
    if pending:
        option, pending_trip, pending_intent = pending
        stop = option.charging_stop
        station = updated_env.stations.get(stop.station_id)
        available = station is not None and station.status != "out_of_service"
        if st.button(f"Confirmar parada en {stop.station_id}", disabled=not available):
            _activate_plan(option, pending_trip, pending_intent)
            st.rerun()
        if not available:
            st.warning("La estación propuesta está fuera de servicio. Solicita un nuevo plan.")
        if st.button("Rechazar parada"):
            st.session_state["pending_charge_plan"] = None
            st.session_state["simulator"] = None
            st.session_state["sim_step_result"] = None
            st.rerun()
        sim = None

    c1, c2 = st.columns(2)
    if c1.button("+5 min", disabled=sim is None or sim.finished, width="stretch"):
        if sim is not None:
            _handle_sim_step(sim.step(5.0), agent)
            st.rerun()
    if c2.button("+10 min", disabled=sim is None or sim.finished, width="stretch"):
        if sim is not None:
            _handle_sim_step(sim.step(10.0), agent)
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
        "Modo animado",
        value=st.session_state.get("sim_animating", False),
        disabled=sim is None or sim.finished,
        help="El simulador avanza solo una vez por segundo; el mapa anima el recorrido entre pasos.",
    )
    st.select_slider(
        "Velocidad (min simulados por segundo)",
        options=[1, 2, 5],
        value=st.session_state.get("sim_speed", 2),
        key="sim_speed",
    )

    if st.button("Caída CAR-01 (La Carolina)", width="stretch"):
        st.session_state["env_state"] = st.session_state["env_state"].with_station_update(
            "CAR-01", "out_of_service"
        )
        st.session_state["_sync_stations_from_env"] = True
        if sim is not None:
            _handle_sim_step(sim.apply_event(SimEvent(event_type="station_outage", station_id="CAR-01")), agent)
        st.rerun()

    if st.button("Caída CEN-01 (Centro Histórico)", width="stretch"):
        st.session_state["env_state"] = st.session_state["env_state"].with_station_update(
            "CEN-01", "out_of_service"
        )
        st.session_state["_sync_stations_from_env"] = True
        if sim is not None:
            _handle_sim_step(sim.apply_event(SimEvent(event_type="station_outage", station_id="CEN-01")), agent)
        st.rerun()

    if st.button("Espera CEN-01 (+25 min)", width="stretch"):
        st.session_state["env_state"] = st.session_state["env_state"].with_station_update(
            "CEN-01", "busy", est_wait_min=25.0
        )
        st.session_state["_sync_stations_from_env"] = True
        if sim is not None:
            _handle_sim_step(
                sim.apply_event(SimEvent(event_type="station_busy", station_id="CEN-01", wait_min=25.0)),
                agent,
            )
        st.rerun()

    if st.button("Tráfico Centro–El Ejido (+15 min)", width="stretch"):
        road = ("centro", "ejido")
        if sim is None:
            st.session_state["env_state"] = st.session_state["env_state"].with_traffic_delay(*road, 15.0)
        else:
            event = SimEvent(event_type="road_delay", road=road, wait_min=15.0)
            _handle_sim_step(sim.apply_event(event), agent)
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
        st.session_state["pending_user_text"] = None
        st.session_state["pending_charge_plan"] = None
        st.session_state["last_state"] = None
        st.session_state["simulator"] = None
        st.session_state["sim_step_result"] = None
        st.session_state["sim_animating"] = False
        st.rerun()


@st.fragment(run_every=1 if st.session_state.get("sim_animating") else None)
def _live_map_panel(active_opt: PlanOption | None, reserve_pct: float) -> None:
    """Mapa, estado de la simulación y perfil. Con el modo animado, sólo este bloque se
    vuelve a ejecutar cada segundo (el resto de la app no parpadea)."""
    sim_now: RouteSimulator | None = st.session_state.get("simulator")
    pending = st.session_state.get("pending_charge_plan")
    if (st.session_state.get("sim_animating") and pending is None
            and sim_now is not None and not sim_now.finished):
        res = sim_now.step(float(st.session_state.get("sim_speed", 2)))
        _handle_sim_step(res, agent)
        if res.plan_invalidated or res.finished:
            st.rerun()  # chat, botones y métricas también cambian: rerun completo
        sim_now = st.session_state.get("simulator")

    # Una propuesta nueva pendiente de confirmar no muestra el vehículo de un viaje anterior.
    sim_for_map = sim_now
    if pending is not None and pending[2] != "replan":
        sim_for_map = None

    sim_dist = sim_soc = None
    if sim_for_map is not None:
        sim_dist = _sim_covered_distance(sim_for_map)
        sim_soc = sim_for_map.current_soc_pct
        city_curr = nodes.get(sim_for_map.current_node).name if sim_for_map.current_node in nodes else sim_for_map.current_node
        state_txt = (
            "Cargando..." if sim_for_map.charging_remaining_min > 0
            else ("Llegó al destino" if sim_for_map.finished else "En ruta")
        )
        st.caption(
            f"Simulación t={sim_for_map.clock_min:.0f} min · Nodo: {city_curr} · "
            f"SoC actual: {sim_for_map.current_soc_pct:.1f}% · {state_txt}"
        )
    else:
        st.caption("Simulación: planifica un viaje factible para iniciar la simulación en ruta.")

    t1, t2 = st.columns(2)
    # Siempre activable: si aún no hay simulación, la cámara empieza a seguir al vehículo cuando aparece.
    follow = t1.toggle(
        "Seguir vehículo",
        key="map_follow",
        help="Acerca la cámara y la mueve con el vehículo durante la simulación.",
    )
    classic = t2.toggle("Mapa clásico (estático)", key="map_classic")

    if classic:
        sim_pos = None
        if sim_for_map is not None:
            lat, lon = sim_for_map.current_position()
            sim_pos = (lat, lon, sim_for_map.current_soc_pct)
        deck = build_route_deck(
            graph=graph,
            env_state=st.session_state["env_state"],
            plan_option=active_opt,
            sim_pos=sim_pos,
            reserve_pct=reserve_pct,
        )
        st.pydeck_chart(deck, width="stretch", height=460, key="route_map_classic")
    else:
        payload = build_map_payload(
            graph,
            st.session_state["env_state"],
            active_opt,
            sim_for_map,
            reserve_pct=reserve_pct,
            tick=st.session_state.get("map_tick", 0),
            follow_vehicle=bool(follow and sim_for_map is not None),
        )
        route_map(payload, key="route_map", height=460)

    fig = build_elevation_soc_chart(
        graph=graph,
        plan_option=active_opt,
        reserve_pct=reserve_pct,
        sim_distance_km=sim_dist,
        sim_soc_pct=sim_soc,
    )
    st.plotly_chart(fig, width="stretch", key="elevation_soc_chart")


col_chat, col_viz = st.columns([1.0, 1.35], gap="large")

with col_chat:
    st.subheader("Asistente de ruta")
    ex1, ex2, ex3 = st.columns(3)
    ex1.button("Quitumbe → Bicentenario", width="stretch", on_click=_queue_user_message,
               args=("Quiero ir de Quitumbe a Bicentenario con 18% de batería y una reserva mínima del 15%.",))
    ex2.button("¿Más batería?", width="stretch", on_click=_queue_user_message,
               args=("¿Y si quiero llegar con más batería?",))
    ex3.button("Incidencia en ruta", width="stretch", on_click=_queue_user_message,
               args=("Estoy en El Recreo con 17% de batería, la estación del Centro Histórico (CEN-01) está fuera de servicio.",))

    chat_box = st.container(height=500, key="chat_box", autoscroll=True)
    with chat_box:
        if not st.session_state["chat_history"]:
            st.info(
                "Escribe tu origen, destino, batería actual y reserva mínima. "
                "Ejemplo: *\"Quiero ir de Quitumbe a Bicentenario con 18% y al menos 15% de reserva\"*."
            )
        for msg in st.session_state["chat_history"]:
            with st.chat_message(msg["role"], avatar=_AVATARS.get(msg["role"])):
                st.markdown(msg["content"])
                st.markdown(_message_footer(msg), unsafe_allow_html=True)

        # El mensaje del usuario ya se ve; mientras el agente piensa se muestra "escribiendo…".
        pending_text = st.session_state.get("pending_user_text")
        if pending_text:
            with st.chat_message("assistant", avatar=_AVATARS["assistant"]):
                st.markdown(
                    '<div class="vr-typing"><span class="vr-dots"><span></span><span></span>'
                    "<span></span></span>Analizando tu ruta…</div>",
                    unsafe_allow_html=True,
                )
            try:
                _run_agent_turn(pending_text, agent, record_user=False)
            except Exception as exc:  # noqa: BLE001 - el error se muestra en el chat
                st.session_state["chat_history"].append(
                    {"role": "assistant", "content": f"❌ Error del agente: {exc}", "time": _now_hhmm()}
                )
            finally:
                st.session_state["pending_user_text"] = None
            st.rerun()

    st.chat_input(
        "Describe tu viaje o reporta un cambio en ruta...", key="trip_input",
        disabled=bool(st.session_state.get("pending_user_text")),
        on_submit=lambda: _queue_user_message(st.session_state["trip_input"]),
    )


with col_viz:
    last_state = st.session_state.get("last_state")
    active_opt = _active_option(last_state)
    trip_obj: Trip | None = last_state.get("trip") if last_state else None
    reserve_pct = float(trip_obj.reserve_pct) if trip_obj and trip_obj.reserve_pct is not None else 15.0

    m1, m2, m3, m4 = st.columns(4)
    if active_opt is not None:
        m1.metric("Tiempo total (min)", f"{active_opt.total_time_min:.1f}")
        m2.metric("Distancia (km)", f"{active_opt.total_distance_km:.1f}")
        m3.metric("SoC llegada", f"{active_opt.arrival_soc_pct:.1f}%")
        stop_label = (
            f"{active_opt.charging_stop.station_id}"
            if active_opt.charging_stop
            else "—"
        )
        m4.metric("Parada de carga", stop_label)
    else:
        m1.metric("Tiempo total (min)", "-")
        m2.metric("Distancia (km)", "-")
        m3.metric("SoC llegada", "-")
        m4.metric("Parada de carga", "-")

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

    _live_map_panel(active_opt, reserve_pct)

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
