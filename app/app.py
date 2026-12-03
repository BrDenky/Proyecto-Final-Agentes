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


# ----------------------------------------------------------------------------- disposición
# Una sola pantalla sin scroll: barra superior + tres columnas (chat · mapa · panel).
# Las alturas dependen del alto de la ventana (100vh) y tienen un mínimo razonable.
LAYOUT_CSS = """
<style>
header[data-testid="stHeader"] { display: none; }
[data-testid="stMainBlockContainer"] {
  padding: .55rem 1rem .3rem !important;
  max-width: 100% !important;
}
[data-testid="stMainBlockContainer"] > div > [data-testid="stVerticalBlock"] { gap: .5rem; }

/* Barra superior: clara, sin adornos */
.st-key-navbar {
  background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px;
  padding: 5px 10px 5px 16px;
}
.st-key-navbar [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
.vr-brand { display: flex; align-items: baseline; gap: 10px; white-space: nowrap; overflow: hidden; }
.vr-name { font-weight: 700; font-size: 1.08rem; color: #0f172a; letter-spacing: .1px; }
.vr-name::before {
  content: ""; display: inline-block; width: 4px; height: 16px; border-radius: 2px;
  background: #1d4ed8; margin-right: 8px; vertical-align: -2px;
}
.vr-sub { font-size: .76rem; color: #64748b; padding-left: 10px; border-left: 1px solid #e2e8f0; }
.vr-pill {
  display: inline-block; margin-left: 8px; padding: 0 7px; border-radius: 4px;
  font-size: .66rem; line-height: 17px; background: #f1f5f9; color: #475569;
  border: 1px solid #e2e8f0; vertical-align: 2px; font-weight: 500;
}
.vr-pill.warn { background: #fffbeb; color: #92400e; border-color: #fcd34d; }
.vr-steps {
  display: flex; align-items: center; gap: 4px; list-style: none; margin: 0; padding: 0;
  justify-content: center; flex-wrap: nowrap;
}
.vr-steps li {
  display: flex; align-items: center; gap: 6px; white-space: nowrap;
  padding: 3px 6px; margin: 0; font-size: .78rem; color: #94a3b8;
}
.vr-steps li + li::before { content: ""; width: 18px; height: 1px; background: #cbd5e1; margin-right: 4px; }
.vr-steps li span {
  width: 19px; height: 19px; border-radius: 50%; border: 1px solid #cbd5e1; color: #94a3b8;
  display: flex; align-items: center; justify-content: center; font-size: .68rem; font-weight: 600;
}
.vr-steps li.done { color: #475569; }
.vr-steps li.done span { border-color: #94a3b8; color: #475569; }
.vr-steps li.now { color: #1d4ed8; font-weight: 600; }
.vr-steps li.now span { background: #1d4ed8; border-color: #1d4ed8; color: #fff; }
.st-key-navbar [data-testid="stSelectbox"] > div { min-height: 34px; }

/* Títulos de columna */
.vr-col-title { font-weight: 650; font-size: .95rem; color: #0f172a; margin: 2px 0 0; }
.vr-col-title small { font-weight: 400; color: #64748b; margin-left: 6px; }

/* Los bloques <style> no ocupan espacio en la página */
[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] > style:first-child) {
  display: none;
}

/* Chat y panel lateral: llenan el alto disponible y hacen scroll por dentro.
   Streamlit fija la altura (500/600 px) en el contenedor y en su envoltorio. */
div:has(> .st-key-chat_box), div:has(> [class*="st-key-panel_"]) {
  height: auto !important; flex: 0 0 auto !important;
}
.st-key-chat_box {
  flex: none !important;
  height: max(300px, calc(100vh - 222px)) !important;
  max-height: none !important;
}
[class*="st-key-panel_"] {
  flex: none !important;
  height: max(300px, calc(100vh - 150px)) !important;
  max-height: none !important;
  border: none !important; padding: 2px 4px 0 0 !important;
}

/* Mapa clásico (pydeck): mismo alto que el mapa animado */
.st-key-classic_wrap [data-testid="stDeckGlJsonChart"],
.st-key-classic_wrap [data-testid="stDeckGlJsonChart"] > div {
  height: max(320px, calc(100vh - 208px)) !important;
}

/* Indicadores del plan */
.vr-kpis { display: flex; gap: 8px; }
.vr-kpi {
  flex: 1 1 0; min-width: 0; padding: 6px 10px; border-radius: 10px;
  background: #f5f7fa; border: 1px solid #e5e9f0;
}
.vr-kpi span { display: block; font-size: .68rem; color: #64748b; text-transform: uppercase; letter-spacing: .3px; }
.vr-kpi b { display: block; font-size: 1.02rem; color: #0f172a; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.vr-kpis.proposed .vr-kpi { background: #fffbeb; border-color: #fde68a; }

/* Aviso de parada pendiente (bajo el mapa) */
.st-key-pending_bar {
  background: #fffbeb; border: 1px solid #fcd34d; border-radius: 10px; padding: 4px 6px 4px 12px;
}
.st-key-pending_bar.vr-bad, .vr-banner.bad { color: #b91c1c; }
.vr-banner { font-size: .82rem; color: #78350f; line-height: 1.3; }
.vr-banner b { color: #0f172a; }

/* Grupos del panel de eventos y estaciones */
/* Barra de simulación compacta (siete controles en una fila) */
.st-key-sim_bar [data-testid="stColumn"] { min-width: 0; }
.st-key-sim_bar button { padding-left: .45rem !important; padding-right: .45rem !important; gap: .3rem; }
.st-key-sim_bar [data-testid="stButtonGroup"] button { padding-left: .3rem !important; padding-right: .3rem !important; min-width: 0; }
.st-key-sim_bar [data-testid="stCheckbox"] label { gap: .35rem; }

/* Panel lateral oculto: la columna desaparece y el mapa se expande */
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .vr-side-closed) > [data-testid="stColumn"]:last-child {
  display: none !important;
}
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .vr-side-closed) > [data-testid="stColumn"]:nth-child(2) {
  /* columnas [1.0, 1.95, 0.95]: el mapa suma su ancho y el del panel (74.36 %) */
  flex: 1 1 calc(74.359% - 32px) !important; width: auto !important; max-width: none !important;
}

/* Pestañas del panel compactas para que quepan las cuatro */
[data-testid="stTabs"] [role="tablist"] { gap: .7rem !important; }
[data-testid="stTab"] p { font-size: .84rem; }

/* Botones de la barra superior: siempre claros sobre el fondo oscuro */


/* Pasos: sólo número salvo el actual cuando no hay espacio para todos */
@media (max-width: 1700px) {
  .vr-steps li:not(.now) { font-size: 0; gap: 0; }
}
/* Pantallas medianas: cifras más compactas */
@media (max-width: 1400px) {
  .vr-steps li + li::before { width: 10px; }
  .vr-sub { display: none; }
  .vr-kpi { padding: 5px 8px; }
  .vr-kpi b { font-size: .92rem; }
  .vr-kpi span { font-size: .6rem; }
}
.vr-group { font-size: .72rem; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: .4px; margin: 6px 0 -4px; }
.vr-hint { font-size: .8rem; color: #64748b; line-height: 1.35; }
.vr-st-head { font-size: .84rem; color: #0f172a; margin: 4px 0 -6px; }
.vr-st-head span { color: #64748b; font-size: .74rem; margin-left: 4px; }
</style>
"""
st.markdown(LAYOUT_CSS, unsafe_allow_html=True)

