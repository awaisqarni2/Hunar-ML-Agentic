// Admin Dashboard — admin-only page (SRS v1.1 §3.2.9, §3.2.10).
// The LLM Provider Manager lives HERE as a tab, not a separate page:
// the sidebar has one "Admin Dashboard" entry, and /llm-providers
// redirects to /admin?tab=llm-providers.
// Tabs: Overview | Users | Analytics | Agent Logs | LLM Providers |
// Roadmaps | System Settings. Every tab is REAL data from the API — nothing here
// links out to Django admin as the normal path. Django admin is only a
// small fallback link in the footer note for the superuser.
// - Overview: totals from GET /admin/analytics/ + provider counts.
// - Users: GET /admin/users/?search=&status=, Deactivate / Reactivate /
//   Delete (with confirm; the backend refuses your own account).
// - Analytics: GET /admin/analytics/?days=30 — totals + per-day div
//   bar charts (users, tasks assigned/completed, reports, agent calls,
//   failed LLM calls).
// - Agent Logs: GET /admin/logs/?user=&agent=&event_type=&from=&to=
//   &errors_only= — filterable list, newest first, click for detail.
// - LLM Providers: the existing LLMProviders component, reused as-is.
// - Roadmaps: the AdminRoadmaps component — the stored standard
//   roadmaps (vendored library + admin uploads), with upload/edit/
//   deactivate/delete. It sits beside the LLM Providers tab and
//   uses the same IsAdminRole gate on the backend.
// - System Settings: GET/PATCH /admin/settings/ (weak threshold/window,
//   default daily minutes) with range checks.
// New admin endpoints may still be landing (backend work in parallel):
// a 404 shows a plain "not available yet" note instead of an error
// banner, and the rest of the dashboard still works.

import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api, apiError, asList } from '../api.js';
import AdminRoadmaps from './AdminRoadmaps.jsx';
import LLMProviders from './LLMProviders.jsx';

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'users', label: 'Users' },
  { id: 'analytics', label: 'Analytics' },
  { id: 'logs', label: 'Agent Logs' },
  { id: 'llm-providers', label: 'LLM Providers' },
  { id: 'roadmaps', label: 'Roadmaps' },
  { id: 'settings', label: 'System Settings' },
];

// Django admin lives on the backend origin (port 8000 in dev) —
// technical fallback only, in the footer note.
const DJANGO_ADMIN = 'http://localhost:8000/admin/';

export default function AdminDashboard() {
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.id === params.get('tab')) ? params.get('tab') : 'overview';
  const [loading, setLoading] = useState(true);
  const [notAdmin, setNotAdmin] = useState(false);
  const [error, setError] = useState('');
  const [okMsg, setOkMsg] = useState('');
  const [providers, setProviders] = useState([]);
  const [myUsername, setMyUsername] = useState('');

  // Admin check + provider counts. The llm-settings endpoint answers
  // 200 only for admins. /profile/ gives our own username so the Users
  // tab never offers Deactivate/Delete on our own account.
  // Guarded: React StrictMode mounts effects twice in dev, and the
  // check must fire once — a second call would only repeat the 403.
  const checkLoadedRef = useRef(false);
  useEffect(() => {
    if (checkLoadedRef.current) return;
    checkLoadedRef.current = true;
    async function load() {
      setLoading(true); setError('');
      try {
        await api.get('/admin/llm-settings/');
        const { data } = await api.get('/admin/llm-providers/');
        setProviders(Array.isArray(data) ? data : (data.results || []));
        api.get('/profile/').then((r) => setMyUsername(r.data?.username || r.data?.email || '')).catch(() => {});
      } catch (err) {
        if (err.response?.status === 403) setNotAdmin(true);
        else setError(apiError(err));
      } finally { setLoading(false); }
    }
    load();
  }, []);

  function goTab(id) {
    setParams({ tab: id });
    setError(''); setOkMsg('');
  }

  if (loading) return <p className="empty">Loading Admin Dashboard…</p>;
  if (notAdmin) return (
    <div>
      <h1>Admin Dashboard</h1>
      <div className="error" style={{ marginTop: 16 }}>
        Admin only. Log in as an admin to manage Hunar.
      </div>
    </div>
  );

  const active = providers.filter((p) => p.is_active).length;
  const paused = providers.length - active;
  const failed = providers.filter((p) => p.last_test_status === 'failed').length;

  return (
    <div>
      <div className="top">
        <div>
          <h1>Admin Dashboard</h1>
          <p className="sub">Users, analytics, agent logs, LLM providers, roadmaps and system settings — in one place.</p>
        </div>
      </div>
      {error && <div className="error" style={{ marginTop: 16 }}>{error}</div>}
      {okMsg && <div className="ok-msg" style={{ marginTop: 16 }}>{okMsg}</div>}

      {/* Tabs — the LLM Providers tab is where the provider manager lives. */}
      <div className="chips" style={{ marginTop: 18 }}>
        {TABS.map((t) => (
          <button key={t.id} className={`chip ${tab === t.id ? 'chip-on' : ''}`}
            onClick={() => goTab(t.id)}>
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <OverviewTab providers={providers} active={active} paused={paused} failed={failed} />
      )}
      {tab === 'users' && (
        <UsersTab myUsername={myUsername} setError={setError} setOkMsg={setOkMsg} />
      )}
      {tab === 'analytics' && <AnalyticsTab />}
      {tab === 'logs' && <LogsTab />}
      {tab === 'llm-providers' && (
        <div style={{ marginTop: 8 }}>
          <LLMProviders />
        </div>
      )}
      {tab === 'roadmaps' && (
        <div style={{ marginTop: 8 }}>
          <AdminRoadmaps />
        </div>
      )}
      {tab === 'settings' && (
        <SystemSettingsTab setError={setError} setOkMsg={setOkMsg} />
      )}

      <p className="sub" style={{ marginTop: 28 }}>
        Technical fallback only: the superuser can still open{' '}
        <a href={DJANGO_ADMIN} target="_blank" rel="noreferrer">Django admin ↗</a>{' '}
        for raw database rows. Day-to-day admin work happens on this dashboard.
      </p>
    </div>
  );
}

