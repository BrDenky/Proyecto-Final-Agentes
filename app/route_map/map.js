// Mapa animado de VoltRoute (componente Streamlit v2).
//
// Regla de diseño: este archivo SOLO dibuja e interpola. La posición, el SoC,
// la carga, los eventos y la replanificación los decide el simulador en Python
// (core/simulator.py); aquí se anima el paso de un estado recibido al siguiente.

const STATIC = "/app/static/";
const VENDOR = STATIC + "vendor/";
const CAR_ICON = STATIC + "route_map/car.svg";
const STYLE_URL = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json";
const BLANK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#eef1f5" } }],
};

const STATION_COLORS = {
  available: [39, 174, 96],
  busy: [243, 156, 18],
  out_of_service: [192, 57, 43],
};
const DRAW_IN_MS = 1200;
const REPLAN_FADE_MS = 450;
const REPLAN_SLIDE_MS = 450;
const FOLLOW_ZOOM = 14.2;

// ---------------------------------------------------------------- carga de librerías

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[data-vr-src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded) return resolve();
      existing.addEventListener("load", () => resolve());
      existing.addEventListener("error", reject);
      return;
    }
    const s = document.createElement("script");
    s.src = src;
    s.dataset.vrSrc = src;
    s.onload = () => {
      s.dataset.loaded = "1";
      resolve();
    };
    s.onerror = reject;
    document.head.appendChild(s);
  });
}

function loadCss(href) {
  if (document.querySelector(`link[data-vr-href="${href}"]`)) return;
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = href;
  l.dataset.vrHref = href;
  document.head.appendChild(l);
}

// deck.gl y luma.gl verifican al iniciar que no haya otra versión registrada en
// globalThis.deck / globalThis.luma. Streamlit trae su propio deck.gl para
// st.pydeck_chart (modo "Mapa clásico"), así que nuestra copia se carga con esos
// globales ocultos, se guarda en window.__vrDeck y luego se restauran: así ambas
// versiones conviven en cualquier orden.
const SHARED_GLOBALS = ["deck", "luma"];

async function loadDeckIsolated() {
  const saved = {};
  for (const k of SHARED_GLOBALS) {
    saved[k] = { had: k in globalThis, value: globalThis[k] };
    globalThis[k] = undefined;
  }
  try {
    await loadScript(VENDOR + "deck.gl.min.js");
    window.__vrDeck = globalThis.deck;
  } finally {
    for (const k of SHARED_GLOBALS) {
      globalThis[k] = saved[k].value;
      if (!saved[k].had) {
        try {
          delete globalThis[k];
        } catch (_e) {
          /* `var deck` del bundle UMD no es borrable; queda en undefined */
        }
      }
    }
  }
}

function loadLibraries() {
  if (!window.__vrLibs) {
    window.__vrLibs = (async () => {
      loadCss(VENDOR + "maplibre-gl.css");
      if (!window.maplibregl) await loadScript(VENDOR + "maplibre-gl.js");
      if (!window.__vrDeck) await loadDeckIsolated();
    })();
  }
  return window.__vrLibs;
}

async function resolveStyle() {
  // Teselas Carto si hay internet; si no, fondo liso (rutas, carro y estaciones se ven igual).
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 4000);
    const res = await fetch(STYLE_URL, { signal: ctrl.signal });
    clearTimeout(t);
    if (!res.ok) throw new Error(String(res.status));
    return await res.json();
  } catch (_err) {
    return BLANK_STYLE;
  }
}

// ---------------------------------------------------------------- geometría

function segLen(a, b) {
  const dx = (b[0] - a[0]) * Math.cos(((a[1] + b[1]) / 2) * (Math.PI / 180));
  const dy = b[1] - a[1];
  return Math.hypot(dx, dy);
}