DETERMINISTIC = "Modo determinista (sin LLM)"
STATUS_ES = {
    "available": "🟢 Disponible",
    "busy": "🟠 Ocupada",
    "out_of_service": "🔴 Fuera de servicio",
}
STRATEGY_ES = {"min_time": ":material/schedule: Rápida", "max_soc": ":material/battery_charging_full: Más SoC"}
EXAMPLES = [
    ("Quitumbe → Bicentenario",
     "Quiero ir de Quitumbe a Bicentenario con 18% de batería y una reserva mínima del 15%."),
    ("¿Y con más batería al llegar?", "¿Y si quiero llegar con más batería?"),
    ("Incidencia: CEN-01 fuera de servicio",
     "Estoy en El Recreo con 17% de batería, la estación del Centro Histórico (CEN-01) está fuera de servicio."),
]


def _reset_all() -> None:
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


def _visible_sim() -> RouteSimulator | None:
    """Simulación que se dibuja: una propuesta nueva pendiente no muestra el viaje anterior."""
    sim_now = st.session_state.get("simulator")
    pending_now = st.session_state.get("pending_charge_plan")
    if pending_now is not None and pending_now[2] != "replan":
        return None
    return sim_now


# --- Estaciones: los widgets (panel derecho) guardan su valor en session_state; el entorno se
# actualiza aquí, antes de dibujar el mapa, para que todo el render use el mismo estado.
_env0: EnvState = st.session_state["env_state"]
if st.session_state.pop("_sync_stations_from_env", False):
    for _sid, _station in _env0.stations.items():
        st.session_state[f"st_status_{_sid}"] = _station.status
        st.session_state[f"st_wait_{_sid}"] = float(_station.est_wait_min)
