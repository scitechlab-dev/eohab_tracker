/* =========================================================================
   Monitoreo HAB — vista única
   Mapa a pantalla completa + panel para agregar puntos + filtros + tabla.
   ========================================================================= */

/* ---------- Capas base (tipos de mapa) ---------- */
const baseLayers = {
    "Oscuro": L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
        attribution: "&copy; OpenStreetMap &copy; CARTO", subdomains: "abcd", maxZoom: 20,
    }),
    "Claro": L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
        attribution: "&copy; OpenStreetMap &copy; CARTO", subdomains: "abcd", maxZoom: 20,
    }),
    "Satélite": L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
        attribution: "Tiles &copy; Esri — Source: Esri, Maxar, Earthstar Geographics", maxZoom: 19,
    }),
    "Relieve": L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenTopoMap (CC-BY-SA) &copy; OpenStreetMap", maxZoom: 17,
    }),
    "Calles": L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap", maxZoom: 19,
    }),
};

const map = L.map("map", {
    zoomControl: true,
    layers: [baseLayers["Oscuro"]],
}).setView([13.6929, -89.2182], 8);

// Expandido en PC (se ven los tipos de mapa); colapsado en celular (se toca para abrir).
const isMobile = window.matchMedia("(max-width: 760px)").matches;
const layerControl = L.control.layers(baseLayers, {}, { position: "topright", collapsed: isMobile }).addTo(map);

// Encabezado "Tipo de mapa" dentro del control de capas.
(function labelLayerControl() {
    const form = layerControl._container.querySelector(".leaflet-control-layers-list");
    if (form && !form.querySelector(".layers-title")) {
        const title = document.createElement("div");
        title.className = "layers-title";
        title.textContent = "Tipo de mapa";
        form.insertBefore(title, form.firstChild);
    }
})();

/* ---------- Capas de datos ----------
   Todo lo que se puede pintar sobre el mapa vive en una capa registrada en el
   control de capas, de modo que "Mostrar todo" / "Ocultar todo" gobiernen la
   vista completa y no solo el clima.

   · sitios y trayectorias  → lo que genera el propio proyecto
   · aterrizajes (calor)    → agregado de las simulaciones filtradas
   · precipitación/temperatura/viento → malla GFS de NOAA vía Open-Meteo */
const siteMarkersLayer = L.layerGroup();
const trajectoryLayer = L.layerGroup();
const precipLayer = L.layerGroup();
const windLayer = L.layerGroup();
const tempLayer = L.layerGroup();
const heatLayer = L.heatLayer([], { radius: 26, blur: 20, minOpacity: 0.35, maxZoom: 12 });
// Radio máximo de operación AAC alrededor de cada punto de lanzamiento.
const aacRadiusLayer = L.layerGroup();

/* Radio máximo regulatorio AAC (millas náuticas): el aterrizaje debe caer
   dentro de este círculo alrededor del punto de lanzamiento. 1 nm = 1852 m. */
const AAC_RADIUS_NM = 5;

/* [etiqueta, capa, visible al abrir] — el orden es el del control de capas. */
const OVERLAYS = [
    ["Sitios monitoreados", siteMarkersLayer, true],
    [`Radio AAC (${AAC_RADIUS_NM} nm)`, aacRadiusLayer, true],
    ["Trayectorias", trajectoryLayer, true],
    ["Aterrizajes (mapa de calor)", heatLayer, false],
    ["Precipitación NOAA", precipLayer, true],
    ["Temperatura NOAA", tempLayer, false],
    ["Viento NOAA", windLayer, false],
];

/* El mapa de calor responde a los MISMOS filtros que la tabla: sin filtros el
   servidor devuelve el cache del histórico completo; con filtros lo recalcula
   sobre ese subconjunto. Así tabla, trayectorias y calor cuentan lo mismo. */
async function loadHeatmap() {
    const note = document.getElementById("heat-note");
    try {
        const params = buildFilterParams();
        const resp = await fetch(`/api/heatmap?${params.toString()}`);
        if (!resp.ok) return;
        const data = await resp.json();
        const pts = (data.points || []).map((p) => [p[0], p[1], p[2]]);
        heatLayer.setLatLngs(pts);
        heatLayer.setOptions({ max: data.max || 1 });
        if (note) {
            note.textContent = data.count
                ? `Mapa de calor: ${data.count} aterrizaje(s) en ${data.cells} celda(s)` +
                  `${data.filtered ? " con los filtros actuales" : " (histórico completo)"}.`
                : "Mapa de calor: sin aterrizajes para los filtros actuales.";
        }
    } catch (e) {
        console.warn("Mapa de calor no disponible:", e);
    }
}

function precipColor(pct) {
    // Escala de azules → violeta según probabilidad de lluvia.
    if (pct == null) return null;
    if (pct < 10) return null;
    if (pct < 30) return "#2a6fdb";
    if (pct < 50) return "#3aa0ff";
    if (pct < 70) return "#5ad1c4";
    if (pct < 90) return "#f5b942";
    return "#ff6b6b";
}

function tempColor(c) {
    // Escala frío (azul) → calor (rojo), en °C.
    if (c == null) return "#888";
    if (c < 22) return "#4575b4";
    if (c < 26) return "#74add1";
    if (c < 30) return "#fee090";
    if (c < 34) return "#fdae61";
    if (c < 38) return "#f46d43";
    return "#d73027";
}

