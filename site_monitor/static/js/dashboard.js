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

/* ---------- Capas meteorológicas NOAA sobre El Salvador ----------
   Malla de pronóstico del modelo GFS de NOAA (vía Open-Meteo) renderizada
   como celdas de precipitación y flechas de viento. Cobertura exacta de
   El Salvador, sin tiles externos. */
const precipLayer = L.layerGroup();
const windLayer = L.layerGroup();
const tempLayer = L.layerGroup();

/* ---------- Capa de calor: zonas de aterrizaje más frecuentes ----------
   Precalculada en el servidor (data/heatmap.json) cada vez que se generan
   nuevas simulaciones. Las zonas donde más globos caen se ven "más calientes". */
const heatLayer = L.heatLayer([], { radius: 26, blur: 20, minOpacity: 0.35, maxZoom: 12 });

async function loadHeatmap() {
    try {
        const resp = await fetch("/api/heatmap");
        if (!resp.ok) return;
        const data = await resp.json();
        const pts = (data.points || []).map((p) => [p[0], p[1], p[2]]);
        heatLayer.setLatLngs(pts);
        if (data.max) heatLayer.setOptions({ max: data.max });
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
                className: "",
                html: `<div style="font-size:11px;font-weight:700;color:#0b0e14;text-shadow:0 0 2px #fff">${Math.round(p.temperature_max_c)}°</div>`,
                iconSize: [28, 14], iconAnchor: [14, 7],
            }),
        }).addTo(tempLayer);

        // Flecha de viento (apunta hacia donde sopla; dir = de dónde viene).
        const arrow = L.divIcon({
            className: "",
            html: `<div style="transform:rotate(${p.wind_direction_deg + 180}deg);font-size:18px;line-height:1;color:#eef1f7;text-shadow:0 0 3px #000">↑</div>`,
            iconSize: [18, 18], iconAnchor: [9, 9],
        });
        L.marker([p.latitude, p.longitude], { icon: arrow, interactive: true })
            .bindPopup(`Viento ${p.wind_speed_kmh} km/h desde ${p.wind_direction_deg}°`)
            .addTo(windLayer);
    });
}

async function addWeatherOverlays() {
    layerControl.addOverlay(heatLayer, "🔥 Aterrizajes (calor)");
    layerControl.addOverlay(precipLayer, "🌧 Precipitación NOAA");
    layerControl.addOverlay(tempLayer, "🌡 Temperatura NOAA");
    layerControl.addOverlay(windLayer, "💨 Viento NOAA");
    try {
        const today = new Date().toISOString().slice(0, 10);
        const resp = await fetch(`/api/weather/grid?date=${today}`);
        if (!resp.ok) return;
        const grid = await resp.json();
        buildWeatherGrid(grid);
        precipLayer.addTo(map); // precipitación visible por defecto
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
let siteMarkersLayer = L.layerGroup().addTo(map);
let pickMarker = null;

/* Multi-trayectoria: varias trayectorias superpuestas a la vez, cada una con
   su color, para correlacionarlas de un vistazo con el mapa de calor. */
const TRAJ_COLORS = [
    "#6fe3c4", "#4fa3ff", "#f5b942", "#ff6b6b", "#b78cff",
    "#57d38c", "#ff9f5a", "#4dd2e6", "#e879f9", "#a3e635",
];
let colorCursor = 0;
const activeTrajectories = new Map(); // simId -> { layerGroup, color, latlngs, row }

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
            chip.classList.add("ok"); chip.classList.remove("bad");
            text.textContent = `NOAA ${data.noaa_dataset_validity ?? "vigente"}`;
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
    const today = new Date().toISOString().slice(0, 10);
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
    });

    // Comparte el catálogo con el panel de fiabilidad.
    fillAccuracySites(sites);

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

async function loadSimulations() {
    const params = buildFilterParams();
    const resp = await fetch(`/api/simulations?${params.toString()}`);
    const sims = await resp.json();
    const tbody = document.querySelector("#sim-table tbody");
    tbody.innerHTML = "";
    document.getElementById("sim-count").textContent = sims.length;
    document.getElementById("sim-empty").classList.toggle("show", sims.length === 0);

    // Al recargar la lista, las trayectorias dibujadas ya no aplican: limpiar.
    clearTrajectories();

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
        tbody.appendChild(tr);
    });

    // Comodidad: mostrar y enfocar la primera simulación de la lista.
    if (sims.length) focusTrajectory(sims[0]);
}

async function drawTrajectory(sim, color) {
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

    layerGroup.addTo(map);
    return { layerGroup, latlngs };
}

/* Alterna una trayectoria en el mapa sin mover la vista. */
async function toggleTrajectory(sim, tr) {
    if (activeTrajectories.has(sim.id)) {
        removeTrajectory(sim.id);
        return;
    }
    const color = nextColor();
    const { layerGroup, latlngs } = await drawTrajectory(sim, color);
    activeTrajectories.set(sim.id, { layerGroup, color, latlngs, row: tr });
    markRow(tr, color);
    updateTrajToolbar();
}

/* Muestra la trayectoria (si no lo estaba) y ajusta la vista a ella. */
async function focusTrajectory(sim) {
    const tr = document.querySelector(`#sim-table tbody tr[data-sim-id="${sim.id}"]`);
    if (!activeTrajectories.has(sim.id)) {
        const color = nextColor();
        const { layerGroup, latlngs } = await drawTrajectory(sim, color);
        activeTrajectories.set(sim.id, { layerGroup, color, latlngs, row: tr });
        if (tr) markRow(tr, color);
        updateTrajToolbar();
    }
    const entry = activeTrajectories.get(sim.id);
    if (entry && entry.latlngs.length) {
        map.fitBounds(entry.latlngs, { padding: [60, 60], maxZoom: 11 });
    }
}

function removeTrajectory(simId) {
    const entry = activeTrajectories.get(simId);
    if (!entry) return;
    map.removeLayer(entry.layerGroup);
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
        resultEl.innerHTML = `
            <strong>“${data.nickname}” guardado.</strong><br>
            Ascenso ${data.site.ascent_rate} m/s · Burst ${data.site.burst_altitude} m ·
            Descenso ${data.site.descent_rate} m/s · Neck lift ${data.site.neck_lift_g} g<br>
            ${data.simulations.length} simulación(es) generadas.
            ${data.warning ? "<br>Aviso: " + data.warning : ""}`;
        resultEl.classList.add("show");
        toast(`Punto “${data.nickname}” agregado · ${data.simulations.length} simulaciones`, "ok");

        // refresca todo sin recargar la página
        if (pickMarker) { map.removeLayer(pickMarker); pickMarker = null; }
        ev.target.reset();
        document.getElementById("launch_altitude").value = "0";
        await loadSites();
        document.getElementById("f-site").value = data.nickname;
        await loadSimulations();
        await loadStatus();
        await loadHeatmap();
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

/* ---------- Init ---------- */
const urlSiteParam = new URLSearchParams(window.location.search).get("site");
loadStatus();
loadWeather();
loadBalloons();
addWeatherOverlays();
loadHeatmap();
applyMobileDefaults();
loadSites().then(() => {
    if (urlSiteParam) document.getElementById("f-site").value = urlSiteParam;
    loadSimulations();
});
