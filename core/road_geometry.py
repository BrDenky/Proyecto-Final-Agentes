"""Geometría vial real (calles de OpenStreetMap) para cada tramo del grafo.

Las polilíneas se precalculan una sola vez con OSRM (ver
``scripts/fetch_road_geometry.py``) y se guardan en ``data/road_geometry.json``
para que la app funcione sin conexión y de forma determinista. Si un tramo no
tiene geometría guardada se usa la línea recta entre sus nodos.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

GEOMETRY_PATH = Path(__file__).resolve().parent.parent / "data" / "road_geometry.json"

Coord = list[float]  # [lon, lat]


@lru_cache(maxsize=1)
def _load_geometry() -> dict[str, list[Coord]]:
    if not GEOMETRY_PATH.exists():
        return {}
    with GEOMETRY_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def segment_path(u: str, v: str, u_lonlat: Coord, v_lonlat: Coord) -> list[Coord]:
    """Polilínea [lon, lat] de ``u`` a ``v`` siguiendo las calles reales.

    Si sólo existe la geometría ``v|u`` se devuelve invertida; si no hay ninguna,
    la línea recta entre los nodos.
    """
    geo = _load_geometry()
    path = geo.get(f"{u}|{v}")
    if path is None and f"{v}|{u}" in geo:
        path = list(reversed(geo[f"{v}|{u}"]))
    if not path:
        return [list(u_lonlat), list(v_lonlat)]
    return [list(u_lonlat), *path, list(v_lonlat)]


def _dist(a: Coord, b: Coord) -> float:
    # Aproximación equirectangular: suficiente para interpolar dentro de la ciudad.
    dx = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    dy = b[1] - a[1]
    return math.hypot(dx, dy)


def cumulative_lengths(path: list[Coord]) -> list[float]:
    """Longitud acumulada (en grados equivalentes) en cada vértice; empieza en 0."""
    acc = [0.0]
    for a, b in zip(path, path[1:]):
        acc.append(acc[-1] + _dist(a, b))
    return acc


def bearing_at(path: list[Coord], frac: float) -> float:
    """Rumbo en grados (0 = norte, sentido horario) en la fracción ``frac`` del camino."""
    acc = cumulative_lengths(path)
    total = acc[-1]
    if total <= 0.0 or len(path) < 2:
        return 0.0
    target = max(0.0, min(1.0, frac)) * total
    i = 0
    while i < len(path) - 2 and acc[i + 1] < target:
        i += 1
    a, b = path[i], path[i + 1]
    dx = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    dy = b[1] - a[1]
    return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0


def point_along(path: list[Coord], frac: float) -> tuple[float, float]:
    """Devuelve (lat, lon) a la fracción ``frac`` (0..1) de la longitud del camino."""
    frac = max(0.0, min(1.0, frac))
    lengths = [_dist(a, b) for a, b in zip(path, path[1:])]
    total = sum(lengths)
    if total <= 0.0:
        return path[0][1], path[0][0]
    target = frac * total
    for (a, b), seg_len in zip(zip(path, path[1:]), lengths):
        if target <= seg_len and seg_len > 0.0:
            t = target / seg_len
            return a[1] + t * (b[1] - a[1]), a[0] + t * (b[0] - a[0])
        target -= seg_len
    return path[-1][1], path[-1][0]
