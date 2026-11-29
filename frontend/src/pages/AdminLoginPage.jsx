// Dedicated Admin Login page (/admin/login): separate from the user workspace
// AuthGateway (no registration tab). Signs in via POST /auth/login/, verifies
// admin role via GET /admin/llm-settings/, and opens /admin directly.

import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, apiError } from '../api.js';
import { clearTokens, isUnlocked, setTokens } from '../auth.js';

export default function AdminLoginPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!isUnlocked()) return;
    let active = true;
    api.get('/admin/llm-settings/')
      .then(() => { if (active) navigate('/admin', { replace: true }); })
      .catch(() => {});
    return () => { active = false; };
  }, [navigate]);

  async function handleSubmit(e) {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError('Please enter both admin username and password.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const { data } = await api.post('/auth/login/', {
        username: username.trim(),
        password,
      });
      if (!data?.access) throw new Error('Login did not return an access token.');
      setTokens({ access: data.access, refresh: data.refresh });
      try {
        await api.get('/admin/llm-settings/');
      } catch (roleErr) {
        clearTokens();
        if (roleErr?.response?.status === 403) {
          setError('This account does not have Admin access.');
        } else {
          setError(apiError(roleErr));
        }
        return;
      }
      navigate('/admin', { replace: true });
    } catch (err) {
      setError(apiError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-hunar-bg auth-glow flex items-center justify-center p-4 text-slate-100 font-sans antialiased">
      <div className="w-full max-w-md rounded-3xl bg-slate-900/85 backdrop-blur-2xl border border-slate-800/90 shadow-2xl p-6 sm:p-8 space-y-6">
        <div className="flex items-center justify-between">
          <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-2xl bg-slate-950 border border-slate-800">
            <span className="font-black tracking-tighter text-lg text-white">
              H<span className="text-emerald-400 text-xl leading-none">.</span>
            </span>
            <span className="text-xs font-bold tracking-wider uppercase text-slate-300">
              HUNAR AI — ADMIN
            </span>
          </div>
          <span className="pill pill-b" style={{ fontSize: 11 }}>Admin Portal</span>
        </div>

        <div>
          <h1 className="text-2xl font-bold text-white m-0">Admin Sign In</h1>
          <p className="text-sm text-slate-400 mt-1">
            Sign in with an administrator account to access users, analytics, logs, LLM providers, and roadmaps.
          </p>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="admin-username" className="block text-xs font-semibold text-slate-300 mb-1.5">
              Username or email
            </label>
            <input
              id="admin-username"
              type="text"
              autoComplete="username"
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin"
              className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
              required
            />
          </div>

          <div>
            <label htmlFor="admin-password" className="block text-xs font-semibold text-slate-300 mb-1.5">
              Password
            </label>
            <div className="relative">
              <input
                id="admin-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full px-4 py-2.5 pr-16 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                required
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs font-semibold text-slate-400 hover:text-slate-200 px-2 py-1 cursor-pointer"
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
          </div>

          <button
            type="submit"
            disabled={busy}
            className="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm transition cursor-pointer disabled:opacity-50"
          >
            {busy ? 'Signing in…' : 'Sign in to Admin'}
          </button>
        </form>
      </div>
    </div>
  );
}
