"""Carga del corredor vial y normalización de nombres de ciudades."""

from __future__ import annotations

import csv
import difflib
import unicodedata
from pathlib import Path

import networkx as nx

from core.models import EnvState, Node, Segment, resolve_path

_NODE_ALIASES: dict[str, str] = {
    "centro historico": "centro",
    "casco colonial": "centro",
    "parque el ejido": "ejido",
    "parque la carolina": "carolina",
    "parque bicentenario": "bicentenario",
    "bicentenarrio": "bicentenario",
    "quitunbe": "quitumbe",
}


def strip_accents(text: str) -> str:
    """Elimina tildes y diacríticos manteniendo caracteres ASCII base."""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def load_nodes(path: str | Path = "data/nodes.csv") -> dict[str, Node]:
    """Carga los nodos del corredor desde CSV."""
    nodes_path = resolve_path(path)
    nodes: dict[str, Node] = {}
    with nodes_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            node = Node(
                id=row["id"].strip(),
                name=row["nombre"].strip(),
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                altitude_m=float(row["altitud_m"]),
            )
            nodes[node.id] = node
    return nodes


def load_corridor(
    nodes_path: str | Path = "data/nodes.csv",
    segments_path: str | Path = "data/segments.csv",
) -> nx.DiGraph:
    """Carga nodos y tramos bidireccionales en un grafo dirigido de NetworkX."""
    nodes = load_nodes(nodes_path)
    seg_path = resolve_path(segments_path)
    graph = nx.DiGraph()

    for node_id, node in nodes.items():
        graph.add_node(
            node_id,
            node=node,
            name=node.name,
            lat=node.lat,
            lon=node.lon,
            altitude_m=node.altitude_m,
        )

    with seg_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            u = row["origen"].strip()
            v = row["destino"].strip()
            dist = float(row["distancia_km"])
            time_min = float(row["tiempo_min"])
            climb_m = float(row["subida_m"])
            descent_m = float(row["bajada_m"])
            raw_preset = (row.get("kwh_preset") or "").strip()
            preset = float(raw_preset) if raw_preset else None

            fwd = Segment(
                origin=u,
                destination=v,
                distance_km=dist,
                time_min=time_min,
                climb_m=climb_m,
                descent_m=descent_m,
                kwh_preset=preset,
            )
            rev = Segment(
                origin=v,
                destination=u,
                distance_km=dist,
                time_min=time_min,
                climb_m=descent_m,
                descent_m=climb_m,
                kwh_preset=preset,
            )
            graph.add_edge(u, v, segment=fwd, time_min=time_min, distance_km=dist)
            graph.add_edge(v, u, segment=rev, time_min=time_min, distance_km=dist)

    return graph


def graph_nodes(graph: nx.DiGraph) -> dict[str, Node]:
    """Extrae el diccionario de nodos desde un grafo de corredor."""
    return {nid: data["node"] for nid, data in graph.nodes(data=True) if "node" in data}


def graph_with_traffic(graph: nx.DiGraph, env: EnvState) -> nx.DiGraph:
    """Use the current road times without mutating the shared city network."""
    if not env.traffic_delays_min:
        return graph
    updated = graph.copy()
    for origin, destination, edge in updated.edges(data=True):
        delay = env.traffic_delay(origin, destination)
        if delay:
            time_min = edge["time_min"] + delay
            edge.update(time_min=time_min, segment=edge["segment"].model_copy(update={"time_min": time_min}))
    return updated


def normalize_node_name(
    raw: str | None,
    nodes: dict[str, Node] | None = None,
) -> str | None:
    """Normaliza un nombre de ciudad con posibles tildes o errores ortográficos."""
    if raw is None:
        return None
    cleaned = strip_accents(raw).strip().lower()
    if not cleaned:
        return None
    for prefix in ("ciudad de ", "terminal de ", "estacion de ", "estación de "):
        if cleaned.startswith(strip_accents(prefix)):
            cleaned = cleaned[len(strip_accents(prefix)) :].strip()

    if cleaned in _NODE_ALIASES:
        target = _NODE_ALIASES[cleaned]
        if nodes is None or target in nodes:
            return target

    if nodes is None:
        nodes = load_nodes()

    if cleaned in nodes:
        return cleaned

    lookup: dict[str, str] = {}
    for nid, node in nodes.items():
        lookup[strip_accents(nid).lower()] = nid
        lookup[strip_accents(node.name).lower()] = nid

    if cleaned in lookup:
        return lookup[cleaned]

    matches = difflib.get_close_matches(cleaned, list(lookup.keys()), n=1, cutoff=0.72)
    if matches:
        return lookup[matches[0]]

    # También busca si algún nombre válido aparece contenido en el texto corto
    for key, nid in lookup.items():
        if key in cleaned and len(cleaned) <= len(key) + 12:
            return nid

    return None
