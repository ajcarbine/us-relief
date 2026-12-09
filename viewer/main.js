import { BASEMAP_STYLE, DEFAULT_DEM, DEM_SOURCES, MAPLIBRE_VERSION } from './sources.js';
import { StateIndex } from './geo.js';

const CDN = `https://cdn.jsdelivr.net/npm/maplibre-gl@${MAPLIBRE_VERSION}/dist`;
const $ = (id) => document.getElementById(id);

function fail(html) {
  const el = $('error');
  el.innerHTML = html;
  el.hidden = false;
}

// ---------------------------------------------------------------- data ----

async function loadJson(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

let cfg, states, mask;
try {
  [cfg, states, mask] = await Promise.all(
    ['data/config.json', 'data/states.geojson', 'data/mask.geojson'].map(loadJson));
} catch (e) {
  fail(`<b>Viewer data missing.</b> From the repo root run <code>uv run build-shared</code>
        then <code>uv run build-viewer</code>, and serve <code>viewer/</code> over HTTP
        (see viewer/README.md).<br><small>${e.message}</small>`);
  throw e;
}

const cssLink = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: `${CDN}/maplibre-gl.css` });
document.head.append(cssLink);
const maplibregl = await import(`${CDN}/maplibre-gl.mjs`);

// ------------------------------------------------------------ regions ----

// Quick-jump views. Lower 48 is always shown; AK and HI only if config includes them.
const REGIONS = [
  { key: 'L48', label: 'Lower 48', bounds: [[-124.8, 24.4], [-66.9, 49.4]], needs: null },
  { key: 'AK', label: 'Alaska', bounds: [[-170, 51.2], [-129.9, 71.5]], needs: 'AK' },
  { key: 'HI', label: 'Hawaii', bounds: [[-160.3, 18.9], [-154.8, 22.3]], needs: 'HI' },
];
const regions = REGIONS.filter((r) => !r.needs || cfg.included.includes(r.needs));
const PAD_DEG = 12;
const maxBounds = [
  [Math.min(...regions.map((r) => r.bounds[0][0])) - PAD_DEG, Math.min(...regions.map((r) => r.bounds[0][1])) - PAD_DEG],
  [Math.max(...regions.map((r) => r.bounds[1][0])) + PAD_DEG, Math.max(...regions.map((r) => r.bounds[1][1])) + PAD_DEG],
];

// -------------------------------------------------------------- map ----

const params = new URLSearchParams(location.search);
const demKey = DEM_SOURCES[params.get('dem')] ? params.get('dem') : DEFAULT_DEM;
const dem = DEM_SOURCES[demKey];

let map;
try {
  map = new maplibregl.Map({
    container: 'map',
    style: BASEMAP_STYLE,
    bounds: regions[0].bounds,
    fitBoundsOptions: { padding: { top: 40, bottom: 40, left: 260, right: 40 } },
    maxBounds,
    maxZoom: 17,
    maxPitch: 85,
    hash: 'view',
    renderWorldCopies: false,
  });
} catch (e) {
  fail(`<b>Could not start the map.</b> It needs WebGL 2.<br><small>${e.message}</small>`);
  throw e;
}
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');
map.addControl(new maplibregl.FullscreenControl(), 'top-right');

$('dem-note').innerHTML = `Elevation: ${demKey}. Switch with ` +
  Object.keys(DEM_SOURCES).filter((k) => k !== demKey).map((k) => `<a href="?dem=${k}${location.hash}">?dem=${k}</a>`).join(', ') + '.';

// ------------------------------------------------------------ state ----

const ui = {
  exag: $('exag'), exagValue: $('exag-value'), exagPrint: $('exag-print'),
  print: $('t-print'), hillshade: $('t-hillshade'), tint: $('t-tint'), roads: $('t-roads'), labels: $('t-labels'),
};
const PRINT_EXAG = cfg.vertical_exaggeration;
ui.exagPrint.textContent = `Use print value (${PRINT_EXAG}×)`;
$('print-exag').textContent = `${PRINT_EXAG}×`;