function buildWeatherGrid(grid) {
    precipLayer.clearLayers();
    windLayer.clearLayers();
    tempLayer.clearLayers();
    const pts = grid.points;
    if (!pts.length) return;

    // Tamaño de celda a partir del espaciado de la malla.
    const lats = [...new Set(pts.map((p) => p.latitude))].sort((a, b) => a - b);
    const lons = [...new Set(pts.map((p) => p.longitude))].sort((a, b) => a - b);
    const dLat = (lats[1] - lats[0]) / 2 || 0.12;
    const dLon = (lons[1] - lons[0]) / 2 || 0.2;

    pts.forEach((p) => {
        const color = precipColor(p.rain_probability_pct);
        if (color) {
            L.rectangle(
                [[p.latitude - dLat, p.longitude - dLon], [p.latitude + dLat, p.longitude + dLon]],
                { stroke: true, weight: 0.5, color: color, fillColor: color, fillOpacity: 0.42 }
            ).bindPopup(
                `<strong>Lluvia ${p.rain_probability_pct}%</strong><br>` +
                `Acum.: ${p.precipitation_mm} mm · Máx: ${p.temperature_max_c}°C<br>` +
                `Viento: ${p.wind_speed_kmh} km/h`
            ).addTo(precipLayer);
        }

        // Temperatura: celda coloreada + número de °C.
        const tc = tempColor(p.temperature_max_c);
        L.rectangle(
            [[p.latitude - dLat, p.longitude - dLon], [p.latitude + dLat, p.longitude + dLon]],
            { stroke: true, weight: 0.5, color: tc, fillColor: tc, fillOpacity: 0.45 }
        ).bindPopup(`<strong>${p.temperature_max_c}°C (máx)</strong><br>Lluvia ${p.rain_probability_pct}% · Viento ${p.wind_speed_kmh} km/h`)
         .addTo(tempLayer);
        L.marker([p.latitude, p.longitude], {
            interactive: false,
            icon: L.divIcon({
                className: "temp-label",
                html: `${Math.round(p.temperature_max_c)}°`,
                iconSize: [28, 16], iconAnchor: [14, 8],
            }),
        }).addTo(tempLayer);

        // Flecha de viento (apunta hacia donde sopla; dir = de dónde viene).
        const arrow = L.divIcon({
            className: "wind-arrow",
            html: `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"
                        style="transform:rotate(${p.wind_direction_deg + 180}deg)">
                     <path d="M12 3.6V20.4M12 3.6 7.1 9.2M12 3.6l4.9 5.6" fill="none"
                           stroke="currentColor" stroke-width="2.2"
                           stroke-linecap="round" stroke-linejoin="round"/>
                   </svg>`,
            iconSize: [20, 20], iconAnchor: [10, 10],
        });
        L.marker([p.latitude, p.longitude], { icon: arrow, interactive: true })
            .bindPopup(`Viento ${p.wind_speed_kmh} km/h desde ${p.wind_direction_deg}°`)
            .addTo(windLayer);
    });
}

/* ---------- Registro de capas + control "Mostrar / Ocultar todo" ----------
   Leaflet reconstruye la lista de capas cuando cambia el estado (_update vacía
   solo las dos listas internas), así que el rótulo y la botonera se añaden al
   formulario contenedor: sobreviven a esos redibujados. */
function registerOverlays() {
    OVERLAYS.forEach(([name, layer, visible]) => {
        layerControl.addOverlay(layer, name);
        if (visible) layer.addTo(map);
    });

    const list = layerControl._container.querySelector(".leaflet-control-layers-list");
    if (!list || list.querySelector(".layers-actions")) return;

    const title = document.createElement("div");
    title.className = "layers-title";
    title.textContent = "Capas de datos";
    list.insertBefore(title, layerControl._overlaysList);

    const actions = document.createElement("div");
    actions.className = "layers-actions";
    [["Mostrar todo", true], ["Ocultar todo", false]].forEach(([label, visible]) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "layers-btn";
        btn.dataset.visible = String(visible);
        btn.textContent = label;
        btn.addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            setAllOverlays(visible);
        });
        actions.appendChild(btn);
    });
    list.appendChild(actions);

    map.on("overlayadd overlayremove", updateLayerActions);
    updateLayerActions();
}

function setAllOverlays(visible) {
    OVERLAYS.forEach(([, layer]) => {
        if (visible && !map.hasLayer(layer)) map.addLayer(layer);
        else if (!visible && map.hasLayer(layer)) map.removeLayer(layer);
    });
    updateLayerActions();
}

/* Deshabilita el botón que ya no haría nada (todo visible / todo oculto). */
function updateLayerActions() {
    const shown = OVERLAYS.filter(([, layer]) => map.hasLayer(layer)).length;
    document.querySelectorAll(".layers-btn").forEach((btn) => {
        const wantsVisible = btn.dataset.visible === "true";
        btn.disabled = wantsVisible ? shown === OVERLAYS.length : shown === 0;
    });
}

/* Fecha de HOY en la zona horaria del usuario. `toISOString()` da la fecha
   UTC: en El Salvador (UTC−6) a partir de las 18:00 locales devolvía el día
   siguiente, así que el clima "de hoy" era el de mañana toda la tarde. */
function todayLocalISO() {
    const now = new Date();
    return new Date(now.getTime() - now.getTimezoneOffset() * 60000)
        .toISOString().slice(0, 10);
}

async function loadWeatherGrid() {
    try {
        const today = todayLocalISO();
        const resp = await fetch(`/api/weather/grid?date=${today}`);
        if (!resp.ok) return;
        buildWeatherGrid(await resp.json());
    } catch (e) {
        console.warn("Malla meteorológica no disponible:", e);
    }
}

/* Recuerda el último tipo de mapa elegido */
const savedBase = localStorage.getItem("hab-base");
if (savedBase && baseLayers[savedBase]) {
    map.eachLayer((l) => { if (l instanceof L.TileLayer) map.removeLayer(l); });
    baseLayers[savedBase].addTo(map);
}
map.on("baselayerchange", (e) => localStorage.setItem("hab-base", e.name));

/* ---------- Estado ---------- */
let pickMarker = null;

/* Multi-trayectoria: varias trayectorias superpuestas a la vez, cada una con
   su color, para correlacionarlas de un vistazo con el mapa de calor. */
const TRAJ_COLORS = [
    "#6fe3c4", "#4fa3ff", "#f5b942", "#ff6b6b", "#b78cff",
    "#57d38c", "#ff9f5a", "#4dd2e6", "#e879f9", "#a3e635",
];
let colorCursor = 0;
const activeTrajectories = new Map(); // simId -> { layerGroup, color, latlngs, row }
let currentSims = [];                 // filas que hay ahora mismo en la tabla

function nextColor() {
    const c = TRAJ_COLORS[colorCursor % TRAJ_COLORS.length];
    colorCursor += 1;
    return c;
}