_updated_env = _env0.clone()
for _sid, _station in _env0.stations.items():
    st.session_state.setdefault(f"st_status_{_sid}", _station.status)
    st.session_state.setdefault(f"st_wait_{_sid}", float(_station.est_wait_min))
    _updated_env = _updated_env.with_station_update(
        _sid,
        st.session_state[f"st_status_{_sid}"],
        est_wait_min=float(st.session_state[f"st_wait_{_sid}"]),
    )
st.session_state["env_state"] = _updated_env
st.session_state.setdefault("sim_speed", 2)
st.session_state.setdefault("model_choice", model_options[0])
if st.session_state["model_choice"] not in model_options:
    st.session_state["model_choice"] = model_options[0]


# ----------------------------------------------------------------------------- barra superior
def _stage() -> int:
    """Paso actual del flujo: 1 describir · 2 confirmar · 3 simular · 4 eventos."""
    sim_s: RouteSimulator | None = st.session_state.get("simulator")
    if st.session_state.get("pending_charge_plan"):
        return 2
    if sim_s is not None:
        return 4 if (sim_s.clock_min > 0 or sim_s.finished) else 3
    return 1


def _steps_html(stage: int) -> str:
    labels = ["Describe tu viaje", "Confirma la parada", "Simula el recorrido", "Prueba eventos"]
    items = []
    for i, label in enumerate(labels, start=1):
        cls = "now" if i == stage else ("done" if i < stage else "")
        mark = str(i)
        items.append(f'<li class="{cls}" title="{label}"><span>{mark}</span>{label}</li>')
    return f'<ol class="vr-steps">{"".join(items)}</ol>'


