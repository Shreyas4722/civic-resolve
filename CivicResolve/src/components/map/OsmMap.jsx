import React, { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { CATS } from '../../data/constants.js';
import { BENGALURU } from './googleMaps.js';
import { OSM_ATTRIBUTION, OSM_TILES } from './osm.js';

// Leaflet map on OpenStreetMap tiles. Free: no key and no billing.

export const PIN_ICON = L.divIcon({
  className: 'osm-pin',
  html: '<span></span>',
  iconSize: [26, 26],
  iconAnchor: [13, 26],
});

// Creates the Leaflet map once and removes it on unmount. Returns a ref to the map.
export function useLeafletMap(containerRef, { center = BENGALURU, zoom = 12 } = {}) {
  const mapRef = useRef(null);
  useEffect(() => {
    const map = L.map(containerRef.current, { zoomControl: true, attributionControl: true })
      .setView([center.lat, center.lng], zoom);
    L.tileLayer(OSM_TILES, { maxZoom: 19, attribution: OSM_ATTRIBUTION }).addTo(map);
    mapRef.current = map;
    // The map's box can settle after first paint (cards, tabs); recompute its size.
    const t = setTimeout(() => map.invalidateSize(), 0);
    return () => {
      clearTimeout(t);
      map.remove();
      mapRef.current = null;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return mapRef;
}

const point = (i) => {
  const lat = Number(i.lat ?? i.latitude);
  const lng = Number(i.lng ?? i.longitude);
  const blank = (v) => v === null || v === undefined || v === '';
  if (blank(i.lat ?? i.latitude) || blank(i.lng ?? i.longitude)) return null;
  return Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180
    ? [lat, lng]
    : null;
};

// Popup content built from DOM nodes, so incident text is never parsed as HTML.
function popupFor(incident, onPick) {
  const box = document.createElement('div');
  box.className = 'incident-map-info';
  const title = document.createElement('b');
  title.textContent = incident.title || incident.id;
  box.append(title);
  [
    ['Category', incident.cat ?? incident.category],
    ['Priority', incident.pri ?? incident.priority],
    ['Status', incident.status],
    ['Reported', incident.date],
    ['Department', incident.dept ?? incident.department],
  ]
    .filter(([, v]) => v)
    .forEach(([k, v]) => {
      const row = document.createElement('div');
      row.textContent = `${k}: ${v}`;
      box.append(row);
    });
  if (onPick) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn incident-map-open';
    btn.textContent = 'Open incident';
    btn.addEventListener('click', () => onPick(incident));
    box.append(btn);
  }
  return box;
}

export function OsmIncidentMap({ items = [], onPick, heat = false, tall = false, single = false }) {
  const box = useRef(null);
  const mapRef = useLeafletMap(box);
  const layer = useRef(null);
  const fitted = useRef({ map: null, key: '' });
  const pickRef = useRef(onPick);
  pickRef.current = onPick;

  const points = items.map((i) => ({ incident: i, at: point(i) })).filter((p) => p.at);
  const missing = items.length - points.length;

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    layer.current?.remove();
    const group = L.layerGroup().addTo(map);
    layer.current = group;
    points.forEach(({ incident, at }) => {
      if (heat) {
        // Overlapping soft circles: busier areas show up darker.
        L.circle(at, { radius: 350, stroke: false, fillColor: '#ef4444', fillOpacity: 0.16 }).addTo(group);
      }
      L.circleMarker(at, {
        radius: 7,
        color: '#ffffff',
        weight: 2,
        fillColor: CATS[incident.cat ?? incident.category]?.[1] || '#0f766e',
        fillOpacity: 1,
      })
        .bindTooltip(incident.title || incident.id)
        .bindPopup(() => popupFor(incident, pickRef.current && ((i) => pickRef.current(i))))
        .addTo(group);
    });
    // Frame the incidents once; a single-incident map follows its incident.
    const key = single ? points.map((p) => p.at.join()).join('|') : 'all';
    // (Compare the map too: React can rebuild it, and a new map starts unframed.)
    if (points.length && (fitted.current.map !== map || fitted.current.key !== key)) {
      if (points.length === 1) map.setView(points[0].at, single ? 16 : 14);
      else map.fitBounds(L.latLngBounds(points.map((p) => p.at)), { padding: [40, 40], maxZoom: 15 });
      fitted.current = { map, key };
    }
  }); // redraw after every render: items and heat are cheap to redraw

  return (
    <div className={`card google-map-shell${tall ? ' google-map-shell-tall' : ''}${single ? ' map-single' : ''}`}>
      <div ref={box} className="google-incident-map osm-map" role="region" aria-label="Incident map" />
      {items.length === 0 && !single && <div className="google-map-empty">No incidents match these filters.</div>}
      {single && items.length > 0 && points.length === 0 && (
        <div className="google-map-empty">This incident has no map position.</div>
      )}
      {missing > 0 && !single && (
        <div className="google-map-coordinate-note">
          {missing} {missing === 1 ? 'incident has' : 'incidents have'} no valid coordinates and
          cannot be shown.
        </div>
      )}
    </div>
  );
}

export default OsmIncidentMap;