const siteIcon = L.divIcon({
    className: "",
    html: '<div style="width:14px;height:14px;border-radius:50% 50% 50% 0;background:#4fa3ff;border:2px solid #fff;transform:rotate(-45deg);box-shadow:0 2px 6px rgba(0,0,0,.5)"></div>',
    iconSize: [16, 16],
    iconAnchor: [8, 14],
});

function landingIcon(color) {
    return L.divIcon({
        className: "",
        html: `<div style="width:14px;height:14px;border-radius:50% 50% 50% 0;background:${color};border:2px solid #fff;transform:rotate(-45deg);box-shadow:0 2px 6px rgba(0,0,0,.5)"></div>`,
        iconSize: [16, 16],
        iconAnchor: [8, 14],
    });
}

/* ---------- Toast ---------- */
function toast(msg, kind = "ok") {
    let el = document.querySelector(".toast");
    if (!el) {
        el = document.createElement("div");
        el.className = "toast";
        document.body.appendChild(el);
    }
    el.className = `toast ${kind} show`;
    el.textContent = msg;
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), 3600);
}

/* ---------- Estado / clima / resumen ---------- */
async function loadStatus() {
    try {
        const resp = await fetch("/api/status");
        const data = await resp.json();
        const chip = document.getElementById("chip-noaa");
        const text = chip.querySelector(".chip-text");
        if (data.noaa_reachable) {
            // Dataset sano: el ciclo vigente no debería llevar más de ~12 h
            // publicado (NOAA publica 4 ciclos/día). Si pasa, el pipeline
            // updater→Tawhiri está parado y el chip se pone en rojo.
            const validity = data.noaa_dataset_validity;
            const ageH = validity ? (Date.now() - new Date(validity).getTime()) / 36e5 : null;
            if (ageH != null && Number.isFinite(ageH) && ageH > 12) {
                chip.classList.add("bad"); chip.classList.remove("ok");
                chip.title = `El dataset NOAA tiene ${Math.floor(ageH)} h: el updater puede estar fallando`;
                text.textContent = `Dataset viejo (${Math.floor(ageH)} h)`;
            } else {
                chip.classList.add("ok"); chip.classList.remove("bad");
                chip.title = "Vigencia del dataset NOAA / Tawhiri";
                // El rótulo del chip ya dice "NOAA": aquí solo va la vigencia.
                text.textContent = validity ?? "vigente";
            }
        } else {
            chip.classList.add("bad"); chip.classList.remove("ok");
            text.textContent = "Tawhiri sin contacto";
        }
        document.querySelector("#chip-summary .chip-text").textContent =
            `${data.sites_count} sitios · ${data.simulations_count} sims`;
    } catch {
        document.querySelector("#chip-noaa .chip-text").textContent = "Estado no disponible";
    }
}

async function loadWeather() {
    const today = todayLocalISO();
    const el = document.querySelector("#chip-weather .chip-text");
    try {
        const resp = await fetch(`/api/weather?date=${today}`);
        if (!resp.ok) { el.textContent = "Clima sin datos"; return; }
        const w = await resp.json();
        el.textContent = `${w.temperature_min_c}–${w.temperature_max_c}°C · lluvia ${w.rain_probability_pct}%`;
    } catch {
        el.textContent = "Clima sin datos";
    }
}

/* ---------- Sitios ---------- */
async function loadSites() {
    const resp = await fetch("/api/sites");
    const sites = await resp.json();
    const select = document.getElementById("f-site");
    const urlSite = new URLSearchParams(window.location.search).get("site");

    // preserva la opción "Todos"
    select.innerHTML = '<option value="">Todos</option>';
    siteMarkersLayer.clearLayers();

    Object.entries(sites).forEach(([nickname, site]) => {
        const opt = document.createElement("option");
        opt.value = nickname;
        opt.textContent = nickname;
        if (nickname === urlSite) opt.selected = true;
        select.appendChild(opt);

        L.marker([site.latitude, site.longitude], { icon: siteIcon })
            .bindPopup(
                `<strong>${nickname}</strong><br>` +
                `Burst: ${site.burst_altitude} m<br>` +
                `Ascenso: ${site.ascent_rate} m/s · Descenso: ${site.descent_rate} m/s`
            )
            .addTo(siteMarkersLayer);

        // Círculo del radio máximo AAC alrededor del punto de lanzamiento.
        L.circle([site.latitude, site.longitude], {
            radius: AAC_RADIUS_NM * 1852,
            color: "#f5b942", weight: 1.5, dashArray: "6 6",
            fillColor: "#f5b942", fillOpacity: 0.05,
        })
            .bindPopup(`<strong>${nickname}</strong><br>Radio máximo AAC: ${AAC_RADIUS_NM} nm`)
            .addTo(aacRadiusLayer);
    });

    // Comparte el catálogo con los paneles de fiabilidad y AAC.
    fillAccuracySites(sites);
    fillAacSites(sites);

    if (urlSite && sites[urlSite]) {
        map.setView([sites[urlSite].latitude, sites[urlSite].longitude], 9);
    }
    return sites;
}

/* ---------- Filtros ---------- */
function buildFilterParams() {
    const params = new URLSearchParams();
    const fields = {
        site: "f-site", day_offset: "f-day-offset",
        trajectory_date_from: "f-traj-date-from", trajectory_date_to: "f-traj-date-to",
        balloon_model: "f-balloon-model", payload_mass_g: "f-payload-mass",
        diameter_min: "f-diameter-min", diameter_max: "f-diameter-max",
    };
    for (const [key, id] of Object.entries(fields)) {
        const val = document.getElementById(id).value;
        if (val) params.set(key, val);
    }
    return params;
}

/* La tabla se sirve paginada: el servidor devuelve como mucho PAGE_SIZE filas
   (las más recientes) y el total real en la cabecera X-Total-Count. El mapa de
   calor y la evaluación AAC sí trabajan sobre el subconjunto completo, así que
   el recorte solo afecta a lo que se dibuja, no a la estadística. */
const PAGE_SIZE = 500;

