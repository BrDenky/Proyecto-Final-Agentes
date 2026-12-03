"""Integración con Ollama, salida estructurada, reintento y fallback determinista."""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from typing import Any, Literal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, Field, field_validator

from agent.prompts import PROMPT_VERSION, build_comparison_prompt, build_explanation_prompt, build_extraction_prompt
from core.corridor import load_nodes, normalize_node_name, strip_accents
from core.models import Node, PlanResult, Trip

logger = logging.getLogger(__name__)

_THINKING_MODEL_PREFIXES = ("gemma4", "qwen3", "deepseek-r1", "qwq")


class StationEventExtract(BaseModel):
    """Cambio de estado de una estación mencionado por el usuario."""

    station_id: str | None = Field(default=None, description="ID como CEN-01 o CAR-01 si se menciona.")
    node_name: str | None = Field(default=None, description="Ciudad de la estación si se menciona.")
    status: Literal["available", "out_of_service", "busy"] = "out_of_service"
    wait_min: float | None = Field(default=None, description="Minutos de espera si está ocupada.")


class ExtractedRequest(BaseModel):
    """Esquema Pydantic para extracción de intención y parámetros de viaje."""

    intent: Literal["plan", "compare", "replan", "clarify"] = "plan"
    origin: str | None = None
    destination: str | None = None
    current_node: str | None = None
    soc_pct: float | None = None
    reserve_pct: float | None = None
    station_events: list[StationEventExtract] = Field(default_factory=list)
    ambiguous_fields: list[Literal["origin", "destination", "soc_pct", "reserve_pct"]] = Field(default_factory=list)

    @field_validator("soc_pct", "reserve_pct")
    @classmethod
    def valid_percentage(cls, value: float | None) -> float | None:
        return value if value is None or 0 <= value <= 100 else None


def list_installed_ollama_models(
    base_url: str = "http://localhost:11434",
    timeout_s: float = 3.0,
    exclude_embeddings: bool = True,
) -> list[str]:
    """Consulta ``/api/tags`` en Ollama y devuelve los nombres de modelos instalados."""
    url = base_url.rstrip("/") + "/api/tags"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = [m["name"] for m in payload.get("models", []) if "name" in m]
        if exclude_embeddings:
            models = [m for m in models if "embed" not in m.lower()]
        return models
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return []


def is_thinking_model(model_name: str) -> bool:
    """Indica si el modelo pertenece a una familia con soporte nativo de thinking."""
    lowered = model_name.lower()
    return any(lowered.startswith(prefix) for prefix in _THINKING_MODEL_PREFIXES)


def resolve_model_info(
    config: dict[str, Any],
    preferred_model: str | None = None,
) -> dict[str, Any]:
    """Resuelve el modelo Ollama a usar sin cambios silenciosos y reporta advertencias."""
    llm_cfg = config.get("llm", {})
    base_url = llm_cfg.get("base_url", "http://localhost:11434")
    requested = preferred_model or llm_cfg.get("model", "gemma4:e4b")
    installed = list_installed_ollama_models(base_url=base_url, exclude_embeddings=True)

    selected = requested
    model_fallback = False
    warning: str | None = None
    is_installed = (requested in installed) if installed else None

    if installed and requested not in installed:
        if llm_cfg.get("auto_fallback_installed", False):
            for candidate in llm_cfg.get("fallback_models", []):
                if candidate in installed:
                    selected = candidate
                    model_fallback = True
                    warning = (
                        f"Modelo solicitado '{requested}' no está instalado en Ollama; "
                        f"usando respaldo '{candidate}'."
                    )
                    logger.warning(warning)
                    break
            if not model_fallback:
                warning = (
                    f"Modelo '{requested}' no está instalado en Ollama. "
                    f"Ejecuta: ollama pull {requested}"
                )
                logger.warning(warning)
        else:
            warning = (
                f"Modelo '{requested}' no está instalado en Ollama (auto_fallback_installed=false). "
                f"Ejecuta: ollama pull {requested}"
            )
            logger.warning(warning)
    elif not installed:
        warning = f"No se pudo contactar Ollama en {base_url}; si falla, se aplicará fallback explícito."
        logger.warning(warning)

    reasoning_cfg = llm_cfg.get("reasoning", False)
    reasoning_flag: bool | None = reasoning_cfg if is_thinking_model(selected) else None
    return {
        "requested_model": requested,
        "model": selected,
        "reasoning": reasoning_flag,
        "installed": installed,
        "is_installed": is_installed,
        "model_fallback": model_fallback,
        "warning": warning,
    }