function bearing(a, b) {
  const dx = (b[0] - a[0]) * Math.cos(((a[1] + b[1]) / 2) * (Math.PI / 180));
  const dy = b[1] - a[1];
  return ((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360;
}

function prepareLeg(leg) {
  const acc = [0];
  for (let i = 1; i < leg.path.length; i++) acc.push(acc[i - 1] + segLen(leg.path[i - 1], leg.path[i]));
  return { ...leg, acc, total: acc[acc.length - 1] };
}

// Punto y rumbo a la fracción f (0..1) de la longitud de un tramo, y el sub-camino recorrido.
function alongLeg(leg, f) {
  const path = leg.path;
  if (leg.total <= 0 || path.length < 2) return { point: path[0], bearing: 0, idx: 0 };
  const target = Math.max(0, Math.min(1, f)) * leg.total;
  let i = 0;
  while (i < path.length - 2 && leg.acc[i + 1] < target) i++;
  const a = path[i];
  const b = path[i + 1];
  const seg = leg.acc[i + 1] - leg.acc[i];
  const t = seg > 0 ? (target - leg.acc[i]) / seg : 0;
  return {
    point: [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])],
    bearing: bearing(a, b),
    idx: i,
  };
}

function legAt(legs, pos) {
  const n = legs.length;
  const p = Math.max(0, Math.min(n, pos));
  const i = Math.min(Math.floor(p), n - 1);
  return { i, f: p - i };
}

function positionAt(legs, pos) {
  if (!legs.length) return null;
  const { i, f } = legAt(legs, pos);
  return alongLeg(legs[i], f);
}

// Parte de cada tramo comprendida en [0, pos]; un registro por tramo (conserva su color).
function slicePaths(legs, pos) {
  const out = [];
  if (!legs.length || pos <= 0) return out;
  const { i, f } = legAt(legs, pos);
  for (let k = 0; k < i; k++) out.push({ leg: legs[k], path: legs[k].path });
  const cut = alongLeg(legs[i], f);
  const partial = legs[i].path.slice(0, cut.idx + 1);
  partial.push(cut.point);
  if (partial.length >= 2) out.push({ leg: legs[i], path: partial });
  return out;
}

// Sub-caminos (uno por tramo) entre las posiciones de ruta a y b.
function sliceRange(legs, a, b) {
  const out = [];
  const n = legs.length;
  if (!n || b <= a) return out;
  for (let k = Math.max(0, Math.floor(a)); k < Math.min(n, Math.ceil(b)); k++) {
    const fa = Math.max(0, a - k);
    const fb = Math.min(1, b - k);
    if (fb <= fa) continue;
    const s = alongLeg(legs[k], fa);
    const e = alongLeg(legs[k], fb);
    const path = [s.point, ...legs[k].path.slice(s.idx + 1, e.idx + 1), e.point];
    if (path.length >= 2) out.push(path);
  }
  return out;
}

const lerp = (a, b, t) => a + (b - a) * t;
const easeInOut = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
const lerpAngle = (a, b, t) => {
  const d = ((((b - a) % 360) + 540) % 360) - 180;
  return (a + d * t + 360) % 360;
};

// ---------------------------------------------------------------- estado por instancia

function createState(parentElement) {
  const host = document.createElement("div");
  host.className = "vr-map-host";
  const mapDiv = document.createElement("div");
  mapDiv.className = "vr-map";
  const chip = document.createElement("div");
  chip.className = "vr-chip";
  chip.hidden = true;
  const legend = document.createElement("div");
  legend.className = "vr-legend";
  legend.innerHTML = `
    <div class="vr-legend-title">Batería sobre la reserva</div>
    <div><i style="background:#2ecc71"></i>≥ 25 pts</div>
    <div><i style="background:#f1c40f"></i>10–25 pts</div>
    <div><i style="background:#e74c3c"></i>&lt; 10 pts</div>
    <div class="vr-legend-title">Estaciones</div>
    <div><i class="dot" style="background:#27ae60"></i>Disponible</div>
    <div><i class="dot" style="background:#f39c12"></i>Ocupada</div>
    <div><i class="dot" style="background:#c0392b"></i>Fuera de servicio</div>`;
  host.append(mapDiv, chip, legend);
  parentElement.appendChild(host);

  return {
    host,
    mapDiv,
    chip,
    map: null,
    overlay: null,
    data: null,
    ready: null,
    reducedMotion: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    // ruta actual y anterior (para el fundido al replanificar)
    planId: undefined,
    legs: [],
    oldLegs: null,
    oldFadeStart: 0,
    drawStart: 0,
    // vehículo
    car: null, // {pos, soc, bearing, lonlat}
    socMarks: [], // historial {pos, color} del SoC real a lo largo de la ruta
    anim: null,
    lastTickAt: 0,
    avgInterval: null,
    // efectos
    stationStatus: {},
    flashUntil: {},
    following: false,
    followEaseUntil: 0,
    lastFollowAt: 0,
    raf: null,
    frame: 0,
  };
}