with st.container(key="navbar"):
    nb_brand, nb_steps, nb_model, nb_panel, nb_help, nb_reset = st.columns(
        [2.15, 2.75, 1.35, 1.0, 0.85, 0.95], vertical_alignment="center", gap="small"
    )
    with nb_model:
        selected_model = st.selectbox(
            "Modelo LLM", model_options, key="model_choice", label_visibility="collapsed",
            help="Modelo de Ollama que usa el agente. El modo determinista no llama al LLM.",
        )
    agent = _get_agent(selected_model)
    if selected_model == DETERMINISTIC:
        pill = '<span class="vr-pill" title="Sin llamadas al LLM">sin LLM</span>'
    elif agent.llm.model_fallback_warning:
        pill = (f'<span class="vr-pill warn" title="{html.escape(agent.llm.model_fallback_warning)}">'
                "modelo alternativo</span>")
    else:
        pill = f'<span class="vr-pill" title="Prompt {PROMPT_VERSION}">{html.escape(agent.llm.model)}</span>'
    nb_brand.markdown(
        f'<div class="vr-brand"><span class="vr-name">VoltRoute</span>'
        f'<span class="vr-sub">Rutas eléctricas · Quito</span>{pill}</div>',
        unsafe_allow_html=True,
    )
    nb_steps.markdown(_steps_html(_stage()), unsafe_allow_html=True)
    side_open = bool(st.session_state.get("side_open", True))
    nb_panel.button(
        "Ocultar panel" if side_open else "Mostrar panel",
        icon=":material/right_panel_close:" if side_open else ":material/right_panel_open:",
        width="stretch", key="toggle_side",
        on_click=lambda: st.session_state.update(side_open=not st.session_state.get("side_open", True)),
        help="Muestra u oculta el panel de eventos, estaciones, análisis y trazas. "
             "Oculto, el mapa ocupa ese espacio.",
    )
    with nb_help.popover("Ayuda", icon=":material/help:", width="stretch"):
        st.markdown(
            "**Cómo usar VoltRoute**\n\n"
            "1. **Describe tu viaje** en el chat: origen, destino, batería y reserva "
            "(o elige un ejemplo).\n"
            "2. Si hace falta cargar, **confirma la parada** en el aviso amarillo bajo el mapa.\n"
            "3. Pulsa **▶ Simular** bajo el mapa: el vehículo recorre la ruta. Ajusta la "
            "velocidad, **Seguir** (cámara sobre el auto) o **Clásico** (mapa estático).\n"
            "4. En **Eventos** (panel derecho) provoca caídas de estaciones, tráfico o pérdida "
            "de batería: el agente replanifica solo.\n\n"
            "**Estaciones** cambia estado y espera a mano · **Análisis** muestra el perfil de "
            "altitud/SoC y la comparación de rutas · **Trazas** el detalle del agente."
        )
    if nb_reset.button("Nuevo chat", icon=":material/restart_alt:", width="stretch",
                       help="Borra el chat, la simulación y restablece las estaciones."):
        _reset_all()
        st.rerun()


# ----------------------------------------------------------------------------- datos comunes
last_state = st.session_state.get("last_state")
active_opt = _active_option(last_state)
trip_obj: Trip | None = last_state.get("trip") if last_state else None
reserve_pct = float(trip_obj.reserve_pct) if trip_obj and trip_obj.reserve_pct is not None else 15.0
animating = bool(st.session_state.get("sim_animating"))


@st.fragment(run_every=1 if animating else None)
def _live_map_panel(active_opt: PlanOption | None, reserve_pct: float) -> None:
    """Mapa. Con la simulación en marcha sólo este bloque se vuelve a ejecutar cada segundo."""
    sim_now: RouteSimulator | None = st.session_state.get("simulator")
    if (st.session_state.get("sim_animating") and st.session_state.get("pending_charge_plan") is None
            and sim_now is not None and not sim_now.finished):
        res = sim_now.step(float(st.session_state.get("sim_speed") or 2))
        _handle_sim_step(res, agent)
        if res.plan_invalidated or res.finished:
            if res.finished:
                st.session_state["sim_animating"] = False
            st.rerun()  # chat, controles e indicadores también cambian: rerun completo

    sim_for_map = _visible_sim()
    if st.session_state.get("map_classic"):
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
        with st.container(key="classic_wrap"):
            st.pydeck_chart(deck, width="stretch", height=520, key="route_map_classic")
    else:
        payload = build_map_payload(
            graph,
            st.session_state["env_state"],
            active_opt,
            sim_for_map,
            reserve_pct=reserve_pct,
            tick=st.session_state.get("map_tick", 0),
            follow_vehicle=bool(st.session_state.get("map_follow") and sim_for_map is not None),
        )
        route_map(payload, key="route_map", height="fill")


