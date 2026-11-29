// Admin Dashboard page (Fix 4): a SEPARATE page on its own route
// ('/admin'), OUTSIDE the user workspace shell — never a tab inside
// it. Renders AdminDashboard untouched, with Admin name, immediate PIN Lock,
// and Sign out confirmation popup in the top-right header.

import React, { useEffect, useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { api } from '../api.js';
import {
  clearTokens,
  getAccess,
  getRefresh,
  lockSession,
  needsPin,
} from '../auth.js';
import AdminDashboard from './AdminDashboard.jsx';
import PinLock from './PinLock.jsx';

export default function AdminPage() {
  const navigate = useNavigate();
  const hasSession = !!(getAccess() || getRefresh());
  const [locked, setLocked] = useState(() => needsPin());
  const [adminName, setAdminName] = useState('Admin');
  const [showSignOutConfirm, setShowSignOutConfirm] = useState(false);

  useEffect(() => {
    if (!hasSession || locked) return;
    let active = true;
    api.get('/profile/')
      .then((r) => {
        if (!active) return;
        const d = r?.data || {};
        const name = (d.name || d.username || d.email || '').trim();
        if (name) setAdminName(name);
      })
      .catch(() => {});
    return () => { active = false; };
  }, [hasSession, locked]);

  if (!hasSession) {
    return <Navigate to="/admin/login" replace />;
  }

  if (locked) {
    return (
      <PinLock
        onUnlocked={() => setLocked(false)}
        redirectTo="/admin"
        loginPath="/admin/login"
      />
    );
  }

  function handleImmediateLock() {
    lockSession();
    setLocked(true);
  }

  function handleConfirmSignOut() {
    clearTokens();
    setShowSignOutConfirm(false);
    navigate('/admin/login', { replace: true });
  }

  return (
    <div className="min-h-screen bg-hunar-bg text-slate-100 font-sans antialiased">
      <header className="h-16 border-b border-slate-800/60 px-4 md:px-8 flex items-center justify-between gap-3 bg-hunar-rail/80 sticky top-0 z-20">
        <div className="flex items-center gap-2.5">
          <span className="font-black tracking-tighter text-lg text-white">
            H<span className="text-emerald-400 text-xl leading-none">.</span>
          </span>
          <span className="text-xs font-bold tracking-wider uppercase text-slate-300">HUNAR AI — Admin</span>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap">
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl bg-slate-900/90 border border-slate-800 text-xs font-semibold text-slate-200">
            <span className="w-2 h-2 rounded-full bg-emerald-400" aria-hidden="true" />
            <span>{adminName}</span>
          </div>
          <button
            type="button"
            onClick={handleImmediateLock}
            className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-amber-300 transition cursor-pointer"
            title="Lock Admin session with PIN immediately"
          >
            🔒 Lock
          </button>
          <button
            type="button"
            onClick={() => setShowSignOutConfirm(true)}
            className="px-3 py-1.5 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-xs font-semibold text-rose-300 transition cursor-pointer"
          >
            Sign out
          </button>
        </div>
      </header>

      <main className="max-w-6xl w-full mx-auto px-4 md:px-8 py-8">
        <AdminDashboard />
      </main>

      {showSignOutConfirm && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="admin-signout-title"
          onClick={(e) => { if (e.target === e.currentTarget) setShowSignOutConfirm(false); }}
          className="fixed inset-0 z-50 bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="w-full max-w-sm rounded-2xl bg-slate-900 border border-slate-800 shadow-2xl p-6 space-y-4">
            <div>
              <h2 id="admin-signout-title" className="text-lg font-bold text-white m-0">
                Sign out of Admin?
              </h2>
              <p className="text-sm text-slate-400 mt-1.5 mb-0">
                You will be signed out of your administrator session and returned to the Admin login page.
              </p>
            </div>
            <div className="flex items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={() => setShowSignOutConfirm(false)}
                className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold transition cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmSignOut}
                className="px-4 py-2 rounded-xl bg-rose-500 hover:bg-rose-400 text-slate-950 text-xs font-bold transition cursor-pointer"
              >
                Sign out
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
