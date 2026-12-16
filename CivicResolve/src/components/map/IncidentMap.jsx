import React from 'react';
import GoogleIncidentMap from './GoogleIncidentMap.jsx';
import OsmIncidentMap from './OsmMap.jsx';
import { MAP_PROVIDER } from './googleMaps.js';

// The incident map: Google Maps when a key is configured, otherwise free OpenStreetMap.
export default function IncidentMap(props) {
  return MAP_PROVIDER === 'google' ? <GoogleIncidentMap {...props} /> : <OsmIncidentMap {...props} />;
}