async function loadSimulations() {
    const params = buildFilterParams();
    params.set("limit", String(PAGE_SIZE));
    const resp = await fetch(`/api/simulations?${params.toString()}`);
    const sims = await resp.json();
    const total = Number(resp.headers.get("X-Total-Count") || sims.length);

    // El mapa de calor describe el mismo subconjunto que la tabla.
    loadHeatmap();

    currentSims = sims;
    const tbody = document.querySelector("#sim-table tbody");
    tbody.innerHTML = "";
    document.getElementById("sim-count").textContent =
        total > sims.length ? `${sims.length} de ${total}` : String(sims.length);
    document.getElementById("sim-empty").classList.toggle("show", sims.length === 0);

    const truncNote = document.getElementById("sim-truncated");
    if (truncNote) {
        truncNote.textContent = total > sims.length
            ? `Mostrando las ${sims.length} simulaciones más recientes de ${total}. ` +
              `Acota con los filtros para ver el resto; el mapa de calor y la pestaña AAC ` +
              `sí usan las ${total}.`
            : "";
        truncNote.classList.toggle("show", total > sims.length);
    }

    // Al recargar la lista, las trayectorias dibujadas ya no aplican: limpiar.
    clearTrajectories();

    // Las filas se montan en un fragmento y se insertan de una vez: añadirlas
    // al tbody una a una fuerza un reflow por fila (cientos por recarga).
    const fragment = document.createDocumentFragment();
    sims.forEach((sim) => {
        const tr = document.createElement("tr");
        tr.dataset.simId = sim.id;
        tr.innerHTML = `
            <td class="col-show"><span class="traj-check" role="checkbox" aria-checked="false" tabindex="0" title="Mostrar/ocultar en el mapa"></span></td>
            <td>${sim.id}</td><td>${sim.site_nickname}</td>
            <td>${sim.execution_date}</td><td>${sim.trajectory_date}</td><td>+${sim.day_offset}</td>
            <td>${sim.launch_time}</td><td>${sim.balloon_model}</td><td>${sim.payload_mass_g}</td>
            <td>${sim.diameter_nm ? sim.diameter_nm.toFixed(2) : "-"}</td><td>${sim.dataset_validity}</td>`;
        // Clic en la fila enfoca esa trayectoria (y la muestra si no lo estaba).
        tr.addEventListener("click", (e) => {
            if (e.target.closest(".traj-check")) return; // el check se maneja aparte
            focusTrajectory(sim);
        });
        // Clic en la casilla: alternar sin cambiar el zoom.
        const check = tr.querySelector(".traj-check");
        check.addEventListener("click", (e) => { e.stopPropagation(); toggleTrajectory(sim, tr); });
        check.addEventListener("keydown", (e) => {
            if (e.key === " " || e.key === "Enter") { e.preventDefault(); toggleTrajectory(sim, tr); }
        });
        fragment.appendChild(tr);
    });
    tbody.appendChild(fragment);

    // Comodidad: mostrar y enfocar la primera simulación de la lista.
    if (sims.length) focusTrajectory(sims[0]);
}

async function drawTrajectory(sim, color) {
    // Si el usuario había ocultado la capa, pedir una trayectoria la reactiva:
    // dibujar algo que no se ve sería una acción sin respuesta visible.
    if (!map.hasLayer(trajectoryLayer)) map.addLayer(trajectoryLayer);
    const resp = await fetch(`/api/simulations/${sim.id}/trajectory`);
    const data = await resp.json();
    const latlngs = data.trajectory.map((p) => [parseFloat(p.latitude), parseFloat(p.longitude)]);
    const layerGroup = L.layerGroup();

    L.polyline(latlngs, { color, weight: 3, opacity: 0.9 }).addTo(layerGroup);
    L.circleMarker(latlngs[0], { radius: 6, color: "#fff", fillColor: color, fillOpacity: 1, weight: 2 })
        .bindPopup(`<strong>${sim.site_nickname}</strong> · lanzamiento<br>Trayectoria ${sim.trajectory_date} (+${sim.day_offset}d)`)
        .addTo(layerGroup);

    const landing = data.trajectory[data.trajectory.length - 1];
    L.marker([parseFloat(landing.latitude), parseFloat(landing.longitude)], { icon: landingIcon(color) })
        .bindPopup(`<strong>${sim.site_nickname}</strong> · aterrizaje (+${sim.day_offset}d)<br>Diámetro: ${sim.diameter_nm != null ? Number(sim.diameter_nm).toFixed(2) : "—"} nm`)
        .addTo(layerGroup);

    // Todas las trayectorias cuelgan de una sola capa: se pueden ocultar en
    // bloque desde el control de capas sin perder la selección de la tabla.
    trajectoryLayer.addLayer(layerGroup);
    return { layerGroup, latlngs };
}

function rowFor(simId) {
    return document.querySelector(`#sim-table tbody tr[data-sim-id="${simId}"]`);
}

/* Dibuja una trayectoria si no estaba ya en el mapa. Punto único de entrada:
   lo usan la casilla, el clic en la fila y la selección masiva. */
async function showTrajectory(sim, tr) {
    const existing = activeTrajectories.get(sim.id);
    if (existing) return existing;
    const row = tr || rowFor(sim.id);
    const color = nextColor();
    const { layerGroup, latlngs } = await drawTrajectory(sim, color);
    const entry = { layerGroup, color, latlngs, row };
    activeTrajectories.set(sim.id, entry);
    if (row) markRow(row, color);
    updateTrajToolbar();
    return entry;
}

/* Alterna una trayectoria en el mapa sin mover la vista. */
async function toggleTrajectory(sim, tr) {
    if (activeTrajectories.has(sim.id)) {
        removeTrajectory(sim.id);
        return;
    }
    await showTrajectory(sim, tr);
}

/* Muestra la trayectoria (si no lo estaba) y ajusta la vista a ella. */
async function focusTrajectory(sim) {
    const entry = await showTrajectory(sim);
    if (entry && entry.latlngs.length) {
        map.fitBounds(entry.latlngs, { padding: [60, 60], maxZoom: 11 });
    }
}

