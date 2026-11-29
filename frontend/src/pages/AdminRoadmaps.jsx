// Admin Roadmaps — the Roadmaps tab of the Admin Dashboard.
// Two lists, kept apart so the admin never confuses them:
// - Standard roadmaps: the stored templates (the 9 curated ones,
//   agent-built rows and templates uploaded from a file). The
//   admin can edit, deactivate and delete these here.
// - User roadmaps: every Roadmap users actually have (owner,
//   title/goal, version, status, days, created date), newest
//   first. The admin can edit one as JSON (saved as a NEW
//   version, the old one archived — see below) and delete one
//   (its Pending tasks are dismissed first, never orphaned).
// The vendored snapshot files are NOT listed here: migration
// 0010 deleted the vendored stored rows, and the snapshots are
// reference data, not library entries — so the standard section
// only ever shows rows that exist in the database.
// API: GET /admin/roadmaps/?search=&page=&user_page= returns
// {roadmaps: [...], user_roadmaps: [...], page, user_page,
// page_size, total, total_pages, standard_total,
// standard_total_pages, user_total, user_total_pages} — each
// section paginates on its OWN page, 10 rows per page, so one
// long section never hides the other (?page=N pages the
// standards, ?user_page=N pages the user roadmaps).
// POST /admin/roadmaps/upload/ (multipart file + key + title +
// keywords), GET/PATCH/DELETE /admin/roadmaps/<key>/,
// GET/PATCH/DELETE /admin/roadmaps/users/<id>/ (user roadmaps:
// GET returns the roadmap as schema JSON in "roadmap", PATCH
// takes {roadmap_json, change_note?} and saves a new version,
// DELETE dismisses its Pending tasks first).
// Rules the backend enforces (shown here as plain messages):
// - A stored vendored row (one that still exists in the database,
//   e.g. from before the deletion) can only be deactivated, never
//   deleted.
// - Deactivating a template hides it from the standard library,
//   from matching, and from standard builds. Roadmaps users
//   already built from it are untouched (they hold copied content).
// - An uploaded template has no refresh source: to update one,
//   edit it here or upload a new file under a new key.
// Milestone editing is a JSON textarea (the stored shape is
// documented in the backend): title/keywords/active cover the
// everyday edits, the JSON box is there for the deep ones.

import { useEffect, useRef, useState } from 'react';
import { api, apiError } from '../api.js';
// The delete confirmations and success notices live in a plain
// module (no JSX) so they can be tested with plain node: every
// message names the roadmap by title AND by the fields that
// tell look-alikes apart (owner/version/status for user
// roadmaps, source/state/key for standard ones).
import {
  standardRoadmapDeleteConfirm,
  standardRoadmapDeletedMessage,
  userRoadmapDeleteConfirm,
  userRoadmapDeletedMessage,
} from '../adminRoadmapsMessages.js';