@st.fragment(run_every=1 if animating else None)
def _live_profile(active_opt: PlanOption | None, reserve_pct: float) -> None:
    """Perfil de altitud y SoC; se refresca junto con la simulación."""
    sim_for_map = _visible_sim()
    sim_dist = sim_soc = None
    if sim_for_map is not None:
        sim_dist = _sim_covered_distance(sim_for_map)
        sim_soc = sim_for_map.current_soc_pct
    fig = build_elevation_soc_chart(
        graph=graph,
        plan_option=active_opt,
        reserve_pct=reserve_pct,
        sim_distance_km=sim_dist,
        sim_soc_pct=sim_soc,
    )
    # Columna estrecha: título fuera del gráfico y leyenda horizontal debajo.
    fig.update_layout(
        height=380, title=None, margin=dict(l=6, r=6, t=10, b=6),
        legend=dict(orientation="h", yanchor="top", y=-0.22, x=0, font=dict(size=10)),
    )
    st.markdown('<div class="vr-group">Perfil de altitud y batería</div>', unsafe_allow_html=True)
    st.plotly_chart(fig, width="stretch", key="elevation_soc_chart",
                    config={"displayModeBar": False})


def _kpis_html(opt: PlanOption | None, proposed: bool) -> str:
    if opt is not None:
        values = [
            ("Tiempo", f"{opt.total_time_min:.0f} min"),
            ("Distancia", f"{opt.total_distance_km:.1f} km"),
            ("SoC final", f"{opt.arrival_soc_pct:.0f} %"),
            ("Parada", opt.charging_stop.station_id if opt.charging_stop else "Sin parada"),
        ]
    else:
        values = [("Tiempo", "—"), ("Distancia", "—"), ("SoC final", "—"), ("Parada", "—")]
    cells = "".join(f'<div class="vr-kpi"><span>{k}</span><b>{v}</b></div>' for k, v in values)
    cls = "vr-kpis proposed" if proposed else "vr-kpis"
    title = ' title="Plan propuesto: confirma la parada bajo el mapa"' if proposed else ""
    return f'<div class="{cls}"{title}>{cells}</div>'


col_chat, col_map, col_side = st.columns([1.0, 1.95, 0.95], gap="medium")

# ----------------------------------------------------------------------------- chat
with col_chat:
    h1, h2 = st.columns([1, 0.85], vertical_alignment="center")
    h1.markdown('<div class="vr-col-title">Asistente de ruta</div>', unsafe_allow_html=True)
    with h2.popover("Ejemplos", icon=":material/lightbulb:", width="stretch"):
        for label, text in EXAMPLES:
            st.button(label, width="stretch", on_click=_queue_user_message, args=(text,),
                      key=f"ex_pop_{label}")

    chat_box = st.container(height=500, key="chat_box", autoscroll=True)
    with chat_box:
        if not st.session_state["chat_history"]:
            st.markdown(
                '<div class="vr-hint">Cuéntame tu viaje: <b>origen</b>, <b>destino</b>, '
                "<b>batería actual</b> y <b>reserva mínima</b>. Calculo la mejor ruta y, si "
                "hace falta, dónde cargar. Prueba con un ejemplo:</div>",
                unsafe_allow_html=True,
            )
            for label, text in EXAMPLES:
                st.button(label, width="stretch", on_click=_queue_user_message, args=(text,),
                          key=f"ex_empty_{label}", icon=":material/chat:")
        for msg in st.session_state["chat_history"]:
            with st.chat_message(msg["role"], avatar=_AVATARS.get(msg["role"])):
                st.markdown(msg["content"])
                st.markdown(_message_footer(msg), unsafe_allow_html=True)

        # El mensaje del usuario ya se ve; mientras el agente piensa se muestra "analizando…".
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