// --- Overview: analytics totals + provider counts -----------------------
// A 404 from the analytics endpoint means it is not live yet: show a
// plain note, not an error — the provider counts below are still real.
function OverviewTab({ providers, active, paused, failed }) {
  const [stats, setStats] = useState(null);
  const [pending, setPending] = useState(false);
  useEffect(() => {
    api.get('/admin/analytics/?days=30')
      .then((r) => setStats(r.data?.totals || r.data))
      .catch((e) => { if (e?.response?.status === 404) setPending(true); });
  }, []);
  const num = (v) => (v ?? '—');
  return (
    <div style={{ marginTop: 22 }}>
      <div className="stats">
        <div className="stat"><small>Users</small><b>{num(stats?.users_total ?? stats?.users)}</b><span>All accounts</span></div>
        <div className="stat"><small>Tasks assigned (30 days)</small><b>{num(stats?.tasks_assigned)}</b><span>{num(stats?.tasks_completed)} completed</span></div>
        <div className="stat"><small>Reports created (30 days)</small><b>{num(stats?.reports_created ?? stats?.reports)}</b><span>Daily reports</span></div>
        <div className="stat"><small>Agent calls (30 days)</small><b>{num(stats?.agent_calls)}</b><span>{num(stats?.failed_llm_calls)} failed LLM calls</span></div>
      </div>
      {pending && (
        <p className="sub">Usage totals for the last 30 days are not available yet — the analytics endpoint is still being added. Provider counts below are live.</p>
      )}
      <div className="stats">
        <div className="stat"><small>LLM provider configs</small><b>{providers.length}</b><span>See the LLM Providers tab</span></div>
        <div className="stat"><small>Active providers</small><b>{active}</b><span>{paused} paused</span></div>
        <div className="stat"><small>Failed LLM tests</small><b>{failed}</b><span>Last test result</span></div>
        <div className="stat"><small>Failed LLM calls (30 days)</small><b>{num(stats?.failed_llm_calls)}</b><span>See Analytics for detail</span></div>
      </div>
    </div>
  );
}

