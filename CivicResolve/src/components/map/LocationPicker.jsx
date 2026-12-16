import React, { useCallback, useEffect, useRef, useState } from 'react';
import { APIProvider, Map, Marker, useMap, useMapsLibrary } from '@vis.gl/react-google-maps';
import Icon from '../icons/Icon.jsx';
import {
  BENGALURU,
  BENGALURU_BOUNDS,
  DARK_MAP_STYLES,
  GOOGLE_MAPS_API_KEY,
} from './googleMaps.js';

// Where a report happened: GPS, address search (Places API New) or a pin on the map.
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

// Without a Google key: GPS and typed coordinates still work.
function BasicPicker({ value, onChange, notify }) {
  const [locating, setLocating] = useState(false);
  const useGps = async () => {
    setLocating(true);
    try {
      const p = await currentPosition();
      onChange({ loc: value.loc || coordsLabel(p), lat: fixed(p.lat), lng: fixed(p.lng) });
      notify('Location found');
    } catch (e) {
      notify(e.message);
    } finally {
      setLocating(false);
    }
  };
  return (
    <>
      <div className="flex gap-2">
        <input
          className="inp flex-1"
          placeholder="Street, landmark or area"
          value={value.loc}
          onChange={(e) => onChange({ ...value, loc: e.target.value })}
          aria-label="Location"
        />
        <button type="button" className="btn2" onClick={useGps} disabled={locating}>
          <Icon n="pin" />
          {locating ? 'Locating…' : 'Use my location'}
        </button>
      </div>
      <div className="mut" style={{ fontSize: 12 }}>
        Map search is off because no Google Maps key is set. Use your location or type the
        coordinates below.
      </div>
    </>
  );
}

export default function LocationPicker({ value, onChange, notify = () => {} }) {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!GOOGLE_MAPS_API_KEY) return undefined;
    const previous = window.gm_authFailure;
    const handler = () => setFailed(true);
    window.gm_authFailure = handler;
    return () => {
      if (window.gm_authFailure === handler) window.gm_authFailure = previous;
    };
  }, []);

  if (!GOOGLE_MAPS_API_KEY || failed) {
    return (
      <>
        {failed && (
          <div className="err">
            Google Maps rejected the API key. Check its website restrictions and that Maps
            JavaScript API, Places API (New) and Geocoding API are enabled.
          </div>
        )}
        <BasicPicker value={value} onChange={onChange} notify={notify} />
      </>
    );
  }
  return (
    <APIProvider apiKey={GOOGLE_MAPS_API_KEY} region="IN" onError={() => setFailed(true)}>
      <GooglePicker value={value} onChange={onChange} notify={notify} />
    </APIProvider>
  );
}
