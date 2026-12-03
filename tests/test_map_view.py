"""Regression checks for the urban viewport and charging locations."""

import json

from agent.graph import default_env_state
from app.map_view import build_route_deck
from core.corridor import graph_nodes, load_corridor


def test_urban_viewport_and_stations_follow_the_network():
    graph = load_corridor()
    nodes = graph_nodes(graph)
    env = default_env_state().with_traffic_delay("centro", "ejido", 15)
    deck = json.loads(build_route_deck(graph, env).to_json())
    view = deck["initialViewState"]
    labels = next(layer for layer in deck["layers"] if layer["@@type"] == "TextLayer")
    assert labels["characterSet"] == "auto"
    assert min(n.lat for n in nodes.values()) < view["latitude"] < max(n.lat for n in nodes.values())
    assert min(n.lon for n in nodes.values()) < view["longitude"] < max(n.lon for n in nodes.values())
    rows = [row for layer in deck["layers"] for row in layer.get("data", [])]
    assert any("Centro Histórico ↔ El Ejido" in row.get("tooltip", "") and "26 min" in row["tooltip"]
               for row in rows)
    for station in env.stations.values():
        marker = next(row for row in rows if row.get("tooltip", "").startswith(station.id))
        node = nodes[station.node_id]
        lon, lat = marker["position"]
        assert abs(lon - node.lon) < 0.005 and lat == node.lat
