import React, { useCallback, useEffect, useRef, useState } from 'react';
import { APIProvider, Map, Marker, useMap, useMapsLibrary } from '@vis.gl/react-google-maps';
import L from 'leaflet';
import Icon from '../icons/Icon.jsx';
import {
  BENGALURU,
  BENGALURU_BOUNDS,
  DARK_MAP_STYLES,
  GOOGLE_MAPS_API_KEY,
  MAP_PROVIDER,
} from './googleMaps.js';
import { PIN_ICON, useLeafletMap } from './OsmMap.jsx';
import { addressFor, searchPlaces } from './osm.js';

// Where a report happened: GPS, address search or a pin on the map. Uses Google Maps when
// a key is configured, otherwise free OpenStreetMap services.
// Calls onChange({ loc, lat, lng }) with lat/lng as strings, like the report form keeps them.

const fixed = (n) => Number(n).toFixed(6);
const asPoint = (lat, lng) => {
  const p = { lat: Number(lat), lng: Number(lng) };
  return lat !== '' && lng !== '' && Number.isFinite(p.lat) && Number.isFinite(p.lng) ? p : null;
};
const coordsLabel = (p) => `${p.lat.toFixed(5)}, ${p.lng.toFixed(5)}`;

const GPS_ERRORS = {
  1: 'Location permission was denied. Allow it in the browser, or search for the place instead.',
  2: 'Your position could not be found. Search for the place or drop a pin on the map.',
  3: 'Finding your position took too long. Try again, or search for the place.',
};

function currentPosition() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error('This browser cannot share its location. Search for the place instead.'));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy }),
      (err) => reject(new Error(GPS_ERRORS[err.code] || 'Could not get your location.')),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 }
    );
  });
}

