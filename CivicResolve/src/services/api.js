import { makeIncident, initialIncidentsRaw, initialNotifications, getNowTime } from '../data/mockData.js';

// In development Vite proxies /api to FastAPI; production can supply the API origin.
const API_BASE = (
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.VITE_API_HOST
    ? `https://${import.meta.env.VITE_API_HOST}/api/v1`
    : '/api/v1')
).replace(/\/$/, '');

// Token storage key
const TOKEN_KEY = 'civicresolve_access_token';

// In-memory fallback data. Incidents come from the FastAPI backend; this copy is used
// only when the backend cannot be reached, so the app keeps working offline.
let DB = initialIncidentsRaw.map(makeIncident);
let NT = [...initialNotifications];

const wait = (v) => new Promise((resolve) => setTimeout(() => resolve(v), 300));

/**
 * Core HTTP Request Wrapper using native fetch()
 * Automatically injects JWT Bearer token if present
 */
async function request(endpoint, options = {}) {
  const token = localStorage.getItem(TOKEN_KEY);
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  };

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json')
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const errorMsg =
      (data && data.detail) ||
      (typeof data === 'string' && data) ||
      'Request failed';
    const error = new Error(errorMsg);
    error.status = response.status;
    error.data = data;
    throw error;
  }

  return data;
}

// A failed sign-in or permission error must reach the caller; anything else (network
// down, server error) falls back to the in-memory data.
const isAuthError = (e) => e && (e.status === 401 || e.status === 403);
const useBackend = () => Boolean(localStorage.getItem(TOKEN_KEY));

// Backend incident -> the shape the UI components use
const toUiIncident = (i) => ({
  id: i.id,
  title: i.title,
  cat: i.category,
  loc: i.location,
  x: i.map_x ?? 50,
  y: i.map_y ?? 30,
  lat: i.latitude,
  lng: i.longitude,
  latitude: i.latitude,
  longitude: i.longitude,
  pri: i.severity,
  status: i.status,
  officer: i.officer || '',
  officerId: i.officer_id ?? null,
  dept: i.department,
  ward: i.ward || '',
  zone: i.zone || '',
  date: (i.created_at || '').slice(0, 10),
  mine: i.mine ? 1 : 0,
  score: i.priority_score,
  conf: i.confidence,
  dup: i.duplicate_score,
  reports: i.report_count,
  sla: i.sla_hours,
  notes: [],
  hist: i.history || [],
  desc: i.description,
});

const toNumber = (v) => {
  const n = typeof v === 'number' ? v : parseFloat(v);
  return Number.isFinite(n) ? n : null;
};

const pushNotification = (t) => {
  NT = [{ id: Date.now(), t, time: 'Just now', read: false }, ...NT];
};

