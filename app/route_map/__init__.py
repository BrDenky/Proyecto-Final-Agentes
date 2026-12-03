"""Componente Streamlit v2 del mapa animado.

El JS (``map.js``) y el CSS (``map.css``) se registran una sola vez. Las
librerías (deck.gl, MapLibre) y el ícono del vehículo se sirven localmente desde
``app/static/`` (``server.enableStaticServing = true`` en ``.streamlit/config.toml``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

_HERE = Path(__file__).resolve().parent
_component = st.components.v2.component(
    "voltroute_route_map",
    js=(_HERE / "map.js").read_text(encoding="utf-8"),
    css=(_HERE / "map.css").read_text(encoding="utf-8"),
    isolate_styles=False,
)


def route_map(payload: dict[str, Any], *, key: str = "route_map", height: int = 460) -> None:
    """Monta (o actualiza sin recargar) el mapa animado con ``payload`` de ``app.map_payload``."""
    _component(data={**payload, "height": height}, key=key, height=height)
