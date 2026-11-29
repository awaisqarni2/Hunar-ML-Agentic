// LLM Providers — admin-only page (LLM Provider Manager).
// The admin can add MANY configs, even several of the same provider
// ("Groq main" + "Groq backup"), pick different models for reasoning
// and for general chat, and switch auto-failover on/off.
// API: GET/POST /admin/llm-providers/, GET /admin/llm-catalog/,
// GET/PATCH /admin/llm-settings/, POST /admin/llm-providers/<id>/test/.
// Keys are never shown in full — the API only returns a masked key.
// This page is deliberately brief: one line per provider (name +
// tagline + Get key link + key-format hint). Model choice is a
// compact dropdown per config, with ★ Recommended in the label only
// — there is no model table or provider essay here.

import { useEffect, useState } from 'react';
import { api, apiError } from '../api.js';

export default function LLMProviders() {
  const [loading, setLoading] = useState(true);
  const [notAdmin, setNotAdmin] = useState(false);
  const [error, setError] = useState('');
  const [okMsg, setOkMsg] = useState('');
  const [catalog, setCatalog] = useState(null);
  const [providers, setProviders] = useState([]);
  const [settings, setSettings] = useState(null);
  // Add/edit form state (null = form closed).
  const [form, setForm] = useState(null);
  const [testResults, setTestResults] = useState({});

  // Load everything at once: catalog, configs, and the model picks.
  // `initial` is only true for the first load: the full-page
  // "Loading LLM providers…" spinner must only show then. Every
  // later refresh (test / toggle / delete / save) reloads in the
  // background instead — the old code unmounted the whole list to
  // a spinner on every click, hiding the test result it had just set.
  async function load({ initial = false } = {}) {
    if (initial) setLoading(true);
    setError('');
    try {
      const [cat, list, set] = await Promise.all([
        api.get('/admin/llm-catalog/'),
        api.get('/admin/llm-providers/'),
        api.get('/admin/llm-settings/'),
      ]);
      setCatalog(cat.data); setProviders(list.data); setSettings(set.data);
    } catch (err) {
      if (err.response?.status === 403) setNotAdmin(true);
      else setError(apiError(err));
    } finally { if (initial) setLoading(false); }
  }
  useEffect(() => { load({ initial: true }); }, []);

  // --- model selection card (which config does reasoning / chat) ---
  async function saveSettings(e) {
    e.preventDefault(); setError(''); setOkMsg('');
    try {
      const { data } = await api.patch('/admin/llm-settings/', {
        default_reasoning_config: settings.default_reasoning_config || null,
        default_general_config: settings.default_general_config || null,
        auto_failover: settings.auto_failover,
      });
      setSettings(data);
      setOkMsg('Model selection saved. Reasoning and general chat now use the configs you picked.');
    } catch (err) { setError(apiError(err)); }
  }

  // --- provider cards: test, toggle active, delete ---
  async function testProvider(id) {
    setTestResults((r) => ({ ...r, [id]: { status: 'testing' } }));
    try {
      const { data } = await api.post(`/admin/llm-providers/${id}/test/`, {});
      setTestResults((r) => ({ ...r, [id]: data }));
      load(); // refresh last_test_status shown on the card
    } catch (err) {
      setTestResults((r) => ({ ...r, [id]: { status: 'failed', detail: apiError(err) } }));
    }
  }
  async function toggleActive(config) {
    try {
      await api.patch(`/admin/llm-providers/${config.id}/`, { is_active: !config.is_active });
      load();
    } catch (err) { setError(apiError(err)); }
  }
  async function deleteProvider(config) {
    if (!window.confirm(`Delete "${config.label}"? Hunar will stop using this provider account.`)) return;
    try { await api.delete(`/admin/llm-providers/${config.id}/`); load(); }
    catch (err) { setError(apiError(err)); }
  }

  // --- add/edit form ---
  function openAddForm() {
    setForm({ id: null, provider: 'groq', label: '', api_key: '',
      reasoning_model: '', general_model: '', priority: 10, is_active: true,
      reasoning_custom: false, general_custom: false });
  }
  function openEditForm(config) {
    const provider = catalog.providers.find((p) => p.id === config.provider);
    const models = provider ? provider.models.map((m) => m.id) : [];
    setForm({ id: config.id, provider: config.provider, label: config.label,
      api_key: '', // blank = keep the saved key
      reasoning_model: config.reasoning_model || '',
      general_model: config.general_model || '',
      priority: config.priority, is_active: config.is_active,
      reasoning_custom: config.reasoning_model && !models.includes(config.reasoning_model),
      general_custom: config.general_model && !models.includes(config.general_model) });
  }
  async function saveForm(e) {
    e.preventDefault(); setError(''); setOkMsg('');
    const body = {
      label: form.label, provider: form.provider,
      reasoning_model: form.reasoning_model, general_model: form.general_model,
      priority: Number(form.priority), is_active: form.is_active,
    };
    // Clean the pasted key before sending: remove all spaces, newlines
    // and invisible characters (a wrapped paste often brings them along).
    // Blank = keep saved key.
    if (form.api_key) body.api_key = form.api_key.replace(/[\s\u200b\ufeff]/g, '');
    try {
      if (form.id) await api.patch(`/admin/llm-providers/${form.id}/`, body);
      else await api.post('/admin/llm-providers/', body);
      setForm(null); setOkMsg('Provider saved.');
      // The model/key may just have changed, so any old "Test: ok"
      // line on a card is now stale — clear it, or it would keep
      // vouching for the OLD model/key.
      setTestResults({});
      load();
    } catch (err) { setError(apiError(err)); }
  }

  if (loading) return <p className="empty">Loading LLM providers…</p>;
  if (notAdmin) return (
    <div>
      <h1>LLM Providers</h1>
      <div className="error" style={{ marginTop: 16 }}>
        Admin only. Log in as an admin to manage LLM providers.
      </div>
    </div>
  );

  const selectedProvider = catalog?.providers.find((p) => p.id === form?.provider);
  const configName = (id) => {
    const c = providers.find((p) => p.id === id);
    return c ? `${c.label} (${c.provider_name})` : '—';
  };

  return (
    <div>
      <div className="top">
        <div>
          <h1>LLM Providers</h1>
          <p className="sub">Add provider accounts, pick the models for reasoning and chat, and let Hunar switch providers when one hits its limit.</p>
        </div>
        <button className="btn" onClick={openAddForm}>+ Add Provider</button>
      </div>
      {error && <div className="error" style={{ marginTop: 16 }}>{error}</div>}
      {okMsg && <div className="ok-msg" style={{ marginTop: 16 }}>{okMsg}</div>}

      {/* --- Model selection: reasoning and general, independently --- */}
      {settings && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>🧠 Model selection</h2>
          <form onSubmit={saveSettings}>
            <div className="grid2">
              <div className="field">
                <label>Reasoning model — hard thinking (roadmaps, planning)</label>
                <select value={settings.default_reasoning_config || ''}
                  onChange={(e) => setSettings({ ...settings, default_reasoning_config: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">— No config picked (use priority order) —</option>
                  {providers.map((c) => (
                    <option key={c.id} value={c.id}>{c.label} — {c.provider_name} • {c.reasoning_model || 'catalog default'}</option>
                  ))}
                </select>
                <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
                  Now: <b>{configName(settings.default_reasoning_config)}</b>
                </p>
              </div>
              <div className="field">
                <label>General chat model — everyday questions</label>
                <select value={settings.default_general_config || ''}
                  onChange={(e) => setSettings({ ...settings, default_general_config: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">— No config picked (use priority order) —</option>
                  {providers.map((c) => (
                    <option key={c.id} value={c.id}>{c.label} — {c.provider_name} • {c.general_model || 'catalog default'}</option>
                  ))}
                </select>
                <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
                  Now: <b>{configName(settings.default_general_config)}</b>
                </p>
              </div>
            </div>
            <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', fontSize: 14 }}>
              <input type="checkbox" checked={settings.auto_failover}
                onChange={(e) => setSettings({ ...settings, auto_failover: e.target.checked })} />
              <span><b>Auto-failover</b> — If the selected provider hits its limit, Hunar automatically switches to the next enabled provider you ranked.</span>
            </label>
            <div style={{ marginTop: 16 }}>
              <button className="btn" type="submit">Save model selection</button>
            </div>
          </form>
        </div>
      )}

      {/* --- Add / edit form --- */}
      {form && selectedProvider && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>{form.id ? `Edit ${form.label}` : 'Add a provider'}</h2>
          <form onSubmit={saveForm}>
            <div className="grid2">
              <div className="field">
                <label>Provider</label>
                <select value={form.provider} disabled={!!form.id}
                  onChange={(e) => setForm({ ...form, provider: e.target.value, reasoning_model: '', general_model: '' })}>
                  {catalog.providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </div>
              <div className="field">
                <label>Label — your nickname for this account</label>
                <input value={form.label} placeholder="e.g. Groq main, Groq backup"
                  onChange={(e) => setForm({ ...form, label: e.target.value })} required />
              </div>
            </div>

            {/* One line per provider: name + tagline + Get key link + key hint. */}
            <p style={{ fontSize: 13, color: '#94A3B8', marginTop: 4 }}>
              <b>{selectedProvider.name}</b> — {selectedProvider.tagline}{' '}
              <a href={selectedProvider.key_url} target="_blank" rel="noreferrer">Get key</a>
              {' • '}Keys look like: {selectedProvider.key_example}
            </p>

            <div className="field" style={{ marginTop: 14 }}>
              <label>API key {form.id ? '(leave blank to keep the saved key)' : ''}</label>
              <input type="password" value={form.api_key} placeholder={selectedProvider.key_example}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })} required={!form.id} />
              <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 4 }}>
                Paste the key exactly — spaces and line breaks are removed automatically.
                Gemini keys start with AIza (capital I, not lowercase L).
              </p>
            </div>
            <div className="grid2">
              <div className="field">
                <label>Reasoning model</label>
                {form.reasoning_custom ? (
                  <div>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <input value={form.reasoning_model} placeholder="e.g. gemini-4-neon"
                        onChange={(e) => setForm({ ...form, reasoning_model: e.target.value })} />
                      <button type="button" className="btn btn-ghost btn-sm"
                        style={{ whiteSpace: 'nowrap' }}
                        onClick={() => setForm({ ...form, reasoning_custom: false, reasoning_model: '' })}>
                        ← List
                      </button>
                    </div>
                    <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 4 }}>
                      Enter any exact provider model ID, then use Test to verify it live.
                    </p>
                  </div>
                ) : (
                  <>
                    <select value={form.reasoning_model}
                      onChange={(e) => {
                        if (e.target.value === '__custom') setForm({ ...form, reasoning_custom: true, reasoning_model: '' });
                        else setForm({ ...form, reasoning_model: e.target.value });
                      }}>
                      <option value="">Catalog default (recommended)</option>
                      {selectedProvider.models.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id}){m.recommended && m.best_for !== 'general' ? ' ★ Recommended' : ''}{m.note ? ' (legacy)' : ''}
                        </option>
                      ))}
                      <option value="__custom">Custom… (type any model ID)</option>
                    </select>
                    {(() => {
                      const picked = selectedProvider.models.find((m) => m.id === form.reasoning_model);
                      return picked?.why ? (
                        <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 4 }}>{picked.why}</p>
                      ) : null;
                    })()}
                  </>
                )}
              </div>
              <div className="field">
                <label>General chat model</label>
                {form.general_custom ? (
                  <div>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <input value={form.general_model} placeholder="e.g. gemini-4-hydrogen"
                        onChange={(e) => setForm({ ...form, general_model: e.target.value })} />
                      <button type="button" className="btn btn-ghost btn-sm"
                        style={{ whiteSpace: 'nowrap' }}
                        onClick={() => setForm({ ...form, general_custom: false, general_model: '' })}>
                        ← List
                      </button>
                    </div>
                    <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 4 }}>
                      Enter any exact provider model ID, then use Test to verify it live.
                    </p>
                  </div>
                ) : (
                  <>
                    <select value={form.general_model}
                      onChange={(e) => {
                        if (e.target.value === '__custom') setForm({ ...form, general_custom: true, general_model: '' });
                        else setForm({ ...form, general_model: e.target.value });
                      }}>
                      <option value="">Catalog default (recommended)</option>
                      {selectedProvider.models.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id}){m.recommended && m.best_for !== 'reasoning' ? ' ★ Recommended' : ''}{m.note ? ' (legacy)' : ''}
                        </option>
                      ))}
                      <option value="__custom">Custom… (type any model ID)</option>
                    </select>
                    {(() => {
                      const picked = selectedProvider.models.find((m) => m.id === form.general_model);
                      return picked?.why ? (
                        <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 4 }}>{picked.why}</p>
                      ) : null;
                    })()}
                  </>
                )}
              </div>
            </div>
            <div className="grid2">
              <div className="field">
                <label>Priority — lower is tried first</label>
                <input type="number" value={form.priority}
                  onChange={(e) => setForm({ ...form, priority: e.target.value })} />
              </div>
              <div className="field">
                <label>Active?</label>
                <label style={{ display: 'flex', gap: 8, fontSize: 14, fontWeight: 400 }}>
                  <input type="checkbox" checked={form.is_active}
                    onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
                  Use this provider (switch off to pause it)
                </label>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 10 }}>
              <button className="btn" type="submit">Save provider</button>
              <button className="btn btn-ghost" type="button" onClick={() => setForm(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* --- Provider list --- */}
      <div style={{ marginTop: 22 }}>
        {providers.length === 0 && (
          <p className="empty">No providers yet. Click “+ Add Provider” — start with Groq, it is free and fast.</p>
        )}
        {providers.map((c) => {
          const test = testResults[c.id];
          return (
            <div className="card" key={c.id} style={{ marginBottom: 14 }}>
              <div className="top">
                <div>
                  <h2 style={{ marginBottom: 4 }}>{c.label} <span className="pill pill-b">{c.provider_name}</span></h2>
                  <p className="sub">Key: {c.masked_key || '—'} • Priority {c.priority} • Used {c.usage_count} times</p>
                </div>
                <span className={c.is_active ? 'pill pill-g' : 'pill pill-a'}>
                  {c.is_active ? '● Active' : 'Paused'}
                </span>
              </div>
              <p style={{ fontSize: 14, marginTop: 10 }}>
                Reasoning: <b>{c.reasoning_model || 'catalog default'}</b>
                {' • '}General: <b>{c.general_model || 'catalog default'}</b>
              </p>
              <p style={{ fontSize: 13, marginTop: 6 }}>
                Last test: <b>{c.last_test_status}</b>
                {c.last_tested_at ? ` (${new Date(c.last_tested_at).toLocaleString()})` : ''}
                {c.last_error ? ` — ${c.last_error}` : ''}
              </p>
              {test && test.status !== 'testing' && (
                <p style={{ fontSize: 13, marginTop: 6, color: test.status === 'ok' ? '#34D399' : '#F87171' }}>
                  Test: <b>{test.status}</b> — {test.detail || ''} {test.model ? `(model: ${test.model})` : ''}
                </p>
              )}
              <div style={{ display: 'flex', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
                <button className="btn btn-ghost" onClick={() => testProvider(c.id)}
                  disabled={test?.status === 'testing'}>
                  {test?.status === 'testing' ? 'Testing…' : 'Test'}
                </button>
                <button className="btn btn-ghost" onClick={() => toggleActive(c)}>
                  {c.is_active ? 'Pause' : 'Activate'}
                </button>
                <button className="btn btn-ghost" onClick={() => openEditForm(c)}>Edit</button>
                <button className="btn btn-ghost" onClick={() => deleteProvider(c)}>Delete</button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