// --- Users: searchable / filterable table with real actions -------------
function UsersTab({ myUsername, setError, setOkMsg }) {
  const [users, setUsers] = useState([]);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState(''); // '' = all, 'active', 'inactive'
  const [pending, setPending] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [openId, setOpenId] = useState(null); // expanded user row

  async function load() {
    setPending(false); setError('');
    try {
      const q = new URLSearchParams();
      if (search.trim()) q.set('search', search.trim());
      if (status) q.set('status', status);
      const { data } = await api.get(`/admin/users/?${q.toString()}`);
      setUsers(asList(data));
    } catch (err) {
      if (err?.response?.status === 404) setPending(true);
      else setError(apiError(err));
    }
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function setActive(user, isActive) {
    setBusyId(user.id); setError(''); setOkMsg('');
    try {
      await api.patch(`/admin/users/${user.id}/`, { is_active: isActive });
      setOkMsg(isActive ? `${user.username || 'User'} reactivated.` : `${user.username || 'User'} deactivated.`);
      load();
    } catch (err) { setError(apiError(err)); } finally { setBusyId(null); }
  }

  async function removeUser(user) {
    if (!window.confirm(`Delete ${user.username || user.email || 'this user'}?\n\nThis removes the account together with ALL of its data (profile, roadmaps, tasks, reports, messages). This cannot be undone.`)) return;
    setBusyId(user.id); setError(''); setOkMsg('');
    try {
      await api.delete(`/admin/users/${user.id}/`);
      setOkMsg('User deleted.');
      load();
    } catch (err) { setError(apiError(err)); } finally { setBusyId(null); }
  }

  if (pending) {
    return (
      <div className="card" style={{ marginTop: 22 }}>
        <h2>Users</h2>
        <p className="empty">The users endpoint is not available yet — it is still being added. Please check back shortly.</p>
      </div>
    );
  }

  return (
    <div className="card" style={{ marginTop: 22 }}>
      <h2>Users</h2>
      <form
        onSubmit={(e) => { e.preventDefault(); load(); }}
        style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 14 }}
      >
        <input
          value={search} onChange={(e) => setSearch(e.target.value)}
          placeholder="Search by name, username or email…" style={{ flex: 1, minWidth: 220 }}
          aria-label="Search users"
        />
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </select>
        <button className="btn" type="submit">Search</button>
      </form>
      {users.length === 0 && <p className="empty">No users match. Try clearing the search or filter.</p>}
      {users.length > 0 && (
        <div style={{ overflowX: 'auto' }}>
          <table className="admin-table">
            <thead>
              <tr><th>Name</th><th>Username</th><th>Email</th><th>Status</th><th>Last active</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {users.map((u) => {
                const isMe = myUsername && (u.username === myUsername || u.email === myUsername);
                const activeUser = u.is_active !== false;
                const name = u.full_name || u.name || '—';
                return (
                  <tr key={u.id}>
                    <td><b>{name}</b></td>
                    <td>{u.username || '—'}</td>
                    <td>{u.email || '—'}</td>
                    <td><span className={`pill ${activeUser ? 'pill-g' : 'pill-b'}`}>{activeUser ? 'Active' : 'Inactive'}</span></td>
                    <td>{u.last_active_at ? new Date(u.last_active_at).toLocaleDateString() : '—'}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpenId(openId === u.id ? null : u.id)}>
                        {openId === u.id ? 'Hide' : 'Details'}
                      </button>{' '}
                      <button
                        type="button" className="btn btn-ghost btn-sm" disabled={busyId === u.id || isMe}
                        title={isMe ? 'You cannot deactivate your own account' : ''}
                        onClick={() => setActive(u, !activeUser)}
                      >{activeUser ? 'Deactivate' : 'Reactivate'}</button>{' '}
                      <button
                        type="button" className="btn btn-ghost btn-sm" disabled={busyId === u.id || isMe}
                        title={isMe ? 'You cannot delete your own account' : ''}
                        onClick={() => removeUser(u)}
                      >Delete</button>
                      {isMe && <span className="sub"> (you)</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {/* Expanded row: account status, roadmap status, task rate.
              The users endpoint carries these when the backend sends
              them; missing values simply show "—". */}
          {users.filter((u) => u.id === openId).map((u) => (
            <div key={`d-${u.id}`} className="card" style={{ marginTop: 12, background: '#0F1A2E' }}>
              <h2 style={{ fontSize: 15 }}>{u.full_name || u.username || 'User'} — details</h2>
              <p style={{ fontSize: 14 }}>Account: <b>{u.is_active === false ? 'Inactive' : 'Active'}</b>
                {u.role ? ` • Role: ${u.role}` : ''}{u.date_joined ? ` • Joined ${new Date(u.date_joined).toLocaleDateString()}` : ''}</p>
              <p style={{ fontSize: 14 }}>Roadmap: <b>{u.roadmap_title || u.active_roadmap || '—'}</b>
                {u.roadmap_percent != null ? ` • ${u.roadmap_percent}% done` : ''}</p>
              <p style={{ fontSize: 14 }}>Task completion rate: <b>{u.task_completion_rate != null ? `${u.task_completion_rate}%` : '—'}</b>
                {u.tasks_completed != null ? ` (${u.tasks_completed} of ${u.tasks_assigned ?? '?'} tasks done)` : ''}</p>
              <p className="sub">Passwords, PINs and chat messages are never shown here.</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// --- Analytics: totals + simple div bar charts --------------------------
function AnalyticsTab() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setPending(false); setError('');
    api.get(`/admin/analytics/?days=${days}`)
      .then((r) => setData(r.data))
      .catch((e) => {
        if (e?.response?.status === 404) setPending(true);
        else setError(apiError(e));
      });
  }, [days]);

  if (pending) {
    return (
      <div className="card" style={{ marginTop: 22 }}>
        <h2>Analytics</h2>
        <p className="empty">Analytics are not available yet — the endpoint is still being added. Please check back shortly.</p>
      </div>
    );
  }

  const t = data?.totals || data || {};
  const perDay = data?.per_day || data?.daily || [];
  const num = (v) => (v ?? '—');
  // Bar chart scale: the biggest daily value sets 100%.
  const maxDay = Math.max(1, ...perDay.map((d) => Math.max(
    d.tasks_assigned || 0, d.tasks_completed || 0, d.reports_created || d.reports || 0,
    d.agent_calls || 0, d.failed_llm_calls || 0)));

  return (
    <div style={{ marginTop: 22 }}>
      {error && <div className="error">{error}</div>}
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <h2 style={{ margin: 0 }}>Analytics</h2>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Period in days">
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
        </select>
      </div>
      <div className="stats">
        <div className="stat"><small>Users</small><b>{num(t.users_total ?? t.users)}</b><span>Total accounts</span></div>
        <div className="stat"><small>Tasks assigned</small><b>{num(t.tasks_assigned)}</b><span>{num(t.tasks_completed)} completed</span></div>
        <div className="stat"><small>Reports created</small><b>{num(t.reports_created ?? t.reports)}</b><span>Daily reports</span></div>
        <div className="stat"><small>Agent calls</small><b>{num(t.agent_calls)}</b><span>{num(t.failed_llm_calls)} failed LLM calls</span></div>
      </div>
      <div className="card">
        <h2>Per day — last {days} days</h2>
        {perDay.length === 0 && <p className="empty">No daily data for this period yet.</p>}
        {perDay.map((d, i) => {
          const date = d.date || d.day || `Day ${i + 1}`;
          const assigned = d.tasks_assigned || 0;
          const completed = d.tasks_completed || 0;
          const reports = d.reports_created ?? d.reports ?? 0;
          const calls = d.agent_calls || 0;
          const failed = d.failed_llm_calls || 0;
          const bar = (v, color) => (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
              <span style={{ width: 130, fontSize: 13, color: '#94A3B8' }}>{v.label}</span>
              <div className="bar-track" style={{ height: 12 }}><i style={{ width: `${Math.round((v.value / maxDay) * 100)}%`, background: color }} /></div>
              <b style={{ fontSize: 13, minWidth: 28, textAlign: 'right' }}>{v.value}</b>
            </div>
          );
          return (
            <div key={date} style={{ padding: '12px 0', borderBottom: '1px solid rgba(255,255,255,0.08)' }}>
              <b style={{ fontSize: 14 }}>{new Date(`${date}T12:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}</b>
              {bar({ label: 'Tasks assigned', value: assigned }, '#3B82F6')}
              {bar({ label: 'Tasks completed', value: completed }, '#16A34A')}
              {bar({ label: 'Reports', value: reports }, '#10B981')}
              {bar({ label: 'Agent calls', value: calls }, '#E2E8F0')}
              {bar({ label: 'Failed LLM calls', value: failed }, '#D97706')}
            </div>
          );
        })}
        <p className="sub" style={{ marginTop: 12 }}>Blue = assigned, green = completed, teal = reports, navy = agent calls, amber = failed LLM calls.</p>
      </div>
    </div>
  );
}

// --- Agent Logs: filterable list, newest first --------------------------
function LogsTab() {
  const [logs, setLogs] = useState([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [openId, setOpenId] = useState(null);
  const [f, setF] = useState({ user: '', agent: '', event_type: '', from: '', to: '', errors_only: false });

  async function load() {
    setPending(false); setError('');
    try {
      const q = new URLSearchParams();
      if (f.user.trim()) q.set('user', f.user.trim());
      if (f.agent.trim()) q.set('agent', f.agent.trim());
      if (f.event_type.trim()) q.set('event_type', f.event_type.trim());
      if (f.from) q.set('from', f.from);
      if (f.to) q.set('to', f.to);
      if (f.errors_only) q.set('errors_only', 'true');
      const { data } = await api.get(`/admin/logs/?${q.toString()}`);
      setLogs(asList(data));
    } catch (err) {
      if (err?.response?.status === 404) setPending(true);
      else setError(apiError(err));
    }
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (pending) {
    return (
      <div className="card" style={{ marginTop: 22 }}>
        <h2>Agent Logs</h2>
        <p className="empty">Agent logs are not available yet — the endpoint is still being added. Please check back shortly.</p>
      </div>
    );
  }

  return (
    <div className="card" style={{ marginTop: 22 }}>
      <h2>Agent Logs</h2>
      <p className="sub">Newest first. Logs show actions and totals, never a user's chat text.</p>
      <form
        onSubmit={(e) => { e.preventDefault(); load(); }}
        style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 14, alignItems: 'end' }}
      >
        <div className="field" style={{ marginBottom: 0 }}><label>User</label>
          <input value={f.user} onChange={(e) => setF({ ...f, user: e.target.value })} placeholder="username or email" />
        </div>
        <div className="field" style={{ marginBottom: 0 }}><label>Agent</label>
          <input value={f.agent} onChange={(e) => setF({ ...f, agent: e.target.value })} placeholder="e.g. roadmap" />
        </div>
        <div className="field" style={{ marginBottom: 0 }}><label>Event type</label>
          <input value={f.event_type} onChange={(e) => setF({ ...f, event_type: e.target.value })} placeholder="e.g. llm_call" />
        </div>
        <div className="field" style={{ marginBottom: 0 }}><label>From</label>
          <input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />
        </div>
        <div className="field" style={{ marginBottom: 0 }}><label>To</label>
          <input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />
        </div>
        <label style={{ fontSize: 14, display: 'flex', gap: 6, alignItems: 'center' }}>
          <input type="checkbox" checked={f.errors_only} onChange={(e) => setF({ ...f, errors_only: e.target.checked })} />
          Errors only
        </label>
        <button className="btn" type="submit">Filter</button>
      </form>
      {error && <div className="error">{error}</div>}
      {logs.length === 0 && <p className="empty">No log entries match these filters.</p>}
      {logs.map((l) => {
        const isError = l.is_error || l.level === 'error' || /fail|error/i.test(l.event_type || '');
        const when = l.created_at ? new Date(l.created_at).toLocaleString() : (l.timestamp || '');
        return (
          <div key={l.id || `${when}-${l.event_type}`} className="trow" style={{ alignItems: 'flex-start', gap: 12, cursor: 'pointer' }}
            onClick={() => setOpenId(openId === l.id ? null : l.id)} role="button" tabIndex={0}
            onKeyDown={(e) => { if (e.key === 'Enter') setOpenId(openId === l.id ? null : l.id); }}>
            <span style={{ flex: 1 }}>
              <b>{l.event_type || l.event || 'Event'}</b>
              {' • '}{l.agent || '—'}{' • '}{l.user || l.username || '—'}
              <br /><small style={{ color: '#94A3B8' }}>{when}</small>
              {openId === l.id && (
                <span style={{ display: 'block', marginTop: 8, fontSize: 14, whiteSpace: 'pre-wrap' }}>
                  {l.detail || l.message || l.summary || 'No further detail recorded for this entry.'}
                </span>
              )}
            </span>
            <span className={`pill ${isError ? 'pill-a' : 'pill-b'}`}>{isError ? 'Error' : 'Info'}</span>
          </div>
        );
      })}
    </div>
  );
}

// --- System Settings: real form with range checks -----------------------
// SRS v1.1 §3.2.10: threshold 1–100, window 1–14 days. Out-of-range
// values are refused with a plain message, never saved.
function SystemSettingsTab({ setError, setOkMsg }) {
  const [form, setForm] = useState(null); // {weak_threshold, weak_window_days, default_daily_minutes, tavily_*}
  const [tavilyInput, setTavilyInput] = useState('');
  const [tavilyTest, setTavilyTest] = useState(null); // {status, detail}
  const [tavilyBusy, setTavilyBusy] = useState(false);
  const [pending, setPending] = useState(false);
  const [localError, setLocalError] = useState('');
  const [busy, setBusy] = useState(false);

  function applySettingsData(d) {
    setForm({
      weak_threshold: d.weak_threshold ?? 50,
      weak_window_days: d.weak_window_days ?? 3,
      default_daily_minutes: d.default_daily_minutes ?? 60,
      tavily_configured: !!d.tavily_configured,
      tavily_masked_key: d.tavily_masked_key || '',
      tavily_source: d.tavily_source || 'none',
    });
  }

  useEffect(() => {
    api.get('/admin/settings/')
      .then((r) => applySettingsData(r.data))
      .catch((e) => { if (e?.response?.status === 404) setPending(true); else setError(apiError(e)); });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function save(e) {
    e.preventDefault();
    setLocalError(''); setError('');
    const threshold = Number(form.weak_threshold);
    const windowDays = Number(form.weak_window_days);
    const dailyMinutes = Number(form.default_daily_minutes);
    if (!(threshold >= 1 && threshold <= 100)) {
      setLocalError('Weak performance threshold must be between 1 and 100 (%).');
      return;
    }
    if (!(windowDays >= 1 && windowDays <= 14)) {
      setLocalError('Weak performance window must be between 1 and 14 days.');
      return;
    }
    if (!(dailyMinutes >= 15 && dailyMinutes <= 480)) {
      setLocalError('Default daily minutes must be between 15 and 480.');
      return;
    }
    setBusy(true);
    try {
      const { data } = await api.patch('/admin/settings/', {
        weak_threshold: threshold, weak_window_days: windowDays,
        default_daily_minutes: dailyMinutes,
      });
      applySettingsData(data);
      setOkMsg('System settings saved. They apply to later evaluations.');
    } catch (err) { setError(apiError(err)); } finally { setBusy(false); }
  }

  async function saveTavilyKey(e) {
    e.preventDefault();
    const cleaned = tavilyInput.replace(/[\s\u200b\ufeff]/g, '');
    if (!cleaned) {
      setLocalError('Paste a Tavily API key (starts with tvly-) before saving.');
      return;
    }
    setLocalError(''); setError(''); setTavilyTest(null); setTavilyBusy(true);
    try {
      const { data } = await api.patch('/admin/settings/', { tavily_api_key: cleaned });
      applySettingsData(data);
      setTavilyInput('');
      setOkMsg('Tavily API key saved securely (encrypted). Click "Test Tavily Key" to verify.');
    } catch (err) { setError(apiError(err)); } finally { setTavilyBusy(false); }
  }

  async function testTavily() {
    setLocalError(''); setError(''); setTavilyBusy(true);
    setTavilyTest({ status: 'testing', detail: 'Contacting api.tavily.com…' });
    try {
      const cleaned = tavilyInput.replace(/[\s\u200b\ufeff]/g, '');
      const { data } = await api.post('/admin/settings/tavily/test/', cleaned ? { tavily_api_key: cleaned } : {});
      setTavilyTest(data);
    } catch (err) {
      setTavilyTest({ status: 'failed', detail: apiError(err) });
    } finally { setTavilyBusy(false); }
  }

  async function removeTavilyKey() {
    if (!window.confirm('Remove the saved Tavily API key from the dashboard?')) return;
    setLocalError(''); setError(''); setTavilyTest(null); setTavilyBusy(true);
    try {
      const { data } = await api.patch('/admin/settings/', { clear_tavily_key: true });
      applySettingsData(data);
      setOkMsg('Saved Tavily API key removed.');
    } catch (err) { setError(apiError(err)); } finally { setTavilyBusy(false); }
  }

  if (pending) {
    return (
      <div className="card" style={{ marginTop: 22 }}>
        <h2>System Settings</h2>
        <p className="empty">System settings are not available yet — the endpoint is still being added. Please check back shortly.</p>
      </div>
    );
  }
  if (!form) return <p className="empty" style={{ marginTop: 22 }}>Loading system settings…</p>;

  return (
    <div className="card" style={{ marginTop: 22 }}>
      <h2>System Settings</h2>
      {localError && <div className="error">{localError}</div>}
      <form onSubmit={save}>
        <div className="row2">
          <div className="field"><label>Weak performance threshold (%)</label>
            <input type="number" min={1} max={100} value={form.weak_threshold}
              onChange={(e) => setForm({ ...form, weak_threshold: e.target.value })} />
            <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>Below this completion / score %, performance counts as weak. Must be 1–100.</p>
          </div>
          <div className="field"><label>Weak performance window (days)</label>
            <input type="number" min={1} max={14} value={form.weak_window_days}
              onChange={(e) => setForm({ ...form, weak_window_days: e.target.value })} />
            <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>How many past days are checked. Must be 1–14. Default is 3.</p>
          </div>
        </div>
        <div className="row2">
          <div className="field"><label>Default daily minutes</label>
            <input type="number" min={15} max={480} value={form.default_daily_minutes}
              onChange={(e) => setForm({ ...form, default_daily_minutes: e.target.value })} />
            <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>Minutes a day for new users. Must be 15–480. Default is 60.</p>
          </div>
        </div>
        <button className="btn" disabled={busy} type="submit">Save system settings</button>
      </form>
      <p style={{ fontSize: 14, marginTop: 18 }}>
        The LLM picks — which model does <b>reasoning</b> and which does
        <b> general chat</b>, and the <b>auto-failover</b> switch — live
        in the <b>LLM Providers</b> tab, not here, so there is only one
        place to change them.
      </p>

      {/* --- Tavily Web Research API Key --- */}
      <div style={{ marginTop: 24, paddingTop: 20, borderTop: '1px solid var(--border)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <h2 style={{ marginBottom: 4 }}>🔎 Tavily Web Research API Key</h2>
            <p className="sub" style={{ margin: 0 }}>
              Used by the Roadmap Agent to search live hiring trends, frameworks, and verified learning resources.{' '}
              <a href="https://app.tavily.com/home" target="_blank" rel="noreferrer">Get a Tavily key ↗</a>
            </p>
          </div>
          <span className={`pill ${form.tavily_configured ? 'pill-g' : 'pill-a'}`}>
            {form.tavily_configured
              ? `● Configured (${form.tavily_source === 'dashboard' ? 'Dashboard' : 'Env'})`
              : 'Not configured'}
          </span>
        </div>
        {form.tavily_masked_key && (
          <p className="sub" style={{ marginTop: 8 }}>
            Saved key: <code>{form.tavily_masked_key}</code>
          </p>
        )}
        <form onSubmit={saveTavilyKey} style={{ marginTop: 12 }}>
          <div className="field">
            <label>Tavily API Key {form.tavily_configured ? '(paste a new key to replace)' : ''}</label>
            <input
              type="password"
              value={tavilyInput}
              onChange={(e) => setTavilyInput(e.target.value)}
              placeholder="tvly-..."
            />
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button className="btn btn-sm" type="submit" disabled={tavilyBusy}>
              {tavilyBusy ? 'Working…' : 'Save Tavily Key'}
            </button>
            <button className="btn btn-ghost btn-sm" type="button" disabled={tavilyBusy} onClick={testTavily}>
              Test Tavily Key
            </button>
            {form.tavily_source === 'dashboard' && (
              <button className="btn btn-ghost btn-sm rm-btn-danger" type="button" disabled={tavilyBusy} onClick={removeTavilyKey}>
                Remove Saved Key
              </button>
            )}
          </div>
        </form>
        {tavilyTest && (
          <p style={{ fontSize: 13.5, marginTop: 10, color: tavilyTest.status === 'ok' ? '#34D399' : tavilyTest.status === 'testing' ? '#94A3B8' : '#F87171' }}>
            <b>{tavilyTest.status === 'ok' ? '✓ Connected:' : tavilyTest.status === 'testing' ? 'Testing…' : '✗ Failed:'}</b>{' '}
            {tavilyTest.detail}
          </p>
        )}
      </div>
    </div>
  );
}