function initMap(st) {
  return (async () => {
    await loadLibraries();
    const style = await resolveStyle();
    const v = st.data.view;
    st.map = new window.maplibregl.Map({
      container: st.mapDiv,
      style,
      center: [v.longitude, v.latitude],
      zoom: v.zoom,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    });
    st.map.addControl(new window.maplibregl.NavigationControl({ showCompass: false }), "top-right");
    st.overlay = new window.__vrDeck.MapboxOverlay({
      interleaved: false,
      layers: [],
      getTooltip: ({ object }) =>
        object && object.tooltip
          ? {
              text: object.tooltip,
              style: {
                fontSize: "12px",
                background: "#0f172a",
                color: "#fff",
                borderRadius: "6px",
                padding: "6px 8px",
                maxWidth: "320px",
              },
            }
          : null,
    });
    st.map.addControl(st.overlay);
    await new Promise((r) => (st.map.loaded() ? r() : st.map.once("load", r)));
  })();
}

// ---------------------------------------------------------------- alto "fill"

const FILL_MIN = 320;   // alto mínimo del mapa (px)
const FILL_BOTTOM = 10; // margen libre bajo el último elemento de la columna (px)

// Ajusta el alto del mapa para que la columna que lo contiene (mapa + controles de abajo)
// termine justo en el borde inferior de la ventana, sin importar qué haya debajo
// (barra de simulación o aviso de confirmar parada) ni el zoom del navegador.
function fitHeight(st) {
  if (!st.fill || !st.host.isConnected) return;
  const column = st.host.closest('[data-testid="stColumn"]');
  const block = column && column.querySelector(':scope > [data-testid="stVerticalBlock"]');
  const last = block && block.lastElementChild;
  if (!last) return;
  const current = st.host.getBoundingClientRect().height;
  const bottom = last.getBoundingClientRect().bottom;
  const target = Math.max(FILL_MIN, Math.floor(current + (window.innerHeight - FILL_BOTTOM - bottom)));
  if (Math.abs(target - current) > 1) {
    st.host.style.height = `${target}px`;
    if (st.map) st.map.resize();
  }
}

function watchFill(st) {
  if (st.fillWatched) return;
  st.fillWatched = true;
  const refit = () => requestAnimationFrame(() => fitHeight(st));
  window.addEventListener("resize", refit);
  // Cambios de contenido en la columna (p. ej. el aviso de parada reemplaza a la barra de
  // simulación) o en el resto de la página también recalculan el alto.
  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(refit);
    const column = st.host.closest('[data-testid="stColumn"]');
    const block = column && column.querySelector(':scope > [data-testid="stVerticalBlock"]');
    if (block) ro.observe(block);
    ro.observe(document.body);
    st.fillObserver = ro;
  }
  st.fillCleanup = () => {
    window.removeEventListener("resize", refit);
    if (st.fillObserver) st.fillObserver.disconnect();
  };
}

// ---------------------------------------------------------------- datos nuevos desde Python

