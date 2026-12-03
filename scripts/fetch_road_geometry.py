"""Descarga la geometría vial real de cada tramo de ``data/segments.csv``.

Usa el servidor público de OSRM (datos de OpenStreetMap) y guarda las
polilíneas en ``data/road_geometry.json``. Sólo hace falta ejecutarlo cuando
cambien los nodos o tramos:

    python scripts/fetch_road_geometry.py
"""

from __future__ import annotations

import csv
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{coords}?overview=full&geometries=geojson"


def _route(a: tuple[float, float], b: tuple[float, float]) -> tuple[list[list[float]], float]:
    coords = f"{a[0]},{a[1]};{b[0]},{b[1]}"
    req = urllib.request.Request(OSRM_URL.format(coords=coords), headers={"User-Agent": "voltroute-demo"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    if data.get("code") != "Ok":
        raise RuntimeError(data)
    route = data["routes"][0]
    return [[round(x, 6), round(y, 6)] for x, y in route["geometry"]["coordinates"]], route["distance"]


def main() -> None:
    with (ROOT / "data" / "nodes.csv").open(encoding="utf-8") as fh:
        nodes = {r["id"]: (float(r["lon"]), float(r["lat"])) for r in csv.DictReader(fh)}
    with (ROOT / "data" / "segments.csv").open(encoding="utf-8") as fh:
        segments = [(r["origen"], r["destino"]) for r in csv.DictReader(fh)]

    out: dict[str, list[list[float]]] = {}
    for u, v in segments:
        for a, b in ((u, v), (v, u)):  # ambos sentidos: las calles pueden ser de un solo sentido
            path, dist_m = _route(nodes[a], nodes[b])
            out[f"{a}|{b}"] = path
            print(f"{a:>13} -> {b:<13} {len(path):4d} pts  {dist_m / 1000:5.1f} km")
            time.sleep(1.0)  # respeta el límite de uso del servidor público

    dest = ROOT / "data" / "road_geometry.json"
    dest.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"Guardado {dest} ({len(out)} tramos)")


if __name__ == "__main__":
    main()
