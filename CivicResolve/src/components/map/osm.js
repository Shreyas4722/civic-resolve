// Free OpenStreetMap services: no key, no account, no billing.
//   Map images: tile.openstreetmap.org   https://operations.osmfoundation.org/policies/tiles/
//   Search:     photon.komoot.io        https://photon.komoot.io
//   Address:    nominatim.openstreetmap.org  https://operations.osmfoundation.org/policies/nominatim/
// They are shared, best-effort servers meant for light use: search waits for a pause in
// typing, and address lookups are cached and spaced at least a second apart, as their
// usage policies ask. The map must credit OpenStreetMap contributors.

import { BENGALURU, BENGALURU_BOUNDS } from './googleMaps.js';

export const OSM_TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
export const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';

const PHOTON = 'https://photon.komoot.io/api/';
const PHOTON_REVERSE = 'https://photon.komoot.io/reverse';
const NOMINATIM_REVERSE = 'https://nominatim.openstreetmap.org/reverse';

const unique = (parts) => parts.filter((p, i) => p && parts.indexOf(p) === i);

// One readable line from a Photon result, e.g. "Forum Mall, Hosur Road, Koramangala, Bengaluru".
function photonLabel(p) {
  const street = p.street ? unique([p.housenumber, p.street]).join(' ') : '';
  return unique([p.name, street, p.district || p.locality, p.city || p.county]).join(', ');
}

// Places matching the text, biased to Bengaluru. Returns [{ id, label, lat, lng }].
export async function searchPlaces(query, { signal } = {}) {
  const b = BENGALURU_BOUNDS;
  const params = new URLSearchParams({
    q: query,
    limit: '6',
    lang: 'en',
    lat: String(BENGALURU.lat),
    lon: String(BENGALURU.lng),
    bbox: [b.west, b.south, b.east, b.north].join(','),
  });
  const res = await fetch(`${PHOTON}?${params}`, { signal });
  if (!res.ok) throw new Error(`Search failed (${res.status})`);
  const data = await res.json();
  return (data.features || [])
    .filter((f) => f.geometry?.type === 'Point')
    .map((f) => ({
      id: `${f.properties.osm_type}${f.properties.osm_id}`,
      label: photonLabel(f.properties),
      lat: f.geometry.coordinates[1],
      lng: f.geometry.coordinates[0],
    }))
    .filter((r) => r.label);
}

// Street address for a point, or null: Nominatim first, Photon if Nominatim fails.
const cache = new Map();
let nextSlot = 0;

export async function addressFor(lat, lng) {
  const key = `${lat.toFixed(5)},${lng.toFixed(5)}`;
  if (cache.has(key)) return cache.get(key);
  const label = (await nominatimAddress(lat, lng)) || (await photonAddress(lat, lng));
  if (label) cache.set(key, label);
  return label;
}

async function photonAddress(lat, lng) {
  try {
    const params = new URLSearchParams({ lat: String(lat), lon: String(lng), lang: 'en', limit: '1' });
    const res = await fetch(`${PHOTON_REVERSE}?${params}`);
    if (!res.ok) return null;
    const f = (await res.json()).features?.[0];
    return f ? photonLabel(f.properties) || null : null;
  } catch {
    return null;
  }
}

// Nominatim allows one request per second.
async function nominatimAddress(lat, lng) {
  const wait = Math.max(0, nextSlot - Date.now());
  nextSlot = Date.now() + wait + 1100;
  if (wait) await new Promise((r) => setTimeout(r, wait));
  const params = new URLSearchParams({
    format: 'jsonv2',
    lat: String(lat),
    lon: String(lng),
    zoom: '18',
    'accept-language': 'en',
  });
  try {
    const res = await fetch(`${NOMINATIM_REVERSE}?${params}`);
    if (!res.ok) return null;
    const data = await res.json();
    const a = data.address || {};
    const short = unique([
      data.name,
      a.road && unique([a.house_number, a.road]).join(' '),
      a.neighbourhood || a.suburb || a.quarter,
      a.city || a.town || a.county,
    ]).join(', ');
    return short || data.display_name || null;
  } catch {
    return null;
  }
}