def resolve_model_name(
    config: dict[str, Any],
    preferred_model: str | None = None,
) -> tuple[str, bool | None]:
    """Compatibilidad: devuelve ``(model_name, reasoning_flag)`` desde ``resolve_model_info``."""
    info = resolve_model_info(config, preferred_model=preferred_model)
    return info["model"], info["reasoning"]


def _strip_think_and_fences(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def _as_extracted_request(value: Any) -> ExtractedRequest:
    """Último paso de la cadena: garantiza un ExtractedRequest validado."""
    if isinstance(value, ExtractedRequest):
        return value
    if isinstance(value, dict):
        return ExtractedRequest(**value)
    raise ValueError(f"Salida inesperada: {type(value)}")


def _require_text(text: str) -> str:
    if not text:
        raise ValueError("Respuesta vacía del LLM en explain.")
    return text


def _verbal_percentages(text_norm: str) -> str:
    replacements = [
        (r"\btres cuartos\b", "75%"),
        (r"\bun cuarto\b", "25%"),
        (r"\bla mitad\b", "50%"),
        (r"\bmitad de bateria\b", "50% de bateria"),
        (r"\bun tercio\b", "33%"),
        (r"\b(?:al\s+)?cien(?:\s+por\s+ciento)?\b|\bllena\b", "100%"),
    ]
    out = text_norm
    for pat, rep in replacements:
        out = re.sub(pat, rep, out)
    return out


def _extract_city_candidate(fragment: str, nodes: dict[str, Node]) -> str | None:
    """Busca un nombre de ciudad (incluso con typos) dentro de un fragmento."""
    words = re.findall(r"[a-z]+", fragment)
    if not words:
        return None
    # Probar n-gramas cortos de 3, 2, 1 palabras
    for n in (3, 2, 1):
        for i in range(len(words) - n + 1):
            cand = " ".join(words[i : i + n])
            if cand in {"de", "a", "hacia", "para", "en", "por", "con", "hasta", "desde"}:
                continue
            nid = normalize_node_name(cand, nodes=nodes)
            if nid:
                return nid
    return None


def extract_regex_fallback(
    text: str,
    known_nodes: dict[str, Node] | None = None,
) -> ExtractedRequest:
    """Extractor determinista basado en expresiones regulares y normalización."""
    nodes = known_nodes or load_nodes()
    norm = _verbal_percentages(strip_accents(text).lower())

    # 1. Eventos de estación
    station_events: list[StationEventExtract] = []
    station_ids = re.findall(r"\b([a-z]{3}-\d{2})\b", norm)
    outage_kw = bool(
        re.search(
            r"fuera de servicio|caid[ao]|no funciona|danad[ao]|inoperativ[ao]|sin servicio|cerrad[ao]",
            norm,
        )
    )
    busy_kw = bool(re.search(r"ocupad[ao]|congestion|cola|espera|llena de autos", norm))
    avail_kw = bool(re.search(r"disponible|operativa|restablecida", norm))

    wait_match = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:min|minutos)\s*(?:de\s*espera)?", norm)
    wait_min = float(wait_match.group(1).replace(",", ".")) if wait_match else None

    if outage_kw or busy_kw or avail_kw:
        ev_status: Literal["available", "out_of_service", "busy"] = (
            "out_of_service" if outage_kw else ("busy" if busy_kw else "available")
        )
        if station_ids:
            for sid in dict.fromkeys(s.upper() for s in station_ids):
                station_events.append(
                    StationEventExtract(
                        station_id=sid,
                        node_name=None,
                        status=ev_status,
                        wait_min=wait_min if ev_status == "busy" else None,
                    )
                )
        else:
            st_city_match = re.search(
                r"(?:estacion|cargador|electrolinera|punto)\s+(?:de\s+)?([a-z]+(?:\s+[a-z]+){0,2})",
                norm,
            )
            if st_city_match:
                cand = _extract_city_candidate(st_city_match.group(1), nodes)
                if cand:
                    station_events.append(
                        StationEventExtract(
                            station_id=None,
                            node_name=cand,
                            status=ev_status,
                            wait_min=wait_min if ev_status == "busy" else None,
                        )
                    )

    # 2. Porcentajes (batería actual vs reserva)
    soc_pct: float | None = None
    reserve_pct: float | None = None

    reserve_patterns = [
        r"(?:reserva(?:\s+minima)?(?:\s+del?)?|reservar|llegar\s+con(?:\s+al\s+menos)?|al\s+menos|minimo|como\s+minimo)\s*(?:de(?:l)?\s*)?(\d+(?:[.,]\d+)?)\s*%",
        r"(\d+(?:[.,]\d+)?)\s*%\s*(?:de\s*)?reserva",
    ]
    for pat in reserve_patterns:
        m = re.search(pat, norm)
        if m:
            reserve_pct = float(m.group(1).replace(",", "."))
            break

    # Eliminar los tramos ya identificados como reserva para no confundir el SoC
    norm_no_reserve = norm
    for pat in reserve_patterns:
        norm_no_reserve = re.sub(pat, " ", norm_no_reserve)

    soc_patterns = [
        r"(?:tengo|con|bateria(?:\s+actual)?(?:\s+al|\s+de)?|soc(?:\s+de)?|carga(?:\s+de)?|estoy[^\d%]*con)\s*(\d+(?:[.,]\d+)?)\s*%",
        r"(\d+(?:[.,]\d+)?)\s*%(?:\s*de\s*(?:bateria|carga|soc))?",
    ]
    for pat in soc_patterns:
        m = re.search(pat, norm_no_reserve)
        if m:
            soc_pct = float(m.group(1).replace(",", "."))
            break

    # 3. Ciudades: current_node, origin, destination
    current_node: str | None = None
    origin: str | None = None
    destination: str | None = None

    loc_match = re.search(
        r"(?:estoy\s+en|voy\s+por|me\s+encuentro\s+en|ubicado\s+en|llegue\s+a)\s+([a-z\s]{3,25}?)(?=\s+(?:con|y|,|\d|%)|$)",
        norm,
    )
    if loc_match:
        current_node = _extract_city_candidate(loc_match.group(1), nodes)

    route_match = re.search(
        r"\b(?:desde|salgo\s+de|de)\s+([a-z]+(?:\s+[a-z]+){0,2}?)\s+(?:a|hasta|hacia|para)\s+([a-z]+(?:\s+[a-z]+){0,2})",
        norm,
    )
    if route_match:
        origin = _extract_city_candidate(route_match.group(1), nodes)
        destination = _extract_city_candidate(route_match.group(2), nodes)
    else:
        dest_match = re.search(r"(?:ir\s+a|viajar\s+a|hacia|destino(?:\s+a)?|para)\s+([a-z]+(?:\s+[a-z]+){0,2})", norm)
        if dest_match:
            destination = _extract_city_candidate(dest_match.group(1), nodes)
        orig_match = re.search(r"(?:salgo\s+de|desde)\s+([a-z]+(?:\s+[a-z]+){0,2})", norm)
        if orig_match:
            origin = _extract_city_candidate(orig_match.group(1), nodes)

    # 4. Intención
    compare_kw = bool(
        re.search(
            r"compara|comparar|mas\s+bateria|mayor\s+(?:soc|bateria)|menor\s+tiempo|versus|\bvs\b|ambas\s+opciones",
            norm,
        )
    )
    replan_kw = bool(
        re.search(r"replan|caida\s+de\s+bateria|bateria\s+cayo|estoy\s+en|voy\s+por", norm)
        or station_events
    )

    if replan_kw:
        intent: Literal["plan", "compare", "replan", "clarify"] = "replan"
    elif compare_kw:
        intent = "compare"
    else:
        intent = "plan"

    ambiguous = []
    for field, pattern in (
        ("origin", r"\b(?:salgo|saldr[eia]|saldre|parto|origen)\s+(?:sera\s+|es\s+)?(?:de\s+)?([a-z]+(?:\s+[a-z]+){0,2}?)\s+o\s+([a-z]+(?:\s+[a-z]+){0,2})\b"),
        ("destination", r"\b(?:destino\s+es|ir\s+a|viajar\s+a)\s+([a-z]+(?:\s+[a-z]+){0,2}?)\s+o\s+([a-z]+(?:\s+[a-z]+){0,2})\b"),
    ):
        alternative = re.search(pattern, norm)
        if alternative:
            left, right = (_extract_city_candidate(city, nodes) for city in alternative.groups())
            if left and right and left != right:
                ambiguous.append(field)

    return ExtractedRequest(
        intent=intent,
        origin=origin,
        destination=destination,
        current_node=current_node,
        soc_pct=soc_pct,
        reserve_pct=reserve_pct,
        station_events=station_events,
        ambiguous_fields=ambiguous,
    )