/* ---------- Selección masiva de filas ----------
   La casilla de la cabecera marca/desmarca todas las filas de la tabla. Cada
   trayectoria es una petición y un polígono más en el mapa, así que se dibujan
   por tandas (para no disparar cientos de peticiones a la vez). No hay tope:
   se pueden mostrar todas las filas del resultado filtrado. */
const BULK_BATCH = 6;
let bulkBusy = false;

async function showAllTrajectories() {
    const pending = currentSims.filter((sim) => !activeTrajectories.has(sim.id));
    if (!pending.length) return;

    for (let i = 0; i < pending.length; i += BULK_BATCH) {
        await Promise.all(
            pending.slice(i, i + BULK_BATCH).map((sim) => showTrajectory(sim).catch(() => null))
        );
    }
    toast(`${pending.length} trayectoria(s) añadidas al mapa.`, "ok");
}

async function toggleAllTrajectories() {
    if (bulkBusy) return;
    const master = document.getElementById("traj-check-all");
    const allShown = currentSims.length > 0 &&
        currentSims.every((sim) => activeTrajectories.has(sim.id));

    bulkBusy = true;
    if (master) master.setAttribute("aria-busy", "true");
    try {
        if (allShown) clearTrajectories();
        else await showAllTrajectories();
    } finally {
        bulkBusy = false;
        if (master) master.removeAttribute("aria-busy");
        updateTrajToolbar();
    }
}

function removeTrajectory(simId) {
    const entry = activeTrajectories.get(simId);
    if (!entry) return;
    trajectoryLayer.removeLayer(entry.layerGroup);
    if (entry.row) unmarkRow(entry.row);
    activeTrajectories.delete(simId);
    updateTrajToolbar();
}

function clearTrajectories() {
    for (const simId of [...activeTrajectories.keys()]) removeTrajectory(simId);
    colorCursor = 0;
}

function markRow(tr, color) {
    tr.classList.add("is-shown");
    tr.style.setProperty("--row-color", color);
    const check = tr.querySelector(".traj-check");
    if (check) { check.style.background = color; check.setAttribute("aria-checked", "true"); }
}

function unmarkRow(tr) {
    tr.classList.remove("is-shown");
    tr.style.removeProperty("--row-color");
    const check = tr.querySelector(".traj-check");
    if (check) { check.style.background = ""; check.setAttribute("aria-checked", "false"); }
}

function updateTrajToolbar() {
    const n = activeTrajectories.size;
    const shown = document.getElementById("traj-shown");
    const clearBtn = document.getElementById("traj-clear");
    shown.querySelector(".traj-shown-n").textContent = n;
    shown.hidden = n === 0;
    clearBtn.hidden = n === 0;

    // Casilla maestra: marcada si están todas las filas de la tabla, "mixed" si
    // solo algunas. Es el mismo tri-estado de cualquier tabla con selección.
    const master = document.getElementById("traj-check-all");
    if (!master) return;
    const total = currentSims.length;
    const inTable = currentSims.filter((sim) => activeTrajectories.has(sim.id)).length;
    master.setAttribute("aria-checked", total && inTable === total ? "true" : inTable ? "mixed" : "false");
    master.setAttribute("aria-disabled", total ? "false" : "true");
}

/* ---------- Globos (para el form de alta) ---------- */
const targetModeLabels = {
    burst_altitude: "Altitud de burst objetivo (m)",
    ascent_rate: "Tasa de ascenso objetivo (m/s)",
};

async function loadBalloons() {
    const resp = await fetch("/api/balloons");
    const balloons = await resp.json();
    const select = document.getElementById("balloon_model");
    const byManufacturer = {};
    Object.entries(balloons).forEach(([code, info]) => {
        (byManufacturer[info.manufacturer] ||= []).push([code, info]);
    });
    Object.entries(byManufacturer).forEach(([manufacturer, entries]) => {
        const group = document.createElement("optgroup");
        group.label = manufacturer;
        entries.sort((a, b) => a[1].mass_g - b[1].mass_g);
        entries.forEach(([code, info]) => {
            const opt = document.createElement("option");
            opt.value = code;
            opt.textContent = `${info.label} (${info.mass_g} g)`;
            group.appendChild(opt);
        });
        select.appendChild(group);
    });
}

document.getElementById("target_mode").addEventListener("change", (ev) => {
    document.getElementById("target_value_label").textContent = targetModeLabels[ev.target.value];
});

/* ---------- Click en el mapa para fijar ubicación ---------- */
const pickIcon = L.divIcon({ className: "", html: '<div class="pin-pulse"></div>', iconSize: [18, 18], iconAnchor: [9, 9] });

function setPick(lat, lng) {
    document.getElementById("latitude").value = lat.toFixed(6);
    document.getElementById("longitude").value = lng.toFixed(6);
    if (pickMarker) pickMarker.setLatLng([lat, lng]);
    else pickMarker = L.marker([lat, lng], { icon: pickIcon, zIndexOffset: 1000 }).addTo(map);
}

map.on("click", (e) => {
    const addActive = document.querySelector('.tab[data-tab="add"]').classList.contains("is-active");
    if (addActive) setPick(e.latlng.lat, e.latlng.lng);
});

// si el usuario escribe coordenadas a mano, mueve el pin
["latitude", "longitude"].forEach((id) => {
    document.getElementById(id).addEventListener("change", () => {
        const lat = parseFloat(document.getElementById("latitude").value);
        const lng = parseFloat(document.getElementById("longitude").value);
        if (!Number.isNaN(lat) && !Number.isNaN(lng)) setPick(lat, lng);
    });
});