// Exaggeration and tint as they were before print preview, restored on exit.
let beforePrint = null;

// Basemap layers, grouped so toggles can show/hide them.
const groups = { roads: [], labels: [], boundaries: [], base: [], hidden: [] };
let backgroundId = null, backgroundColor = null;

function classify(layer) {
  const sl = layer['source-layer'];
  if (layer.id === 'natural_earth' || layer.type === 'fill-extrusion') return 'hidden'; // our hillshade replaces the raster relief
  if (layer.type === 'background') return 'background';
  if (sl === 'transportation' || sl === 'transportation_name') return 'roads';
  if (layer.type === 'symbol') return 'labels';
  if (sl === 'boundary') return 'boundaries';
  return 'base';
}

// ----------------------------------------------------------- layers ----

const PRINT_BACKGROUND = '#e9e7e2';

const TINT_RAMP = [
  'interpolate', ['linear'], ['elevation'],
  -6000, '#2b5b8a', -200, '#8db4d9', -1, '#bcd5ea',
  0, '#5f9a5b', 200, '#8fb66b', 600, '#c9cf86', 1200, '#d8bb7c',
  1800, '#bb8f5e', 2500, '#9a7b67', 3200, '#b8b0aa', 4000, '#ffffff',
];

function addOwnLayers() {
  map.addSource('dem-terrain', { ...dem });
  map.addSource('dem-shade', { ...dem }); // separate source: MapLibre's recommended setup for terrain + hillshade
  map.addSource('states', { type: 'geojson', data: states });
  map.addSource('mask', { type: 'geojson', data: mask });

  const layers = map.getStyle().layers;
  // Our relief layers go under the first water layer, so water, roads and labels draw on top.
  const firstWater = layers.find((l) => l['source-layer'] === 'water' || l['source-layer'] === 'waterway')?.id;
  const firstBoundary = layers.find((l) => l['source-layer'] === 'boundary')?.id;

  map.addLayer({ id: 'tint', type: 'color-relief', source: 'dem-shade',
    paint: { 'color-relief-color': TINT_RAMP, 'color-relief-opacity': 0.75 } }, firstWater);
  map.addLayer({ id: 'states-fill', type: 'fill', source: 'states',
    paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 1 } }, firstWater);
  map.addLayer({ id: 'hillshade', type: 'hillshade', source: 'dem-shade',
    paint: { 'hillshade-method': 'multidirectional', 'hillshade-exaggeration': 0.5,
             'hillshade-shadow-color': '#3b3328', 'hillshade-highlight-color': '#ffffff' } }, firstWater);
  // Print preview: blank out everything that won't be printed.
  map.addLayer({ id: 'print-mask', type: 'fill', source: 'mask',
    paint: { 'fill-color': PRINT_BACKGROUND, 'fill-antialias': false } }, firstWater);
  map.addLayer({ id: 'states-line', type: 'line', source: 'states',
    paint: { 'line-color': '#333', 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 0.6, 8, 1.5] } }, firstBoundary);

  map.setTerrain({ source: 'dem-terrain', exaggeration: Number(ui.exag.value) });
  map.setSky({
    'sky-color': '#7fb0e0', 'horizon-color': '#e4eef7', 'fog-color': '#f2f4f6',
    'sky-horizon-blend': 0.6, 'horizon-fog-blend': 0.6, 'fog-ground-blend': 0.85,
  });
}

function setVis(ids, on) {
  for (const id of ids) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
}

function apply() {
  const print = ui.print.checked;
  setVis(groups.hidden, false);
  setVis(groups.roads, ui.roads.checked);
  setVis(groups.labels, ui.labels.checked);
  setVis(groups.boundaries, !print);
  setVis(groups.base, !print);
  setVis(['tint'], ui.tint.checked && !print);
  setVis(['hillshade'], ui.hillshade.checked);
  setVis(['states-fill', 'states-line', 'print-mask'], print);
  if (backgroundId) map.setPaintProperty(backgroundId, 'background-color', print ? PRINT_BACKGROUND : backgroundColor);
  ui.tint.disabled = print;
  $('print-legend').hidden = !print;
}

