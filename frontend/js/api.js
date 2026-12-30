/**
 * ReZoom AI — Centralized API Client
 * Supports same-origin Flask serving, Vite proxy dev, and explicit VITE_API_BASE deployments.
 */

const TOKEN_STORAGE_KEY = 'rezoom_auth_token';
const API_OVERRIDE_KEY = 'rezoom_api_base';

export function resolveApiBase() {
  const { hostname, protocol } = window.location;
  if (protocol === 'file:') return 'http://127.0.0.1:5000';

  // Production frontend and API share the same Vercel deployment.
  // Clear any legacy browser override that points to the retired Render API.
  if (hostname.endsWith('vercel.app')) {
    localStorage.removeItem(API_OVERRIDE_KEY);
    return '';
  }

  const override = localStorage.getItem(API_OVERRIDE_KEY);
  if (override) return override.replace(/\/$/, '');

  try {
    if (import.meta?.env?.VITE_API_BASE) {
      return String(import.meta.env.VITE_API_BASE).replace(/\/$/, '');
    }
  } catch {
    // non-Vite static execution
  }

  return '';
}

export function getAuthToken() {
  // Authentication is carried by the HttpOnly, Secure session cookie.
  // Remove legacy localStorage bearer tokens so they cannot override the cookie.
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  return '';
}

export function setAuthToken(_token) {
  // Tokens are intentionally inaccessible to JavaScript.
  localStorage.removeItem(TOKEN_STORAGE_KEY);
}

export class ApiError extends Error {
  constructor(message, status = 500, code = 'API_ERROR', details = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request(path, { method = 'GET', body = null, isForm = false, signal = null, timeoutMs = 45000 } = {}) {
  const base = resolveApiBase();
  const headers = {};
  const token = getAuthToken();
  if (token) headers['Authorization'] = `Bearer ${token}`;
  if (body && !isForm) headers['Content-Type'] = 'application/json';

  const timeoutCtrl = new AbortController();
  const timer = setTimeout(() => timeoutCtrl.abort(), timeoutMs);
  if (signal) {
    signal.addEventListener('abort', () => timeoutCtrl.abort(), { once: true });
  }

  let res;
  try {
    res = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
      credentials: 'include',
      signal: timeoutCtrl.signal,
    });
  } catch (err) {
    clearTimeout(timer);
    if (err.name === 'AbortError') {
      if (signal?.aborted) throw err;
      throw new ApiError('Request timed out. The server took too long to respond.', 504, 'TIMEOUT');
    }
    throw new ApiError('Unable to reach the ReZoom AI backend. Check your connection or backend status.', 0, 'NETWORK_ERROR');
  }
  clearTimeout(timer);

  const contentType = res.headers.get('content-type') || '';
  if (!res.ok) {
    let payload = null;
    try {
      payload = contentType.includes('application/json') ? await res.json() : { error: await res.text() };
    } catch {
      payload = { error: `Request failed with status ${res.status}` };
    }
    if (res.status === 401 && path !== '/api/auth/login') {
      window.dispatchEvent(new CustomEvent('rezoom:unauthorized'));
    }
    throw new ApiError(payload?.error || `HTTP ${res.status}`, res.status, payload?.code || 'HTTP_ERROR', payload);
  }

  if (contentType.includes('application/pdf') || contentType.includes('wordprocessingml')) {
    return res.blob();
  }
  return res.json();
}

export const api = {
  // Health
  health: () => request('/api/health', { timeoutMs: 8000 }),
  aiHealth: (live = false) => request(`/api/health/ai${live ? '?live=1' : ''}`, { timeoutMs: 12000 }),

  // Auth & Account
  me: () => request('/api/auth/me'),
  register: (payload) => request('/api/auth/register', { method: 'POST', body: payload }),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: payload }),
  guest: () => request('/api/auth/guest', { method: 'POST' }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  forgotPassword: (email) => request('/api/auth/forgot-password', { method: 'POST', body: { email } }),
  resetPassword: (payload) => request('/api/auth/reset-password', { method: 'POST', body: payload }),
  updateProfile: (payload) => request('/api/account/profile', { method: 'PUT', body: payload }),
  changePassword: (payload) => request('/api/account/password', { method: 'PUT', body: payload }),
  updatePreferences: (payload) => request('/api/account/preferences', { method: 'PUT', body: payload }),
  exportAccountData: () => request('/api/account/export'),
  deleteAccount: () => request('/api/account', { method: 'DELETE', body: { confirm: 'DELETE' } }),

  // Resumes & Versions
  listResumes: (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return request(`/api/resumes${qs ? `?${qs}` : ''}`);
  },
  createResume: (payload) => request('/api/resumes', { method: 'POST', body: payload }),
  getResume: (id) => request(`/api/resumes/${id}`),
  updateResume: (id, payload) => request(`/api/resumes/${id}`, { method: 'PUT', body: payload }),
  deleteResume: (id) => request(`/api/resumes/${id}`, { method: 'DELETE' }),
  duplicateResume: (id) => request(`/api/resumes/${id}/duplicate`, { method: 'POST' }),
  listVersions: (id) => request(`/api/resumes/${id}/versions`),
  createVersion: (id, label, data, template) =>
    request(`/api/resumes/${id}/versions`, { method: 'POST', body: { label, data, template } }),
  restoreVersion: (id, vid) => request(`/api/resumes/${id}/versions/${vid}/restore`, { method: 'POST' }),

  // AI & Processing
  parsePDF: (formData, signal) => request('/api/parse', { method: 'POST', body: formData, isForm: true, signal }),
  optimizeResume: (payload, signal) => request('/api/optimize', { method: 'POST', body: payload, signal }),
  getOptimizationSuggestions: (payload, signal) =>
    request('/api/optimize/suggestions', { method: 'POST', body: payload, signal }),
  aiAssist: (payload, signal) => request('/api/ai/assist', { method: 'POST', body: payload, signal }),
  analyzeMatch: (payload, signal) => request('/api/analyze', { method: 'POST', body: payload, signal }),

  // Exports
  generatePDF: async (payload, signal) => {
    const blob = await request('/api/generate', { method: 'POST', body: payload, signal });
    return window.URL.createObjectURL(blob);
  },
  generateDOCX: async (payload, signal) => {
    const blob = await request('/api/export/docx', { method: 'POST', body: payload, signal });
    return window.URL.createObjectURL(blob);
  },

  // Analytics, Analyses History & Notifications
  analytics: () => request('/api/analytics'),
  listAnalyses: () => request('/api/analyses'),
  deleteAnalysis: (id) => request(`/api/analyses/${id}`, { method: 'DELETE' }),
  platformInsights: () => request('/api/platform-insights'),
  notifications: () => request('/api/notifications'),
  markNotificationRead: (id) => request(`/api/notifications/${id}/read`, { method: 'POST' }),
  markAllNotificationsRead: () => request('/api/notifications/read-all', { method: 'POST' }),
};