// Keeps the map centred on the chosen point.
function FollowPoint({ point }) {
  const map = useMap();
  useEffect(() => {
    if (map && point) {
      map.panTo(point);
      if ((map.getZoom() ?? 0) < 16) map.setZoom(17);
    }
  }, [map, point?.lat, point?.lng]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

function GooglePicker({ value, onChange, notify }) {
  const places = useMapsLibrary('places');
  const geocoding = useMapsLibrary('geocoding');
  const [query, setQuery] = useState('');
  const [suggestions, setSuggestions] = useState([]);
  const [searching, setSearching] = useState(false);
  const [locating, setLocating] = useState(false);
  const session = useRef(null);
  const point = asPoint(value.lat, value.lng);

  // An address for a pin or GPS fix; falls back to the coordinates.
  const describe = useCallback(
    async (p) => {
      if (!geocoding) return coordsLabel(p);
      try {
        const { results } = await new geocoding.Geocoder().geocode({ location: p });
        return results?.[0]?.formatted_address || coordsLabel(p);
      } catch {
        return coordsLabel(p);
      }
    },
    [geocoding]
  );

  const choose = useCallback(
    async (p, label) => {
      onChange({ loc: label || coordsLabel(p), lat: fixed(p.lat), lng: fixed(p.lng) });
      if (!label) onChange({ loc: await describe(p), lat: fixed(p.lat), lng: fixed(p.lng) });
    },
    [describe, onChange]
  );

  // Address search, debounced; one session token covers the typing and the pick.
  useEffect(() => {
    if (!places || query.trim().length < 3) {
      setSuggestions([]);
      return undefined;
    }
    let live = true;
    const timer = setTimeout(async () => {
      setSearching(true);
      try {
        session.current ||= new places.AutocompleteSessionToken();
        const { suggestions: found } = await places.AutocompleteSuggestion.fetchAutocompleteSuggestions({
          input: query.trim(),
          sessionToken: session.current,
          locationBias: BENGALURU_BOUNDS,
          includedRegionCodes: ['in'],
        });
        if (live) setSuggestions((found || []).filter((s) => s.placePrediction).slice(0, 5));
      } catch (e) {
        if (live) {
          setSuggestions([]);
          notify('Address search failed. Check that Places API (New) is enabled for the key.');
          console.warn('Places autocomplete failed', e);
        }
      } finally {
        if (live) setSearching(false);
      }
    }, 300);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [places, query, notify]);

  const pickSuggestion = async (suggestion) => {
    setSuggestions([]);
    setQuery('');
    try {
      const place = suggestion.placePrediction.toPlace();
      await place.fetchFields({ fields: ['location', 'formattedAddress', 'displayName'] });
      session.current = null; // the pick ends this search session
      if (!place.location) throw new Error('no location');
      const name = place.displayName && !place.formattedAddress?.startsWith(place.displayName)
        ? `${place.displayName}, ${place.formattedAddress}`
        : place.formattedAddress || place.displayName;
      choose({ lat: place.location.lat(), lng: place.location.lng() }, name);
    } catch (e) {
      notify('Could not load that place. Try another result or drop a pin.');
      console.warn('Place details failed', e);
    }
  };

  const useGps = async () => {
    setLocating(true);
    try {
      const p = await currentPosition();
      await choose(p);
      notify(p.accuracy > 100 ? `Location found (accurate to about ${Math.round(p.accuracy)} m). Drag the pin if needed.` : 'Location found');
    } catch (e) {
      notify(e.message);
    } finally {
      setLocating(false);
    }
  };

  return (
    <>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <input
            className="inp"
            placeholder="Search for a street, landmark or area"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search for a location"
            autoComplete="off"
          />
        </div>
        <button type="button" className="btn2" onClick={useGps} disabled={locating}>
          <Icon n="pin" />
          {locating ? 'Locating…' : 'Use my location'}
        </button>
      </div>
      {(suggestions.length > 0 || searching) && (
        <div className="grid">
          {searching && suggestions.length === 0 && <div className="mut">Searching…</div>}
          {suggestions.map((s) => (
            <button key={s.placePrediction.placeId} type="button" className="nav" onClick={() => pickSuggestion(s)}>
              {s.placePrediction.text?.text}
            </button>
          ))}
        </div>
      )}
      <div className="card google-map-shell location-picker-map">
        <Map
          defaultCenter={point || BENGALURU}
          defaultZoom={point ? 17 : 12}
          gestureHandling="greedy"
          disableDefaultUI
          zoomControl
          clickableIcons={false}
          styles={DARK_MAP_STYLES}
          className="google-incident-map"
          onClick={(e) => e.detail.latLng && choose(e.detail.latLng)}
        >
          <FollowPoint point={point} />
          {point && (
            <Marker
              position={point}
              draggable
              title="Drag to the exact spot"
              onDragEnd={(e) => e.latLng && choose({ lat: e.latLng.lat(), lng: e.latLng.lng() })}
            />
          )}
        </Map>
      </div>
      <div className="mut" style={{ fontSize: 12 }}>
        Tap the map or drag the pin to the exact spot.
      </div>
    </>
  );
}

// Free OpenStreetMap version: Photon search, Nominatim addresses, Leaflet map. No key needed.
function OsmPicker({ value, onChange, notify }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [locating, setLocating] = useState(false);
  const box = useRef(null);
  const point = asPoint(value.lat, value.lng);
  const mapRef = useLeafletMap(box, { center: point || BENGALURU, zoom: point ? 17 : 12 });
  const marker = useRef(null);
  const latest = useRef(0);

  const choose = useCallback(
    async (p, label) => {
      const at = { lat: fixed(p.lat), lng: fixed(p.lng) };
      onChange({ loc: label || coordsLabel(p), ...at });
      if (label) return;
      const ticket = ++latest.current; // ignore answers for points the user has moved away from
      const address = await addressFor(Number(at.lat), Number(at.lng));
      if (address && ticket === latest.current) onChange({ loc: address, ...at });
    },
    [onChange]
  );
  const chooseRef = useRef(choose);
  chooseRef.current = choose;

  // Tap the map to place the pin.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return undefined;
    const onClick = (e) => chooseRef.current({ lat: e.latlng.lat, lng: e.latlng.lng });
    map.on('click', onClick);
    return () => map.off('click', onClick);
  }, [mapRef]);

  // Keep the draggable pin on the chosen point.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (!point) {
      marker.current?.remove();
      marker.current = null;
      return;
    }
    if (!marker.current || !map.hasLayer(marker.current)) {
      marker.current?.remove();
      marker.current = L.marker(point, { draggable: true, icon: PIN_ICON, title: 'Drag to the exact spot' }).addTo(map);
      marker.current.on('dragend', (e) => {
        const ll = e.target.getLatLng();
        chooseRef.current({ lat: ll.lat, lng: ll.lng });
      });
    } else {
      marker.current.setLatLng(point);
    }
    if (!map.getBounds().pad(-0.2).contains(point)) map.setView(point, Math.max(map.getZoom(), 16));
  }, [mapRef, point?.lat, point?.lng]); // eslint-disable-line react-hooks/exhaustive-deps

  // Search after a pause in typing.
  useEffect(() => {
    if (query.trim().length < 3) {
      setResults([]);
      return undefined;
    }
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      setSearching(true);
      try {
        setResults(await searchPlaces(query.trim(), { signal: ctrl.signal }));
      } catch (e) {
        if (e.name !== 'AbortError') {
          setResults([]);
          notify('Address search is not responding. Tap the map or use your location instead.');
        }
      } finally {
        if (!ctrl.signal.aborted) setSearching(false);
      }
    }, 450);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [query, notify]);

  const useGps = async () => {
    setLocating(true);
    try {
      const p = await currentPosition();
      mapRef.current?.setView(p, 17);
      await choose(p);
      notify(p.accuracy > 100 ? `Location found (accurate to about ${Math.round(p.accuracy)} m). Drag the pin if needed.` : 'Location found');
    } catch (e) {
      notify(e.message);
    } finally {
      setLocating(false);
    }
  };

  return (
    <>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <input
            className="inp"
            placeholder="Search for a street, landmark or area"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search for a location"
            autoComplete="off"
          />
        </div>
        <button type="button" className="btn2" onClick={useGps} disabled={locating}>
          <Icon n="pin" />
          {locating ? 'Locating…' : 'Use my location'}
        </button>
      </div>
      {(results.length > 0 || searching) && (
        <div className="grid">
          {searching && results.length === 0 && <div className="mut">Searching…</div>}
          {results.map((r) => (
            <button
              key={r.id}
              type="button"
              className="nav"
              onClick={() => {
                setResults([]);
                setQuery('');
                mapRef.current?.setView([r.lat, r.lng], 17);
                choose(r, r.label);
              }}
            >
              {r.label}
            </button>
          ))}
        </div>
      )}
      <div className="card google-map-shell location-picker-map">
        <div ref={box} className="google-incident-map osm-map" role="region" aria-label="Choose the location on the map" />
      </div>
      <div className="mut" style={{ fontSize: 12 }}>
        Tap the map or drag the pin to the exact spot.
      </div>
    </>
  );
}

export default function LocationPicker({ value, onChange, notify = () => {} }) {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (MAP_PROVIDER !== 'google') return undefined;
    const previous = window.gm_authFailure;
    const handler = () => setFailed(true);
    window.gm_authFailure = handler;
    return () => {
      if (window.gm_authFailure === handler) window.gm_authFailure = previous;
    };
  }, []);

  if (MAP_PROVIDER !== 'google' || failed) {
    return (
      <>
        {failed && (
          <div className="err">
            Google Maps rejected the API key, so the free OpenStreetMap map is shown instead.
            Check the key's website restrictions and that Maps JavaScript API, Places API (New)
            and Geocoding API are enabled.
          </div>
        )}
        <OsmPicker value={value} onChange={onChange} notify={notify} />
      </>
    );
  }
  return (
    <APIProvider apiKey={GOOGLE_MAPS_API_KEY} region="IN" onError={() => setFailed(true)}>
      <GooglePicker value={value} onChange={onChange} notify={notify} />
    </APIProvider>
  );
}