# ----------------------------------------------------------------------------- mapa
with col_map:
    pending = st.session_state["pending_charge_plan"]
    k1, k2 = st.columns([2.45, 1.55], vertical_alignment="center", gap="small")
    k1.markdown(_kpis_html(active_opt, proposed=bool(pending)), unsafe_allow_html=True)
    if last_state and last_state.get("result_time") and last_state.get("result_soc"):
        k2.segmented_control(
            "Ruta mostrada", ["min_time", "max_soc"], format_func=STRATEGY_ES.get,
            key="view_strategy", required=True, label_visibility="collapsed", width="stretch",
            help="El agente calcula dos rutas en paralelo: la más rápida y la que llega con más batería.",
        )

    _live_map_panel(active_opt, reserve_pct)

    sim: RouteSimulator | None = st.session_state.get("simulator")
    if pending:
        option, pending_trip, pending_intent = pending
        stop = option.charging_stop
        station = st.session_state["env_state"].stations.get(stop.station_id)
        available = station is not None and station.status != "out_of_service"
        with st.container(key="pending_bar"):
            pb1, pb2, pb3 = st.columns([3.2, 1.2, 1.0], vertical_alignment="center", gap="small")
            name = html.escape(station.name) if station else stop.station_id
            if available:
                pb1.markdown(
                    f'<div class="vr-banner" title="{name}"><b>Parada propuesta: {stop.station_id}</b> · '
                    f"{stop.soc_arrival_pct:.0f}% → {stop.soc_departure_pct:.0f}% · "
                    f"{stop.total_stop_min:.0f} min</div>",
                    unsafe_allow_html=True,
                )
            else:
                pb1.markdown(
                    f'<div class="vr-banner bad"><b>{stop.station_id}</b> fuera de servicio: '
                    "pide otro plan en el chat.</div>",
                    unsafe_allow_html=True,
                )
            if pb2.button("Confirmar", type="primary", icon=":material/check:", width="stretch",
                          disabled=not available, key="confirm_stop"):
                _activate_plan(option, pending_trip, pending_intent)
                st.rerun()
            if pb3.button("Rechazar", width="stretch", key="reject_stop"):
                st.session_state["pending_charge_plan"] = None
                st.session_state["simulator"] = None
                st.session_state["sim_step_result"] = None
                st.rerun()
    else:
        has_sim = sim is not None
        done = bool(sim is not None and sim.finished)
        sim_bar = st.container(key="sim_bar")
        c = sim_bar.columns([1.2, 0.88, 0.95, 0.42, 1.1, 1.05, 1.1], vertical_alignment="center", gap="small")
        if done:
            play_label, play_icon = "Llegó", ":material/flag:"
        elif animating:
            play_label, play_icon = "Pausar", ":material/pause:"
        else:
            play_label, play_icon = "Simular", ":material/play_arrow:"
        if c[0].button(
            play_label, icon=play_icon, type="primary", width="stretch",
            disabled=not has_sim or done, key="sim_play",
            help="Inicia o pausa el recorrido animado (avanza solo cada segundo)."
            if has_sim else "Primero planifica un viaje en el chat.",
        ):
            st.session_state["sim_animating"] = not animating
            st.rerun()
        if c[1].button("+5 min", width="stretch", disabled=not has_sim or done, key="sim_p5",
                       help="Avanza la simulación 5 minutos."):
            _handle_sim_step(sim.step(5.0), agent)
            st.rerun()
        if c[2].button("+10 min", width="stretch", disabled=not has_sim or done, key="sim_p10",
                       help="Avanza la simulación 10 minutos."):
            _handle_sim_step(sim.step(10.0), agent)
            st.rerun()
        if c[3].button("", icon=":material/replay:", width="stretch", disabled=not has_sim,
                       key="sim_restart", help="Reinicia la simulación desde el origen."):
            opt = _active_option(last_state)
            trip = last_state.get("trip") if last_state else None
            if opt and trip:
                st.session_state["simulator"] = RouteSimulator(
                    graph=graph, trip=trip, plan=opt, env=st.session_state["env_state"]
                )
                st.session_state["sim_step_result"] = None
                st.session_state["sim_animating"] = False
                _bump_map_tick()
                st.rerun()
        c[4].segmented_control(
            "Velocidad", [1, 2, 5], format_func=lambda v: f"{v}×", key="sim_speed",
            required=True, label_visibility="collapsed", width="stretch",
            help="Velocidad: minutos simulados por cada segundo real.",
        )
        # Sin ícono de ayuda (le quita espacio a la etiqueta); se explica en "Ayuda".
        c[5].toggle("Seguir", key="map_follow")
        c[6].toggle("Clásico", key="map_classic")

