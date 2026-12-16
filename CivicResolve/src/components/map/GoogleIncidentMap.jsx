import React, { useEffect, useLayoutEffect, useMemo, useState } from 'react';
import {
  APIProvider,
  InfoWindow,
  Map,
  Marker,
  useApiLoadingStatus,
  useMap,
} from '@vis.gl/react-google-maps';
import { CATS } from '../../data/constants.js';
import { BENGALURU, DARK_MAP_STYLES, GOOGLE_MAPS_API_KEY } from './googleMaps.js';


const coordinate = (incident) => {
  const latitude = incident.lat ?? incident.latitude;
  const longitude = incident.lng ?? incident.longitude;
  if (
    latitude === null ||
    latitude === undefined ||
    longitude === null ||
    longitude === undefined ||
    (typeof latitude === 'string' && !latitude.trim()) ||
    (typeof longitude === 'string' && !longitude.trim())
  ) {
    return null;
  }

  const lat = Number(latitude);
  const lng = Number(longitude);
  if (!Number.isFinite(lat) || !Number.isFinite(lng) || lat < -90 || lat > 90 || lng < -180 || lng > 180) {
    return null;
  }
  return { lat, lng };
};

const availableDetails = (incident) =>
  [
    ['Category', incident.cat ?? incident.category],
    ['Description', incident.desc ?? incident.description],
    ['Priority', incident.pri ?? incident.priority],
    ['Status', incident.status],
    ['Reported date', incident.date ?? incident.reported_at ?? incident.reportedDate],
    ['Department', incident.dept ?? incident.department],
  ].filter(([, value]) => value !== null && value !== undefined && value !== '');

function IncidentHeatmap({ points }) {
  const map = useMap();

  useEffect(() => {
    if (!map || !points.length) return undefined;

    let canvas;
    const overlay = new google.maps.OverlayView();
    overlay.onAdd = () => {
      canvas = document.createElement('canvas');
      Object.assign(canvas.style, {
        position: 'absolute',
        left: '0',
        top: '0',
        pointerEvents: 'none',
      });
      overlay.getPanes()?.overlayLayer.appendChild(canvas);
    };
    overlay.draw = () => {
      if (!canvas) return;
      const { clientWidth: width, clientHeight: height } = map.getDiv();
      const scale = window.devicePixelRatio || 1;
      canvas.width = width * scale;
      canvas.height = height * scale;
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const context = canvas.getContext('2d');
      if (!context) return;
      context.setTransform(scale, 0, 0, scale, 0, 0);
      context.clearRect(0, 0, width, height);

      const projection = overlay.getProjection();
      points.forEach(({ position }) => {
        const pixel = projection.fromLatLngToDivPixel(
          new google.maps.LatLng(position.lat, position.lng)
        );
        if (!pixel) return;
        const gradient = context.createRadialGradient(pixel.x, pixel.y, 0, pixel.x, pixel.y, 46);
        gradient.addColorStop(0, 'rgba(239, 68, 68, 0.52)');
        gradient.addColorStop(0.35, 'rgba(249, 115, 22, 0.34)');
        gradient.addColorStop(0.7, 'rgba(250, 204, 21, 0.19)');
        gradient.addColorStop(1, 'rgba(250, 204, 21, 0)');
        context.fillStyle = gradient;
        context.fillRect(pixel.x - 46, pixel.y - 46, 92, 92);
      });
    };
    overlay.onRemove = () => canvas?.remove();
    overlay.setMap(map);

    return () => overlay.setMap(null);
  }, [map, points]);

  return null;
}

