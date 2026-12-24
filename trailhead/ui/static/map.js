/*
 * Trailhead browser map. Plain script, no build step.
 *
 * window.Trailhead = { init, setRoute, setHiker, setSpeech, gps: { start, stop, active } }
 *
 * Every call may arrive before the map container exists (Gradio mounts late): the
 * latest route and hiker are kept and drawn when it appears. Route, POI and stage
 * names come from uploaded GPX files and OpenStreetMap, so they only ever reach the
 * DOM through textContent.
 */
(() => {
  "use strict";

  /**
   * @typedef {[number, number]} LatLon
   * @typedef {{name: string, lat: number, lon: number, dist_m: number, ele: ?number}} Checkpoint
   * @typedef {{id: string, lat: number, lon: number, type: string, name: string,
   *   offset_m: number, source: "osm"|"gpx"|"user", icon: string, color: string,
   *   label: string}} Poi
   * @typedef {{index: number, color: string, latlngs: LatLon[], label: string}} Stage
   * @typedef {{url: string, bbox: [number, number, number, number], minzoom: number,
   *   maxzoom: number, attribution: string}} Basemap  bbox is [west, south, east, north]
   * @typedef {{name: string, points: number[][], checkpoints: Checkpoint[], pois: Poi[],
   *   stages: Stage[], basemap: ?Basemap}} RoutePayload  points are [lat, lon, ele]
   * @typedef {{lat: number, lon: number, ele: ?number, dist_m: ?number, off_route: boolean,
   *   snap: ?LatLon, accuracy_m: ?number}} HikerPayload
   * @typedef {{lat: number, lon: number, ele: ?number, acc: number, heading: ?number,
   *   t: number}} GpsFix  t is the browser timestamp in milliseconds since the epoch
   * @typedef {{code: "permission_denied"|"unavailable"|"timeout"|"unsupported"|"insecure",
   *   message: string}} GpsError  also dispatched as a "trailhead:gps-error" window event
   */

  const STATIC_BASE =
    window.TRAILHEAD_STATIC_BASE ||
    (document.currentScript ? new URL(".", document.currentScript.src).href : "");
  const OSM_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  const OSM_CREDIT =
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  const SOURCE_LABELS = { osm: "OSM", gpx: "GPX", user: "You" };
  // Follow mode pans only once the hiker gets this close to an edge. Zoomed in, a quarter of the
  // view keeps the path ahead visible; on a whole-route overview only a near-exit should move it.
  const FOLLOW_MARGIN_RATIO = 0.25;
  const OVERVIEW_MARGIN_PX = 16;
  const FIT_PADDING = [32, 32];
  const GPS_INTERVAL_MS = 1000;
  const SOUND_KEY = "trailhead.sound";
  const ROUTE_COLOR = "#d2430b";
  const ALERT_COLOR = "#b3123b";
  const HIKER_COLOR = "#0b63ce";
  /** Start and finish closer than this share one marker. */
  const LOOP_M = 30;
  /** Map colours, the same as in the Android app. */
  const FLAVOR = {
    background: "#e4e7df", earth: "#eef0e8", park_a: "#d3e2c8", park_b: "#c9dcbd",
    wood_a: "#c9dcbd", wood_b: "#c3d8b6", scrub_a: "#dbe5cd", scrub_b: "#d3e0c4",
    glacier: "#f3f7f8", sand: "#ece6d3", beach: "#ece6d3", water: "#9cc7dc",
    buildings: "#c4c6bb", hospital: "#eedfdc", school: "#ebe7da", industrial: "#e2e4de",
    zoo: "#dbe5cd", aerodrome: "#e2e4de", runway: "#cfd3ca", pedestrian: "#e8e6dc",
    pier: "#dcdfd6", major: "#bdb9a9", railway: "#8d9189", boundaries: "#9a9f95",
    roads_label_minor: "#5f665f", roads_label_minor_halo: "#ffffff",
    roads_label_major: "#4c534d", roads_label_major_halo: "#ffffff",
    ocean_label: "#2f6c86", state_label: "#6a726b", state_label_halo: "#ffffff",
    country_label: "#4c534d", city_label: "#39413b", city_label_halo: "#ffffff",
  };

  const state = {
    containerId: null,
    /** @type {?RoutePayload} */ route: null,
    /** @type {?HikerPayload} */ hiker: null,
    routeKey: null,
    online: false,
    /** URLs of offline basemaps that failed their check. */
    brokenBasemaps: new Set(),
    follow: true,
    sound: readSoundSetting(),
    spoken: new Set(),
    messages: new Map(),
  };
  /** Leaflet objects of the mounted map; null until the container exists. */
  let view = null;

  // --- small helpers ---------------------------------------------------------

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function parsePayload(payload, what) {
    if (payload === null || payload === undefined || payload === "") return null;
    if (typeof payload === "object") return payload;
    try {
      return JSON.parse(payload);
    } catch (error) {
      console.error(`Trailhead: invalid ${what} payload`, error);
      setMessage("payload", `Could not read ${what} data.`);
      return null;
    }
  }

  const isLatLon = (lat, lon) =>
    Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;

  const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const formatDistance = (metres) =>
    metres < 1000 ? `${Math.round(metres)} m` : `${(metres / 1000).toFixed(2)} km`;

  const escapeHtml = (text) => el("span", "", text).innerHTML;

  function readSoundSetting() {
    try {
      return window.localStorage.getItem(SOUND_KEY) === "on";
    } catch {
      return false; // storage blocked: sound stays opt-in for this page view
    }
  }

  function storeSoundSetting(on) {
    try {
      window.localStorage.setItem(SOUND_KEY, on ? "on" : "off");
    } catch {
      console.info("Trailhead: sound preference is not persisted (storage blocked)");
    }
  }

  /** Black or white, whichever reads better on a #rrggbb background. */
  function inkFor(color) {
    const hex = /^#([0-9a-f]{6})$/i.exec(color || "");
    if (!hex) return "#fff";
    const [r, g, b] = [0, 2, 4].map((i) => {
      const c = parseInt(hex[1].slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 ? "#000" : "#fff";
  }

  function setMessage(key, text) {
    if (text) state.messages.set(key, text);
    else state.messages.delete(key);
    showMessages();
  }

  function showMessages() {
    if (!view) return;
    const texts = [...state.messages.values()];
    view.status.textContent = texts.join(" ");
    view.status.hidden = texts.length === 0;
  }

  // --- loading and mounting --------------------------------------------------

  function appendToHead(node, url) {
    return new Promise((resolve, reject) => {
      node.onload = resolve;
      node.onerror = () => reject(new Error(`could not load ${url}`));
      document.head.appendChild(node);
    });
  }

  function loadStylesheet(href) {
    const link = el("link");
    link.rel = "stylesheet";
    link.href = href;
    return appendToHead(link, href);
  }

  function loadScript(src) {
    const script = el("script");
    script.src = src;
    return appendToHead(script, src);
  }

  let dependencies = null;
  let dependenciesSettled = false;

  function loadDependencies() {
    dependencies ??= (async () => {
      // Leaflet measures its panes on creation, so its stylesheet must be applied first.
      // The page may already link the vendored files; then only the missing ones are loaded.
      if (!document.querySelector('link[href*="vendor/leaflet/leaflet.css"]')) {
        await loadStylesheet(`${STATIC_BASE}vendor/leaflet/leaflet.css`);
      }
      if (!window.L) await loadScript(`${STATIC_BASE}vendor/leaflet/leaflet.js`);
      if (!window.protomapsL) {
        await loadScript(`${STATIC_BASE}vendor/protomaps-leaflet/protomaps-leaflet.js`);
      }
    })().catch((error) => {
      console.error("Trailhead:", error);
      const node = document.getElementById(state.containerId);
      if (node) node.textContent = "The map library could not be loaded.";
    });
    return dependencies;
  }

  function ensureMap() {
    if (!state.containerId || !dependenciesSettled || !window.L) return;
    if (view && view.container.isConnected && view.container.id === state.containerId) return;
    const container = document.getElementById(state.containerId);
    if (!container) return;
    if (view) destroyMap();
    createMap(container);
  }

  /** Mount the map in the element with this id, now or as soon as it appears. */
  function init(containerId) {
    if (state.containerId === null) {
      new MutationObserver(() => {
        if (!view || !view.container.isConnected) ensureMap();
      }).observe(document.documentElement, { childList: true, subtree: true });
    }
    state.containerId = containerId;
    loadDependencies().then(() => {
      dependenciesSettled = true;
      ensureMap();
    });
  }

  function destroyMap() {
    view.resizeObserver.disconnect();
    view.map.remove();
    view = null;
  }

  function createMap(container) {
    const L = window.L;
    const animate = !reducedMotion();
    container.classList.add("th-map");
    container.setAttribute("role", "region");
    container.setAttribute("aria-label", "Route map. Arrow keys pan, plus and minus zoom.");
    const map = L.map(container, {
      zoomAnimation: animate,
      fadeAnimation: animate,
      markerZoomAnimation: animate,
      inertia: animate,
      maxZoom: 19,
      worldCopyJump: true,
    }).setView([0, 0], 2);
    map.attributionControl.setPrefix(false);
    map.createPane("graticule").style.zIndex = 250;
    L.control.scale({ imperial: false }).addTo(map);

    view = {
      map,
      container,
      routeLayer: L.layerGroup().addTo(map),
      hikerLayer: L.layerGroup().addTo(map),
      graticule: L.layerGroup().addTo(map),
      graticuleRenderer: L.svg({ pane: "graticule" }),
      tiles: null,
      tilesKey: null,
      routeBounds: null,
      pendingFit: false,
      hikerMarker: null,
    };
    addControls();
    pauseFollowOnUserMoves();
    map.on("moveend", drawGraticule);
    view.resizeObserver = new ResizeObserver(() => {
      map.invalidateSize({ pan: false });
      if (view.pendingFit) fitRoute();
    });
    view.resizeObserver.observe(container);
    drawRoute();
    view.pendingFit = view.routeBounds !== null;
    fitRoute();
    drawHiker();
    showMessages();
  }

  // --- controls --------------------------------------------------------------

  function addControl(position, node) {
    const L = window.L;
    const control = L.control({ position });
    control.onAdd = () => {
      L.DomEvent.disableClickPropagation(node);
      L.DomEvent.disableScrollPropagation(node);
      return node;
    };
    control.addTo(view.map);
    return node;
  }

  function button(className, text, onClick) {
    const node = el("button", `leaflet-control th-map-btn ${className}`, text);
    node.type = "button";
    node.addEventListener("click", onClick);
    return node;
  }

  function addControls() {
    view.badge = addControl("topright", el("div", "leaflet-control th-badge th-map-badge"));
    view.onlineButton = addControl(
      "topright",
      button("th-map-online", "Load online map", () => {
        state.online = true;
        drawBasemap();
      }),
    );
    view.soundButton = addControl("topright", button("th-map-sound", "", toggleSound));
    view.recentreButton = addControl("bottomright", button("th-map-recentre", "Recentre", recentre));
    view.status = el("div", "th-map-status");
    view.status.setAttribute("role", "status");
    view.container.appendChild(view.status);
    showSoundState();
  }

  function toggleSound() {
    state.sound = !state.sound;
    storeSoundSetting(state.sound);
    if (!state.sound) window.speechSynthesis?.cancel();
    showSoundState();
  }

  function showSoundState() {
    if (!view) return;
    view.soundButton.textContent = state.sound ? "Sound on" : "Sound off";
    view.soundButton.setAttribute("aria-pressed", String(state.sound));
  }

  // --- follow mode -----------------------------------------------------------

  function setFollow(follow) {
    state.follow = follow;
    showRecentreState();
  }

  function showRecentreState() {
    view.recentreButton.hidden = !view.routeBounds && !view.hikerMarker;
    view.recentreButton.classList.toggle("th-paused", !state.follow);
    view.recentreButton.title = state.follow ? "Following your position" : "Following paused";
  }

  function pauseFollowOnUserMoves() {
    const pause = () => setFollow(false);
    view.map.on("dragstart", pause);
    view.container.addEventListener("wheel", pause, { passive: true });
    view.container.addEventListener("dblclick", pause);
    view.container.addEventListener("keydown", (event) => {
      if (event.key.startsWith("Arrow")) pause();
    });
  }

  function recentre() {
    setFollow(true);
    view.map.closePopup();
    if (view.hikerMarker) {
      view.map.panTo(view.hikerMarker.getLatLng(), { animate: !reducedMotion() });
    } else {
      view.pendingFit = true;
      fitRoute();
    }
  }

  function followHiker() {
    const { map, hikerMarker } = view;
    const popup = map._popup;
    if (!state.follow || !hikerMarker || (popup && popup.isOpen())) return;
    const size = map.getSize();
    const point = map.latLngToContainerPoint(hikerMarker.getLatLng());
    const overview = view.routeBounds && map.getBounds().contains(view.routeBounds);
    const marginX = overview ? OVERVIEW_MARGIN_PX : size.x * FOLLOW_MARGIN_RATIO;
    const marginY = overview ? OVERVIEW_MARGIN_PX : size.y * FOLLOW_MARGIN_RATIO;
    const inside =
      point.x >= marginX &&
      point.x <= size.x - marginX &&
      point.y >= marginY &&
      point.y <= size.y - marginY;
    if (!inside) map.panTo(hikerMarker.getLatLng(), { animate: !reducedMotion() });
  }

  // --- basemap ---------------------------------------------------------------

  function boundsOfBbox([west, south, east, north]) {
    return window.L.latLngBounds([south, west], [north, east]);
  }

  /** The offline basemap of the current route, if it overlaps the route at all. */
  function offlineBasemap() {
    const basemap = state.route?.basemap;
    if (!basemap?.url || !view.routeBounds || state.brokenBasemaps.has(basemap.url)) return null;
    if (basemap.bbox && !boundsOfBbox(basemap.bbox).intersects(view.routeBounds)) return null;
    return basemap;
  }

  function drawBasemap() {
    const offline = offlineBasemap();
    const coversRoute =
      offline && (!offline.bbox || boundsOfBbox(offline.bbox).contains(view.routeBounds));
    // An explicit "Load online map" wins only where the offline file is not enough.
    const wantOnline = state.online && !coversRoute;
    const key = wantOnline ? "online" : offline ? offline.url : null;
    if (key !== view.tilesKey) {
      view.tiles?.remove();
      view.tiles = null;
      view.tilesKey = key;
      setMessage("basemap", null);
      setMessage("tiles", null);
      if (wantOnline) addOnlineTiles();
      else if (offline) addOfflineTiles(offline);
    }
    showBasemapState(Boolean(coversRoute));
  }

  function showBasemapState(coversRoute) {
    const label = view.tilesKey === "online" ? "Online map" : "Offline map";
    view.badge.textContent = view.tiles ? label : "Route only";
    view.onlineButton.hidden = coversRoute || view.tilesKey === "online";
    drawGraticule();
  }

  function addOnlineTiles() {
    view.tiles = window.L.tileLayer(OSM_TILES, {
      maxZoom: 19,
      attribution: OSM_CREDIT,
      updateWhenIdle: true,
      keepBuffer: 0,
    });
    view.tiles.on("tileerror", () => setMessage("tiles", "Online map tiles could not be loaded."));
    view.tiles.on("tileload", () => setMessage("tiles", null));
    view.tiles.addTo(view.map);
  }

  /** PMTiles is read with HTTP range requests; check that before trusting the layer. */
  async function checkPmtiles(url) {
    if (!window.protomapsL) throw new Error("the offline map library is not loaded");
    if (new URL(url, location.href).origin !== location.origin) {
      throw new Error("basemap URL is not on this server");
    }
    const controller = new AbortController();
    const response = await fetch(url, {
      headers: { Range: "bytes=0-6" },
      signal: controller.signal,
    });
    if (response.status !== 206) {
      controller.abort();
      throw new Error(`expected a partial response, got HTTP ${response.status}`);
    }
    if ((await response.text()) !== "PMTiles") throw new Error("not a PMTiles file");
  }

  async function addOfflineTiles(basemap) {
    const target = view;
    try {
      await checkPmtiles(basemap.url);
    } catch (error) {
      console.error("Trailhead: offline basemap unavailable", error);
      state.brokenBasemaps.add(basemap.url);
      if (view === target && target.tilesKey === basemap.url) {
        drawBasemap();
        setMessage("basemap", "Offline map could not be loaded; showing the route only.");
      }
      return;
    }
    if (view !== target || target.tilesKey !== basemap.url) return; // superseded meanwhile
    const { leafletLayer, paintRules, labelRules, LineSymbolizer } = window.protomapsL;
    // Footpaths, which a road map barely shows but a walker needs most.
    const footpaths = {
      dataLayer: "roads",
      minzoom: 12,
      filter: (_zoom, feature) => feature.props.kind === "path",
      symbolizer: new LineSymbolizer({ color: "#8a4b1f", width: 1.2, dash: [5, 3] }),
    };
    target.tiles = leafletLayer({
      url: basemap.url,
      paintRules: [...paintRules(FLAVOR), footpaths],
      labelRules: labelRules(FLAVOR, "en"),
      backgroundColor: FLAVOR.background,
      maxDataZoom: basemap.maxzoom,
      maxZoom: 19,
      attribution: basemap.attribution
        ? escapeHtml(basemap.attribution)
        : `${OSM_CREDIT}, <a href="https://protomaps.com">Protomaps</a>`,
    });
    target.tiles.addTo(target.map);
    showBasemapState(!target.routeBounds || boundsOfBbox(basemap.bbox).contains(target.routeBounds));
  }

  /** Latitude/longitude grid, so that a map without tiles still shows scale and motion. */
  function drawGraticule() {
    view.graticule.clearLayers();
    if (view.tiles) return;
    const L = window.L;
    const bounds = view.map.getBounds().pad(0.5);
    const span = bounds.getEast() - bounds.getWest();
    const steps = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 45];
    const step = steps.find((s) => span / s <= 14) ?? 45;
    const style = {
      renderer: view.graticuleRenderer,
      className: "th-graticule",
      interactive: false,
      weight: 1,
    };
    const lines = (from, to, toLine) => {
      for (let i = Math.ceil(from / step); i * step <= to; i += 1) {
        L.polyline(toLine(i * step), style).addTo(view.graticule);
      }
    };
    const south = Math.max(bounds.getSouth(), -85);
    const north = Math.min(bounds.getNorth(), 85);
    lines(south, north, (lat) => [
      [lat, bounds.getWest()],
      [lat, bounds.getEast()],
    ]);
    lines(bounds.getWest(), bounds.getEast(), (lon) => [
      [south, lon],
      [north, lon],
    ]);
  }

  // --- route -----------------------------------------------------------------

  function popupContent(title, rows, badge) {
    const root = el("div", "th-popup");
    root.appendChild(el("strong", "th-popup-title", title));
    if (badge) root.appendChild(el("span", "th-badge th-popup-source", badge));
    for (const row of rows) root.appendChild(el("div", "", row));
    return root;
  }

  function pinMarker(latlon, { glyph, color, title, className, size = 24 }) {
    const L = window.L;
    const pin = el("span", "th-pin-dot", glyph);
    pin.style.background = color;
    pin.style.color = inkFor(color);
    const marker = L.marker(latlon, {
      title,
      icon: L.divIcon({
        className: `th-pin ${className}`,
        html: pin,
        iconSize: [size, size],
        iconAnchor: [size / 2, size / 2],
        popupAnchor: [0, -size / 2],
      }),
    });
    marker.on("add", () => marker.getElement().setAttribute("aria-label", title));
    return marker;
  }

  function addLine(latlngs, color, label) {
    const L = window.L;
    const casing = { color: "#ffffff", weight: 9, opacity: 0.95, interactive: false };
    L.polyline(latlngs, casing).addTo(view.routeLayer);
    const line = L.polyline(latlngs, { color, weight: 4, opacity: 1, className: "th-route-line" });
    if (label) line.bindTooltip(el("span", "", label), { sticky: true });
    line.addTo(view.routeLayer);
  }

  function addCheckpoints(checkpoints) {
    const first = checkpoints[0];
    checkpoints.forEach((cp, i) => {
      if (!isLatLon(cp.lat, cp.lon)) return;
      const end = i === checkpoints.length - 1 && i > 0;
      // On a loop the finish would cover the start.
      if (end && window.L.latLng(cp).distanceTo(first) < LOOP_M) return;
      const rows = [`${formatDistance(cp.dist_m)} from start`];
      if (Number.isFinite(cp.ele)) rows.push(`Elevation ${Math.round(cp.ele)} m`);
      pinMarker([cp.lat, cp.lon], {
        glyph: i === 0 ? "S" : end ? "F" : "",
        color: i === 0 ? "#1f6b45" : end ? "#18221d" : "#ffffff",
        title: cp.name,
        className: "th-checkpoint",
        size: i === 0 || end ? 24 : 12,
      })
        .bindPopup(popupContent(cp.name, rows))
        .addTo(view.routeLayer);
    });
  }

  function addPois(pois) {
    for (const poi of pois) {
      if (!isLatLon(poi.lat, poi.lon)) continue;
      const source = SOURCE_LABELS[poi.source] ?? "Unknown source";
      const name = poi.name || poi.label || poi.type;
      const rows = [poi.label || poi.type];
      if (Number.isFinite(poi.offset_m)) rows.push(`${formatDistance(poi.offset_m)} from route`);
      pinMarker([poi.lat, poi.lon], {
        glyph: poi.icon,
        color: poi.color || "#a78bfa",
        title: `${name} (${poi.label || poi.type}, ${source})`,
        className: `th-poi th-poi-${poi.source === "user" ? "user" : "mapped"}`,
      })
        .bindPopup(popupContent(name, rows, source))
        .addTo(view.routeLayer);
    }
  }

  function routePoints() {
    return (state.route?.points ?? []).filter((p) => isLatLon(p[0], p[1])).map((p) => [p[0], p[1]]);
  }

  function drawRoute() {
    if (!view) return;
    view.routeLayer.clearLayers();
    const latlngs = routePoints();
    view.routeBounds = latlngs.length ? window.L.latLngBounds(latlngs) : null;
    if (latlngs.length) {
      const stages = state.route.stages ?? [];
      if (stages.length) {
        for (const stage of stages) {
          addLine(stage.latlngs, stage.color || ROUTE_COLOR, stage.label);
        }
      } else {
        addLine(latlngs, ROUTE_COLOR, state.route.name);
      }
      addCheckpoints(state.route.checkpoints ?? []);
      addPois(state.route.pois ?? []);
    }
    drawBasemap();
    showRecentreState();
  }

  /** Fit once the container has a size; a hidden tab reports zero. */
  function fitRoute() {
    if (!view.pendingFit || !view.routeBounds) return;
    const size = view.map.getSize();
    if (!size.x || !size.y) return;
    view.pendingFit = false;
    view.map.fitBounds(view.routeBounds, { padding: FIT_PADDING, maxZoom: 17, animate: false });
  }

  /** @param {RoutePayload|string} payload */
  function setRoute(payload) {
    const route = parsePayload(payload, "route");
    if (!route) return;
    setMessage("payload", null);
    const points = route.points ?? [];
    const key = JSON.stringify([route.name, points.length, points[0], points[points.length - 1]]);
    const changed = key !== state.routeKey;
    if (changed && state.routeKey !== null) state.hiker = null;
    state.route = route;
    state.routeKey = key;
    if (!view) return;
    drawRoute();
    if (changed) {
      // Re-sending the same route (a new waypoint, say) must not move the map.
      view.pendingFit = true;
      setFollow(true);
      fitRoute();
    }
    drawHiker();
  }

  // --- hiker -----------------------------------------------------------------

  function hikerPopup(hiker) {
    const rows = [];
    if (Number.isFinite(hiker.dist_m)) rows.push(`${formatDistance(hiker.dist_m)} along route`);
    if (Number.isFinite(hiker.ele)) rows.push(`Elevation ${Math.round(hiker.ele)} m`);
    if (Number.isFinite(hiker.accuracy_m)) rows.push(`Accuracy ${Math.round(hiker.accuracy_m)} m`);
    if (hiker.off_route) rows.push("Off route");
    return popupContent("Your position", rows);
  }

  function drawHiker() {
    if (!view) return;
    const L = window.L;
    const hiker = state.hiker;
    const hadPopup = view.hikerMarker?.isPopupOpen();
    view.hikerLayer.clearLayers();
    view.hikerMarker = null;
    if (!hiker) {
      showRecentreState();
      return;
    }
    const latlng = [hiker.lat, hiker.lon];
    const color = hiker.off_route ? ALERT_COLOR : HIKER_COLOR;
    if (hiker.accuracy_m > 0) {
      L.circle(latlng, {
        radius: hiker.accuracy_m,
        color,
        weight: 1,
        fillOpacity: 0.12,
        interactive: false,
        className: "th-accuracy",
      }).addTo(view.hikerLayer);
    }
    if (hiker.off_route && hiker.snap && isLatLon(...hiker.snap)) {
      L.polyline([latlng, hiker.snap], {
        color: ALERT_COLOR,
        weight: 3,
        dashArray: "6 8",
        interactive: false,
        className: "th-offroute-line",
      }).addTo(view.hikerLayer);
    }
    view.hikerMarker = pinMarker(latlng, {
      glyph: hiker.off_route ? "!" : "",
      color,
      title: hiker.off_route ? "Your position, off route" : "Your position",
      className: hiker.off_route ? "th-hiker th-hiker-off" : "th-hiker",
      size: 22,
    })
      .setZIndexOffset(1000)
      .bindPopup(hikerPopup(hiker), { autoPan: false })
      .addTo(view.hikerLayer);
    if (hadPopup) view.hikerMarker.openPopup();
    showRecentreState();
    followHiker();
  }

  /** @param {HikerPayload|{clear: number}|string} payload */
  function setHiker(payload) {
    const hiker = parsePayload(payload, "position");
    if (hiker?.clear) {
      state.hiker = null;
      drawHiker();
      return;
    }
    if (!hiker || !isLatLon(hiker.lat, hiker.lon)) return;
    setMessage("payload", null);
    state.hiker = hiker;
    drawHiker();
  }

  // --- speech ----------------------------------------------------------------

  /**
   * Announce an alert once per id. Ids are consumed even while sound is off, so that
   * enabling sound later does not replay stale alerts.
   * @param {{id: string|number, text: string}|string} payload
   */
  function setSpeech(payload) {
    const speech = parsePayload(payload, "alert");
    if (!speech?.text || speech.id === undefined || speech.id === null) return;
    const id = String(speech.id);
    if (state.spoken.has(id)) return;
    state.spoken.add(id);
    if (state.spoken.size > 200) state.spoken.delete(state.spoken.values().next().value);
    // Browsers refuse (and log) vibration before the first user gesture.
    if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.([200, 100, 200]);
    if (state.sound && window.speechSynthesis) {
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(String(speech.text)));
    }
  }

  // --- GPS -------------------------------------------------------------------

  const GPS_ERRORS = {
    permission_denied: "Location permission denied. Allow location access to track your position.",
    unavailable: "Your position is currently unavailable.",
    timeout: "Waiting for a GPS fix is taking longer than expected.",
    unsupported: "This browser does not support location.",
    insecure: "Location needs HTTPS or localhost.",
  };
  const watch = { id: null, lastMs: -Infinity, onFix: null };

  function reportGpsError(code) {
    /** @type {GpsError} */
    const error = { code, message: GPS_ERRORS[code] };
    setMessage("gps", error.message);
    window.dispatchEvent(new CustomEvent("trailhead:gps-error", { detail: error }));
  }

  function handlePosition(position) {
    const now = performance.now();
    if (watch.id === null || now - watch.lastMs < GPS_INTERVAL_MS) return;
    watch.lastMs = now;
    setMessage("gps", null);
    const c = position.coords;
    watch.onFix?.({
      lat: c.latitude,
      lon: c.longitude,
      ele: c.altitude ?? null,
      acc: c.accuracy,
      heading: Number.isFinite(c.heading) ? c.heading : null,
      t: position.timestamp,
    });
  }

  function handlePositionError(error) {
    if (watch.id === null) return;
    if (error.code === error.PERMISSION_DENIED) {
      gps.stop();
      reportGpsError("permission_denied");
    } else {
      reportGpsError(error.code === error.TIMEOUT ? "timeout" : "unavailable");
    }
  }

  const gps = {
    /**
     * Watch the position, at most one fix per second.
     * @param {(fix: GpsFix) => void} onFix
     * @returns {boolean} false when tracking cannot start (see the status region).
     */
    start(onFix) {
      watch.onFix = onFix;
      if (watch.id !== null) return true;
      if (!window.isSecureContext) {
        reportGpsError("insecure");
        return false;
      }
      if (!navigator.geolocation) {
        reportGpsError("unsupported");
        return false;
      }
      setMessage("gps", null);
      watch.lastMs = -Infinity;
      watch.id = navigator.geolocation.watchPosition(handlePosition, handlePositionError, {
        enableHighAccuracy: true,
        maximumAge: 1000,
        timeout: 15000,
      });
      return true;
    },
    stop() {
      if (watch.id !== null) navigator.geolocation.clearWatch(watch.id);
      watch.id = null;
      watch.onFix = null;
      setMessage("gps", null);
    },
    get active() {
      return watch.id !== null;
    },
  };

  window.Trailhead = { init, setRoute, setHiker, setSpeech, gps };

  // Gradio adds this script after its own start-up, so the first calls can come before it. The
  // page queues every call as [method, argument]; from here on they run at once.
  const run = ([method, argument]) => window.Trailhead[method](argument);
  const waiting = window.trailheadCalls || [];
  window.trailheadCalls = { push: run };
  waiting.forEach(run);
})();
