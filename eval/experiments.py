"""Experimentos E1–E3 reproducibles sobre el nodo real de extracción del agente.

E1 y E2 usan la primera solicitud de los 22 escenarios y la misma cadena LCEL que
ejecuta el nodo ``extract`` (prompt | ChatOllama con JSON Schema | validación Pydantic).
E3 ejecuta el grafo completo en las cinco conversaciones de varios turnos.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter
from typing import Any

import yaml
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import Field, create_model

from agent.graph import build_graph, default_env_state
from agent.llm import ExtractedRequest, VoltRouteLLM, is_thinking_model
from agent.prompts import EXTRACTION_SYSTEM_PROMPT, build_extraction_prompt
from core.corridor import load_nodes, normalize_node_name
from core.models import EnvState, load_config, resolve_path

RULES_ONLY = EXTRACTION_SYSTEM_PROMPT.split("Ejemplos few-shot:")[0].rstrip()
COT_STEPS = (
    "\n\nRazona paso a paso antes de responder y escribe ese razonamiento breve en el campo reasoning:\n"
    "1. ¿El conductor ya está en ruta o reporta una incidencia (estación caída u ocupada, caída de batería, "
    "tráfico, nueva ubicación)? Entonces replan.\n"
    "2. ¿Pide comparar alternativas o llegar con más batería? Entonces compare. Una reserva mínima sola no es compare.\n"
    "3. ¿Falta origen, destino, batería o reserva, o hay dos valores posibles para un dato? Entonces clarify.\n"
    "4. En otro caso, plan. Después rellena los campos con los datos explícitos del mensaje."
)
SAMPLING = {"deterministic": (0.0, 0.9, 20), "balanced": (0.5, 0.9, 40), "creative": (0.9, 0.95, 100)}

# Esquema CoT: el razonamiento se genera antes que la intención y los campos.
CoTExtraction = create_model(
    "CoTExtraction",
    reasoning=(str, Field(description="Razonamiento breve paso a paso.")),
    **{name: (field.annotation, field) for name, field in ExtractedRequest.model_fields.items()},
)


def load_scenarios() -> list[dict[str, Any]]:
    return [yaml.safe_load(path.read_text(encoding="utf-8"))
            for path in sorted(resolve_path("scenarios").glob("s*.yaml"))]


def make_llm(model: str, sampling: tuple[float, float, int]) -> VoltRouteLLM:
    temperature, top_p, top_k = sampling
    cfg = load_config()["llm"]
    return VoltRouteLLM(
        model=model, base_url=cfg["base_url"], temperature=temperature,
        sampling={"extract": {"temperature": temperature, "top_p": top_p, "top_k": top_k}},
        reasoning=False if is_thinking_model(model) else None, timeout_s=float(cfg.get("timeout_s", 90)),
    )


def make_chain(llm: VoltRouteLLM, strategy: str):
    """Devuelve la cadena del nodo extract con la variante de prompt indicada."""
    if strategy == "few-shot":
        return llm.extraction_chain(llm.reasoning)
    system = RULES_ONLY + (COT_STEPS if strategy == "CoT" else "")
    prompt = ChatPromptTemplate.from_messages([("system", system), ("human", "{user_text}")])
    schema = CoTExtraction if strategy == "CoT" else ExtractedRequest
    client = llm._build_client(llm.reasoning).with_structured_output(schema, method="json_schema")
    to_request = RunnableLambda(lambda out: ExtractedRequest(**{
        k: v for k, v in (out.model_dump() if hasattr(out, "model_dump") else out).items() if k != "reasoning"
    }))
    return prompt | client | to_request


def fields_ok(parsed: ExtractedRequest, expected: dict[str, Any] | None, nodes) -> bool | None:
    if not expected:
        return None
    origin = normalize_node_name(parsed.origin or parsed.current_node, nodes=nodes)
    destination = normalize_node_name(parsed.destination, nodes=nodes)
    got = {"origin": origin, "destination": destination, "soc_pct": parsed.soc_pct, "reserve_pct": parsed.reserve_pct}
    return all(got[key] == value for key, value in expected.items())


def classify(model: str, strategy: str, sampling, cases, repeats: int) -> list[dict[str, Any]]:
    llm = make_llm(model, sampling)
    chain = make_chain(llm, strategy)
    nodes = load_nodes()
    context = {"trip_context": "Ninguno (conversación nueva)."}
    try:  # Llamada de calentamiento excluida de la medición.
        chain.invoke({**context, "user_text": "Hola"})
    except Exception:  # noqa: BLE001
        pass
    rows = []
    for repeat in range(repeats):
        for case in cases:
            start = perf_counter()
            actual, ok_fields, error = None, None, None
            try:
                parsed = chain.invoke({**context, "user_text": case["messages"][0]})
                actual = parsed.intent
                single = len(case["messages"]) == 1
                ok_fields = fields_ok(parsed, case["expected"].get("trip") if single else None, nodes)
            except Exception as exc:  # noqa: BLE001
                error = str(exc)[:300]
            rows.append({
                "id": case["id"], "repeat": repeat + 1, "expected": case["expected"]["intents"][0],
                "actual": actual, "fields_ok": ok_fields, "seconds": round(perf_counter() - start, 3),
                "error": error,
            })
            print(f"  {strategy} r{repeat + 1} {case['id']}: {actual}", flush=True)
    return rows


def compare_memory(model: str, cases, keep_memory: bool) -> list[dict[str, Any]]:
    cfg = load_config()["llm"]
    baseline = VoltRouteLLM(mock=True)

    class ExtractionOnly(VoltRouteLLM):
        """Mantiene la explicación por plantilla para aislar el efecto de la memoria."""

        calls = 0

        def _build_client(self, *args, **kwargs):
            self.calls += 1
            return super()._build_client(*args, **kwargs)

        def explain(self, *args, **kwargs):
            return baseline.explain(*args, **kwargs)

    llm = ExtractionOnly(model=model, base_url=cfg["base_url"], sampling=cfg["sampling"],
                         reasoning=False if is_thinking_model(model) else None)
    agent = build_graph(llm=llm)
    rows = []
    try:
        for case in cases:
            env = default_env_state()
            start = perf_counter()
            calls_before = llm.calls
            fallbacks = 0
            intents = []
            for index, message in enumerate(case["messages"]):
                thread = case["id"] if keep_memory else f"{case['id']}-{index}"
                state = agent.invoke(message, thread, env)
                env = EnvState.from_snapshot(state["env_snapshot"])
                intents.append(state["intent"])
                fallbacks += int(state["trace"][0]["llm"]["used_fallback"])
            expected = case["expected"]
            fields = expected.get("trip", {})
            good = intents == expected["intents"] and all(
                getattr(state["trip"], field, None) == value for field, value in fields.items()
            )
            rows.append({"id": case["id"], "success": good, "llm_calls": llm.calls - calls_before,
                         "fallbacks": fallbacks, "seconds": round(perf_counter() - start, 3), "intents": intents})
            print(f"  E3 {'memory' if keep_memory else 'stateless'} {case['id']}: {intents} ok={good}", flush=True)
    finally:
        agent.close()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=load_config()["llm"]["model"])
    parser.add_argument("--out", type=Path, default=Path("eval/experiments_urbano.json"))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--resume", action="store_true", help="Reutiliza los grupos ya completos del archivo.")
    args = parser.parse_args()
    scenarios = load_scenarios()
    conversations = [case for case in scenarios if len(case["messages"]) > 1]
    result: dict[str, Any] = {"model": args.model, "cases": len(scenarios), "E1": {}, "E2": {}, "E3": {}}
    if args.resume and args.out.is_file():
        result = json.loads(args.out.read_text(encoding="utf-8"))
        if result["model"] != args.model:
            parser.error("El archivo guardado usa otro modelo.")

    def save() -> None:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    for label, settings in SAMPLING.items():
        if label not in result["E1"]:
            print(f"E1 {label}", flush=True)
            result["E1"][label] = {"sampling": settings,
                                   "runs": classify(args.model, "few-shot", settings, scenarios, args.repeats)}
            save()
    for strategy in ("zero-shot", "few-shot", "CoT"):
        if strategy not in result["E2"]:
            print(f"E2 {strategy}", flush=True)
            if strategy == "few-shot":
                runs = [row for row in result["E1"]["deterministic"]["runs"] if row["repeat"] == 1]
            else:
                runs = classify(args.model, strategy, SAMPLING["deterministic"], scenarios, 1)
            result["E2"][strategy] = runs
            save()
    for label, keep in (("stateless", False), ("memory", True)):
        if label not in result["E3"]:
            print(f"E3 {label}", flush=True)
            result["E3"][label] = compare_memory(args.model, conversations, keep)
            save()


if __name__ == "__main__":
    main()
