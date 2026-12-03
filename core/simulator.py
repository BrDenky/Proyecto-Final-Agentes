"""Simulador dinámico de avance, consumo y eventos en ruta."""

from __future__ import annotations

from typing import Literal

import networkx as nx
from pydantic import BaseModel, Field

from core.corridor import graph_nodes
from core.energy import kwh_to_soc_pct
from core.models import EnvState, PlanOption, Trip
from core.stations import find_station
from core.road_geometry import point_along, segment_path


class SimEvent(BaseModel):
    """Evento programado o manual que altera el entorno o la batería."""

    event_type: Literal["station_outage", "station_busy", "soc_drop", "road_delay"]
    station_id: str | None = None
    wait_min: float = Field(default=30.0, ge=0.0)
    soc_drop_pct: float = Field(default=10.0, ge=0.0)
    road: tuple[str, str] | None = None
    trigger_min: float | None = None
    trigger_node: str | None = None
    triggered: bool = False


class StepResult(BaseModel):
    """Resultado de un paso de simulación o inyección de evento."""

    clock_min: float
    current_node: str
    current_soc_pct: float
    lat: float
    lon: float
    finished: bool
    charging: bool
    triggered_events: list[str] = Field(default_factory=list)
    plan_invalidated: bool = False
    invalidation_reason: str | None = None
    replan_message: str | None = None


