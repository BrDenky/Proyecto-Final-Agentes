"""Acceso y gestión del catálogo de estaciones en SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Literal

from core.corridor import load_nodes, normalize_node_name
from core.models import Station, resolve_path


def init_db(
    sql_path: str | Path = "data/stations.sql",
    db_path: str | Path = "data/stations_quito.db",
    force: bool = False,
) -> Path:
    """Inicializa la base SQLite de estaciones a partir del script SQL semilla."""
    src = resolve_path(sql_path)
    dst = resolve_path(db_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    sql_text = src.read_text(encoding="utf-8")
    conn = sqlite3.connect(dst)
    try:
        if force:
            conn.execute("DROP TABLE IF EXISTS stations")
        conn.executescript(sql_text)
        conn.commit()
    finally:
        conn.close()
    return dst


def ensure_db(
    sql_path: str | Path = "data/stations.sql",
    db_path: str | Path = "data/stations_quito.db",
) -> Path:
    """Garantiza que exista la base SQLite y tenga la tabla stations."""
    dst = resolve_path(db_path)
    if not dst.exists():
        return init_db(sql_path=sql_path, db_path=dst, force=True)
    conn = sqlite3.connect(dst)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='stations'"
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return init_db(sql_path=sql_path, db_path=dst, force=True)
    return dst


def load_stations(
    db_path: str | Path = "data/stations_quito.db",
    sql_path: str | Path = "data/stations.sql",
) -> dict[str, Station]:
    """Carga todas las estaciones de SQLite como diccionario por ID."""
    dst = ensure_db(sql_path=sql_path, db_path=db_path)
    conn = sqlite3.connect(dst)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, node_id, name, connector, power_kw, status, est_wait_min "
            "FROM stations ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    return {
        row["id"]: Station(
            id=row["id"],
            node_id=row["node_id"],
            name=row["name"] or row["id"],
            connector=row["connector"],
            power_kw=float(row["power_kw"]),
            status=row["status"],
            est_wait_min=float(row["est_wait_min"] or 0.0),
        )
        for row in rows
    }


def update_station_status(
    db_path: str | Path,
    station_id: str,
    status: Literal["available", "out_of_service", "busy"],
    est_wait_min: float | None = None,
) -> None:
    """Actualiza el estado simulado de una estación en SQLite."""
    dst = resolve_path(db_path)
    conn = sqlite3.connect(dst)
    try:
        if est_wait_min is not None:
            conn.execute(
                "UPDATE stations SET status = ?, est_wait_min = ? WHERE id = ?",
                (status, max(0.0, float(est_wait_min)), station_id),
            )
        elif status == "available":
            conn.execute(
                "UPDATE stations SET status = ?, est_wait_min = 0.0 WHERE id = ?",
                (status, station_id),
            )
        else:
            conn.execute(
                "UPDATE stations SET status = ? WHERE id = ?",
                (status, station_id),
            )
        conn.commit()
    finally:
        conn.close()


def stations_at_node(stations: dict[str, Station], node_id: str) -> list[Station]:
    """Devuelve las estaciones ubicadas en un nodo específico."""
    return [st for st in stations.values() if st.node_id == node_id]


def find_station(
    stations: dict[str, Station],
    station_id: str | None = None,
    node_name: str | None = None,
) -> Station | None:
    """Busca una estación por ID o por nombre de ciudad normalizado."""
    if station_id:
        target_id = station_id.strip().upper()
        for sid, st in stations.items():
            if sid.upper() == target_id:
                return st

    if node_name:
        nodes = load_nodes()
        nid = normalize_node_name(node_name, nodes=nodes)
        if nid:
            matches = stations_at_node(stations, nid)
            if matches:
                return matches[0]
        # Búsqueda por subcadena en el nombre de la estación
        lowered = node_name.strip().lower()
        for st in stations.values():
            if lowered in st.name.lower() or lowered in st.id.lower():
                return st

    return None