/* ---------- Alta de sitio ---------- */
document.getElementById("add-site-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = document.getElementById("add-submit");
    const errEl = document.getElementById("form-error");
    const resultEl = document.getElementById("form-result");
    errEl.textContent = "";

    const payload = {};
    for (const id of ["nickname", "latitude", "longitude", "launch_altitude", "balloon_model",
                      "gas", "payload_mass_g", "target_mode", "target_value", "parachute_diameter_m"]) {
        payload[id] = document.getElementById(id).value;
    }

    btn.disabled = true;
    btn.textContent = "Simulando…";
    try {
        // Alta pública: cualquier visitante puede proponer un sitio a monitorear.
        const resp = await fetch("/api/sites", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) {
            errEl.textContent = data.error || "Error desconocido.";
            return;
        }
        // La simulación corre en segundo plano en el servidor (no bloquea la
        // petición): se avisa y se vuelve a consultar cuando ya debe haber resultados.
        const simMsg = data.simulations_scheduled
            ? "Simulaciones en curso: aparecerán en la tabla en unos segundos."
            : `${(data.simulations || []).length} simulación(es) generadas.`;
        resultEl.innerHTML = `
            <strong>“${data.nickname}” guardado.</strong><br>
            Ascenso ${data.site.ascent_rate} m/s · Burst ${data.site.burst_altitude} m ·
            Descenso ${data.site.descent_rate} m/s · Neck lift ${data.site.neck_lift_g} g<br>
            ${simMsg}
            ${data.warning ? "<br>Aviso: " + data.warning : ""}`;
        resultEl.classList.add("show");
        toast(`Punto “${data.nickname}” agregado · simulando…`, "ok");

        // refresca todo sin recargar la página
        if (pickMarker) { map.removeLayer(pickMarker); pickMarker = null; }
        ev.target.reset();
        document.getElementById("launch_altitude").value = "0";
        await loadSites();
        document.getElementById("f-site").value = data.nickname;
        await loadSimulations();
        await loadStatus();
        await loadHeatmap();
        // Reconsultar cuando la simulación en background previsiblemente terminó.
        [25000, 75000].forEach((t) => setTimeout(() => {
            loadSimulations(); loadHeatmap(); loadStatus();
        }, t));
    } catch (e) {
        errEl.textContent = "No se pudo contactar al servidor.";
    } finally {
        btn.disabled = false;
        btn.textContent = "Guardar punto y simular";
    }
});

/* ---------- Tabs ---------- */
document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((t) => t.classList.remove("is-active"));
        document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("is-active"));
        tab.classList.add("is-active");
        document.querySelector(`.tab-pane[data-pane="${tab.dataset.tab}"]`).classList.add("is-active");
    });
});

/* ---------- Toggle del panel lateral ---------- */
const panel = document.getElementById("side-panel");
const toggle = document.getElementById("panel-toggle");
toggle.addEventListener("click", () => {
    panel.classList.toggle("collapsed");
    toggle.textContent = panel.classList.contains("collapsed") ? "›" : "‹";
    setTimeout(() => map.invalidateSize(), 300);
});

/* ---------- Drawer de simulaciones ---------- */
const drawer = document.getElementById("sim-drawer");
document.getElementById("drawer-header").addEventListener("click", () => {
    drawer.classList.toggle("collapsed");
});
// "Limpiar mapa": quita todas las trayectorias sin colapsar el drawer.
document.getElementById("traj-clear").addEventListener("click", (e) => {
    e.stopPropagation();
    clearTrajectories();
});
document.getElementById("traj-shown").addEventListener("click", (e) => e.stopPropagation());

/* Casilla maestra de la cabecera: marca/desmarca TODAS las filas de la tabla
   de una vez (dibuja las trayectorias por tandas, con tope). Mismo contrato de
   eventos que las casillas de fila: clic y teclado (espacio/enter). */
const masterCheck = document.getElementById("traj-check-all");
masterCheck.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleAllTrajectories();
});
masterCheck.addEventListener("keydown", (e) => {
    if (e.key === " " || e.key === "Enter") { e.preventDefault(); toggleAllTrajectories(); }
});

/* ---------- Filtros: enviar / limpiar ---------- */
document.getElementById("filters-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    loadSimulations();
});
document.getElementById("filters-clear").addEventListener("click", () => {
    document.getElementById("filters-form").reset();
    loadSimulations();
});

/* ---------- Adaptación a pantallas pequeñas ---------- */
function applyMobileDefaults() {
    if (window.matchMedia("(max-width: 760px)").matches) {
        // En celular: panel y tabla colapsados para liberar el mapa.
        drawer.classList.add("collapsed");
    }
    setTimeout(() => map.invalidateSize(), 200);
}

/* ---------- Modal de información (botón "i") ----------
   Usa delegación de eventos y una clase explícita (.is-open) para la
   visibilidad, evitando la fragilidad del atributo HTML `hidden` frente a
   reglas CSS con display:flex. Robusto a caché y a re-renders. */
(function setupInfoModal() {
    const modal = document.getElementById("info-modal");
    if (!modal) { console.warn("Modal info: #info-modal no encontrado"); return; }
    const open = () => modal.classList.add("is-open");
    const close = () => modal.classList.remove("is-open");
    document.addEventListener("click", (e) => {
        if (e.target.closest("#info-btn")) open();
        else if (e.target.closest("#info-close")) close();
        else if (e.target === modal) close();
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && modal.classList.contains("is-open")) close();
    });
})();

/* ---------- Panel de fiabilidad (comparación por anticipación) ---------- */
function fillAccuracySites(sites) {
    const sel = document.getElementById("acc-site");
    if (!sel) return;
    sel.innerHTML = "";
    Object.keys(sites).sort().forEach((nick) => {
        const opt = document.createElement("option");
        opt.value = nick;
        opt.textContent = nick;
        sel.appendChild(opt);
    });
}

function escHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[c]);
}