function applyData(st, data, prev) {
  const now = performance.now();
  // Altura: número (px), expresión CSS o "fill" (llenar el alto libre de la ventana).
  if (data.height === "fill") {
    st.fill = true;
    watchFill(st);
    fitHeight(st);
  } else {
    st.fill = false;
    const h = typeof data.height === "number" ? `${data.height}px` : (data.height || "460px");
    if (st.host.style.height !== h) st.host.style.height = h;
  }
  if (st.map) st.map.resize();

  // Estaciones que cambian de estado: parpadeo breve.
  for (const s of data.stations) {
    const before = st.stationStatus[s.id];
    if (before && before !== s.status) st.flashUntil[s.id] = now + 1600;
    st.stationStatus[s.id] = s.status;
  }

  // Plan nuevo o replanificación.
  const newPlan = data.plan_id !== st.planId;
  if (newPlan) {
    if (st.legs.length && data.plan_id) {
      st.oldLegs = st.legs;
      st.oldFadeStart = now;
    }
    st.planId = data.plan_id;
    st.legs = data.route ? data.route.legs.map(prepareLeg) : [];
    st.socMarks = [];
    st.drawStart = st.reducedMotion ? -Infinity : now;
    if (!data.follow_vehicle && st.map) {
      if (st.legs.length) fitToRoute(st);
      else fitToCity(st, prev !== null && prev !== undefined);
    }
  }

  // Vehículo.
  const v = data.vehicle;
  if (!v) {
    st.car = null;
    st.anim = null;
  } else {
    const onRoute = v.route_pos !== null && v.route_pos !== undefined && st.legs.length;
    const target = onRoute ? positionAt(st.legs, v.route_pos) : { point: v.position, bearing: st.car ? st.car.bearing : 0 };
    const interval = st.lastTickAt ? now - st.lastTickAt : data.tick_ms;
    st.lastTickAt = now;
    st.avgInterval = st.avgInterval ? 0.7 * st.avgInterval + 0.3 * interval : data.tick_ms;
    const dur = st.reducedMotion ? 0 : Math.max(250, Math.min(2000, st.avgInterval));

    if (onRoute && v.soc_color) {
      const last = st.socMarks[st.socMarks.length - 1];
      if (last && v.route_pos < last.pos - 1e-3) st.socMarks = []; // reinicio
      st.socMarks.push({ pos: v.route_pos, color: v.soc_color });
    }
    const restarted =
      onRoute && !newPlan && st.car && st.car.pos !== null && v.route_pos < st.car.pos - 1e-3 && v.clock_min === 0;
    if (!st.car || (prev && !prev.vehicle) || restarted) {
      // Simulación recién creada o reiniciada: aparece en su sitio.
      st.car = { pos: onRoute ? v.route_pos : null, soc: v.soc, bearing: target.bearing, lonlat: target.point };
      st.anim = null;
    } else if (newPlan || !onRoute || st.car.pos === null) {
      // Replanificación o vehículo fuera de la ruta mostrada: desplazamiento corto en lon/lat.
      st.anim = {
        mode: "free",
        t0: now,
        dur: st.reducedMotion ? 0 : REPLAN_SLIDE_MS,
        fromLL: st.car.lonlat,
        toLL: target.point,
        fromBearing: st.car.bearing,
        toBearing: target.bearing,
        fromSoc: st.car.soc,
        toSoc: v.soc,
        toPos: onRoute ? v.route_pos : null,
      };
    } else if (Math.abs(v.route_pos - st.car.pos) > 1e-6 || Math.abs(v.soc - st.car.soc) > 1e-3) {
      st.anim = {
        mode: "route",
        t0: now,
        dur,
        fromPos: st.car.pos,
        toPos: v.route_pos,
        fromSoc: st.car.soc,
        toSoc: v.soc,
      };
    }
  }

  // Cámara.
  if (data.follow_vehicle && !st.following && st.map && st.car) {
    const d = st.reducedMotion ? 0 : 900;
    st.map.easeTo({ center: st.car.lonlat, zoom: FOLLOW_ZOOM, duration: d });
    st.followEaseUntil = now + d; // no interrumpir el acercamiento inicial
  }
  if (!data.follow_vehicle && st.following && st.map) {
    if (st.legs.length) fitToRoute(st);
    else fitToCity(st);
  }
  st.following = !!data.follow_vehicle;
  ensureLoop(st);
}

function fitPoints(st, points, animate = true) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const [x, y] of points) {
    minX = Math.min(minX, x); maxX = Math.max(maxX, x);
    minY = Math.min(minY, y); maxY = Math.max(maxY, y);
  }
  if (!isFinite(minX)) return;
  st.map.fitBounds([[minX, minY], [maxX, maxY]], {
    padding: { top: 50, bottom: 30, left: 30, right: 150 },
    duration: st.reducedMotion || !animate ? 0 : 900,
    maxZoom: 14,
  });
}

function fitToRoute(st) {
  fitPoints(st, st.legs.flatMap((leg) => leg.path));
}

function fitToCity(st, animate = true) {
  fitPoints(st, st.data.sectors.map((s) => s.position), animate);
}

// ---------------------------------------------------------------- bucle de animación