def _format_option_summary(
    result: PlanResult | None,
    nodes: dict[str, Node],
) -> dict[str, Any]:
    if result is None:
        return {"feasible": False, "reason": "Sin resultado."}
    if not result.feasible or result.option is None:
        return {
            "feasible": False,
            "strategy": result.strategy,
            "reason": result.reason,
        }
    opt = result.option
    route_names = [nodes[nid].name if nid in nodes else nid for nid in opt.route]
    stop_payload: dict[str, Any] | None = None
    if opt.charging_stop is not None:
        st = opt.charging_stop
        stop_payload = {
            "station_id": st.station_id,
            "station_name": st.station_name,
            "city": nodes[st.node_id].name if st.node_id in nodes else st.node_id,
            "connector": st.connector,
            "power_kw": round(st.power_kw, 1),
            "soc_arrival_at_station_pct": round(st.soc_arrival_pct, 1),
            "soc_departure_pct": round(st.soc_departure_pct, 1),
            "charge_time_min": round(st.charge_time_min, 1),
            "wait_time_min": round(st.wait_time_min, 1),
            "total_stop_min": round(st.total_stop_min, 1),
        }
    return {
        "feasible": True,
        "strategy": result.strategy,
        "route": route_names,
        "total_distance_km": round(opt.total_distance_km, 1),
        "drive_time_min": round(opt.drive_time_min, 1),
        "charge_time_min": round(opt.charge_time_min, 1),
        "wait_time_min": round(opt.wait_time_min, 1),
        "total_time_min": round(opt.total_time_min, 1),
        "total_energy_kwh": round(opt.total_energy_kwh, 1),
        "destination_arrival_soc_pct": round(opt.arrival_soc_pct, 1),
        "min_soc_pct": round(opt.min_soc_pct, 1),
        "charging_stop": stop_payload,
    }