function renderAccuracyDetail(data) {
    const out = document.getElementById("acc-result");
    const base = data.baseline;
    const series = data.series || [];

    if (!base) {
        const ahead = series.filter((s) => s.day_offset !== 0).length;
        out.innerHTML = `<p class="acc-empty">
            Hay ${ahead} predicción(es) anticipada(s) para
            <strong>${escHtml(data.site)}</strong> en
            <strong>${escHtml(data.trajectory_date)}</strong>, pero todavía no
            existe la predicción del <strong>mismo día</strong> (día 0) que sirve
            de referencia. Vuelve cuando esa fecha ya haya pasado (el cron la
            simulará como día 0).
        </p>`;
        return;
    }

    // Solo los días con anticipación (day_offset > 0) tienen desvío; el día 0 es
    // la referencia (0 km por definición).
    const ahead = series.filter((s) => s.day_offset !== 0 && s.deviation_km != null);

    if (!ahead.length) {
        out.innerHTML = `
            <div class="acc-summary">
                <strong>${escHtml(data.site)}</strong> · trayectoria
                <strong>${escHtml(data.trajectory_date)}</strong><br>
                Referencia (día 0): ejecución ${escHtml(base.execution_date)},
                dataset ${escHtml(base.dataset_validity)},
                aterrizaje en (${base.landing.lat.toFixed(4)}, ${base.landing.lon.toFixed(4)}).
            </div>
            <p class="acc-empty">Aún no hay predicciones <em>anticipadas</em>
            (días previos) para esta fecha con las que comparar.</p>`;
        return;
    }

    // Escala de barras: la barra mas larga = max(deviation_km) o 1 km si todo es <1.
    const maxKm = Math.max(1, ...ahead.map((s) => s.deviation_km));

    const bars = ahead.map((s) => {
        const pct = Math.min(100, (s.deviation_km / maxKm) * 100);
        return `
            <div class="acc-bar" title="Ejecución ${escHtml(s.execution_date)} · dataset ${escHtml(s.dataset_validity)}">
                <span class="acc-bar-label">día +${s.day_offset}</span>
                <div class="acc-bar-track"><div class="acc-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
                <span class="acc-bar-label">${s.deviation_km} km</span>
            </div>`;
    }).join("");

    const rows = ahead.map((s) => `
        <tr>
            <td>+${s.day_offset}</td>
            <td>${escHtml(s.execution_date)}</td>
            <td>${s.deviation_km}</td>
            <td>${s.deviation_nm}</td>
            <td>${s.diameter_nm != null ? Number(s.diameter_nm).toFixed(2) : "-"}</td>
        </tr>`).join("");

    out.innerHTML = `
        <div class="acc-summary">
            <strong>${escHtml(data.site)}</strong> · trayectoria
            <strong>${escHtml(data.trajectory_date)}</strong><br>
            Referencia (día 0): ejecución ${escHtml(base.execution_date)},
            dataset ${escHtml(base.dataset_validity)},
            aterrizaje en (${base.landing.lat.toFixed(4)}, ${base.landing.lon.toFixed(4)}),
            diámetro ${Number(base.diameter_nm).toFixed(2)} nm.
        </div>
        ${bars}
        <table class="acc-table">
            <thead><tr><th>Anticip.</th><th>Ejecución</th><th>Desvío (km)</th><th>Desvío (nm)</th><th>Diámetro (nm)</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
    `;
}

function renderAccuracySummary(data) {
    const out = document.getElementById("acc-result");
    const rows = data.by_day_offset || [];
    if (!rows.length) {
        out.innerHTML = `<p class="acc-empty">
            Sin pares comparables para <strong>${escHtml(data.site)}</strong>
            (se necesitan trayectorias con day_offset = 0 y &gt; 0 sobre la misma fecha).
        </p>`;
        return;
    }
    const maxKm = Math.max(1, ...rows.map((r) => r.p90_km || 0));
    const bars = rows.map((r) => {
        const pct = Math.min(100, (r.median_km / maxKm) * 100);
        return `
            <div class="acc-bar">
                <span class="acc-bar-label">día +${r.day_offset}</span>
                <div class="acc-bar-track"><div class="acc-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
                <span class="acc-bar-label">${r.median_km} km</span>
            </div>`;
    }).join("");
    const tableRows = rows.map((r) => `
        <tr>
            <td>+${r.day_offset}</td>
            <td>${r.samples}</td>
            <td>${r.median_km}</td>
            <td>${r.p90_km}</td>
            <td>${r.max_km}</td>
        </tr>`).join("");
    out.innerHTML = `
        <div class="acc-summary">
            <strong>${escHtml(data.site)}</strong> · resumen agregado sobre
            <strong>${data.samples}</strong> comparación(es) pareadas.
            Mediana de desvío del aterrizaje respecto a la predicción del día 0.
        </div>
        ${bars}
        <table class="acc-table">
            <thead><tr><th>Día</th><th>Muestras</th><th>Mediana (km)</th><th>p90 (km)</th><th>Máx (km)</th></tr></thead>
            <tbody>${tableRows}</tbody>
        </table>
    `;
}

function isoToDdMmYyyy(iso) {
    // "2026-06-23" -> "23-06-2026"
    const [y, m, d] = iso.split("-");
    return `${d}-${m}-${y}`;
}

(async function setupAccuracyPanel() {
    const form = document.getElementById("accuracy-form");
    if (!form) return;
    form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const site = document.getElementById("acc-site").value;
        const trajIso = document.getElementById("acc-traj-date").value;
        if (!site || !trajIso) return;
        const out = document.getElementById("acc-result");
        out.innerHTML = `<p class="acc-empty">Calculando…</p>`;
        const traj = isoToDdMmYyyy(trajIso);
        try {
            const resp = await fetch(`/api/prediction_accuracy?site=${encodeURIComponent(site)}&trajectory_date=${encodeURIComponent(traj)}`);
            const data = await resp.json();
            if (!resp.ok) { out.innerHTML = `<p class="acc-empty">${escHtml(data.error || "Error")}</p>`; return; }
            renderAccuracyDetail(data);
        } catch {
            out.innerHTML = `<p class="acc-empty">No se pudo contactar al servidor.</p>`;
        }
    });

    document.getElementById("acc-summary-btn").addEventListener("click", async () => {
        const site = document.getElementById("acc-site").value;
        if (!site) return;
        const out = document.getElementById("acc-result");
        out.innerHTML = `<p class="acc-empty">Calculando…</p>`;
        try {
            const resp = await fetch(`/api/prediction_accuracy?site=${encodeURIComponent(site)}&summary=true`);
            const data = await resp.json();
            if (!resp.ok) { out.innerHTML = `<p class="acc-empty">${escHtml(data.error || "Error")}</p>`; return; }
            renderAccuracySummary(data);
        } catch {
            out.innerHTML = `<p class="acc-empty">No se pudo contactar al servidor.</p>`;
        }
    });
})();