export const api = {
  // ==========================================
  // TOKEN MANAGEMENT
  // ==========================================
  getToken: () => localStorage.getItem(TOKEN_KEY),
  setToken: (token) => {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  },
  clearToken: () => localStorage.removeItem(TOKEN_KEY),

  // ==========================================
  // AUTHENTICATION (Real FastAPI Backend)
  // ==========================================
  login: async (credentials) => {
    const data = await request('/auth/login', {
      method: 'POST',
      body: JSON.stringify(credentials),
    });
    if (data && data.access_token) {
      api.setToken(data.access_token);
    }
    return data;
  },

  register: async (userData) => {
    const data = await request('/auth/register', {
      method: 'POST',
      body: JSON.stringify(userData),
    });
    if (data && data.access_token) {
      api.setToken(data.access_token);
    }
    return data;
  },

  getMe: async () => {
    return await request('/auth/me');
  },

  logout: async () => {
    try {
      await request('/auth/logout', { method: 'POST' });
    } catch {
      // Ignore network errors on logout
    } finally {
      api.clearToken();
    }
  },

  updateProfile: async (updateData) => {
    return await request('/users/me', {
      method: 'PATCH',
      body: JSON.stringify(updateData),
    });
  },

  getFieldOfficers: async () => {
    return await request('/users/officers');
  },

  // ==========================================
  // INCIDENTS (Real FastAPI Backend, in-memory fallback when it is unreachable)
  // NOTIFICATIONS (in-memory)
  // ==========================================
  getIncidents: async () => {
    if (useBackend()) {
      try {
        return (await request('/incidents')).map(toUiIncident);
      } catch (e) {
        if (isAuthError(e)) return [];
      }
    }
    return wait(DB.map((x) => ({ ...x })));
  },

  getIncident: async (id) => {
    if (useBackend()) {
      try {
        return toUiIncident(await request('/incidents/' + encodeURIComponent(id)));
      } catch (e) {
        if (isAuthError(e) || e.status === 404) return undefined;
      }
    }
    return wait(DB.find((x) => x.id === id));
  },

  // Open incidents within radiusM metres of a point, nearest first (PostGIS on the server).
  nearbyIncidents: async ({ lat, lng, radiusM = 300, category } = {}) => {
    const la = toNumber(lat);
    const ln = toNumber(lng);
    if (!useBackend() || la === null || ln === null) return [];
    const q = new URLSearchParams({ lat: la, lng: ln, radius_m: radiusM });
    if (category) q.set('category', category);
    try {
      return (await request('/incidents/nearby?' + q)).map((i) => ({ ...toUiIncident(i), distanceM: i.distance_m }));
    } catch {
      return [];
    }
  },

  getNotifications: () => wait(NT.map((x) => ({ ...x }))),

  // Asks the backend's classifier which category a draft report belongs to. Nothing is
  // saved. Returns { category, department, confidence } or null when it cannot answer.
  suggestCategory: async (title, desc) => {
    if (!useBackend()) return null;
    try {
      const r = await request('/incidents/analyse', {
        method: 'POST',
        body: JSON.stringify({ title: title || '', description: desc || title || '' }),
      });
      return { category: r.category, department: r.department, confidence: r.confidence };
    } catch {
      return null;
    }
  },

  // Sends the report through the backend pipeline: classify -> duplicate check ->
  // prioritize -> route. A report that repeats an open incident is merged into it;
  // the returned incident then has `merged: true`.
  createIncident: async (d) => {
    if (useBackend()) {
      try {
        const res = await request('/incidents', {
          method: 'POST',
          body: JSON.stringify({
            title: d.title || '',
            description: d.desc || d.title || '',
            category: d.cat || null,
            severity: d.sev || null,
            location: d.loc || '',
            latitude: toNumber(d.lat),
            longitude: toNumber(d.lng),
          }),
        });
        const n = {
          ...toUiIncident(res.incident),
          merged: res.merged,
          analysis: res.analysis,
        };
        pushNotification(
          res.merged
            ? 'Your report was linked to existing incident ' + n.id + ' (' + n.reports + ' reports so far).'
            : 'Incident ' + n.id + ' submitted and routed to ' + n.dept + '.'
        );
        return n;
      } catch (e) {
        if (isAuthError(e)) throw e;
      }
    }
    return api.createIncidentOffline(d);
  },

  createIncidentOffline: async (d) => {
    const cat = d.cat;
    const n = {
      ...makeIncident([
        'INC-' + (1050 + DB.length),
        d.title,
        cat,
        d.loc,
        10 + Math.random() * 80,
        8 + Math.random() * 44,
        d.sev,
        'Pending',
        '',
        new Date().toISOString().slice(0, 10),
        1,
        d.sev === 'Critical' ? 90 : d.sev === 'High' ? 75 : d.sev === 'Medium' ? 52 : 30,
        92,
        Math.round(Math.random() * 30),
      ]),
      desc: d.desc,
    };
    DB = [n, ...DB];
    pushNotification('Incident ' + n.id + ' submitted and routed to ' + n.dept + '.');
    return wait(n);
  },

  updateIncident: async (id, p, msg) => {
    if (useBackend()) {
      try {
        const body = { message: msg || null };
        if (p.status !== undefined) body.status = p.status;
        if (p.dept !== undefined) body.department = p.dept;
        if (p.officer !== undefined) body.officer = p.officer;
        if (p.pri !== undefined) body.severity = p.pri;
        await request('/incidents/' + encodeURIComponent(id), {
          method: 'PATCH',
          body: JSON.stringify(body),
        });
        if (msg) pushNotification(id + ': ' + msg);
        return 1;
      } catch (e) {
        if (isAuthError(e)) throw e;
      }
    }
    DB = DB.map((x) =>
      x.id === id
        ? {
            ...x,
            ...p,
            hist: msg ? [...x.hist, [getNowTime(), msg]] : x.hist,
          }
        : x
    );
    if (msg) pushNotification(id + ': ' + msg);
    return wait(1);
  },

  assignDepartment: (id, dept) =>
    api.updateIncident(id, { dept }, 'Assigned to ' + dept + ' Department'),

  assignOfficer: (id, officer) =>
    api.updateIncident(
      id,
      { officer, status: 'Assigned' },
      'Field officer assigned: ' + officer
    ),

  updateStatus: (id, status) =>
    api.updateIncident(id, { status }, 'Status changed to ' + status),

  readAll: () => {
    NT = NT.map((x) => ({ ...x, read: true }));
    return wait(1);
  },

  // ==========================================
  // AI CHATBOT ENGINE (Real FastAPI Backend)
  // ==========================================
  aiChat: async ({ message, history = [], draft = null, incidentsContext = [] }) => {
    return await request('/ai/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        history,
        draft,
        incidents_context: incidentsContext,
      }),
    });
  },

  aiStats: async () => {
    return await request('/ai/stats');
  },

  aiStatus: async () => {
    return await request('/ai/status');
  },

  setGeminiKey: async (apiKey) => {
    return await request('/ai/key', {
      method: 'POST',
      body: JSON.stringify({ api_key: apiKey }),
    });
  },
};

export default api;