def _describe_single_result(label: str, payload: dict[str, Any]) -> str:
    if not payload.get("feasible"):
        return f"{label}: Ruta no factible. Motivo: {payload.get('reason')}"
    ruta = " → ".join(payload["route"])
    stop = payload.get("charging_stop")
    if stop:
        wait_txt = (
            f" (incluye {stop['wait_time_min']:.1f} min de espera y {stop['charge_time_min']:.1f} min de carga)"
            if stop["wait_time_min"] > 0
            else f" ({stop['charge_time_min']:.1f} min de carga)"
        )
        stop_txt = (
            f"Parada de carga en {stop['station_id']} ({stop['city']}, {stop['power_kw']:.0f} kW {stop['connector']}): "
            f"llega con {stop['soc_arrival_at_station_pct']:.1f}% y sale con {stop['soc_departure_pct']:.1f}%{wait_txt}."
        )
    else:
        stop_txt = "Sin paradas de carga."
    return (
        f"{label}: {ruta} ({payload['total_distance_km']:.1f} km, "
        f"tiempo total {payload['total_time_min']:.1f} min, "
        f"energía {payload['total_energy_kwh']:.1f} kWh, "
        f"batería al llegar {payload['destination_arrival_soc_pct']:.1f}%). {stop_txt}"
    )