function stepCar(st, now) {
  const a = st.anim;
  if (!a || !st.car) return false;
  const t = a.dur > 0 ? Math.min(1, (now - a.t0) / a.dur) : 1;
  const e = easeInOut(t);
  st.car.soc = lerp(a.fromSoc, a.toSoc, t);
  if (a.mode === "route") {
    st.car.pos = lerp(a.fromPos, a.toPos, e);
    const p = positionAt(st.legs, st.car.pos);
    st.car.lonlat = p.point;
    // Suaviza el giro para que no "tiemble" en curvas cerradas.
    st.car.bearing = lerpAngle(st.car.bearing, p.bearing, st.reducedMotion ? 1 : 0.25);
  } else {
    st.car.lonlat = [lerp(a.fromLL[0], a.toLL[0], e), lerp(a.fromLL[1], a.toLL[1], e)];
    st.car.bearing = lerpAngle(a.fromBearing, a.toBearing, e);
    if (t >= 1) st.car.pos = a.toPos;
  }
  if (t >= 1) st.anim = null;
  return true;
}

function ensureLoop(st) {
  if (st.raf) return;
  const tick = (now) => {
    st.raf = null;
    if (!st.host.isConnected) return;
    const moving = stepCar(st, now);
    const effects = hasEffects(st, now);
    // Sin movimiento, los efectos (pulsos) bastan a ~30 fps.
    st.frame++;
    if (moving || st.frame % 2 === 0) render(st, now);
    if (st.following && st.car && st.map && now > (st.followEaseUntil || 0)) {
      // Suavizado por tiempo (independiente de los fps): ~90 % del camino en 0,7 s.
      const dt = Math.min(250, now - (st.lastFollowAt || now));
      const k = 1 - Math.exp(-dt / 300);
      const c = st.map.getCenter();
      if (k > 0)
        st.map.jumpTo({
          center: [lerp(c.lng, st.car.lonlat[0], k), lerp(c.lat, st.car.lonlat[1], k)],
          zoom: lerp(st.map.getZoom(), FOLLOW_ZOOM, k),
        });
    }
    st.lastFollowAt = now;
    if (moving || effects || st.following) st.raf = requestAnimationFrame(tick);
    else render(st, now);
  };
  st.raf = requestAnimationFrame(tick);
}

function hasEffects(st, now) {
  if (st.reducedMotion) return false;
  const v = st.data && st.data.vehicle;
  if (now - st.drawStart < DRAW_IN_MS) return true;
  if (st.oldLegs && now - st.oldFadeStart < REPLAN_FADE_MS) return true;
  if (Object.values(st.flashUntil).some((u) => u > now)) return true;
  return !!(v && (v.charging || v.finished));
}

// ---------------------------------------------------------------- capas