# ----------------------------------------------------------------------------- panel lateral
with col_side:
    if not side_open:
        # Marca para el CSS: oculta esta columna y deja que el mapa ocupe su lugar. La columna
        # sigue existiendo, así el mapa no se vuelve a montar al abrir o cerrar el panel.
        st.markdown('<span class="vr-side-closed"></span>', unsafe_allow_html=True)
    else:
        tab_ev, tab_st, tab_an, tab_tr = st.tabs(
            [":material/bolt: Eventos", ":material/ev_station: Estaciones",
             ":material/monitoring: Análisis", ":material/receipt_long: Trazas"]
        )

        with tab_ev, st.container(height=600, key="panel_events", border=False):
            sim = st.session_state.get("simulator")
            st.markdown(
                '<div class="vr-hint">Provoca imprevistos. Si afectan al viaje en curso, el agente '
                + ("<b>replanifica automáticamente</b>." if sim is not None
                   else "replanifica en cuanto haya una simulación activa.")
                + "</div>",
                unsafe_allow_html=True,
            )

            def _station_event(sid: str, status: str, wait: float | None = None) -> None:
                env_now: EnvState = st.session_state["env_state"]
                st.session_state["env_state"] = (
                    env_now.with_station_update(sid, status, est_wait_min=wait)
                    if wait is not None else env_now.with_station_update(sid, status)
                )
                st.session_state["_sync_stations_from_env"] = True
                if sim is not None:
                    event_type = "station_outage" if status == "out_of_service" else "station_busy"
                    ev = SimEvent(event_type=event_type, station_id=sid, wait_min=wait) if wait is not None \
                        else SimEvent(event_type=event_type, station_id=sid)
                    _handle_sim_step(sim.apply_event(ev), agent)
                st.rerun()

            st.markdown('<div class="vr-group">Estaciones de carga</div>', unsafe_allow_html=True)
            if st.button("Caída de CAR-01 · La Carolina", icon=":material/power_off:", width="stretch",
                         key="ev_car01", help="Deja la estación CAR-01 fuera de servicio."):
                _station_event("CAR-01", "out_of_service")
            if st.button("Caída de CEN-01 · Centro Histórico", icon=":material/power_off:", width="stretch",
                         key="ev_cen01", help="Deja la estación CEN-01 fuera de servicio."):
                _station_event("CEN-01", "out_of_service")
            if st.button("Cola en CEN-01 · +25 min de espera", icon=":material/hourglass_top:",
                         width="stretch", key="ev_cen01_wait",
                         help="Marca CEN-01 como ocupada con 25 minutos de espera."):
                _station_event("CEN-01", "busy", 25.0)

            st.markdown('<div class="vr-group">Vías</div>', unsafe_allow_html=True)
            if st.button("Tráfico Centro – El Ejido · +15 min", icon=":material/traffic:", width="stretch",
                         key="ev_traffic", help="Añade 15 minutos al tramo Centro – El Ejido (en naranja en el mapa)."):
                road = ("centro", "ejido")
                if sim is None:
                    st.session_state["env_state"] = st.session_state["env_state"].with_traffic_delay(*road, 15.0)
                else:
                    _handle_sim_step(sim.apply_event(SimEvent(event_type="road_delay", road=road, wait_min=15.0)), agent)
                st.rerun()

            st.markdown('<div class="vr-group">Vehículo</div>', unsafe_allow_html=True)
            if st.button("Caída de batería · −15 %", icon=":material/battery_alert:", width="stretch",
                         key="ev_soc", disabled=sim is None or sim.finished,
                         help="Resta 15 puntos de SoC al vehículo." if sim is not None
                         else "Requiere una simulación activa."):
                _handle_sim_step(sim.apply_event(SimEvent(event_type="soc_drop", soc_drop_pct=15.0)), agent)
                st.rerun()

            result: StepResult | None = st.session_state.get("sim_step_result")
            if result is not None and result.plan_invalidated and result.invalidation_reason:
                st.warning(f"Último evento: {result.invalidation_reason}")

        with tab_st, st.container(height=600, key="panel_stations", border=False):
            st.markdown(
                '<div class="vr-hint">Cambia el estado o la espera de cada estación; el siguiente '
                "plan del agente lo tendrá en cuenta.</div>",
                unsafe_allow_html=True,
            )
            hs1, hs2 = st.columns([1.55, 1], gap="small")
            hs1.markdown('<div class="vr-group">Estado</div>', unsafe_allow_html=True)
            hs2.markdown('<div class="vr-group">Espera (min)</div>', unsafe_allow_html=True)
            env_view: EnvState = st.session_state["env_state"]
            for sid, station in env_view.stations.items():
                city_name = nodes[station.node_id].name if station.node_id in nodes else station.node_id
                st.markdown(
                    f'<div class="vr-st-head"><b>{sid}</b> · {html.escape(city_name)}'
                    f"<span>{station.connector} · {station.power_kw:.0f} kW</span></div>",
                    unsafe_allow_html=True,
                )
                s1, s2 = st.columns([1.55, 1], vertical_alignment="bottom", gap="small")
                s1.selectbox(
                    f"Estado de {sid}", list(STATUS_ES), key=f"st_status_{sid}",
                    format_func=STATUS_ES.get, label_visibility="collapsed",
                )
                s2.number_input(
                    f"Espera en {sid} (min)", min_value=0.0, max_value=180.0, step=5.0,
                    key=f"st_wait_{sid}", label_visibility="collapsed", format="%.0f",
                    help="Minutos de espera estimados en la estación.",
                )

        with tab_an, st.container(height=600, key="panel_analysis", border=False):
            _live_profile(active_opt, reserve_pct)
            if last_state and (last_state.get("result_time") or last_state.get("result_soc")):
                df_cmp = build_comparison_dataframe(
                    last_state.get("result_time"),
                    last_state.get("result_soc"),
                    nodes,
                )
                if not df_cmp.empty:
                    st.markdown('<div class="vr-group">Comparación de rutas paralelas</div>',
                                unsafe_allow_html=True)
                    st.dataframe(df_cmp, width="stretch", hide_index=True)

        with tab_tr, st.container(height=600, key="panel_traces", border=False):
            if not last_state:
                st.markdown('<div class="vr-hint">Aquí verás qué hizo el agente en cada turno: '
                            "intención, datos extraídos, modelo, latencia y nodos ejecutados.</div>",
                            unsafe_allow_html=True)
            else:
                llm_sum = _extract_llm_summary(last_state.get("trace"))
                if llm_sum.get("used_fallback"):
                    st.warning(
                        f"Este turno usó fallback ({llm_sum.get('extract_method')} / "
                        f"{llm_sum.get('explain_method')}). "
                        f"Motivo: {llm_sum.get('error') or llm_sum.get('model_fallback_warning')}"
                    )
                st.json(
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
                st.markdown('<div class="vr-group">Traza completa</div>', unsafe_allow_html=True)
                st.json(last_state.get("trace") or [], expanded=False)