def _comparison_deltas(time: PlanResult | None, charge: PlanResult | None) -> dict[str, float]:
    if not time or not time.option or not charge or not charge.option:
        return {}
    return {
        "extra_time_min": round(charge.option.total_time_min - time.option.total_time_min, 1),
        "extra_arrival_soc_points": round(charge.option.arrival_soc_pct - time.option.arrival_soc_pct, 1),
    }


def _complete_trade_off(text: str, deltas: dict[str, float]) -> str:
    if not deltas or not any(deltas.values()):
        return text
    time = deltas["extra_time_min"]
    charge = deltas["extra_arrival_soc_points"]
    normalized = text.casefold().replace(",", ".")
    time_number = re.escape(f"{time:g}")
    charge_number = re.escape(f"{charge:g}")
    time_mentioned = re.search(rf"(?<![\d.]){time_number}(?:\.0)?\s+min", normalized)
    charge_mentioned = re.search(rf"(?<![\d.]){charge_number}(?:\.0)?\s+puntos porcentuales", normalized)
    if time_mentioned and charge_mentioned:
        return text
    return f"{text}\n\nElegir la opción de mayor batería suma {time:.1f} min y {charge:.1f} puntos porcentuales al llegar."


def template_explanation(
    intent: str | None,
    trip: Trip | None,
    result_time: PlanResult | None,
    result_soc: PlanResult | None,
    selected: PlanResult | None,
    nodes: dict[str, Node] | None = None,
) -> str:
    """Genera una respuesta determinista en español fiel a los números calculados."""
    node_map = nodes or load_nodes()
    if intent == "compare":
        p_time = _format_option_summary(result_time, node_map)
        p_soc = _format_option_summary(result_soc, node_map)
        if not p_time.get("feasible") and not p_soc.get("feasible"):
            return f"No se encontró ninguna ruta factible. {p_time.get('reason')}"
        description = (
            "Comparación de rutas:\n"
            f"- {_describe_single_result('Menor tiempo total', p_time)}\n"
            f"- {_describe_single_result('Mayor batería al llegar', p_soc)}"
        )
        return _complete_trade_off(description, _comparison_deltas(result_time, result_soc))

    target = selected or result_time
    payload = _format_option_summary(target, node_map)
    if not payload.get("feasible"):
        return f"No es posible completar el viaje con las condiciones actuales. {payload.get('reason')}"

    prefix = "Ruta replanificada" if intent == "replan" else "Ruta recomendada"
    return _describe_single_result(prefix, payload)