function render(st, now) {
  if (!st.overlay || !st.data) return;
  const D = window.__vrDeck;
  const data = st.data;
  const pulse = st.reducedMotion ? 0.5 : (Math.sin(now / 260) + 1) / 2;
  const layers = [];

  // 1. Red base (calles reales; naranja si hay tráfico).
  layers.push(
    new D.PathLayer({
      id: "network",
      data: data.network,
      getPath: (d) => d.path,
      getColor: (d) => (d.delayed ? [225, 116, 24, 230] : [148, 163, 184, 150]),
      getWidth: (d) => (d.delayed ? 5 : 3),
      widthUnits: "pixels",
      capRounded: true,
      jointRounded: true,
      pickable: true,
      updateTriggers: { getColor: data.tick, getWidth: data.tick },
    }),
  );

  // 2. Ruta anterior que se desvanece al replanificar.
  if (st.oldLegs) {
    const k = 1 - Math.min(1, (now - st.oldFadeStart) / REPLAN_FADE_MS);
    if (k <= 0) st.oldLegs = null;
    else
      layers.push(
        new D.PathLayer({
          id: "route-old",
          data: st.oldLegs,
          getPath: (d) => d.path,
          getColor: (d) => [...d.color, Math.round(200 * k)],
          getWidth: 6,
          widthUnits: "pixels",
          capRounded: true,
          jointRounded: true,
          updateTriggers: { getColor: k },
        }),
      );
  }

  // 3. Ruta planificada: se dibuja progresivamente; delante del carro, semitransparente.
  if (st.legs.length) {
    const n = st.legs.length;
    const drawT = Math.min(1, (now - st.drawStart) / DRAW_IN_MS);
    const drawnPos = easeInOut(drawT) * n;
    const hasCar = st.car && st.car.pos !== null && st.car.pos !== undefined;
    const aheadAlpha = hasCar ? 105 : 245;
    const planned = slicePaths(st.legs, drawnPos);
    layers.push(
      new D.PathLayer({
        id: "route-casing",
        data: planned,
        getPath: (d) => d.path,
        getColor: [255, 255, 255, hasCar ? 160 : 230],
        getWidth: 10,
        widthUnits: "pixels",
        capRounded: true,
        jointRounded: true,
      }),
      new D.PathLayer({
        id: "route-planned",
        data: planned,
        getPath: (d) => d.path,
        getColor: (d) => [...d.leg.color, aheadAlpha],
        getWidth: 6,
        widthUnits: "pixels",
        capRounded: true,
        jointRounded: true,
        pickable: true,
        updateTriggers: { getColor: aheadAlpha },
      }),
    );
    if (hasCar && st.car.pos > 0) {
      const trail = buildTrail(st, Math.min(st.car.pos, drawnPos));
      layers.push(
        new D.PathLayer({
          id: "trail-glow",
          data: trail,
          getPath: (d) => d.path,
          getColor: (d) => [...d.color, 70],
          getWidth: 16,
          widthUnits: "pixels",
          capRounded: true,
          jointRounded: true,
        }),
        new D.PathLayer({
          id: "trail",
          data: trail,
          getPath: (d) => d.path,
          getColor: (d) => [...d.color, 255],
          getWidth: 7,
          widthUnits: "pixels",
          capRounded: true,
          jointRounded: true,
        }),
      );
    }
  }

  // 4. Sectores.
  layers.push(
    new D.ScatterplotLayer({
      id: "sectors",
      data: data.sectors,
      getPosition: (d) => d.position,
      getFillColor: [51, 65, 85, 220],
      getLineColor: [255, 255, 255],
      stroked: true,
      lineWidthMinPixels: 1.5,
      radiusUnits: "pixels",
      getRadius: 4.5,
      pickable: true,
    }),
    new D.TextLayer({
      id: "sector-labels",
      data: data.sectors,
      getPosition: (d) => d.position,
      getText: (d) => d.name,
      characterSet: "auto",
      getSize: 12,
      getColor: [30, 41, 59, 235],
      getPixelOffset: [10, -10],
      getTextAnchor: "start",
      fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif",
      fontWeight: 600,
      outlineWidth: 3,
      outlineColor: [255, 255, 255, 230],
      fontSettings: { sdf: true },
    }),
  );

  // 5. Estaciones (parpadean al cambiar de estado).
  const flashing = (s) => (st.flashUntil[s.id] || 0) > now;
  layers.push(
    new D.ScatterplotLayer({
      id: "stations",
      data: data.stations,
      getPosition: (d) => d.position,
      getFillColor: (d) => {
        const c = STATION_COLORS[d.status] || [100, 116, 139];
        return flashing(d) ? [...c, Math.round(120 + 135 * pulse)] : [...c, 255];
      },
      getLineColor: [255, 255, 255],
      stroked: true,
      lineWidthMinPixels: 2,
      radiusUnits: "pixels",
      getRadius: (d) => (flashing(d) ? 9 + 5 * pulse : 8),
      pickable: true,
      updateTriggers: { getFillColor: [data.tick, now], getRadius: now },
    }),
  );

  // 6. Pulsos: carga en curso y llegada.
  const v = data.vehicle;
  const rings = [];
  if (v && v.charging && data.route && data.route.charging_stop)
    rings.push({ position: data.route.charging_stop.position, color: [34, 197, 94] });
  if (v && v.finished && data.route) rings.push({ position: data.route.destination.position, color: [29, 78, 216] });
  if (rings.length) {
    const phase = st.reducedMotion ? 0.5 : (now % 1400) / 1400;
    layers.push(
      new D.ScatterplotLayer({
        id: "rings",
        data: rings,
        getPosition: (d) => d.position,
        getFillColor: (d) => [...d.color, Math.round(60 * (1 - phase))],
        getLineColor: (d) => [...d.color, Math.round(255 * (1 - phase))],
        stroked: true,
        filled: true,
        lineWidthMinPixels: 2,
        radiusUnits: "pixels",
        getRadius: 12 + 26 * phase,
        updateTriggers: { getFillColor: phase, getLineColor: phase },
      }),
    );
  }

  // 7. Vehículo y su etiqueta.
  if (st.car && st.car.lonlat) {
    const car = { position: st.car.lonlat, angle: -st.car.bearing };
    layers.push(
      new D.IconLayer({
        id: "car",
        data: [car],
        getPosition: (d) => d.position,
        getIcon: () => ({ url: CAR_ICON, width: 64, height: 64, anchorX: 32, anchorY: 32 }),
        getAngle: (d) => d.angle,
        getSize: 40,
        sizeUnits: "pixels",
        billboard: false,
      }),
      new D.TextLayer({
        id: "car-label",
        data: [{ position: st.car.lonlat, text: carLabel(st, v) }],
        getPosition: (d) => d.position,
        getText: (d) => d.text,
        characterSet: "auto",
        getSize: 12,
        getColor: [15, 23, 42, 255],
        getPixelOffset: [0, -32],
        fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif",
        fontWeight: 700,
        background: true,
        getBackgroundColor: [255, 255, 255, 235],
        getBorderColor: v && v.charging ? [34, 197, 94, 255] : [203, 213, 225, 255],
        getBorderWidth: 1.5,
        backgroundPadding: [7, 4, 7, 4],
      }),
    );
  }

  st.overlay.setProps({ layers });
  updateChip(st, v);
}

