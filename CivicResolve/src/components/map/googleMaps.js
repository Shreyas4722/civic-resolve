// Shared Google Maps settings. The key is a browser key: Vite puts it in the page, so it
// must be restricted to this site's addresses in Google Cloud (see README, "Google Maps").
export const BENGALURU = { lat: 12.9716, lng: 77.5946 };
export const GOOGLE_MAPS_API_KEY = import.meta.env.VITE_GOOGLE_MAPS_API_KEY?.trim();

export const DARK_MAP_STYLES = [
  { elementType: 'geometry', stylers: [{ color: '#18263b' }] },
  { elementType: 'labels.text.fill', stylers: [{ color: '#b8c6d9' }] },
  { elementType: 'labels.text.stroke', stylers: [{ color: '#101827' }] },
  { featureType: 'administrative', elementType: 'geometry', stylers: [{ color: '#52647c' }] },
  { featureType: 'landscape', elementType: 'geometry', stylers: [{ color: '#18263b' }] },
  { featureType: 'poi', elementType: 'geometry', stylers: [{ color: '#20324a' }] },
  { featureType: 'road', elementType: 'geometry', stylers: [{ color: '#34445c' }] },
  { featureType: 'road', elementType: 'geometry.stroke', stylers: [{ color: '#25344a' }] },
  { featureType: 'transit', elementType: 'geometry', stylers: [{ color: '#263850' }] },
  { featureType: 'water', elementType: 'geometry', stylers: [{ color: '#0e1d31' }] },
];

// Greater Bengaluru, used to bias address search towards the city.
export const BENGALURU_BOUNDS = { north: 13.2, south: 12.73, east: 77.88, west: 77.34 };

// Which map the app uses. Without a Google key it is always the free OpenStreetMap one.
// VITE_MAP_PROVIDER=osm keeps OpenStreetMap even when a Google key is set.
const forced = import.meta.env.VITE_MAP_PROVIDER?.trim().toLowerCase();
export const MAP_PROVIDER = GOOGLE_MAPS_API_KEY && forced !== 'osm' ? 'google' : 'osm';