// ------------------------------------------------------ exaggeration ----

let pendingExag = null;
function setExaggeration(v) {
  ui.exag.value = v;
  ui.exagValue.textContent = `${Number(v)}×`;
  // Coalesce slider events to one terrain update per frame.
  if (pendingExag === null) requestAnimationFrame(() => {
    map.setTerrain({ source: 'dem-terrain', exaggeration: pendingExag });
    pendingExag = null;
  });
  pendingExag = Number(v);
}

ui.exag.addEventListener('input', () => setExaggeration(ui.exag.value));
ui.exagPrint.addEventListener('click', () => setExaggeration(PRINT_EXAG));

ui.print.addEventListener('change', () => {
  if (ui.print.checked) {
    beforePrint = { exag: Number(ui.exag.value) };
    setExaggeration(PRINT_EXAG);
  } else if (beforePrint) {
    setExaggeration(beforePrint.exag);
    beforePrint = null;
  }
  apply();
});
for (const t of [ui.hillshade, ui.tint, ui.roads, ui.labels]) t.addEventListener('change', apply);

// ------------------------------------------------------------ legend ----

const counts = Object.fromEntries(cfg.palette.map((_, i) => [i, 0]));
for (const f of states.features) counts[f.properties.color_index]++;
$('swatches').innerHTML = cfg.palette.map((p, i) =>
  `<li><span class="chip" style="background:${p.hex}"></span>${p.name}` +
  `<span class="count" title="${p.filament}">${counts[i]}</span></li>`).join('');

// ----------------------------------------------------------- regions ----

$('regions').innerHTML = regions.map((r) => `<button type="button" data-key="${r.key}">${r.label}</button>`).join('');
$('regions').addEventListener('click', (e) => {
  const r = regions.find((x) => x.key === e.target.dataset?.key);
  if (r) map.fitBounds(r.bounds, { padding: { top: 40, bottom: 40, left: 260, right: 40 }, pitch: 0, bearing: 0 });
});

// ----------------------------------------------------------- readout ----

const index = new StateIndex(states);
const fmt = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
let lastMove = null;

function updateReadout() {
  const e = lastMove;
  lastMove = null;
  const { lng, lat } = e.lngLat;
  const exag = map.getTerrain()?.exaggeration || 1;
  const raw = map.queryTerrainElevation(e.lngLat); // includes exaggeration
  const st = index.at(lng, lat);
  const parts = [];
  if (raw !== null && raw !== undefined) {
    const m = raw / exag;
    parts.push(`<b>${fmt.format(m)} m</b> (${fmt.format(m * 3.28084)} ft)`);
  }
  parts.push(st ? st.name : '—');
  parts.push(`${Math.abs(lat).toFixed(3)}°${lat >= 0 ? 'N' : 'S'} ${Math.abs(lng).toFixed(3)}°${lng >= 0 ? 'E' : 'W'}`);
  $('readout').innerHTML = parts.join(' · ');
}

map.on('mousemove', (e) => {
  if (lastMove === null) requestAnimationFrame(updateReadout);
  lastMove = e;
});
map.on('mouseout', () => { $('readout').textContent = 'Move the cursor over the map'; });

// -------------------------------------------------------------- init ----

map.on('load', () => {
  for (const l of map.getStyle().layers) {
    const g = classify(l);
    if (g === 'background') { backgroundId = l.id; backgroundColor = map.getPaintProperty(l.id, 'background-color'); }
    else groups[g].push(l.id);
  }
  addOwnLayers();
  apply();
});

map.on('error', (e) => {
  // DEM tiles 404 over open ocean (Mapterhorn) by design; don't spam the console for those.
  if (e.sourceId?.startsWith('dem-') && e.error?.status === 404) return;
  console.error(e.error || e);
});

// Handy for debugging from the console.
window.map = map;