// Estela recorrida coloreada con el SoC REAL registrado en cada paso del simulador
// (una caída de batería cambia el color desde ese punto). Sin historial, usa el color planificado.
function buildTrail(st, upTo) {
  const marks = st.socMarks;
  if (!marks.length) return slicePaths(st.legs, upTo).map((d) => ({ path: d.path, color: d.leg.color }));
  const out = [];
  let from = 0;
  for (let i = 0; i < marks.length && from < upTo; i++) {
    const to = Math.min(upTo, marks[i].pos);
    for (const path of sliceRange(st.legs, from, to)) out.push({ path, color: marks[i].color });
    from = Math.max(from, to);
  }
  if (from < upTo) {
    const color = marks[marks.length - 1].color;
    for (const path of sliceRange(st.legs, from, upTo)) out.push({ path, color });
  }
  return out;
}

function carLabel(st, v) {
  const soc = st.car.soc;
  if (v && v.charging) {
    const stop = st.data.route && st.data.route.charging_stop;
    if (stop && v.charge_progress !== null && v.charge_progress !== undefined) {
      const shown = stop.soc_from + (stop.soc_to - stop.soc_from) * v.charge_progress;
      return `⚡ Cargando ${shown.toFixed(0)}% → ${stop.soc_to.toFixed(0)}%`;
    }
    return "⚡ Cargando…";
  }
  if (v && v.finished) return `Llegó · SoC ${soc.toFixed(1)}%`;
  return `SoC ${soc.toFixed(1)}%`;
}

function updateChip(st, v) {
  if (!v) {
    st.chip.hidden = true;
    return;
  }
  st.chip.hidden = false;
  const state = v.charging ? "Cargando" : v.finished ? "Llegó al destino" : v.route_pos === null ? "Detenido" : "En ruta";
  st.chip.textContent = `t = ${Math.round(v.clock_min)} min · ${state}`;
  st.chip.dataset.state = v.charging ? "charging" : v.finished ? "done" : "moving";
}

// ---------------------------------------------------------------- punto de entrada

export default function (component) {
  const { data, parentElement } = component;
  let st = parentElement.__vr;
  if (!st) {
    st = parentElement.__vr = createState(parentElement);
  }
  const prev = st.data;
  st.data = data;
  if (!st.ready) st.ready = initMap(st);
  st.ready
    .then(() => {
      if (st.data === data) applyData(st, data, prev);
    })
    .catch((err) => {
      st.host.classList.add("vr-error");
      st.chip.hidden = false;
      st.chip.textContent = "No se pudo cargar el mapa animado: " + err;
    });

  return () => {
    // Se libera sólo si el elemento salió del DOM (no entre actualizaciones de datos).
    setTimeout(() => {
      if (!parentElement.isConnected && st.map) {
        if (st.raf) cancelAnimationFrame(st.raf);
        if (st.fillCleanup) st.fillCleanup();
        st.map.remove();
        parentElement.__vr = null;
      }
    }, 0);
  };
}