class RouteSimulator:
    """Simula la ejecución paso a paso de un PlanOption."""

    def __init__(
        self,
        graph: nx.DiGraph,
        trip: Trip,
        plan: PlanOption,
        env: EnvState,
        scheduled_events: list[SimEvent] | None = None,
    ) -> None:
        self.graph = graph
        self.nodes = graph_nodes(graph)
        self.trip = trip.model_copy()
        self.plan = plan.model_copy(deep=True)
        self.env = env.clone()
        self.scheduled_events: list[SimEvent] = [
            e.model_copy() for e in (scheduled_events or [])
        ]

        self.clock_min: float = 0.0
        self.leg_index: int = 0
        self.leg_progress: float = 0.0
        self.current_soc_pct: float = float(trip.soc_pct or 0.0)
        self.charging_remaining_min: float = 0.0
        self.charged_at_stop: bool = False
        self.finished: bool = len(self.plan.legs) == 0
        self.event_log: list[str] = []

        self._check_start_charging()

    @property
    def current_node(self) -> str:
        if not self.plan.legs:
            return self.plan.route[0]
        if self.finished or self.leg_index >= len(self.plan.legs):
            return self.plan.route[-1]
        return self.plan.legs[self.leg_index].origin

    def current_position(self) -> tuple[float, float]:
        """Devuelve (lat, lon) interpolados según el avance actual."""
        if not self.plan.legs or self.finished or self.leg_index >= len(self.plan.legs):
            nid = self.current_node
            node = self.nodes[nid]
            return node.lat, node.lon

        leg = self.plan.legs[self.leg_index]
        u = self.nodes[leg.origin]
        v = self.nodes[leg.destination]
        path = segment_path(leg.origin, leg.destination, [u.lon, u.lat], [v.lon, v.lat])
        return point_along(path, self.leg_progress)

    def _check_start_charging(self) -> None:
        stop = self.plan.charging_stop
        if (
            stop is not None
            and not self.charged_at_stop
            and self.charging_remaining_min <= 0.0
            and self.leg_progress == 0.0
            and self.current_node == stop.node_id
        ):
            st = self.env.stations.get(stop.station_id)
            if st is None or st.status == "out_of_service":
                return
            delta_pct = max(0.0, self.env.vehicle.charge_target_pct - self.current_soc_pct)
            energy_kwh = (delta_pct / 100.0) * self.env.vehicle.battery_kwh
            charge_min = (energy_kwh / st.power_kw) * 60.0 if energy_kwh > 0 else 0.0
            wait_min = st.est_wait_min if st.status == "busy" or st.est_wait_min > 0 else 0.0
            self.charging_remaining_min = charge_min + wait_min
            if self.charging_remaining_min == 0.0:
                self.charged_at_stop = True

    def _remaining_plan_valid(self) -> tuple[bool, str | None]:
        """Verifica si el plan restante sigue siendo factible desde el estado actual."""
        if self.finished:
            return True, None

        reserve = float(self.trip.reserve_pct or 0.0)
        sim_soc = self.current_soc_pct
        stop = self.plan.charging_stop

        # Si ya está cargando en la estación, verificar si sigue operativa
        if (
            stop is not None
            and not self.charged_at_stop
            and self.leg_progress == 0.0
            and self.current_node == stop.node_id
        ):
            st = self.env.stations.get(stop.station_id)
            if st is None or st.status == "out_of_service":
                city = self.nodes[stop.node_id].name
                return False, f"La estación {stop.station_id} ({city}) quedó fuera de servicio."
            sim_soc = max(sim_soc, self.env.vehicle.charge_target_pct)

        for idx in range(self.leg_index, len(self.plan.legs)):
            leg = self.plan.legs[idx]
            if idx == self.leg_index and self.leg_progress > 0.0:
                fraction_left = 1.0 - self.leg_progress
            else:
                fraction_left = 1.0

            delta_soc = kwh_to_soc_pct(leg.energy_kwh * fraction_left, self.env.vehicle)
            sim_soc = min(100.0, sim_soc - delta_soc)
            if sim_soc < reserve:
                dest_name = self.nodes[leg.destination].name
                return (
                    False,
                    f"El SoC proyectado cae por debajo de la reserva ({reserve:.0f}%) antes de llegar a {dest_name}.",
                )

            if (
                stop is not None
                and not self.charged_at_stop
                and leg.destination == stop.node_id
            ):
                st = self.env.stations.get(stop.station_id)
                if st is None or st.status == "out_of_service":
                    city = self.nodes[stop.node_id].name
                    return False, f"La estación planificada {stop.station_id} ({city}) quedó fuera de servicio."
                sim_soc = max(sim_soc, self.env.vehicle.charge_target_pct)

        return True, None

    def _build_replan_message(self, reason: str, event: SimEvent | None = None) -> str:
        node_id = self.current_node
        city = self.nodes[node_id].name if node_id in self.nodes else node_id
        soc_str = f"{self.current_soc_pct:.1f}%"

        if event is not None and event.station_id:
            st = find_station(self.env.stations, station_id=event.station_id)
            st_city = self.nodes[st.node_id].name if st and st.node_id in self.nodes else ""
            if event.event_type == "station_outage":
                return (
                    f"Estoy en {city} con {soc_str} de batería, "
                    f"la estación de {st_city} ({event.station_id}) está fuera de servicio."
                )
            if event.event_type == "station_busy":
                return (
                    f"Estoy en {city} con {soc_str} de batería, "
                    f"la estación de {st_city} ({event.station_id}) está ocupada con {event.wait_min:.0f} min de espera."
                )

        return f"Estoy en {city} con {soc_str} de batería y necesito replanificar: {reason}"

    def _apply_event_internal(self, event: SimEvent) -> tuple[str, bool, str | None]:
        """Aplica un evento al estado y devuelve (descripción, invalidado, razón)."""
        event.triggered = True
        desc = ""
        if event.event_type == "station_outage" and event.station_id:
            self.env = self.env.with_station_update(event.station_id, "out_of_service")
            st = self.env.stations.get(event.station_id)
            city = self.nodes[st.node_id].name if st and st.node_id in self.nodes else event.station_id
            desc = f"Estación {event.station_id} ({city}) fuera de servicio"
        elif event.event_type == "station_busy" and event.station_id:
            self.env = self.env.with_station_update(
                event.station_id, "busy", est_wait_min=event.wait_min
            )
            st = self.env.stations.get(event.station_id)
            city = self.nodes[st.node_id].name if st and st.node_id in self.nodes else event.station_id
            desc = f"Estación {event.station_id} ({city}) ocupada ({event.wait_min:.0f} min)"
        elif event.event_type == "soc_drop":
            self.current_soc_pct = max(0.0, self.current_soc_pct - event.soc_drop_pct)
            desc = f"Caída de batería de {event.soc_drop_pct:.1f}% (SoC actual: {self.current_soc_pct:.1f}%)"
        elif event.event_type == "road_delay" and event.road:
            a, b = event.road
            if self.graph.has_edge(a, b):
                self.env = self.env.with_traffic_delay(a, b, event.wait_min)
                desc = f"Tráfico entre {self.nodes[a].name} y {self.nodes[b].name} (+{event.wait_min:g} min)"

        if desc:
            self.event_log.append(f"t={self.clock_min:.1f}m: {desc}")

        valid, reason = self._remaining_plan_valid()
        invalidated = not valid
        if not self.finished and event.event_type == "road_delay" and desc:
            if any({leg.origin, leg.destination} == set(event.road) for leg in self.plan.legs[self.leg_index:]):
                invalidated = True
                reason = desc

        # Si el evento fue congestión sobre la parada pendiente, también sugiere replanificar
        stop = self.plan.charging_stop
        if (
            not invalidated
            and event.event_type == "station_busy"
            and stop is not None
            and not self.charged_at_stop
            and event.station_id == stop.station_id
            and event.wait_min >= 20.0
        ):
            invalidated = True
            reason = f"La estación planificada {stop.station_id} presenta congestión de {event.wait_min:.0f} min."

        return desc, invalidated, reason

    def apply_event(self, event: SimEvent) -> StepResult:
        """Inyecta un evento manual inmediato."""
        ev = event.model_copy()
        desc, invalidated, reason = self._apply_event_internal(ev)
        lat, lon = self.current_position()
        replan_msg = self._build_replan_message(reason or desc, ev) if invalidated else None
        return StepResult(
            clock_min=self.clock_min,
            current_node=self.current_node,
            current_soc_pct=self.current_soc_pct,
            lat=lat,
            lon=lon,
            finished=self.finished,
            charging=self.charging_remaining_min > 0.0,
            triggered_events=[desc] if desc else [],
            plan_invalidated=invalidated,
            invalidation_reason=reason,
            replan_message=replan_msg,
        )

    def step(self, dt_min: float = 10.0) -> StepResult:
        """Avanza la simulación ``dt_min`` minutos."""
        remaining = max(0.0, float(dt_min))
        triggered_descs: list[str] = []
        plan_invalidated = False
        invalidation_reason: str | None = None
        replan_msg: str | None = None

        # Disparar eventos cuya condición se cumple al inicio del paso
        for ev in self.scheduled_events:
            if ev.triggered:
                continue
            by_time = ev.trigger_min is not None and self.clock_min >= ev.trigger_min
            by_node = (
                ev.trigger_node is not None
                and self.leg_progress == 0.0
                and self.current_node == ev.trigger_node
            )
            if by_time or by_node:
                desc, inv, reason = self._apply_event_internal(ev)
                if desc:
                    triggered_descs.append(desc)
                if inv:
                    plan_invalidated = True
                    invalidation_reason = reason
                    replan_msg = self._build_replan_message(reason or desc, ev)

        while remaining > 1e-6 and not self.finished and not plan_invalidated:
            if self.charging_remaining_min > 0.0:
                dt = min(remaining, self.charging_remaining_min)
                stop = self.plan.charging_stop
                prev_rem = self.charging_remaining_min
                self.charging_remaining_min -= dt
                self.clock_min += dt
                remaining -= dt
                if stop is not None and prev_rem > 0:
                    target = self.env.vehicle.charge_target_pct
                    if self.charging_remaining_min <= 1e-6:
                        self.charging_remaining_min = 0.0
                        self.current_soc_pct = max(self.current_soc_pct, target)
                        self.charged_at_stop = True
                continue

            if self.leg_index >= len(self.plan.legs):
                self.finished = True
                break

            leg = self.plan.legs[self.leg_index]
            leg_time_left = leg.time_min * (1.0 - self.leg_progress)
            dt = min(remaining, leg_time_left)
            frac_advance = dt / leg.time_min

            delta_soc = kwh_to_soc_pct(leg.energy_kwh * frac_advance, self.env.vehicle)
            self.current_soc_pct = max(0.0, min(100.0, self.current_soc_pct - delta_soc))
            self.leg_progress += frac_advance
            self.clock_min += dt
            remaining -= dt

            if self.leg_progress >= 1.0 - 1e-6:
                self.leg_index += 1
                self.leg_progress = 0.0
                if self.leg_index >= len(self.plan.legs):
                    self.finished = True
                else:
                    self._check_start_charging()

            # Revisar eventos que se activen tras llegar a un nodo o alcanzar un minuto
            for ev in self.scheduled_events:
                if ev.triggered:
                    continue
                by_time = ev.trigger_min is not None and self.clock_min >= ev.trigger_min
                by_node = (
                    ev.trigger_node is not None
                    and self.leg_progress == 0.0
                    and self.current_node == ev.trigger_node
                )
                if by_time or by_node:
                    desc, inv, reason = self._apply_event_internal(ev)
                    if desc:
                        triggered_descs.append(desc)
                    if inv:
                        plan_invalidated = True
                        invalidation_reason = reason
                        replan_msg = self._build_replan_message(reason or desc, ev)
                        break

        lat, lon = self.current_position()
        return StepResult(
            clock_min=self.clock_min,
            current_node=self.current_node,
            current_soc_pct=self.current_soc_pct,
            lat=lat,
            lon=lon,
            finished=self.finished,
            charging=self.charging_remaining_min > 0.0,
            triggered_events=triggered_descs,
            plan_invalidated=plan_invalidated,
            invalidation_reason=invalidation_reason,
            replan_message=replan_msg,
        )

    def update_plan(self, new_plan: PlanOption, new_trip: Trip | None = None) -> None:
        """Reemplaza el plan activo tras una replanificación manteniendo el reloj."""
        self.plan = new_plan.model_copy(deep=True)
        if new_trip is not None:
            self.trip = new_trip.model_copy()
        self.leg_index = 0
        self.leg_progress = 0.0
        self.charging_remaining_min = 0.0
        self.charged_at_stop = False
        self.finished = len(self.plan.legs) == 0
        self._check_start_charging()