export default function AdminRoadmaps() {
  const [loading, setLoading] = useState(true);
  const [notAdmin, setNotAdmin] = useState(false);
  const [error, setError] = useState('');
  const [okMsg, setOkMsg] = useState('');
  const [roadmaps, setRoadmaps] = useState([]);
  // Every user's own roadmap, newest first (read-only here).
  const [userRoadmaps, setUserRoadmaps] = useState([]);
  const [search, setSearch] = useState('');
  // Per-section pagination (10 rows per page per section):
  // `page` pages the standard list, `userPage` the user list.
  // The totals come from the list reply.
  const [page, setPage] = useState(1);
  const [userPage, setUserPage] = useState(1);
  const [standardTotalPages, setStandardTotalPages] = useState(1);
  const [userTotalPages, setUserTotalPages] = useState(1);
  const [standardTotal, setStandardTotal] = useState(0);
  const [userTotal, setUserTotal] = useState(0);
  // Upload form state (null = form closed).
  const [uploadForm, setUploadForm] = useState(null);
  // "Build with agent" form state (null = form closed).
  const [buildForm, setBuildForm] = useState(null);
  const [buildBusy, setBuildBusy] = useState(false);
  // The last build's reply (null = no build yet this visit): the
  // stored template + its "research" (the sources actually used).
  const [buildResult, setBuildResult] = useState(null);
  // Edit form state (null = form closed). `key` names the row.
  const [editForm, setEditForm] = useState(null);
  // User-roadmap JSON edit form (null = closed): `id` names the
  // user roadmap, `jsonText` is the schema JSON from the GET,
  // `changeNote` is stored as the new version's change summary.
  const [userEditForm, setUserEditForm] = useState(null);
  const [userEditBusy, setUserEditBusy] = useState(false);
  // Expanded detail: key -> full row (milestones) once loaded.
  const [details, setDetails] = useState({});
  // Tier 1 Canonical Core Roadmaps (30-day TTL cache + One-Click Refresh + Delete)
  // and Tier 2 User Personalized Roadmaps (list + Delete).
  const [coreRoadmaps, setCoreRoadmaps] = useState([]);
  const [personalizedRoadmaps, setPersonalizedRoadmaps] = useState([]);
  const [staleCount, setStaleCount] = useState(0);
  const [coreRoleInput, setCoreRoleInput] = useState('');
  const [coreBusySlug, setCoreBusySlug] = useState('');
  // Segmented view filter for clean Admin Roadmaps navigation.
  const [sectionTab, setSectionTab] = useState('all'); // 'all' | 'core' | 'standard' | 'users'
  // Full read-only roadmap preview modal (opened by the "View" button next to Delete).
  const [viewModal, setViewModal] = useState(null); // {kind, title, subtitle, summary, phases, loading}

  function openCoreView(cr) {
    const data = cr.roadmap_data || {};
    const phases = (data.phases || []).map((p, idx) => ({
      title: p.phase_name || `Phase ${idx + 1}`,
      meta: `${p.estimated_weeks ? `${p.estimated_weeks}w • ` : ''}${(p.nodes || []).length} modules`,
      modules: (p.nodes || []).map((n) => ({
        title: n.title,
        description: n.description || '',
        badges: [
          n.priority ? { label: n.priority, cls: n.priority === 'critical' ? 'pill-a' : 'pill-b' } : null,
          n.estimated_hours ? { label: `${n.estimated_hours} h`, cls: 'pill-b' } : null,
        ].filter(Boolean),
        topics: n.key_topics || [],
        resources: (n.recommended_resources || []).map((r) => ({
          title: r.resource_name || r.title || r.url,
          url: r.url || '',
          type: r.resource_type || r.type || '',
        })),
      })),
    }));
    setViewModal({
      title: cr.role_title,
      subtitle: `Core Roadmap (Tier 1) • ${cr.role_slug} • v${cr.version} • ${cr.is_stale ? 'Needs Update' : 'Fresh'}`,
      summary: cr.market_summary || data.market_summary || '',
      phases,
      loading: false,
    });
  }

  function openPersonalizedView(pr) {
    const data = pr.personalized_data || {};
    const phases = (data.personalized_phases || []).map((p, idx) => ({
      title: p.phase_name || `Phase ${idx + 1}`,
      meta: `${(p.nodes || []).length} nodes`,
      modules: (p.nodes || []).map((n) => ({
        title: n.title,
        description: n.reason || '',
        badges: [
          { label: (n.status || 'locked').replace('_', ' '), cls: n.status === 'completed' || n.status === 'skipped' ? 'pill-g' : n.status === 'unlocked' || n.status === 'in_progress' ? 'pill-b' : 'pill-a' },
          n.is_remedial ? { label: 'Remedial', cls: 'pill-a' } : null,
          n.estimated_hours ? { label: `${n.estimated_hours} h`, cls: 'pill-b' } : null,
        ].filter(Boolean),
        topics: n.key_topics || [],
        resources: [],
      })),
    }));
    setViewModal({
      title: pr.role_title,
      subtitle: `Personalized Skill Tree • by ${pr.owner || 'user'} • ${pr.status} • ${pr.progress_percentage}% done${data.calculated_timeline_weeks ? ` • ${data.calculated_timeline_weeks}w` : ''}`,
      summary: '',
      phases,
      loading: false,
    });
  }

  async function openStandardView(row) {
    setViewModal({
      title: row.title,
      subtitle: `Standard Template • ${row.key} • ${row.is_active ? 'Active' : 'Hidden'}`,
      summary: '',
      phases: [],
      loading: true,
    });
    try {
      const { data } = await api.get(`/admin/roadmaps/${row.key}/`);
      const phases = (data.milestones || []).map((m, idx) => ({
        title: m.title || `Milestone ${idx + 1}`,
        meta: `${(m.items || []).length} modules`,
        description: m.description || '',
        modules: (m.items || []).map((it) => ({
          title: it.title || 'Topic',
          description: it.description || '',
          badges: it.minutes ? [{ label: `${it.minutes} min`, cls: 'pill-b' }] : [],
          topics: (it.subtopics || []).map((s) => (typeof s === 'string' ? s : (s.title || ''))).filter(Boolean),
          resources: [
            ...(it.video_url ? [{ title: it.video_title || 'Video', url: it.video_url, type: 'video' }] : []),
            ...(it.doc_url ? [{ title: it.doc_title || 'Docs', url: it.doc_url, type: 'docs' }] : []),
          ],
        })),
      }));
      setViewModal({
        title: data.title || row.title,
        subtitle: `Standard Template • ${row.key} • ${row.is_active ? 'Active' : 'Hidden'} • ${row.topics} topics`,
        summary: (data.keywords || []).length ? `Keywords: ${(data.keywords || []).join(', ')}` : '',
        phases,
        loading: false,
      });
    } catch (err) {
      setViewModal(null);
      setError(apiError(err));
    }
  }

  async function openUserRoadmapView(row) {
    setViewModal({
      title: row.title,
      subtitle: `User Roadmap • by ${row.owner || 'unknown'} • v${row.version} • ${row.status}`,
      summary: '',
      phases: [],
      loading: true,
    });
    try {
      const { data } = await api.get(`/admin/roadmaps/users/${row.id}/`);
      const rm = data.roadmap || {};
      const phases = (rm.phases || []).map((p, idx) => ({
        title: p.title || `Phase ${idx + 1}`,
        meta: `${p.duration_weeks ? `${p.duration_weeks}w • ` : ''}${(p.modules || []).length} modules`,
        description: p.description || '',
        modules: (p.modules || []).map((mod) => ({
          title: mod.title || 'Module',
          description: mod.description || '',
          badges: [
            mod.difficulty ? { label: mod.difficulty, cls: mod.difficulty === 'advanced' ? 'pill-a' : mod.difficulty === 'intermediate' ? 'pill-b' : 'pill-g' } : null,
            mod.estimated_hours ? { label: `${mod.estimated_hours} h`, cls: 'pill-b' } : null,
          ].filter(Boolean),
          topics: mod.topics || [],
          resources: (mod.resources || []).map((r) => ({
            title: r.title || r.url,
            url: r.url || '',
            type: r.type || '',
          })),
        })),
      }));
      setViewModal({
        title: rm.roadmap_title || data.title || row.title,
        subtitle: `User Roadmap • by ${data.owner || row.owner || 'unknown'} • v${data.version || row.version} • ${row.status} • ${row.total_days} days`,
        summary: rm.summary || '',
        phases,
        loading: false,
      });
    } catch (err) {
      setViewModal(null);
      setError(apiError(err));
    }
  }

  async function loadCoreRoadmaps() {
    try {
      const [coreRes, persRes] = await Promise.all([
        api.get('/admin/roadmaps/core/'),
        api.get('/admin/roadmaps/personalized/').catch(() => ({ data: { personalized_roadmaps: [] } })),
      ]);
      setCoreRoadmaps(Array.isArray(coreRes.data?.core_roadmaps) ? coreRes.data.core_roadmaps : []);
      setStaleCount(Number(coreRes.data?.stale_count) || 0);
      setPersonalizedRoadmaps(
        Array.isArray(persRes.data?.personalized_roadmaps) ? persRes.data.personalized_roadmaps : [],
      );
    } catch {
      // Non-fatal if core endpoint is unavailable.
    }
  }

  async function seedCoreRoadmap(e) {
    e.preventDefault();
    const role = coreRoleInput.trim();
    if (!role) return;
    setError(''); setOkMsg(''); setCoreBusySlug('__new__');
    try {
      const { data } = await api.post('/admin/roadmaps/core/', { role_title: role });
      const cr = data?.core_roadmap;
      setCoreRoleInput('');
      setOkMsg(`Core roadmap "${cr?.role_title || role}" ready (v${cr?.version || 1} • ${data?.meta?.cache || 'cached'}).`);
      loadCoreRoadmaps();
    } catch (err) { setError(apiError(err)); }
    finally { setCoreBusySlug(''); }
  }

  async function refreshCoreRoadmap(row) {
    setError(''); setOkMsg(''); setCoreBusySlug(row.role_slug);
    try {
      const { data } = await api.post(`/admin/roadmaps/core/${row.role_slug}/refresh/`, {});
      const cr = data?.core_roadmap;
      setOkMsg(`Agent updated "${cr?.role_title || row.role_title}" to v${cr?.version || (row.version + 1)} — TTL reset.`);
      loadCoreRoadmaps();
    } catch (err) { setError(apiError(err)); }
    finally { setCoreBusySlug(''); }
  }

  async function deleteCoreRoadmap(row) {
    if (!window.confirm(`Delete core roadmap "${row.role_title}" (${row.role_slug} • v${row.version})? Linked personalized plans will also be removed.`)) return;
    setError(''); setOkMsg(''); setCoreBusySlug(row.role_slug);
    try {
      await api.delete(`/admin/roadmaps/core/${row.role_slug}/`);
      setOkMsg(`Deleted core roadmap "${row.role_title}" (${row.role_slug}).`);
      loadCoreRoadmaps();
    } catch (err) { setError(apiError(err)); }
    finally { setCoreBusySlug(''); }
  }

  async function deletePersonalizedRoadmap(row) {
    if (!window.confirm(`Delete personalized roadmap "${row.role_title}" for ${row.owner || 'user'} (${row.status})?`)) return;
    setError(''); setOkMsg('');
    try {
      await api.delete(`/admin/roadmaps/personalized/${row.id}/`);
      setOkMsg(`Deleted personalized roadmap "${row.role_title}" for ${row.owner || 'user'}.`);
      loadCoreRoadmaps();
    } catch (err) { setError(apiError(err)); }
  }

  async function load({ initial = false, query = '', page: pageNo = page, userPage: userPageNo = userPage } = {}) {
    if (initial) setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams();
      if (query) params.set('search', query);
      if (pageNo > 1) params.set('page', String(pageNo));
      if (userPageNo > 1) params.set('user_page', String(userPageNo));
      const qs = params.toString();
      const { data } = await api.get(`/admin/roadmaps/${qs ? `?${qs}` : ''}`);
      setRoadmaps(Array.isArray(data?.roadmaps) ? data.roadmaps : []);
      setUserRoadmaps(Array.isArray(data?.user_roadmaps) ? data.user_roadmaps : []);
      setPage(Number(data?.page) || 1);
      setUserPage(Number(data?.user_page) || 1);
      setStandardTotalPages(Number(data?.standard_total_pages) || 1);
      setUserTotalPages(Number(data?.user_total_pages) || 1);
      setStandardTotal(Number(data?.standard_total) || 0);
      setUserTotal(Number(data?.user_total) || 0);
    } catch (err) {
      if (err.response?.status === 403) setNotAdmin(true);
      else setError(apiError(err));
    } finally { if (initial) setLoading(false); }
  }
  useEffect(() => { load({ initial: true }); loadCoreRoadmaps(); }, []);

  // Debounced search: typing waits ~300ms after the last
  // keystroke before fetching, so a search fires once per
  // pause, not once per keystroke — and always from page 1 of
  // both sections. The first run is skipped (the mount load
  // above already ran).
  const firstSearch = useRef(true);
  useEffect(() => {
    if (firstSearch.current) { firstSearch.current = false; return; }
    const timer = setTimeout(() => {
      setPage(1);
      setUserPage(1);
      load({ query: search.trim(), page: 1, userPage: 1 });
    }, 300);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  function searchRoadmaps(e) {
    e.preventDefault();
    setPage(1);
    setUserPage(1);
    load({ query: search.trim(), page: 1, userPage: 1 });
  }

  function goToPage(section, pageNo) {
    if (section === 'user') {
      const next = Math.min(Math.max(1, pageNo), userTotalPages);
      setUserPage(next);
      load({ query: search.trim(), userPage: next });
    } else {
      const next = Math.min(Math.max(1, pageNo), standardTotalPages);
      setPage(next);
      load({ query: search.trim(), page: next });
    }
  }

  async function toggleActive(row) {
    try {
      await api.patch(`/admin/roadmaps/${row.key}/`, { is_active: !row.is_active });
      setOkMsg(row.is_active
        ? `"${row.title}" deactivated — it no longer appears in the standard library.`
        : `"${row.title}" re-activated.`);
      load({ query: search.trim() });
    } catch (err) { setError(apiError(err)); }
  }

  async function deleteRoadmap(row) {
    // The confirm names the row by title, source, Active/Hidden
    // and key — standard rows have no version or status, so
    // those are what tell two same-titled templates apart.
    const what = row.source === 'vendored'
      ? `Vendored roadmaps cannot be deleted. Deactivate "${row.title}" instead to hide it.`
      : standardRoadmapDeleteConfirm(row);
    if (row.source === 'vendored') { setError(what); return; }
    if (!window.confirm(what)) return;
    try {
      await api.delete(`/admin/roadmaps/${row.key}/`);
      setOkMsg(standardRoadmapDeletedMessage(row));
      load({ query: search.trim() });
    } catch (err) { setError(apiError(err)); }
  }

  // --- user-roadmap delete: confirm first; the backend
  // dismisses its Pending tasks (never orphans them) and keeps
  // Done tasks as history. Deleting a standard roadmap above
  // never touches user roadmaps built from it.
  // The confirm names the row by title, owner, version AND
  // status: two rows can share a title (25 Nov 2026 the admin
  // deleted ayesha's Active Version 1 instead of admin's
  // Archived Version 2), and those three fields are what tell
  // them apart.
  async function deleteUserRoadmap(row) {
    if (!window.confirm(userRoadmapDeleteConfirm(row))) return;
    try {
      await api.delete(`/admin/roadmaps/users/${row.id}/`);
      setOkMsg(userRoadmapDeletedMessage(row));
      load({ query: search.trim() });
    } catch (err) { setError(apiError(err)); }
  }

  // --- user-roadmap JSON edit ---
  // GET loads the roadmap as schema JSON (phases -> modules);
  // PATCH saves the edited JSON as a NEW version (old version
  // archived) with the change note. Invalid JSON or a schema
  // failure is a plain error and nothing is saved.
  async function openUserEditForm(row) {
    setError(''); setOkMsg('');
    try {
      const { data } = await api.get(`/admin/roadmaps/users/${row.id}/`);
      setUserEditForm({ id: row.id, owner: data.owner, title: data.title,
        version: data.version,
        jsonText: JSON.stringify(data.roadmap || {}, null, 2),
        changeNote: '' });
    } catch (err) { setError(apiError(err)); }
  }
  async function saveUserEdit(e) {
    e.preventDefault(); setError(''); setOkMsg('');
    let parsed;
    try { parsed = JSON.parse(userEditForm.jsonText); }
    catch { setError('Roadmap JSON is not valid JSON — fix it and save again. Nothing was saved.'); return; }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      setError('Roadmap JSON must be one JSON object (phases, modules, topics, resources). Nothing was saved.');
      return;
    }
    setUserEditBusy(true);
    try {
      const { data } = await api.patch(`/admin/roadmaps/users/${userEditForm.id}/`,
        { roadmap_json: userEditForm.jsonText, change_note: userEditForm.changeNote.trim() });
      setUserEditForm(null);
      setOkMsg(`"${data.title}" saved as version ${data.version} — the old version is archived.`);
      load({ query: search.trim() });
    } catch (err) {
      // The backend returns the plain check list in detail (and
      // in errors); show the detail so the admin can fix the
      // exact problems instead of guessing.
      setError(apiError(err));
    } finally { setUserEditBusy(false); }
  }

  async function showDetails(row) {
    if (details[row.key]) {
      setDetails((d) => { const next = { ...d }; delete next[row.key]; return next; });
      return;
    }
    try {
      const { data } = await api.get(`/admin/roadmaps/${row.key}/`);
      setDetails((d) => ({ ...d, [row.key]: data }));
    } catch (err) { setError(apiError(err)); }
  }

  // --- upload form ---
  function openUploadForm() {
    setUploadForm({ file: null, key: '', title: '', keywords: '' });
  }
  async function saveUpload(e) {
    e.preventDefault(); setError(''); setOkMsg('');
    if (!uploadForm.file) { setError('Choose a .pdf or .txt roadmap file first.'); return; }
    const body = new FormData();
    body.append('file', uploadForm.file);
    body.append('key', uploadForm.key.trim().toLowerCase());
    body.append('title', uploadForm.title.trim());
    body.append('keywords', uploadForm.keywords);
    try {
      const { data } = await api.post('/admin/roadmaps/upload/', body);
      setUploadForm(null);
      setOkMsg(`"${data.title}" uploaded — it is now a standard roadmap users can pick.`);
      load({ query: search.trim() });
    } catch (err) { setError(apiError(err)); }
  }

  // --- "build with agent" form ---
  // POST /admin/roadmaps/build/ {goal, days?, key?, keywords?} —
  // 201 creates a StandardRoadmap with source "agent", 200 rebuilds
  // the existing row for that key, 400 for a missing goal / bad
  // days (7–364) / bad key. The reply is the stored template plus
  // "research": the sources the agent actually used.
  function openBuildForm() {
    setBuildForm({ goal: '', days: 84, key: '', keywords: '' });
    setBuildResult(null);
  }
  async function saveBuild(e) {
    e.preventDefault(); setError(''); setOkMsg(''); setBuildResult(null);
    const goal = (buildForm.goal || '').trim();
    if (!goal) { setError('Goal is required — for example: "Frontend Developer".'); return; }
    const days = Number(buildForm.days);
    if (!Number.isInteger(days) || days < 7 || days > 364) {
      setError('Days must be between 7 and 364.');
      return;
    }
    const body = { goal, days };
    const key = (buildForm.key || '').trim().toLowerCase();
    if (key) body.key = key;
    if ((buildForm.keywords || '').trim()) body.keywords = buildForm.keywords;
    setBuildBusy(true);
    try {
      const { data, status } = await api.post('/admin/roadmaps/build/', body);
      setBuildResult(data);
      setOkMsg(`"${data.title || goal}" ${status === 200 ? 'rebuilt' : 'built'} with the agent — ${data.topics ?? '?'} topics. It is now a standard roadmap users can pick.`);
      load({ query: search.trim() });
    } catch (err) { setError(apiError(err)); }
    finally { setBuildBusy(false); }
  }

  // --- edit form ---
  function openEditForm(row) {
    setEditForm({ key: row.key, title: row.title,
      keywords: (row.keywords || []).join(', '), is_active: row.is_active,
      milestonesJson: '', milestonesLoaded: false });
  }
  async function loadEditMilestones() {
    try {
      const { data } = await api.get(`/admin/roadmaps/${editForm.key}/`);
      setEditForm((f) => ({ ...f,
        milestonesJson: JSON.stringify(data.milestones || [], null, 2),
        milestonesLoaded: true }));
    } catch (err) { setError(apiError(err)); }
  }
  async function saveEdit(e) {
    e.preventDefault(); setError(''); setOkMsg('');
    const body = { title: editForm.title.trim(),
      keywords: editForm.keywords, is_active: editForm.is_active };
    if (editForm.milestonesLoaded) {
      try { body.milestones = JSON.parse(editForm.milestonesJson); }
      catch { setError('Milestones is not valid JSON — fix it and save again.'); return; }
    }
    try {
      await api.patch(`/admin/roadmaps/${editForm.key}/`, body);
      setEditForm(null);
      setOkMsg('Roadmap saved.');
      load({ query: search.trim() });
    } catch (err) { setError(apiError(err)); }
  }

  if (loading) return <p className="empty">Loading roadmaps…</p>;
  if (notAdmin) return (
    <div>
      <h1>Roadmaps</h1>
      <div className="error" style={{ marginTop: 16 }}>
        Admin only. Log in as an admin to manage roadmaps.
      </div>
    </div>
  );

  return (
    <div>
      <div className="top">
        <div>
          <h1>Roadmaps</h1>
          <p className="sub">Standard roadmaps users can pick — the stored templates (curated, agent-built and uploaded). Below them, every roadmap users actually have: edit one as JSON (saved as a new version) or delete one (its Pending tasks are dismissed first). Deactivating hides one; deleting a standard roadmap only works for uploaded and agent-built rows.</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn" onClick={openUploadForm}>+ Upload Roadmap</button>
          <button className="btn btn-ghost" onClick={openBuildForm}>🤖 Build with agent</button>
        </div>
      </div>
      {error && <div className="error" style={{ marginTop: 16 }}>{error}</div>}
      {okMsg && <div className="ok-msg" style={{ marginTop: 16 }}>{okMsg}</div>}

      {/* --- Overview KPIs --- */}
      <div className="admin-kpi-row">
        <div className="admin-kpi">
          <small>Tier 1 Core Cache</small>
          <strong>{coreRoadmaps.length} {staleCount > 0 ? `(${staleCount} stale)` : ''}</strong>
        </div>
        <div className="admin-kpi">
          <small>Standard Templates</small>
          <strong>{standardTotal}</strong>
        </div>
        <div className="admin-kpi">
          <small>User Roadmaps</small>
          <strong>{userTotal}</strong>
        </div>
      </div>

      {/* --- Segmented section filter --- */}
      <div className="view-toggle" role="group" aria-label="Admin roadmap sections" style={{ marginTop: 18 }}>
        <button type="button" className={sectionTab === 'all' ? 'on' : ''} onClick={() => setSectionTab('all')}>All</button>
        <button type="button" className={sectionTab === 'core' ? 'on' : ''} onClick={() => setSectionTab('core')}>
          Core Cache ({coreRoadmaps.length})
        </button>
        <button type="button" className={sectionTab === 'standard' ? 'on' : ''} onClick={() => setSectionTab('standard')}>
          Standard ({standardTotal})
        </button>
        <button type="button" className={sectionTab === 'users' ? 'on' : ''} onClick={() => setSectionTab('users')}>
          User Roadmaps ({userTotal})
        </button>
      </div>

      {/* --- Tier 1 Canonical Core Roadmaps (30-Day TTL Cache) --- */}
      {(sectionTab === 'all' || sectionTab === 'core') && (
      <div className="card" style={{ marginTop: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <h2 style={{ marginBottom: 4 }}>Canonical Core Roadmaps (Tier 1 • 30-Day TTL)</h2>
            <p className="sub" style={{ margin: 0 }}>
              Shared role baselines cached globally. Entries older than 30 days show a <b>Needs Update</b> badge for One-Click Refresh.
            </p>
          </div>
          {staleCount > 0 && <span className="pill pill-a">{staleCount} Needs Update</span>}
        </div>
        <form onSubmit={seedCoreRoadmap} style={{ display: 'flex', gap: 8, marginTop: 14, flexWrap: 'wrap' }}>
          <div className="field" style={{ flex: 1, minWidth: 220, marginBottom: 0 }}>
            <input
              value={coreRoleInput}
              onChange={(e) => setCoreRoleInput(e.target.value)}
              placeholder="Seed a canonical role — e.g. AI Engineer, Cloud Architect, Full-Stack Developer"
            />
          </div>
          <button className="btn btn-sm" type="submit" disabled={coreBusySlug === '__new__'}>
            {coreBusySlug === '__new__' ? 'Generating…' : '+ Generate Core Roadmap'}
          </button>
        </form>
        <div style={{ display: 'grid', gap: 10, marginTop: 14 }}>
          {coreRoadmaps.length === 0 ? (
            <p className="empty" style={{ margin: 0 }}>No Tier 1 core roadmaps cached yet. Generate one above or let a user cold-start one automatically.</p>
          ) : coreRoadmaps.map((cr) => (
            <div key={cr.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', padding: '12px 14px', borderRadius: 12, background: 'rgba(7, 12, 20, .5)', border: '1px solid var(--border)' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <b style={{ fontSize: 15 }}>{cr.role_title}</b>
                  <span className="pill pill-b">v{cr.version}</span>
                  <span className={`pill ${cr.is_stale ? 'pill-a' : 'pill-g'}`}>
                    {cr.is_stale ? 'Needs Update' : 'Fresh'}
                  </span>
                </div>
                <p className="sub" style={{ margin: '4px 0 0' }}>
                  <code>{cr.role_slug}</code> • {cr.phase_count} phases • {cr.node_count} nodes • Updated {cr.age_days}d ago
                </p>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                {cr.is_stale && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={coreBusySlug === cr.role_slug}
                    onClick={() => refreshCoreRoadmap(cr)}
                  >
                    {coreBusySlug === cr.role_slug ? 'Updating…' : '↻ Update Roadmap'}
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => openCoreView(cr)}
                >
                  View
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm rm-btn-danger"
                  disabled={coreBusySlug === cr.role_slug}
                  onClick={() => deleteCoreRoadmap(cr)}
                >
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
        {personalizedRoadmaps.length > 0 && (
          <div style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid var(--border)' }}>
            <h3 style={{ marginBottom: 8, fontSize: 15 }}>User Personalized Skill Trees ({personalizedRoadmaps.length})</h3>
            <div style={{ display: 'grid', gap: 8 }}>
              {personalizedRoadmaps.map((pr) => (
                <div key={pr.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', padding: '10px 12px', borderRadius: 10, background: 'rgba(7, 12, 20, .4)', border: '1px solid var(--border)' }}>
                  <div>
                    <b>{pr.role_title}</b>{' '}
                    <span className="pill pill-b">by {pr.owner || 'user'}</span>{' '}
                    <span className={`pill ${pr.status === 'active' ? 'pill-g' : 'pill-a'}`}>{pr.status}</span>{' '}
                    <span className="sub" style={{ marginLeft: 4 }}>{pr.progress_percentage}% done</span>
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => openPersonalizedView(pr)}>
                      View
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm rm-btn-danger" onClick={() => deletePersonalizedRoadmap(pr)}>
                      Delete
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
      )}

      {/* --- Search: find one roadmap by key or title --- */}
      <form onSubmit={searchRoadmaps} style={{ marginTop: 18, display: 'flex', gap: 8 }}>
        <div className="field" style={{ flex: 1, marginBottom: 0 }}>
          <input value={search} placeholder="Search both lists — key, title or owner, e.g. frontend, quantum, ayesha"
            onChange={(e) => setSearch(e.target.value)} />
        </div>
        <button className="btn btn-ghost" type="submit">Search</button>
        {search && (
          <button className="btn btn-ghost" type="button"
            onClick={() => { setSearch(''); setPage(1); setUserPage(1); load({}); }}>Clear</button>
        )}
      </form>

      {/* --- Upload form --- */}
      {uploadForm && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>Upload a roadmap</h2>
          <form onSubmit={saveUpload}>
            <div className="grid2">
              <div className="field">
                <label>File — .pdf or .txt, at most 5 MB</label>
                <input type="file" accept=".pdf,.txt"
                  onChange={(e) => setUploadForm({ ...uploadForm, file: e.target.files?.[0] || null })} required />
                <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
                  One heading per milestone (for example “# HTML Basics”), with its topics listed underneath.
                  The file is used exactly as written.
                </p>
              </div>
              <div className="field">
                <label>Key — short slug, e.g. quantum-computing</label>
                <input value={uploadForm.key} placeholder="quantum-computing"
                  onChange={(e) => setUploadForm({ ...uploadForm, key: e.target.value })} required />
              </div>
              <div className="field">
                <label>Title</label>
                <input value={uploadForm.title} placeholder="Quantum Computing"
                  onChange={(e) => setUploadForm({ ...uploadForm, title: e.target.value })} />
              </div>
              <div className="field">
                <label>Keywords — comma separated, for matching goals</label>
                <input value={uploadForm.keywords} placeholder="quantum computing, quantum"
                  onChange={(e) => setUploadForm({ ...uploadForm, keywords: e.target.value })} />
              </div>
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn" type="submit">Upload</button>
              <button className="btn btn-ghost" type="button" onClick={() => setUploadForm(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* --- Build with agent form --- */}
      {buildForm && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>Build a roadmap with the agent</h2>
          <form onSubmit={saveBuild}>
            <div className="grid2">
              <div className="field">
                <label>Goal — e.g. Frontend Developer</label>
                <input value={buildForm.goal} placeholder="Frontend Developer"
                  onChange={(e) => setBuildForm({ ...buildForm, goal: e.target.value })} required />
              </div>
              <div className="field">
                <label>Days — 7 to 364</label>
                <input type="number" min={7} max={364} value={buildForm.days}
                  onChange={(e) => setBuildForm({ ...buildForm, days: e.target.value })} required />
              </div>
              <div className="field">
                <label>Key — short slug, e.g. frontend-developer (optional)</label>
                <input value={buildForm.key} placeholder="Leave blank to use the goal"
                  onChange={(e) => setBuildForm({ ...buildForm, key: e.target.value })} />
                <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
                  Building again with the same key rebuilds that template from current sources.
                </p>
              </div>
              <div className="field">
                <label>Keywords — comma separated, for matching goals (optional)</label>
                <input value={buildForm.keywords} placeholder="frontend, react, javascript"
                  onChange={(e) => setBuildForm({ ...buildForm, keywords: e.target.value })} />
              </div>
            </div>
            <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
              The Roadmap agent researches the goal — a good stored roadmap first, then Tavily web research, then live roadmap.sh and job listings — and stores the finished plan as a standard roadmap. This can take a while; please wait for the result.
            </p>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn" type="submit" disabled={buildBusy}>
                {buildBusy ? 'Building…' : 'Build with agent'}
              </button>
              <button className="btn btn-ghost" type="button" disabled={buildBusy}
                onClick={() => { setBuildForm(null); setBuildResult(null); }}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* --- Last build result: the stored template + research --- */}
      {buildResult && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>Built: {buildResult.title || buildResult.key}</h2>
          <p className="sub" style={{ margin: '4px 0 0' }}>
            {buildResult.key}
            {buildResult.source ? ` • Source: ${buildResult.source}` : ''}
            {` • ${buildResult.topics ?? '?'} topics • ${buildResult.subtopics ?? '?'} sub-topics`}
            {` • ${buildResult.is_active ? 'Active' : 'Hidden'}`}
          </p>
          <h3 style={{ marginTop: 14, marginBottom: 6 }}>Research sources actually used</h3>
          {(!Array.isArray(buildResult.research) || buildResult.research.length === 0) ? (
            <p className="empty">No research sources were reported for this build.</p>
          ) : (
            <ul className="tp-docs" style={{ margin: 0 }}>
              {buildResult.research.map((r, i) => {
                const kind = typeof r === 'string' ? r : (r.kind || 'Source');
                const status = r && typeof r === 'object' ? (r.status || '') : '';
                const detail = r && typeof r === 'object' ? (r.detail || '') : '';
                const url = r && typeof r === 'object' ? (r.url || '') : '';
                return (
                  <li key={i}>
                    <b>{kind}</b>
                    {status ? ` — ${status}` : ''}
                    {detail ? ` — ${detail}` : ''}
                    {url ? (<> — <a href={url} target="_blank" rel="noreferrer">{url} ↗</a></>) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}

      {/* --- Edit form --- */}
      {editForm && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>Edit {editForm.key}</h2>
          <form onSubmit={saveEdit}>
            <div className="grid2">
              <div className="field">
                <label>Title</label>
                <input value={editForm.title}
                  onChange={(e) => setEditForm({ ...editForm, title: e.target.value })} required />
              </div>
              <div className="field">
                <label>Keywords — comma separated</label>
                <input value={editForm.keywords}
                  onChange={(e) => setEditForm({ ...editForm, keywords: e.target.value })} />
              </div>
            </div>
            <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 14 }}>
              <input type="checkbox" checked={editForm.is_active}
                onChange={(e) => setEditForm({ ...editForm, is_active: e.target.checked })} />
              <span><b>Active</b> — uncheck to hide this roadmap from the standard library.</span>
            </label>
            <div className="field" style={{ marginTop: 14 }}>
              <label>Milestones (JSON) — optional, for deep edits</label>
              {editForm.milestonesLoaded ? (
                <textarea rows={10} value={editForm.milestonesJson}
                  onChange={(e) => setEditForm({ ...editForm, milestonesJson: e.target.value })} />
              ) : (
                <button className="btn btn-ghost btn-sm" type="button" onClick={loadEditMilestones}>
                  Load milestones to edit
                </button>
              )}
              <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
                Leave unloaded to keep the milestones exactly as they are. A video link is kept only when it is a real link you verified — never invent one.
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn" type="submit">Save changes</button>
              <button className="btn btn-ghost" type="button" onClick={() => setEditForm(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* --- User-roadmap JSON edit form --- */}
      {/* Saved as a NEW version (old version archived) with the
          change note; invalid JSON or a schema failure is a plain
          error and nothing is saved. */}
      {userEditForm && (
        <div className="card" style={{ marginTop: 22 }}>
          <h2>Edit user roadmap — {userEditForm.title} (version {userEditForm.version})</h2>
          <p className="sub" style={{ margin: '4px 0 0' }}>
            By {userEditForm.owner || 'unknown owner'} • Saved as a new version — the old version is archived, never overwritten.
          </p>
          <form onSubmit={saveUserEdit}>
            <div className="field" style={{ marginTop: 14 }}>
              <label>Roadmap (JSON) — phases → modules → topics + resources</label>
              <textarea rows={16} value={userEditForm.jsonText}
                onChange={(e) => setUserEditForm({ ...userEditForm, jsonText: e.target.value })} />
              <p style={{ fontSize: 12, color: '#94A3B8', marginTop: 6 }}>
                Each phase needs 3–6 modules, each module 4–10 topics and at least 2 resources with real links, and difficulty must be beginner, intermediate or advanced. A roadmap whose stored items lack a description, topics or resources will not save until those are filled in — nothing is invented for you.
              </p>
            </div>
            <div className="field">
              <label>Change note — stored on the new version</label>
              <input value={userEditForm.changeNote} placeholder="e.g. Fixed the SQL module topics"
                onChange={(e) => setUserEditForm({ ...userEditForm, changeNote: e.target.value })} />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn" type="submit" disabled={userEditBusy}>
                {userEditBusy ? 'Saving…' : 'Save as new version'}
              </button>
              <button className="btn btn-ghost" type="button" disabled={userEditBusy}
                onClick={() => setUserEditForm(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* --- Standard roadmap templates --- */}
      {(sectionTab === 'all' || sectionTab === 'standard') && (<>
      <h2 style={{ marginTop: 26, marginBottom: 4 }}>Standard roadmaps</h2>
      <p className="sub" style={{ margin: '0 0 12px' }}>
        Stored templates users can pick. Edit, deactivate or delete them here.
      </p>
      <div style={{ display: 'grid', gap: 12 }}>
        {roadmaps.length === 0 && <p className="empty">No roadmaps found.</p>}
        {roadmaps.map((row) => (
          <div className="card" key={row.key} style={{ marginTop: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
                  <h2 style={{ margin: 0 }}>{row.title}</h2>
                  <span className={`pill ${row.is_active ? 'pill-g' : 'pill-a'}`}>
                    {row.is_active ? 'Active' : 'Hidden'}
                  </span>
                  <span className="pill pill-b">
                    {row.source === 'vendored' ? 'Vendored' : row.source === 'agent' ? 'Agent-built' : 'Uploaded'}
                  </span>
                </div>
                <p className="sub" style={{ margin: 0 }}>
                  <code>{row.key}</code>
                  {row.uploaded_by ? ` • by ${row.uploaded_by}` : ''}
                  {' • '}{row.topics} topics • {row.subtopics} sub-topics
                  {' • '}used by {row.usage} {row.usage === 1 ? 'roadmap' : 'roadmaps'}
                </p>
                {(row.keywords || []).length > 0 && (
                  <p style={{ fontSize: 12, color: '#94A3B8', margin: '6px 0 0' }}>
                    Keywords: {(row.keywords || []).join(', ')}
                  </p>
                )}
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', flexWrap: 'wrap' }}>
                <button className="btn btn-ghost btn-sm" onClick={() => showDetails(row)}>
                  {details[row.key] ? 'Hide details' : 'Details'}
                </button>
                <button className="btn btn-ghost btn-sm" onClick={() => openEditForm(row)}>Edit</button>
                <button className="btn btn-ghost btn-sm" onClick={() => toggleActive(row)}>
                  {row.is_active ? 'Deactivate' : 'Activate'}
                </button>
                <button className="btn btn-ghost btn-sm" onClick={() => openStandardView(row)}>View</button>
                {row.source !== 'vendored' && (
                  <button className="btn btn-ghost btn-sm rm-btn-danger" onClick={() => deleteRoadmap(row)}>Delete</button>
                )}
              </div>
            </div>
            {details[row.key] && (
              <div style={{ marginTop: 14 }}>
                {(details[row.key].milestones || []).map((m, i) => (
                  <p key={i} style={{ fontSize: 13, margin: '4px 0' }}>
                    <b>{m.title}</b> — {(m.items || []).length} topics
                  </p>
                ))}
                {details[row.key].original_filename && (
                  <p style={{ fontSize: 12, color: '#94A3B8', margin: '8px 0 0' }}>
                    From file: {details[row.key].original_filename}
                  </p>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      {/* --- Pagination for the standard list (10 per page) --- */}
      {standardTotal > 0 && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', justifyContent: 'center', marginTop: 18, flexWrap: 'wrap' }}>
          <button className="btn btn-ghost btn-sm" disabled={page <= 1} onClick={() => goToPage('standard', page - 1)}>
            ← Previous
          </button>
          <span style={{ fontSize: 14 }}>
            Page {page} of {standardTotalPages} • {standardTotal} {standardTotal === 1 ? 'standard roadmap' : 'standard roadmaps'}
          </span>
          <button className="btn btn-ghost btn-sm" disabled={page >= standardTotalPages} onClick={() => goToPage('standard', page + 1)}>
            Next →
          </button>
        </div>
      )}

      {/* --- User roadmaps: every plan users actually have --- */}
      </>)}
      {(sectionTab === 'all' || sectionTab === 'users') && (<>
      {/* Edit JSON saves a NEW version (old archived); Delete
          asks first and dismisses the roadmap's Pending tasks. */}
      <h2 style={{ marginTop: 30, marginBottom: 4 }}>User roadmaps</h2>
      <p className="sub" style={{ margin: '0 0 12px' }}>
        Roadmaps users built for themselves, newest first. Edit one as JSON (saved as a new version) or delete one — deleting dismisses its Pending tasks first and keeps Done tasks as history.
      </p>
      <div style={{ display: 'grid', gap: 12 }}>
        {userRoadmaps.length === 0 && <p className="empty">No user roadmaps yet.</p>}
        {userRoadmaps.map((row) => (
          <div className="card" key={row.id} style={{ marginTop: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
                  <h2 style={{ margin: 0 }}>{row.title}</h2>
                  <span className={`pill ${row.status === 'Active' ? 'pill-g' : 'pill-a'}`}>
                    {row.status}
                  </span>
                  <span className="pill pill-b">v{row.version}</span>
                </div>
                <p className="sub" style={{ margin: 0 }}>
                  {row.owner ? `by ${row.owner}` : 'Owner unknown'}
                  {' • '}User roadmap
                  {` • ${row.total_days} days`}
                  {row.created_at ? ` • Created ${new Date(row.created_at).toLocaleDateString()}` : ''}
                </p>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', flexWrap: 'wrap' }}>
                <button className="btn btn-ghost btn-sm" onClick={() => openUserEditForm(row)}>Edit JSON</button>
                <button className="btn btn-ghost btn-sm" onClick={() => openUserRoadmapView(row)}>View</button>
                <button className="btn btn-ghost btn-sm rm-btn-danger" onClick={() => deleteUserRoadmap(row)}>Delete</button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* --- Pagination for the user list (10 per page) --- */}
      {userTotal > 0 && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', justifyContent: 'center', marginTop: 26, flexWrap: 'wrap' }}>
          <button className="btn btn-ghost btn-sm" disabled={userPage <= 1} onClick={() => goToPage('user', userPage - 1)}>
            ← Previous
          </button>
          <span style={{ fontSize: 14 }}>
            Page {userPage} of {userTotalPages} • {userTotal} {userTotal === 1 ? 'user roadmap' : 'user roadmaps'}
          </span>
          <button className="btn btn-ghost btn-sm" disabled={userPage >= userTotalPages} onClick={() => goToPage('user', userPage + 1)}>
            Next →
          </button>
        </div>
      )}
      </>)}
      {/* --- Full Roadmap Preview Modal (opened via View button) --- */}
      {viewModal && (
        <div className="overlay" onClick={() => setViewModal(null)} role="dialog" aria-modal="true" aria-label={`View roadmap: ${viewModal.title}`}>
          <div
            className="modal"
            style={{ width: 780, maxWidth: '94vw', position: 'relative' }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="modal-close"
              aria-label="Close roadmap preview"
              onClick={() => setViewModal(null)}
            >×</button>
            <h2 style={{ textAlign: 'left', paddingRight: 40 }}>{viewModal.title}</h2>
            <p className="sub" style={{ textAlign: 'left', margin: '4px 0 12px' }}>{viewModal.subtitle}</p>
            {viewModal.summary && (
              <p style={{ fontSize: 13.5, color: '#CBD5E1', marginBottom: 16, lineHeight: 1.55 }}>{viewModal.summary}</p>
            )}
            {viewModal.loading ? (
              <p className="empty">Loading full roadmap…</p>
            ) : viewModal.phases.length === 0 ? (
              <p className="empty">No phases or modules found in this roadmap.</p>
            ) : (
              <div style={{ display: 'grid', gap: 14 }}>
                {viewModal.phases.map((ph, pi) => (
                  <div key={pi} style={{ padding: 14, borderRadius: 12, background: 'rgba(7, 12, 20, .55)', border: '1px solid var(--border)' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
                      <div>
                        <span className="rm-phase-badge">Phase {pi + 1}</span>
                        <h3 style={{ margin: '2px 0 0', fontSize: 16 }}>{ph.title}</h3>
                      </div>
                      {ph.meta && <span className="sub" style={{ margin: 0 }}>{ph.meta}</span>}
                    </div>
                    {ph.description && <p className="sub" style={{ margin: '0 0 10px' }}>{ph.description}</p>}
                    <div style={{ display: 'grid', gap: 8 }}>
                      {(ph.modules || []).map((mod, mi) => (
                        <div key={mi} style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--card)', border: '1px solid var(--border)' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <b style={{ fontSize: 14 }}>{mi + 1}. {mod.title}</b>
                            {(mod.badges || []).map((b, bi) => (
                              <span key={bi} className={`pill ${b.cls}`}>{b.label}</span>
                            ))}
                          </div>
                          {mod.description && <p className="sub" style={{ margin: '4px 0 0' }}>{mod.description}</p>}
                          {(mod.topics || []).length > 0 && (
                            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                              {mod.topics.map((t, ti) => <span key={ti} className="pill pill-b">{t}</span>)}
                            </div>
                          )}
                          {(mod.resources || []).length > 0 && (
                            <ul className="tp-docs" style={{ margin: '8px 0 0' }}>
                              {mod.resources.map((r, ri) => (
                                <li key={ri} style={{ padding: '2px 0', border: 'none', fontSize: 12.5 }}>
                                  {r.url ? (
                                    <a href={r.url} target="_blank" rel="noreferrer">{r.title} ↗</a>
                                  ) : (
                                    <span>{r.title}</span>
                                  )}
                                  {r.type && <span className="sub" style={{ marginLeft: 6 }}>({r.type})</span>}
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
            <div style={{ marginTop: 18, display: 'flex', justifyContent: 'flex-end' }}>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setViewModal(null)}>Close</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
