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


def route_map(payload: dict[str, Any], *, key: str = "route_map", height: int | str = 460) -> None:
    """Monta (o actualiza sin recargar) el mapa animado con ``payload`` de ``app.map_payload``.

    ``height`` puede ser un entero (px), una expresión CSS (``"calc(100vh - 260px)"``) o
    ``"fill"``: el mapa crece hasta que su columna termina en el borde inferior de la ventana.
    """
    css_height = height if isinstance(height, str) else int(height)
    _component(data={**payload, "height": css_height}, key=key,
               height=int(height) if isinstance(height, int) else "content")