class VoltRouteLLM:
    """Envoltorio sobre ChatOllama con reintento, fallback regex y modo mock."""

    def __init__(
        self,
        model: str = "gemma3:latest",
        base_url: str = "http://localhost:11434",
        temperature: float = 0.0,
        num_ctx: int = 2048,
        keep_alive: str = "10m",
        reasoning: bool | None = None,
        mock: bool = False,
        force_extract_error: bool = False,
        nodes: dict[str, Node] | None = None,
        requested_model: str | None = None,
        model_fallback_warning: str | None = None,
        sampling: dict[str, dict[str, float | int]] | None = None,
        timeout_s: float = 90.0,
    ) -> None:
        self.model = model
        self.requested_model = requested_model or model
        self.model_fallback_warning = model_fallback_warning
        self.base_url = base_url
        self.temperature = temperature
        self.sampling = sampling or {}
        self.timeout_s = timeout_s
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.reasoning = reasoning
        self.mock = mock
        self.force_extract_error = force_extract_error
        self.nodes = nodes or load_nodes()
        self._extract_prompt = build_extraction_prompt()
        self._explain_prompt = build_explanation_prompt()
        self._compare_prompt = build_comparison_prompt()

    def _build_meta(
        self,
        stage: Literal["extract", "explain"],
        method: str,
        method_category: Literal["llm", "regex_fallback", "template_fallback", "mock"],
        latency_s: float,
        error: str | None = None,
        retries: int | None = None,
    ) -> dict[str, Any]:
        used_fallback = method_category in ("regex_fallback", "template_fallback") or (
            method_category != "mock" and self.model != self.requested_model
        )
        effective_model = "deterministic" if method_category == "mock" else self.model
        meta: dict[str, Any] = {
            "method": method,
            "method_category": method_category,
            "model": effective_model,
            "requested_model": "deterministic" if method_category == "mock" else self.requested_model,
            "used_fallback": used_fallback,
            "model_fallback_warning": self.model_fallback_warning,
            "prompt_version": PROMPT_VERSION,
            "latency_s": round(latency_s, 4),
            "error": error,
        }
        if retries is not None:
            meta["retries"] = retries

        if method_category in ("regex_fallback", "template_fallback"):
            logger.warning(
                "VoltRouteLLM.%s usó %s (modelo=%s, latencia=%.3fs, error=%s)",
                stage,
                method,
                effective_model,
                meta["latency_s"],
                error,
            )
        elif method_category == "llm" and self.model_fallback_warning:
            logger.warning(
                "VoltRouteLLM.%s usó %s con modelo de respaldo=%s (solicitado=%s, latencia=%.3fs)",
                stage,
                method,
                effective_model,
                self.requested_model,
                meta["latency_s"],
            )
        else:
            logger.info(
                "VoltRouteLLM.%s completado con método=%s modelo=%s latencia=%.3fs",
                stage,
                method,
                effective_model,
                meta["latency_s"],
            )
        return meta

    def _build_client(self, use_reasoning: bool | None, stage: str = "extract") -> Any:
        from langchain_ollama import ChatOllama

        kwargs: dict[str, Any] = {
            "model": self.model,
            "base_url": self.base_url,
            "temperature": self.temperature,
            "num_ctx": self.num_ctx,
            "keep_alive": self.keep_alive,
            "client_kwargs": {"timeout": self.timeout_s},
            "top_p": 0.9,
            "top_k": 20,
            **self.sampling.get(stage, {}),
        }
        if use_reasoning is not None:
            kwargs["reasoning"] = use_reasoning
        return ChatOllama(**kwargs)

    def extraction_chain(self, use_reasoning: bool | None = None) -> Runnable:
        """Cadena LCEL secuencial: prompt | LLM con JSON Schema | validación Pydantic."""
        structured = self._build_client(use_reasoning).with_structured_output(ExtractedRequest, method="json_schema")
        return self._extract_prompt | structured | RunnableLambda(_as_extracted_request)

    def explanation_chain(self, prompt: Any, use_reasoning: bool | None = None) -> Runnable:
        """Cadena LCEL secuencial: prompt | LLM | parser de texto | limpieza | verificación."""
        return (
            prompt
            | self._build_client(use_reasoning, stage="explain")
            | StrOutputParser()
            | RunnableLambda(_strip_think_and_fences)
            | RunnableLambda(_require_text)
        )

    @staticmethod
    def _is_reasoning_unsupported_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return "think" in msg or "reasoning" in msg

    def extract(
        self,
        user_text: str,
        trip: Trip | None = None,
    ) -> tuple[ExtractedRequest, dict[str, Any]]:
        """Extrae intención y campos del mensaje usando LLM + 1 reintento + fallback regex."""
        t0 = time.perf_counter()
        if self.mock:
            parsed = extract_regex_fallback(user_text, self.nodes)
            return parsed, self._build_meta(
                stage="extract",
                method="mock_regex",
                method_category="mock",
                latency_s=time.perf_counter() - t0,
                retries=0,
            )

        trip_ctx = (
            json.dumps(trip.model_dump(), ensure_ascii=False)
            if trip is not None
            else "Ninguno (conversación nueva)."
        )
        prompt_input = {"trip_context": trip_ctx, "user_text": user_text}

        last_err: str | None = None
        use_reasoning = self.reasoning
        retries = 0

        for attempt in range(2):
            try:
                if self.force_extract_error:
                    raise ValueError("Error simulado de esquema JSON en extracción.")
                result = self.extraction_chain(use_reasoning).invoke(prompt_input)
                return result, self._build_meta(
                    stage="extract",
                    method="ollama_json_schema",
                    method_category="llm",
                    latency_s=time.perf_counter() - t0,
                    retries=retries,
                )
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
                if use_reasoning is not None and self._is_reasoning_unsupported_error(exc):
                    use_reasoning = None
                    self.reasoning = None
                if attempt == 0:
                    retries += 1
                    # Segundo intento: pedir JSON directo en contenido por si json_schema falló
                    try:
                        if self.force_extract_error:
                            raise ValueError("Error simulado de esquema JSON en reintento.")
                        retry_msgs = self._extract_prompt.format_messages(**prompt_input) + [
                            (
                                "human",
                                "Responde ÚNICAMENTE con un objeto JSON válido con las claves: "
                                "intent, origin, destination, current_node, soc_pct, reserve_pct, station_events.",
                            )
                        ]
                        retry_chain = (
                            self._build_client(use_reasoning)
                            | StrOutputParser()
                            | RunnableLambda(_strip_think_and_fences)
                            | RunnableLambda(json.loads)
                            | RunnableLambda(_as_extracted_request)
                        )
                        parsed = retry_chain.invoke(retry_msgs)
                        return parsed, self._build_meta(
                            stage="extract",
                            method="ollama_json_retry",
                            method_category="llm",
                            latency_s=time.perf_counter() - t0,
                            retries=retries,
                        )
                    except Exception as retry_exc:  # noqa: BLE001
                        last_err = str(retry_exc)
                        break

        fallback = extract_regex_fallback(user_text, self.nodes)
        return fallback, self._build_meta(
            stage="extract",
            method="regex_fallback",
            method_category="regex_fallback",
            latency_s=time.perf_counter() - t0,
            error=last_err,
            retries=retries,
        )

    def explain(
        self,
        intent: str | None,
        trip: Trip | None,
        result_time: PlanResult | None,
        result_soc: PlanResult | None,
        selected: PlanResult | None,
    ) -> tuple[str, dict[str, Any]]:
        """Redacta la explicación en español a partir del PlanResult calculado."""
        t0 = time.perf_counter()
        if self.mock:
            text = template_explanation(intent, trip, result_time, result_soc, selected, self.nodes)
            return text, self._build_meta(
                stage="explain",
                method="mock_template",
                method_category="mock",
                latency_s=time.perf_counter() - t0,
            )

        trip_payload = trip.model_dump() if trip is not None else {}
        deltas = {}
        if intent == "compare":
            result_payload: dict[str, Any] = {
                "min_time": _format_option_summary(result_time, self.nodes),
                "max_soc": _format_option_summary(result_soc, self.nodes),
            }
            deltas = _comparison_deltas(result_time, result_soc)
            if deltas:
                result_payload["trade_off"] = deltas
        else:
            result_payload = _format_option_summary(selected or result_time, self.nodes)

        prompt = self._compare_prompt if intent == "compare" else self._explain_prompt
        prompt_input = {
            "intent": intent or "plan",
            "trip_json": json.dumps(trip_payload, ensure_ascii=False),
            "result_json": json.dumps(result_payload, ensure_ascii=False, separators=(",", ":")),
        }

        use_reasoning = self.reasoning
        for attempt in range(2):
            try:
                text = self.explanation_chain(prompt, use_reasoning).invoke(prompt_input)
                return _complete_trade_off(text, deltas), self._build_meta(
                    stage="explain",
                    method="ollama_explain",
                    method_category="llm",
                    latency_s=time.perf_counter() - t0,
                )
            except Exception as exc:  # noqa: BLE001
                if use_reasoning is not None and self._is_reasoning_unsupported_error(exc):
                    use_reasoning = None
                    self.reasoning = None
                    continue
                fallback = template_explanation(
                    intent, trip, result_time, result_soc, selected, self.nodes
                )
                return fallback, self._build_meta(
                    stage="explain",
                    method="template_fallback",
                    method_category="template_fallback",
                    latency_s=time.perf_counter() - t0,
                    error=str(exc),
                )

        fallback = template_explanation(intent, trip, result_time, result_soc, selected, self.nodes)
        return fallback, self._build_meta(
            stage="explain",
            method="template_fallback",
            method_category="template_fallback",
            latency_s=time.perf_counter() - t0,
            error="No se pudo obtener respuesta de Ollama.",
        )