function IncidentMapContents({ items, onPick, heat, onLoaded, single }) {
  const [selected, setSelected] = useState(null);
  const status = useApiLoadingStatus();
  const points = useMemo(
    () =>
      items
        .map((incident) => ({ incident, position: coordinate(incident) }))
        .filter((point) => point.position),
    [items]
  );

  useEffect(() => {
    if (status === 'LOADED') onLoaded();
  }, [status, onLoaded]);

  return (
    <Map
      defaultCenter={(single && points[0]?.position) || BENGALURU}
      defaultZoom={single && points[0] ? 16 : 12}
      gestureHandling="greedy"
      disableDefaultUI
      zoomControl
      fullscreenControl
      styles={DARK_MAP_STYLES}
      className="google-incident-map"
    >
      {heat && points.length > 0 && <IncidentHeatmap points={points} />}
      {points.map(({ incident, position }) => {
        const color = CATS[incident.cat ?? incident.category]?.[1] || '#0f766e';
        return (
          <Marker
            key={incident.id}
            position={position}
            title={incident.title || incident.id}
            icon={{
              path: 'M 0,0 m -7,0 a 7,7 0 1,0 14,0 a 7,7 0 1,0 -14,0',
              fillColor: color,
              fillOpacity: 1,
              strokeColor: '#ffffff',
              strokeWeight: 2,
              scale: 1,
            }}
            onClick={() => setSelected(incident)}
          />
        );
      })}
      {selected && (
        <InfoWindow
          position={coordinate(selected)}
          onCloseClick={() => setSelected(null)}
          headerContent={selected.title || selected.id}
        >
          <div className="incident-map-info">
            {availableDetails(selected).map(([label, value]) => (
              <div key={label}>
                <b>{label}:</b> {String(value)}
              </div>
            ))}
            {onPick && (
              <button
                type="button"
                className="btn incident-map-open"
                onClick={() => onPick(selected)}
              >
                Open incident
              </button>
            )}
          </div>
        </InfoWindow>
      )}
    </Map>
  );
}

export function GoogleIncidentMap({ items = [], onPick, heat = false, tall = false, single = false }) {
  const [loadError, setLoadError] = useState('');
  const [loaded, setLoaded] = useState(false);

  useLayoutEffect(() => {
    if (!GOOGLE_MAPS_API_KEY || typeof window === 'undefined') return undefined;
    const previousAuthFailure = window.gm_authFailure;
    const handleAuthFailure = () => {
      setLoadError(
        'Google Maps rejected this API key. Check its restrictions, Maps JavaScript API access, and Google Cloud billing setup.'
      );
    };
    window.gm_authFailure = handleAuthFailure;
    return () => {
      if (window.gm_authFailure === handleAuthFailure) {
        window.gm_authFailure = previousAuthFailure;
      }
    };
  }, []);

  const points = items.filter((incident) => coordinate(incident));
  const missingCoordinates = items.length - points.length;

  if (!GOOGLE_MAPS_API_KEY) {
    return (
      <div className="card google-map-message" role="alert">
        Google Maps is not configured. Add <code>VITE_GOOGLE_MAPS_API_KEY</code> to the
        repository-root <code>.env</code> file and restart Vite.
      </div>
    );
  }

  return (
    <div className={`card google-map-shell${tall ? ' google-map-shell-tall' : ''}${single ? ' map-single' : ''}`}>
      {loadError ? (
        <div className="google-map-message" role="alert">
          {loadError}
        </div>
      ) : (
        <>
          <APIProvider
            apiKey={GOOGLE_MAPS_API_KEY}
            onLoad={() => setLoaded(true)}
            onError={() =>
              setLoadError(
                'Google Maps could not load. Check your API key, Maps JavaScript API access, network connection, and Google Cloud billing setup.'
              )
            }
          >
            <IncidentMapContents
              items={items}
              onPick={onPick}
              heat={heat}
              single={single}
              onLoaded={() => setLoaded(true)}
            />
          </APIProvider>
          {!loaded && (
            <div className="google-map-loading" role="status">
              Loading Google Maps…
            </div>
          )}
        </>
      )}
      {loaded && !loadError && items.length === 0 && (
        <div className="google-map-empty">No incidents match these filters.</div>
      )}
      {loaded && !loadError && items.length > 0 && points.length === 0 && (
        <div className="google-map-empty">
          No incidents with valid latitude and longitude are available to map.
        </div>
      )}
      {loaded && !loadError && missingCoordinates > 0 && points.length > 0 && (
        <div className="google-map-coordinate-note">
          {missingCoordinates} {missingCoordinates === 1 ? 'incident has' : 'incidents have'} no
          valid coordinates and cannot be shown.
        </div>
      )}
      {loaded && !loadError && heat && points.length === 0 && (
        <div className="google-map-heat-note">
          Heatmap needs incidents with valid coordinates.
        </div>
      )}
    </div>
  );
}

export default GoogleIncidentMap;