/* ---------- Panel AAC (cumplimiento regulatorio) ---------- */
function fillAacSites(sites) {
    const sel = document.getElementById("aac-site");
    if (!sel) return;
    sel.innerHTML = "";
    Object.keys(sites).sort().forEach((nick) => {
        const opt = document.createElement("option");
        opt.value = nick;
        opt.textContent = nick;
        sel.appendChild(opt);
    });
}

function renderAacCompliance(data, site, periodLabel) {
    const out = document.getElementById("aac-result");
    if (!data.samples) {
        out.innerHTML = `<p class="acc-empty">Sin simulaciones para
            <strong>${escHtml(site)}</strong> en el período elegido.</p>`;
        return;
    }

    const d = data.dist_nm;
    const pctDentro = (data.dentro_radio / data.samples * 100).toFixed(1);
    const pctFuera = data.prob_fuera_pct.toFixed(1);
    const ci = data.prob_fuera_ci95_pct;
    const ciTxt = ci
        ? ` <span class="muted">(IC 95 %: ${ci[0]}–${ci[1]} %)</span>`
        : ` <span class="muted">(muestra &lt; 10: sin intervalo de confianza)</span>`;

    // Barras: probabilidad de salir del radio por anticipación.
    const maxPct = Math.max(1, ...data.by_day_offset.map((r) => r.prob_fuera_pct));
    const bars = data.by_day_offset.map((r) => {
        const pct = Math.min(100, (r.prob_fuera_pct / maxPct) * 100);
        return `
            <div class="acc-bar" title="${r.samples} simulación(es) con anticipación +${r.day_offset}">
                <span class="acc-bar-label">día +${r.day_offset}</span>
                <div class="acc-bar-track"><div class="acc-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
                <span class="acc-bar-label">${r.prob_fuera_pct} %</span>
            </div>`;
    }).join("");

    const rows = data.by_day_offset.map((r) => `
        <tr>
            <td>+${r.day_offset}</td><td>${r.samples}</td><td>${r.median_nm}</td>
            <td>${r.fuera_radio}</td><td>${r.prob_fuera_pct} %</td>
        </tr>`).join("");

    const w = data.worst;
    out.innerHTML = `
        <div class="acc-summary">
            <strong>${escHtml(site)}</strong> · radio máximo <strong>${data.radio_nm} nm</strong>
            · <strong>${data.samples}</strong> simulaciones${periodLabel}.<br>
            Distancia lanzamiento→aterrizaje (nm): mín ${d.min} · mediana ${d.median} ·
            media ${d.mean} · p90 ${d.p90} · máx ${d.max}.
        </div>
        <div class="aac-stack" title="Verde: dentro del radio · rojo: fuera">
            <span class="aac-stack-in" style="width:${pctDentro}%"></span>
        </div>
        <p class="acc-empty">
            Dentro del radio: <strong>${data.dentro_radio}</strong> (${pctDentro} %) ·
            fuera: <strong>${data.fuera_radio}</strong> (${pctFuera} %).<br>
            Probabilidad estimada de aterrizaje fuera del radio:
            <strong>${pctFuera} %</strong>${ciTxt}.
        </p>
        <h4 class="aac-sub">Riesgo por anticipación (días antes del lanzamiento)</h4>
        ${bars}
        <table class="acc-table">
            <thead><tr><th>Día</th><th>Muestras</th><th>Mediana (nm)</th><th>Fuera</th><th>P(fuera)</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
        ${w ? `
        <p class="acc-empty">
            Peor caso: <strong>${w.diameter_nm} nm</strong> — simulación
            #${w.simulation_id}, trayectoria ${escHtml(w.trajectory_date)}
            (+${w.day_offset} d, ${String(w.launch_hour).padStart(2, "0")}Z),
            ejecución ${escHtml(w.execution_date)}.
            <button type="button" id="aac-worst-btn" class="btn-mini">Ver en el mapa</button>
        </p>` : ""}
        <p class="acc-empty muted">Estimación basada en el histórico de simulaciones
            (GFS/Tawhiri); no sustituye el análisis operacional del lanzamiento.</p>
    `;

    const worstBtn = document.getElementById("aac-worst-btn");
    if (worstBtn) worstBtn.addEventListener("click", () => focusTrajectory({
        id: w.simulation_id,
        site_nickname: site,
        trajectory_date: w.trajectory_date,
        day_offset: w.day_offset,
        diameter_nm: w.diameter_nm,
    }));
}

(function setupAacPanel() {
    const form = document.getElementById("aac-form");
    if (!form) return;
    form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const site = document.getElementById("aac-site").value;
        if (!site) return;
        const out = document.getElementById("aac-result");
        out.innerHTML = `<p class="acc-empty">Evaluando…</p>`;

        const params = new URLSearchParams();
        const from = document.getElementById("aac-date-from").value;
        const to = document.getElementById("aac-date-to").value;
        const radio = document.getElementById("aac-radio").value;
        if (from) params.set("trajectory_date_from", from);
        if (to) params.set("trajectory_date_to", to);
        if (radio) params.set("radio_nm", radio);

        try {
            const resp = await fetch(
                `/api/sites/${encodeURIComponent(site)}/compliance?${params.toString()}`
            );
            const data = await resp.json();
            if (!resp.ok) {
                out.innerHTML = `<p class="acc-empty">${escHtml(data.error || "Error")}</p>`;
                return;
            }
            const periodLabel = (from || to)
                ? ` (trayectoria ${from || "inicio"} → ${to || "hoy"})`
                : " (histórico completo)";
            renderAacCompliance(data, site, periodLabel);
        } catch {
            out.innerHTML = `<p class="acc-empty">No se pudo contactar al servidor.</p>`;
        }
    });
})();

/* ---------- Init ---------- */
const urlSiteParam = new URLSearchParams(window.location.search).get("site");
loadStatus();
loadWeather();
loadBalloons();
registerOverlays();
loadWeatherGrid();
loadHeatmap();
applyMobileDefaults();
loadSites().then(() => {
    if (urlSiteParam) document.getElementById("f-site").value = urlSiteParam;
    loadSimulations();
});
