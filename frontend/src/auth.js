// Auth token storage (CONTRACT §3 + §5).
// Refresh token lives in localStorage (survives closing the tab).
// Access token + unlocked flag live in sessionStorage (cleared on tab close).
// If a refresh token exists but there is no unlocked access token,
// the app shows ONLY the PIN screen.

export function getRefresh() { return localStorage.getItem('hunar_refresh'); }
export function getAccess() { return sessionStorage.getItem('hunar_access'); }
export function setTokens({ refresh, access }) {
  if (refresh) localStorage.setItem('hunar_refresh', refresh);
  if (access) sessionStorage.setItem('hunar_access', access);
}
export function clearTokens() {
  localStorage.removeItem('hunar_refresh');
  sessionStorage.removeItem('hunar_access');
}

// Lock the profile: drop the unlocked access token, keep the refresh
// token, so the app shows the PIN screen next. This is the same
// mechanism as the login-time PIN lock — no parallel lock system.
export function lockSession() {
  sessionStorage.removeItem('hunar_access');
}

// Read the `unlocked` claim out of a JWT without a library.
// Returns true only when the payload says unlocked=true.
export function tokenIsUnlocked(token) {
  if (!token) return false;
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
    return payload.unlocked === true;
  } catch {
    return false;
  }
}

// True when the user is fully signed in (unlocked access token present).
export function isUnlocked() { return tokenIsUnlocked(getAccess()); }
// True when the user has a refresh token but no unlocked access token.
export function needsPin() { return !!getRefresh() && !isUnlocked(); }
