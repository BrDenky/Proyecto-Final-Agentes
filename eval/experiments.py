"""Run reproducible E1–E3 experiments with a local model and write measured results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter
from typing import Literal

import yaml
from httpx import HTTPError
from langchain_core.prompts import ChatPromptTemplate
from langchain_ollama import ChatOllama
from pydantic import BaseModel

from agent.graph import build_graph, default_env_state
from agent.llm import VoltRouteLLM, is_thinking_model
from core.models import EnvState, load_config, resolve_path


class RoutingDecision(BaseModel):
    intent: Literal["plan", "replan", "compare", "clarify"]


ROUTING_TASK = (
    "Clasifica viajes electricos. plan: viaje nuevo completo; compare: pide comparar tiempo y bateria; "
    "replan: cambia un viaje en curso por un problema; clarify: falta origen, destino, carga o reserva. "
    "Devuelve solo JSON con intent."
)
STRATEGIES = {
    "zero-shot": "",
    "few-shot": (
        '\nDe El Ejido a La Carolina con 80% y reserva 15% -> plan. '
        'Estoy en El Recreo y se cayo mi cargador -> replan. '
        'Compara las opciones por tiempo y bateria -> compare. '
        'Voy a La Alameda, no se desde donde -> clarify.'
    ),
    "CoT": (
        "\nAntes de responder, revisa internamente si es una incidencia de viaje, si pide comparar "
        "y si tiene datos suficientes. Devuelve unicamente la etiqueta en JSON."
    ),
}
SAMPLING = {"deterministic": (0.0, 0.9, 20), "balanced": (0.5, 0.9, 40), "creative": (0.9, 0.95, 100)}


def classify(model, strategy, sampling, cases, repeats):
    temperature, top_p, top_k = sampling
    prompt = ChatPromptTemplate.from_messages([
        ("system", ROUTING_TASK + STRATEGIES[strategy]), ("human", "{request}"),
    ])
    client = ChatOllama(
        model=model, base_url=load_config()["llm"]["base_url"], temperature=temperature,
        top_p=top_p, top_k=top_k, num_ctx=2048, num_predict=64,
        reasoning=False if is_thinking_model(model) else None, client_kwargs={"timeout": 90},
    )
    chain = prompt | client.with_structured_output(RoutingDecision, method="json_schema")
    data = []
    for repeat in range(repeats):
        for case in cases:
            start = perf_counter()
            error = None
            try:
                actual = chain.invoke({"request": case["messages"][0]}).intent
            except (ValueError, RuntimeError, OSError, HTTPError) as exc:
                actual, error = None, str(exc)
            data.append({
                "id": case["id"], "repeat": repeat + 1, "expected": case["expected"]["intents"][0],
                "actual": actual, "seconds": round(perf_counter() - start, 3), "error": error,
            })
    return data


def compare_memory(model, cases, keep_memory):
    cfg = load_config()["llm"]
    # Keep explanations deterministic in both arms to isolate memory in the routing experiment.
    class ExtractionOnly(VoltRouteLLM):
        calls = 0

        def _build_client(self, *args, **kwargs):
            self.calls += 1
            return super()._build_client(*args, **kwargs)

        def explain(self, *args, **kwargs):
            return baseline.explain(*args, **kwargs)

    baseline = VoltRouteLLM(mock=True)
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
                meta = state["trace"][0]["llm"]
                fallbacks += int(meta["used_fallback"])
            expected = case["expected"]
            fields = expected.get("trip", {})
            good = intents == expected["intents"] and all(
                getattr(state["trip"], field, None) == value for field, value in fields.items()
            )
            rows.append({"id": case["id"], "success": good, "llm_calls": llm.calls - calls_before, "fallbacks": fallbacks,
                         "seconds": round(perf_counter() - start, 3), "intents": intents})
    finally:
        agent.close()
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=load_config()["llm"]["model"])
    parser.add_argument("--out", type=Path, default=Path("eval/experiments_urbano.json"))
    parser.add_argument("--resume", action="store_true", help="Reuse completed groups in the selected output file.")
    args = parser.parse_args()
    cases = {int(path.stem[1:3]): yaml.safe_load(path.read_text(encoding="utf-8"))
             for path in resolve_path("scenarios").glob("s*.yaml")}
    routing = [cases[index] for index in (1, 12, 16, 20)]
    conversations = [cases[index] for index in (9, 12, 15)]
    result = {"model": args.model, "E1": {}, "E2": {}, "E3": {}}
    if args.resume and args.out.is_file():
        result = json.loads(args.out.read_text(encoding="utf-8"))
        if result["model"] != args.model:
            parser.error("The saved experiment uses a different model.")
    for label, settings in SAMPLING.items():
        if label in result["E1"]:
            continue
        print(f"E1 {label}", flush=True)
        result["E1"][label] = {"sampling": settings, "runs": classify(args.model, "few-shot", settings, routing, 3)}
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for strategy in STRATEGIES:
        if strategy in result["E2"]:
            continue
        print(f"E2 {strategy}", flush=True)
        runs = result["E1"]["deterministic"]["runs"][:len(routing)] if strategy == "few-shot" else classify(
            args.model, strategy, SAMPLING["deterministic"], routing, 1
        )
        result["E2"][strategy] = runs
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for label, keep in (("stateless", False), ("memory", True)):
        if label in result["E3"]:
            continue
        print(f"E3 {label}", flush=True)
        result["E3"][label] = compare_memory(args.model, conversations, keep)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
