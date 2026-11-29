// Axios client for the Hunar API (CONTRACT §3).
// Base URL comes from VITE_API_URL, default http://localhost:8000/api/v1.
//
// Auth rules (Fix 1 — the old client fired a storm of refreshes):
// - ONE shared in-flight refresh: parallel 401s all wait on the SAME
//   refresh promise, never fire multiple refreshes.
// - A failed request is retried at most ONCE after a successful refresh.
// - On a 403, on a refresh failure, or on a second 401 for the same
//   request: do NOT re-request that route again. Redirect ONCE — to the
//   PIN screen when the session is locked, to the chat page when the
//   user is logged in, or to the login page when they are not.
// - A 403 here usually means the PIN lock is on: a fresh token would
//   still be locked, so retrying is futile — the PIN screen is the
//   way back, not another request.

import axios from 'axios';
import { getAccess, getRefresh, setTokens, clearTokens } from './auth.js';

export const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

export const api = axios.create({
  baseURL: API_URL,
  // A dead provider must fail fast instead of hanging the chat
  // forever: 90 seconds covers even a slow LLM roadmap draft, but
  // a request that never answers is cut off and the catch in the
  // chat view shows the plain "could not reach the server" reply.
  timeout: 90000,
});

// The one refresh running right now, or null when none is running.
// Every 401 that arrives while this exists waits on it (see below).
let refreshPromise = null;
// True once this page load has redirected for an auth failure, so a
// locked session can never bounce between pages forever.
let redirectedThisLoad = false;

// Redirect at most once per page load, and never twice within a few
// seconds even across a reload (the timestamp survives the reload in
// sessionStorage). Used for every auth-failure redirect below.
function redirectOnce(url) {
  if (redirectedThisLoad) return;
  const now = Date.now();
  const last = Number(sessionStorage.getItem('hunar_last_redirect') || 0);
  if (now - last < 5000) return; // a redirect just happened: do not loop
  redirectedThisLoad = true;
  sessionStorage.setItem('hunar_last_redirect', String(now));
  window.location.href = url;
}

// Send the user to the PIN screen when they are logged in (they have a
// refresh token) or to the login page when they are not.
function goToPinOrLogin() {
  redirectOnce(getRefresh() ? '/pin' : '/login');
}

// Swap the refresh token for a new access token. If one refresh is
// already running, return THAT promise — callers share it instead of
// starting a second refresh. The shared promise is forgotten once it
// settles, so a LATER expiry can refresh again.
function refreshAccess() {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    const { data } = await axios.post(`${API_URL}/auth/refresh/`, { refresh: getRefresh() });
    setTokens({ access: data.access });
    return data.access;
  })();
  refreshPromise.then(
    () => { refreshPromise = null; },
    () => { refreshPromise = null; },
  );
  return refreshPromise;
}

// Attach the access token to every request.
api.interceptors.request.use((config) => {
  const access = getAccess();
  if (access) config.headers.Authorization = `Bearer ${access}`;
  return config;
});

// Handle 401 (expired access) and 403 (locked / not allowed).
api.interceptors.response.use(
  (res) => res,
  async (err) => {
    const original = err.config || {};
    const status = err.response?.status;
    const url = String(original.url || '');

    // 401: the access token expired. Never try to refresh the refresh
    // call itself — that would loop on a dead refresh token.
    if (status === 401 && !url.includes('/auth/refresh/')) {
      // Second 401 for the same request: the new token is locked or
      // dead too. Stop here — go to the PIN screen (or login when
      // there is no refresh token at all). The access token is KEPT:
      // POST /pin/verify/ needs an (even locked) token to
      // authenticate, and the shell shows the PIN screen — never
      // data calls — while the token is not unlocked, so keeping it
      // cannot cause another storm.
      if (original._retried) {
        goToPinOrLogin();
        return Promise.reject(err);
      }
      if (!getRefresh()) {
        goToPinOrLogin();
        return Promise.reject(err);
      }
      // First 401: wait on the ONE shared refresh, then replay this
      // request exactly once with the new token.
      original._retried = true;
      try {
        const access = await refreshAccess();
        original.headers.Authorization = `Bearer ${access}`;
        return api(original);
      } catch {
        // The refresh itself failed: the refresh token is dead, so
        // the user must sign in again with their password.
        clearTokens();
        redirectOnce('/login');
        return Promise.reject(err);
      }
    }

    // 403: never retry this request.
    if (status === 403) {
      const detail = String(err.response.data?.detail || '').toLowerCase();
      if (detail.includes('lock') || detail.includes('pin')) {
        // Locked session: a fresh token would still be locked, so
        // retrying is futile. Show the PIN screen once — and KEEP
        // the locked access token: POST /pin/verify/ needs it to
        // authenticate, so keeping it saves a refresh round-trip.
        // The shell shows the PIN screen (never data calls) while
        // the token is not unlocked, so keeping it cannot loop.
        redirectOnce('/pin');
        return Promise.reject(err);
      }
      // Any other 403 (e.g. a non-admin opening an admin page):
      // send the user back to the chat page once — unless they are
      // already there, where reloading the same page would loop.
      if (window.location.pathname !== '/') {
        redirectOnce(getRefresh() ? '/' : '/login');
      }
      return Promise.reject(err);
    }

    return Promise.reject(err);
  }
);

// --- Admin check cache (Fix 1) ---
// The admin check (GET /admin/llm-settings/) is called at most once
// per browser session: its outcome is cached in sessionStorage, so a
// 403 for a non-admin is recorded once and never re-requested.
// Returns 'yes', 'no', or null (not checked yet this session).
export function adminCheckCached() {
  return sessionStorage.getItem('hunar_admin_check');
}
export function setAdminCheck(isAdmin) {
  sessionStorage.setItem('hunar_admin_check', isAdmin ? 'yes' : 'no');
}
export function clearAdminCheck() {
  sessionStorage.removeItem('hunar_admin_check');
}

// Small helpers shared by pages.

// The API may return a plain array or a paginated {results: [...]} object.
export function asList(data) {
  if (Array.isArray(data)) return data;
  if (data && Array.isArray(data.results)) return data.results;
  return [];
}

// Turn an axios error into one short, plain-English message for the screen.
export function apiError(err) {
  if (!err.response) return 'Could not reach the server. Is the backend running on port 8000?';
  const d = err.response.data;
  if (typeof d === 'string') return d;
  if (d?.detail) return d.detail;
  if (d) {
    const first = Object.values(d).flat()[0];
    if (typeof first === 'string') return first;
  }
  return `Request failed (${err.response.status}). Please try again.`;
}

// Format a Date as YYYY-MM-DD for the tasks API (?from=&to=).
export function isoDate(d) {
  return d.toISOString().slice(0, 10);
}
export function todayStr() { return isoDate(new Date()); }
export function addDaysStr(dateStr, n) {
  const d = new Date(dateStr + 'T12:00:00');
  d.setDate(d.getDate() + n);
  return isoDate(d);
}
