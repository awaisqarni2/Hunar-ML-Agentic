// Roadmap view (shell look, real data): the user's REAL roadmaps.
// GET /api/v1/roadmaps/active/ + GET /api/v1/roadmaps/ (ALL roadmaps)
// + GET /api/v1/roadmaps/<id>/ (the FULL nested roadmap: Roadmap ->
// Milestone -> Day -> Topic -> Sub-topic, used for the detail on
// screen). New roadmaps are built from Chat, not from this page:
// the chat flow POSTs /api/v1/roadmaps/ {goal,days,daily_minutes,
// style,build_mode,standard_key} and builds SYNCHRONOUSLY, returning
// the finished roadmap directly — there is NO job polling anywhere
// in this file. POST /api/v1/roadmaps/<id>/activate/ makes that
// roadmap the Active one.
// PATCH /api/v1/roadmaps/<id>/ {title,description,goal,style} edits
// the roadmap (saved as a new version). PATCH /api/v1/roadmaps/
// <id>/milestones/<id>/ {title,description,duration_days,items,
// order} edits or moves one milestone; POST /roadmaps/<id>/
// milestones/ adds one; DELETE removes one. POST /roadmaps/<id>/
// milestones/<id>/days/<day>/topics/ {title,description,minutes,
// subtopics} adds a topic to a day; PATCH /roadmaps/<id>/milestones/
// <id>/topics/<idx>/ {title,description,minutes,order} edits or
// moves a topic; DELETE removes it. POST .../topics/<idx>/subtopics/
// {title} adds a sub-topic; PATCH/DELETE .../subtopics/<sidx>/
// renames/removes one. EVERY edit saves a NEW version (reason
// "User Request") and returns the full new roadmap — the page uses
// the NEW roadmap id (and new milestone ids) from that reply for
// the next call; old ids belong to the archived version.
// A custom roadmap file (.txt) is uploaded from the chat composer's
// + button (POST /api/v1/roadmaps/upload/); the Roadmap Agent's
// recommendations are shown in chat, not on this page.
// POST /api/v1/roadmaps/<id>/milestones/<index>/details/ researches
// one milestone into sequenced study topics (cached on the milestone).
// Roadmaps are built from Chat (Detailed, Important 80/20, or Custom
// style). All durations are in DAYS, never weeks.
// A 404 from /roadmaps/active/ is the normal "no roadmap yet" state,
// never an error banner. The page always shows the Active roadmap —
// there is no list of roadmaps and no "Set active" button any more
// (Nov 2026 cleanup); POST /roadmaps/<id>/activate/ is still a live
// backend endpoint, it is just not called from this page any more.
// APPROVED CHANGE: the next item's label is "Next" alone (not "Next • Blue").
//
// RENDER (new): the page renders ONLY from the `phases` shape —
// phase = one milestone, module = one milestone item — through the
// components in frontend/src/components/roadmap/ (RoadmapHeader,
// PhaseNav, PhaseSection, ModuleCard, ResourceList, ProgressBar,
// RoadmapSkeleton). Every roadmap uses the same components; there
// is no per-roadmap custom UI. The backend serializer sends
// roadmap.phases in the contract shape; until that lands, the SAME
// shape is derived from the milestones the API already sends
// (see derivePhases below), so the page works with either shape.
// The timeline is nested and toggleable: Phase -> Module -> Day ->
// Topic -> Sub-topic. Clicking any topic or sub-topic opens it in
// the docked side panel (video inside the system, resources, AI Tutor).
// Generation: when a roadmap is being generated in the background,
// the page polls GET /roadmaps/generate/latest/ every 2 seconds
// while its status is queued/processing and shows its steps.

import { useEffect, useRef, useState } from 'react';
import { api, apiError, asList } from '../api.js';
import { getAccess } from '../auth.js';
import { normalizeYouTubeUrl } from '../utils/youtube.js';
// Graph view + docked topic panel.
import RoadmapGraph from './RoadmapGraph.jsx';
import TopicPanel from './TopicPanel.jsx';
// The new phase-based roadmap components (one layout for all roadmaps).
import RoadmapHeader from '../components/roadmap/RoadmapHeader.jsx';
import PhaseNav from '../components/roadmap/PhaseNav.jsx';
import PhaseSection from '../components/roadmap/PhaseSection.jsx';
import RoadmapSkeleton from '../components/roadmap/RoadmapSkeleton.jsx';
import TopicExplainDrawer from '../components/roadmap/TopicExplainDrawer.jsx';

// The sources of one roadmap as a flat list of readable entries:
// [{kind, url, status, detail}] — kind names the source ("stored
// roadmap", "live roadmap.sh", "roadmap.sh"), status is used /
// failed / missing (or "" when the source does not say), detail is
// the plain-words reason, url is the link when there is one.
// The API now sends exactly this shape (the serializer flattens
// the stored value — see normalize_sources in
// backend/roadmaps/serializers.py), but this helper still accepts
// every shape real data has held, so an old cached reply can never
// show raw JSON again:
// - a list of {kind, url, status, detail} entries (the new shape)
// - a list of {title, url} entries (LLM-drafted plans)
// - a dict {roadmap_sh, job_posts_counted, youtube_channels, docs,
//   research: [...]} (how the build stores sources on the row)
// - a plain URL string, a plain text string, or a JSON string
//   holding any of the above (a stored string is parsed, never
//   printed as-is).
// Anything unknown or empty is dropped — never JSON.stringify'd.
function normalizeSources(rawSources) {
  if (rawSources == null) return [];
  if (typeof rawSources === 'string') {
    const text = rawSources.trim();
    if (!text) return [];
    // A JSON string: parse it and normalise what it holds.
    if (text.startsWith('{') || text.startsWith('[')) {
      try {
        return normalizeSources(JSON.parse(text));
      } catch {
        // Not valid JSON after all: fall through and show the text.
      }
    }
    if (/^https?:\/\//i.test(text)) {
      return [{ kind: 'link', url: text, status: 'used', detail: '' }];
    }
    return [{ kind: text, url: '', status: '', detail: '' }];
  }
  if (Array.isArray(rawSources)) {
    // One entry each, flattened — a nested list or a JSON string
    // inside the list is normalised the same way.
    return rawSources.flatMap((item) => normalizeSources(item));
  }
  if (typeof rawSources === 'object') {
    // One research / link entry: {kind, url, status, detail}
    // or {title, url} from an LLM-drafted plan.
    if (rawSources.kind || rawSources.title) {
      return [{
        kind: String(rawSources.kind || rawSources.title || 'source'),
        url: typeof rawSources.url === 'string' ? rawSources.url : '',
        status: String(rawSources.status || ''),
        detail: String(rawSources.detail || rawSources.note || ''),
      }];
    }
    // Otherwise a bag of named sources: one entry per key.
    const normalized = [];
    for (const [key, value] of Object.entries(rawSources)) {
      if (value == null || value === '') continue;
      const label = key === 'roadmap_sh' ? 'roadmap.sh' : key.replaceAll('_', ' ');
      if (typeof value === 'string') {
        if (/^https?:\/\//i.test(value)) {
          normalized.push({ kind: label, url: value, status: 'used', detail: '' });
        } else {
          normalized.push({ kind: label, url: '', status: '', detail: value });
        }
      } else if (typeof value === 'boolean') {
        normalized.push({ kind: label, url: '', status: '', detail: value ? 'yes' : 'no' });
      } else if (typeof value === 'number') {
        normalized.push({ kind: label, url: '', status: '', detail: String(value) });
      } else if (Array.isArray(value)) {
        if (value.length && value.every((x) => typeof x === 'string')) {
          // A list of names (channels, docs): one entry, names joined.
          normalized.push({ kind: label, url: '', status: '', detail: value.join(', ') });
        } else {
          // The "research" list: its entries, each normalised.
          normalized.push(...normalizeSources(value));
        }
      } else if (typeof value === 'object') {
        normalized.push(...normalizeSources(value));
      }
    }
    return normalized;
  }
  return [];
}

// A sub-topic title, whether the backend sent a plain string (the
// topic panel endpoint) or an object (the nested roadmap).
function subTitle(s) {
  if (typeof s === 'string') return s;
  return (s && (s.title || s.topic)) || '';
}

// One interview question, whether the backend sent a plain string
// (the day/topic shape) or an object with a question/title field.
function questionText(q) {
  if (typeof q === 'string') return q;
  return (q && (q.question || q.title || q.text)) || '';
}

// The cleaned interview-question list for one day or one topic:
// [] when the field is absent (older roadmaps built before the
// interview-questions change carry none) — never a crash.
function questionList(value) {
  if (!Array.isArray(value)) return [];
  return value.map(questionText).map((q) => q.trim()).filter(Boolean);
}

// --- Phases: the ONE shape the new components render -----------------
// The backend serializer sends roadmap.phases in EXACTLY this shape:
//   phases: [{phase_number, title, description, duration_weeks,
//     duration_days, progress (0..1), modules: [{module_number,
//     title, description, estimated_hours, difficulty, prerequisites,
//     topics [str], resources [{title, url, type, is_free}], outcomes,
//     project, done, progress, days: [{day_number, date, topics:
//     [{index, title, description, minutes, status, video_title,
//     video_channel, video_url, doc_title, doc_url, practice,
//     interview_questions, subtopics}], practice_session,
//     interview_questions, resources}]}]}]
// Until that field lands (the backend worker is still building it),
// the SAME shape is derived from the milestones the API already
// sends, so the page works with either shape and every roadmap
// renders through the same components: phase = one milestone,
// module = one milestone item (its topics are that item's
// sub-topics), and a module's days are the milestone days holding
// that item's topic.
function derivePhases(roadmap, milestones, itemDone) {
  const fromApi = Array.isArray(roadmap?.phases) ? roadmap.phases : [];
  if (fromApi.length) {
    return fromApi.map((p, pi) => ({
      phase_number: p.phase_number ?? pi + 1,
      title: p.title || `Phase ${pi + 1}`,
      description: p.description || '',
      duration_weeks: p.duration_weeks ?? null,
      duration_days: p.duration_days ?? null,
      progress: typeof p.progress === 'number' ? p.progress : null,
      modules: (Array.isArray(p.modules) ? p.modules : []).map((mod, mi2) => ({
        module_number: mod.module_number ?? mi2 + 1,
        title: mod.title || '',
        description: mod.description || '',
        estimated_hours: mod.estimated_hours ?? null,
        difficulty: mod.difficulty || 'beginner',
        prerequisites: Array.isArray(mod.prerequisites) ? mod.prerequisites : [],
        topics: Array.isArray(mod.topics) ? mod.topics : [],
        resources: Array.isArray(mod.resources) ? mod.resources : [],
        outcomes: Array.isArray(mod.outcomes) ? mod.outcomes : [],
        project: mod.project || '',
        done: !!mod.done,
        progress: typeof mod.progress === 'number' ? mod.progress : (mod.done ? 1 : 0),
        // The backend's module days are whole days (their topics
        // may hold several modules' topics). Narrow each day to
        // just this module's topic, so the day renders once, under
        // its own module — never twice. If a day's topics carry no
        // matching index (older shape), keep the day as it is.
        days: (Array.isArray(mod.days) ? mod.days : []).map((d) => {
          const dTopics = Array.isArray(d.topics) ? d.topics : [];
          const mine = dTopics.filter((t) => t.index === (mod.module_number ?? mi2 + 1) - 1);
          return mine.length ? { ...d, topics: mine } : d;
        }),
      })),
    }));
  }
  // Fallback: build the same shape from milestones + items.
  return milestones.map((m, mi) => {
    const items = m.items || [];
    const days = Array.isArray(m.days) ? m.days : [];
    const doneCount = items.filter(itemDone).length;
    return {
      phase_number: mi + 1,
      title: m.title || `Milestone ${mi + 1}`,
      description: m.description || '',
      duration_weeks: null,
      duration_days: m.duration_days ?? null,
      progress: items.length ? doneCount / items.length : 0,
      modules: items.map((it, ii) => {
        // The days holding this item's topic (topic.index === ii),
        // each narrowed to just this topic — so a day renders once,
        // under its own module, never twice.
        const modDays = days
          .filter((d) => (d.topics || []).some((t) => t.index === ii))
          .map((d) => ({ ...d, topics: (d.topics || []).filter((t) => t.index === ii) }));
        const subs = it.subtopics || it.sub_topics || [];
        return {
          module_number: ii + 1,
          title: it.title || '',
          description: it.description || '',
          estimated_hours: it.minutes ? Math.round((it.minutes / 60) * 10) / 10 : null,
          difficulty: 'beginner',
          prerequisites: [],
          topics: subs.map((s) => subTitle(s)),
          resources: [
            ...(it.video_url ? [{ title: it.video_title || it.title, url: it.video_url, type: 'video', is_free: true }] : []),
            ...(it.doc_url ? [{ title: it.doc_title || 'Documentation', url: it.doc_url, type: 'docs', is_free: true }] : []),
          ],
          outcomes: [],
          project: '',
          done: itemDone(it),
          progress: itemDone(it) ? 1 : 0,
          days: modDays,
        };
      }),
    };
  });
}

// Apply optimistic module-done overrides (from the ModuleCard
// checkbox, while PATCH /roadmaps/<id>/progress/ is in flight) on
// top of the derived phases. Keys are "phaseIndex:moduleIndex".
// A phase's progress is recomputed from its modules when any of
// them is overridden, so the phase bar moves at once.
function applyProgressOverrides(phases, overrides) {
  if (!Object.keys(overrides).length) return phases;
  return phases.map((p, pi) => {
    let touched = false;
    const modules = p.modules.map((mod, mi2) => {
      const ov = overrides[`${pi}:${mi2}`];
      if (ov === undefined) return mod;
      touched = true;
      return { ...mod, done: ov, progress: ov ? 1 : 0 };
    });
    if (!touched) return p;
    const doneCount = modules.filter((m) => m.done).length;
    return {
      ...p,
      modules,
      progress: modules.length ? doneCount / modules.length : 0,
    };
  });
}

export default function RoadmapView({
  // onSwitchTab: the shell's tab switch — the "New roadmap" button
  // goes to Chat, where roadmaps are built (no create form here).
  onSwitchTab,
  userProfile,
  showToast,
  refreshKey,
}) {
  const [roadmap, setRoadmap] = useState(null); // the Active roadmap
  const [history, setHistory] = useState([]); // ALL roadmaps (also the list)
  const [selectedId, setSelectedId] = useState(null); // null = show the Active one
  // The full nested roadmap for a clicked (non-active) row, fetched
  // with GET /roadmaps/<id>/. Null while the Active one is on screen.
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState('');
  const [okMsg, setOkMsg] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  // No create form, upload card or version-history card on this page:
  // new roadmaps are built in Chat, and .txt uploads come from the
  // chat composer's + button (see HunarCareerCoach).
  // Inline editing: which roadmap field / milestone is being edited, and
  // the draft values. Saving a roadmap or milestone edit creates a NEW
  // version (the backend versions it and keeps the old one).
  const [editTitle, setEditTitle] = useState(null); // draft title, null = not editing
  const [editGoal, setEditGoal] = useState(null); // draft goal, null = not editing
  const [editDesc, setEditDesc] = useState(null); // draft 3-line description, null = not editing
  const [editMs, setEditMs] = useState(null); // {id, title, description, duration_days, itemsText}
  // Add a whole milestone: the small form under the timeline.
  const [showAddMs, setShowAddMs] = useState(false);
  const [newMs, setNewMs] = useState({ title: '', description: '', duration_days: 7 });
  // Toggleable days / topics inside a module's day plan. Keys are
  // positions (milestone index, day number, topic index), not ids —
  // an edit saves a NEW version with NEW ids, so id-keyed open state
  // would collapse everything after every save. Phases themselves
  // are always shown (the sequence is the point of the page).
  const [openDays, setOpenDays] = useState({}); // "mi:day_number" -> open
  const [openTopics, setOpenTopics] = useState({}); // "mi:day:topicIndex" -> open
  // Inline topic editing: {mi, mid, idx, day, title, description, minutes}.
  const [editTopic, setEditTopic] = useState(null);
  // Add a topic to one day: {mi, mid, day, title, minutes, subtopicsText}.
  const [newTopic, setNewTopic] = useState(null);
  // Inline sub-topic editing: {mi, mid, idx, day, sidx, title}.
  const [editSub, setEditSub] = useState(null);
  // Add a sub-topic to one topic: {mi, mid, idx, day, title}.
  const [newSub, setNewSub] = useState(null);
  // Timeline (default) or Graph view of the same milestones/topics.
  const [view, setView] = useState('timeline');
  // The docked topic side panel (replaces the old centred Details
  // modal): {kind:'topic', milestone, mi, item, ii, day, subtopicIndex, data, loading, error}
  // or {kind:'details', milestone, mi, data, loading, error}.
  const [panel, setPanel] = useState(null);
  // A roadmap generation running in the background (POST
  // /roadmaps/generate/): the newest row from GET
  // /roadmaps/generate/latest/, or null when there is none.
  const [gen, setGen] = useState(null);
  const [genElapsed, setGenElapsed] = useState(0);
  const [genCancelling, setGenCancelling] = useState(false);
  const [showFoundPanel, setShowFoundPanel] = useState(true);
  const genTimerRef = useRef(null);
  const genAbortRef = useRef(null);
  // Optimistic module-done overrides (see applyProgressOverrides)
  // and the overall progress the progress endpoint just returned.
  const [progressOverride, setProgressOverride] = useState({});
  const [serverProgress, setServerProgress] = useState(null);
  // Tier 2 Personalized Roadmap (delta-adapted skill tree + state machine).
  const [personalized, setPersonalized] = useState(null);
  const [personalizedBusy, setPersonalizedBusy] = useState(false);
  // Right-side popup drawer for explaining topics not mentioned in the video
  const [explainDrawer, setExplainDrawer] = useState(null);
  // Normalized effort completion vs. diagnostic skill mastery summary
  const [mastery, setMastery] = useState(null);
  // Selected phase index in the left phase sidebar ({ roadmapId, idx }), defaults to current working phase
  const [selectedPhase, setSelectedPhase] = useState(null);
  const [v2QueueBusy, setV2QueueBusy] = useState(false);
  const [v2ModuleJobs, setV2ModuleJobs] = useState({});

  async function loadPersonalized() {
    try {
      const { data } = await api.get('/roadmaps/personalized/');
      setPersonalized(data || null);
    } catch (e) {
      if (e?.response?.status === 404) setPersonalized(null);
    }
  }

  async function generatePersonalized(goalOverride) {
    const goal = (goalOverride || shown?.goal || '').trim();
    if (!goal) return;
    setPersonalizedBusy(true); setError(''); setOkMsg('');
    try {
      const { data } = await api.post('/roadmaps/personalized/', { goal });
      setPersonalized(data?.roadmap || null);
      setOkMsg(`Personalized skill tree ready (${data?.meta?.cache || 'cached'} • ${data?.meta?.personalization_engine || 'delta'}).`);
    } catch (err) { setError(apiError(err)); }
    finally { setPersonalizedBusy(false); }
  }

  async function setPersonalizedNodeStatus(nodeId, nextStatus) {
    if (!personalized) return;
    setPersonalizedBusy(true); setError('');
    try {
      const { data } = await api.post(
        `/roadmaps/personalized/${personalized.id}/nodes/${encodeURIComponent(nodeId)}/progress/`,
        { status: nextStatus },
      );
      setPersonalized(data?.roadmap || null);
      if (Array.isArray(data?.unlocked_nodes) && data.unlocked_nodes.length > 0) {
        setOkMsg(`Node updated — unlocked next step!`);
      }
    } catch (err) { setError(apiError(err)); }
    finally { setPersonalizedBusy(false); }
  }

  // Flip one entry in an open/closed map ({key: true/false}).
  function toggleIn(setter, key) {
    setter((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  // Load the Active roadmap + the roadmaps list (the list is still
  // fetched for the edit flows, but no list is shown on screen any
  // more — see the note above the timeline).
  // A 404 from /roadmaps/active/ is the NORMAL empty state (no
  // roadmap yet) — it must never show an error banner. A successful
  // load clears any stale error left over from an earlier failed load.
  // `quiet` skips the big loading screen (used after a save).
  function load(quiet) {
    if (!quiet) setLoading(true);
    api.get('/roadmaps/active/')
      .then((r) => { setRoadmap(r.data); setError(''); setServerProgress(null); })
      .catch((e) => {
        if (e?.response?.status === 404) {
          setRoadmap(null); setError(''); // no roadmap yet: not an error
        } else {
          setError(apiError(e));
        }
      })
      .finally(() => { if (!quiet) setLoading(false); });
    api.get('/roadmaps/').then((r) => setHistory(asList(r.data))).catch(() => {});
    loadPersonalized();
  }
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A chat command may have changed a roadmap or a task (the chat
  // reply itself carries no roadmap for an edit — the backend
  // returns roadmap: null there — so the shell bumps refreshKey
  // after EVERY successful chat reply). Re-fetch quietly; no polling.
  useEffect(() => {
    if (refreshKey) load(true);
  }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // --- Background generation polling ----------------------------------
  // One check of the newest generation row: 404 means no generation
  // has ever run (normal), any other failure just hides the
  // generation card instead of erroring the whole page.
  async function fetchGenRow() {
    try {
      const { data } = await api.get('/roadmaps/generate/latest/');
      setGen(data || null);
      return data || null;
    } catch (e) {
      if (e?.response?.status === 404) setGen(null);
      return null;
    }
  }

  async function cancelGeneration() {
    if (!gen?.id || genCancelling) return;
    setGenCancelling(true);
    try {
      const { data } = await api.post(`/roadmaps/generate/${gen.id}/cancel/`);
      if (data) setGen(data);
    } catch (e) {
      setError(apiError(e));
    } finally {
      setGenCancelling(false);
    }
  }

  // Subscribe to live SSE (/roadmaps/generate/<id>/stream/) with automatic
  // 2-second polling fallback if SSE closes or is unavailable.
  useEffect(() => {
    let alive = true;
    if (genTimerRef.current) {
      clearInterval(genTimerRef.current);
      genTimerRef.current = null;
    }
    if (genAbortRef.current) {
      genAbortRef.current.abort();
      genAbortRef.current = null;
    }

    function startPollingFallback() {
      if (!alive || genTimerRef.current) return;
      genTimerRef.current = setInterval(() => {
        fetchGenRow().then((r2) => {
          if (!alive) return;
          if (!r2 || (r2.status !== 'queued' && r2.status !== 'processing')) {
            if (genTimerRef.current) {
              clearInterval(genTimerRef.current);
              genTimerRef.current = null;
            }
            if (r2 && r2.status === 'done') load(true);
          }
        });
      }, 2000);
    }

    async function subscribeSse(genId) {
      const token = getAccess();
      const base = (api.defaults.baseURL || '/api/v1').replace(/\/$/, '');
      const controller = new AbortController();
      genAbortRef.current = controller;
      try {
        const res = await fetch(`${base}/roadmaps/generate/${genId}/stream/`, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          signal: controller.signal,
        });
        if (!res.ok || !res.body) {
          startPollingFallback();
          return;
        }
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        while (alive) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const frames = buf.split('\n\n');
          buf = frames.pop() || '';
          for (const frame of frames) {
            const dataLine = frame.split('\n').find((l) => l.startsWith('data:'));
            if (!dataLine) continue;
            try {
              const payload = JSON.parse(dataLine.slice(5).trim());
              if (!alive) return;
              setGen(payload);
              if (payload.status === 'done') {
                load(true);
                return;
              }
              if (payload.status === 'failed' || payload.status === 'cancelled') {
                return;
              }
            } catch {
              // ignore malformed SSE chunk
            }
          }
        }
        // Stream ended before terminal state -> poll safely
        if (alive) startPollingFallback();
      } catch {
        if (alive && !controller.signal.aborted) startPollingFallback();
      }
    }

    fetchGenRow().then((row) => {
      if (!alive || !row) return;
      if (row.status === 'queued' || row.status === 'processing') {
        subscribeSse(row.id);
      } else if (row.status === 'done') {
        load(true);
      }
    });
    return () => {
      alive = false;
      if (genTimerRef.current) {
        clearInterval(genTimerRef.current);
        genTimerRef.current = null;
      }
      if (genAbortRef.current) {
        genAbortRef.current.abort();
        genAbortRef.current = null;
      }
    };
  }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live elapsed timer while building
  useEffect(() => {
    const active = !!(gen && (gen.status === 'queued' || gen.status === 'processing'));
    if (!active) return undefined;
    const anchor = Date.parse(gen.started_at || gen.created_at || '') || Date.now();
    const tick = () => setGenElapsed(Math.max(0, Math.floor((Date.now() - anchor) / 1000)));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [gen?.id, gen?.status, gen?.started_at, gen?.created_at]);

  // The roadmap whose detail is on screen: the Active one. (The
  // page used to let the user pick another roadmap from a "My
  // roadmaps" list — that list is gone, so `selectedId`/`detail`
  // always stay null and `shown` is always the Active roadmap.)
  const shown = detail
    || (selectedId
      ? (history.find((r) => r.id === selectedId) || roadmap)
      : roadmap);
  const shownId = shown?.id;
  useEffect(() => {
    if (!shownId) {
      setMastery(null);
      return;
    }
    let cancelled = false;
    api.get(`/roadmaps/${shownId}/mastery/`)
      .then((r) => {
        if (!cancelled && r?.data) setMastery(r.data);
      })
      .catch(() => {
        if (!cancelled) setMastery(null);
      });
    return () => { cancelled = true; };
  }, [shownId, refreshKey]);

  // Milestones may arrive as roadmap.milestones or roadmap.milestone_set.
  const rawMilestones = Array.isArray(shown?.milestones)
    ? shown.milestones
    : (Array.isArray(shown?.milestone_set) ? shown.milestone_set : []);

  // Is one roadmap item done? (green) or still to do? (blue)
  function itemDone(it) { return !!(it.done || it.status === 'Done' || it.completed); }

  // The milestones on screen, with optimistic module-done overrides
  // applied, so the graph, the "Next" item and the % done all move
  // at once with a ModuleCard checkbox (before the server replies).
  const milestones = rawMilestones.map((m, mi) => ({
    ...m,
    items: (m.items || []).map((it, ii) => {
      const ov = progressOverride[`${mi}:${ii}`];
      return ov === undefined
        ? it
        : { ...it, done: ov, status: ov ? 'Done' : 'Learning' };
    }),
  }));
  // Percent done: prefer the API value, else count done items.
  const allItems = milestones.flatMap((m) => m.items || []);
  const doneItems = allItems.filter((i) => i.done || i.status === 'Done' || i.completed).length;
  const percent = shown?.progress_percent ?? shown?.percent
    ?? (allItems.length ? Math.round((doneItems / allItems.length) * 100) : 0);
  // All durations are in days (SRS v1.1). Older data only has weeks:
  // one week is 7 days, so it is shown in days the same way.
  // (RoadmapHeader works out "Day X of Y" itself from the roadmap.)
  const totalDays = shown?.total_days ?? (shown?.total_weeks ? shown.total_weeks * 7 : 84);
  // First not-done item in the current milestone is the "Next" item.
  const currentMs = milestones.find((m) => m.status === 'In progress' || m.in_progress)
    || milestones.find((m) => (m.items || []).some((i) => !i.done && i.status !== 'Done' && !i.completed))
    || milestones[0];
  const currentMi = Math.max(0, milestones.indexOf(currentMs));
  const nextItem = currentMs ? (currentMs.items || []).find((i) => !i.done && i.status !== 'Done' && !i.completed) : null;

  // The phases the components render, with optimistic overrides
  // applied. A roadmap with no phases (and no milestones) renders
  // the empty state below, never a crash.
  const phases = applyProgressOverrides(derivePhases(shown, milestones, itemDone), progressOverride);
  const activePhaseIdx = phases.length === 0
    ? 0
    : (selectedPhase && selectedPhase.roadmapId === shown?.id && selectedPhase.idx >= 0 && selectedPhase.idx < phases.length)
      ? selectedPhase.idx
      : Math.min(Math.max(0, currentMi), phases.length - 1);
  const selectedPhaseObj = phases[activePhaseIdx] || null;
  const totalModules = phases.reduce((n, p) => n + (p.modules || []).length, 0);
  const doneModules = phases.reduce((n, p) => n + (p.modules || []).filter((m) => m.done).length, 0);
  // Overall progress 0..1: the progress endpoint's reply wins, then
  // the API value, then the counted % done. While an override is
  // pending, count the modules (the override is the newest truth).
  const overallProgress = Object.keys(progressOverride).length
    ? (totalModules ? doneModules / totalModules : 0)
    : (serverProgress ?? shown?.overall_progress ?? percent / 100);

  // --- One edit, saved as a new version ---------------------------------
  // Every hand edit (roadmap, milestone, topic, sub-topic) saves a
  // NEW version on the backend and returns the FULL new roadmap.
  // Use that reply at once: it carries the NEW roadmap id and NEW
  // milestone ids (old ids belong to the archived version), show
  // the version plainly, close the panel (its ids are stale now),
  // and refresh the roadmaps list held in state. The new version is
  // the Active one, so the selection is cleared and the new
  // roadmap is what is on screen.
  async function saveEdit(call, what) {
    setBusy(true); setError(''); setOkMsg('');
    try {
      const { data } = await call();
      const rm = data && data.id ? data : data?.roadmap;
      if (!rm) { load(true); return; }
      setRoadmap(rm);
      setDetail(null);
      setSelectedId(null);
      setPanel(null);
      setEditMs(null); setEditTitle(null); setEditGoal(null); setEditDesc(null);
      setEditTopic(null); setNewTopic(null); setEditSub(null); setNewSub(null);
      setShowAddMs(false); setNewMs({ title: '', description: '', duration_days: 7 });
      setOkMsg(`${what} — saved as version ${rm.version || '?'}. The old version is kept.`);
      api.get('/roadmaps/').then((r) => setHistory(asList(r.data))).catch(() => {});
    } catch (err) { setError(apiError(err)); } finally { setBusy(false); }
  }

  // Toggle one whole module done / not done: PATCH
  // /roadmaps/<id>/progress/ {milestone_id, item_index, done}.
  // Optimistic — the checkbox, the phase bar and the overall bar
  // move at once; on error the override is dropped (the server
  // state comes back) and the error is shown.
  async function toggleModuleDone(pi, module, done) {
    if (!shown) return;
    const key = `${pi}:${(module.module_number || 1) - 1}`;
    const milestone = milestones[pi];
    const milestoneId = milestone?.id ?? pi;
    setProgressOverride((prev) => ({ ...prev, [key]: done }));
    setError('');
    try {
      const { data } = await api.patch(`/roadmaps/${shown.id}/progress/`, {
        milestone_id: milestoneId,
        item_index: (module.module_number || 1) - 1,
        done,
      });
      if (typeof data?.overall_progress === 'number') setServerProgress(data.overall_progress);
      setProgressOverride((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      load(true); // reload quietly so tasks + progress match the server
    } catch (err) {
      setProgressOverride((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      setError(apiError(err));
    }
  }

  // Open the right-side Supervisor AI Tutor drawer to research & explain any module topic
  async function openExplainTopic({ topic, moduleTitle, milestoneIndex = 0, notInVideo, fallbackDocs, moduleVideo }) {
    if (!topic) return;
    setExplainDrawer({
      topic,
      moduleTitle: moduleTitle || '',
      milestoneIndex: Number(milestoneIndex || 0),
      notInVideo: !!notInVideo,
      loading: true,
      error: '',
      data: null,
      fallbackDocs: fallbackDocs || [],
      moduleVideo: moduleVideo || null,
    });
    try {
      const { data } = await api.post('/roadmaps/topic/explain/', {
        topic,
        goal: shown?.goal || '',
        milestone: moduleTitle || '',
        module_video: moduleVideo || null,
      });
      setExplainDrawer((prev) => (prev && prev.topic === topic ? { ...prev, loading: false, data } : prev));
    } catch (err) {
      setExplainDrawer((prev) => (
        prev && prev.topic === topic
          ? { ...prev, loading: false, error: apiError(err) }
          : prev
      ));
    }
  }

  // The day's own content (practice session, interview questions,
  // resources) for the panel: the topic endpoint does not return
  // it, so it comes from the nested roadmap data already on screen
  // (MilestoneSerializer.get_days). Null when the topic was not
  // opened from a day, or the day is not in the nested data.
  function dayContentFor(milestone, dayNo) {
    if (dayNo == null) return null;
    const days = Array.isArray(milestone?.days) ? milestone.days : [];
    return days.find((d) => d.day_number === dayNo) || null;
  }

  // Day fields merged into a panel's data, so TopicPanel can show
  // the selected day's practice session, interview questions and
  // resources. Missing fields stay missing — the panel shows a
  // plain "not yet" note instead of inventing anything.
  function withDayContent(data, milestone, item, dayNo) {
    const day = dayContentFor(milestone, dayNo);
    return {
      ...data,
      // This topic's own interview questions (the day's topics
      // carry them; older flat items do not — then []).
      interview_questions: questionList(item?.interview_questions),
      ...(day ? {
        day_practice_session: typeof day.practice_session === 'string' ? day.practice_session : '',
        day_interview_questions: questionList(day.interview_questions),
        day_resources: Array.isArray(day.resources) ? day.resources : [],
      } : {}),
    };
  }

  // Open ONE topic in the docked side panel: the backend returns the
  // video, docs, sub-topics and status for that topic. `dayNo` (when
  // the topic was opened from a day row) is sent as ?day=<n> so the
  // panel also knows its day number and date. If the backend topic
  // endpoint is not live yet, the panel still opens with the
  // roadmap's own info for the topic (marked as a local fallback),
  // so clicking a topic never shows a dead end.
  async function openTopic(milestone, mi, item, ii, dayNo) {
    if (!shown) return;
    const mid = milestone.id ?? mi;
    setPanel({ kind: 'topic', milestone, mi, item, ii, day: dayNo ?? null, subtopicIndex: null, data: null, loading: true, error: '' });
    const dayQ = dayNo != null ? `?day=${dayNo}` : '';
    try {
      const { data } = await api.get(`/roadmaps/${shown.id}/milestones/${mid}/topics/${ii}/${dayQ}`);
      setPanel((p) => (p && p.kind === 'topic' ? { ...p, data: withDayContent({ ...data, canSetStatus: true }, milestone, item, dayNo), loading: false } : p));
    } catch {
      // Fallback: the roadmap already knows the title/minutes (and
      // sometimes a video/doc link); show those and say the full
      // topic detail needs the backend endpoint.
      const q = encodeURIComponent(item.title || '');
      setPanel((p) => (p && p.kind === 'topic' ? {
        ...p,
        data: withDayContent({
          topic: item.title, description: item.description || '',
          minutes: item.minutes,
          video: item.video_url
            ? { title: item.video_title || item.title, channel: item.video_channel || '', url: item.video_url, search_url: `https://www.youtube.com/results?search_query=${q}` }
            : { title: item.video_title || '', channel: item.video_channel || '', url: null, search_url: `https://www.youtube.com/results?search_query=${q}` },
          docs: item.doc_url ? [{ title: item.doc_title || 'Documentation', url: item.doc_url }] : [],
          sub_topics: item.sub_topics || item.subtopics || [],
          practice: item.practice || '',
          status: itemDone(item) ? 'Done' : 'Learning',
          canSetStatus: false,
        }, milestone, item, dayNo),
        loading: false,
        error: 'Full topic details need the backend topic endpoint — showing the roadmap’s own info for now.',
      } : p));
    }
  }

  // Open ONE sub-topic in the SAME docked side panel: a sub-topic
  // has no video of its own — it shares its topic's video, docs and
  // status (its status IS its topic's status). The panel heading is
  // the sub-topic; the Done/Learning toggle at the top still works
  // (it posts the topic's status, by the topic's index).
  async function openSubtopic(milestone, mi, item, ii, sidx, dayNo) {
    if (!shown || !item) return;
    const mid = milestone.id ?? mi;
    setPanel({ kind: 'topic', milestone, mi, item, ii, day: dayNo ?? null, subtopicIndex: sidx, data: null, loading: true, error: '' });
    const dayQ = dayNo != null ? `?day=${dayNo}` : '';
    try {
      const { data } = await api.get(`/roadmaps/${shown.id}/milestones/${mid}/topics/${ii}/subtopics/${sidx}/${dayQ}`);
      setPanel((p) => (p && p.kind === 'topic' ? { ...p, data: withDayContent({ ...data, canSetStatus: true }, milestone, item, dayNo), loading: false } : p));
    } catch {
      // Fallback: the roadmap's own info for the topic + the
      // sub-topic's title from the nested day data.
      const subs = item.subtopics || item.sub_topics || [];
      const sub = subs[sidx];
      const q = encodeURIComponent(item.title || '');
      setPanel((p) => (p && p.kind === 'topic' ? {
        ...p,
        data: withDayContent({
          topic: item.title, subtopic: subTitle(sub), subtopic_index: sidx,
          description: item.description || '',
          minutes: item.minutes,
          video: item.video_url
            ? { title: item.video_title || item.title, channel: item.video_channel || '', url: item.video_url, search_url: `https://www.youtube.com/results?search_query=${q}` }
            : { title: item.video_title || '', channel: item.video_channel || '', url: null, search_url: `https://www.youtube.com/results?search_query=${q}` },
          docs: item.doc_url ? [{ title: item.doc_title || 'Documentation', url: item.doc_url }] : [],
          sub_topics: subs,
          practice: item.practice || '',
          status: itemDone(item) ? 'Done' : 'Learning',
          canSetStatus: false,
        }, milestone, item, dayNo),
        loading: false,
        error: 'Full sub-topic details need the backend endpoint — showing the roadmap’s own info for now.',
      } : p));
    }
  }

  // Open one researched topic from the milestone-details list in the
  // panel: if it matches a roadmap item, fetch that topic properly;
  // otherwise show the researched topic itself (no Done toggle —
  // it is not a roadmap item yet).
  function openDetailTopic(t) {
    if (!panel || panel.kind !== 'details') return;
    const { milestone, mi } = panel;
    const items = milestone.items || [];
    const title = (t.topic || t.title || '').toLowerCase();
    const ii = items.findIndex((it) => (it.title || '').toLowerCase() === title
      || (title && (it.title || '').toLowerCase() && title.includes((it.title || '').toLowerCase())));
    if (ii >= 0) { openTopic(milestone, mi, items[ii], ii); return; }
    const resources = t.resources || [];
    const videoRes = resources.find((r) => r.kind === 'video');
    setPanel({
      kind: 'topic', milestone, mi, item: null, ii: null, day: null, subtopicIndex: null,
      data: {
        topic: t.topic || t.title, description: t.description || '',
        minutes: t.minutes || null,
        video: videoRes ? { title: videoRes.title || '', channel: '', url: videoRes.url || null, search_url: `https://www.youtube.com/results?search_query=${encodeURIComponent(t.topic || t.title || '')}` } : null,
        docs: resources.filter((r) => r.kind !== 'video' && r.url).map((r) => ({ title: r.title || r.url, url: r.url })),
        sub_topics: t.subtopics || [], practice: '', status: 'Learning', canSetStatus: false,
        interview_questions: questionList(t.interview_questions),
      },
      loading: false, error: '',
    });
  }

  // Done / Learning toggle in the panel: posts to the backend, then
  // updates the timeline/graph node colour + progress from the real
  // reply (never local-only state) and reloads quietly so tasks and
  // progress stay in sync. Works for a topic AND for a sub-topic:
  // both carry the topic's index (ii), and a sub-topic shares its
  // topic's status.
  async function setTopicStatus(status) {
    if (!panel || panel.kind !== 'topic' || panel.ii === null || panel.ii === undefined) return;
    const mid = panel.milestone.id ?? panel.mi;
    try {
      const { data } = await api.post(
        `/roadmaps/${shown.id}/milestones/${mid}/topics/${panel.ii}/status/`, { status });
      const updated = data?.topic || data;
      // Keep the sub-topic heading when the panel is showing one:
      // the status reply is about the topic and carries no subtopic.
      setPanel((p) => (p ? { ...p, data: { ...(p.data || {}), ...updated, status: updated.status || status, canSetStatus: true }, error: '' } : p));
      // Mark the same item done/not-done in the roadmap on screen so
      // the node colour and the % done update at once…
      const done = status === 'Done';
      const mark = (r) => (r ? {
        ...r,
        milestones: (r.milestones || r.milestone_set || []).map((m, mi2) => (mi2 === panel.mi
          ? { ...m, items: (m.items || []).map((it, ii2) => (ii2 === panel.ii ? { ...it, done, status } : it)) }
          : m)),
      } : r);
      setRoadmap((r) => mark(r));
      setHistory((h) => h.map((r) => (r.id === shown.id ? mark(r) : r)));
      if (detail) setDetail((d) => mark(d));
      load(true); // …then reload quietly so tasks + progress match the server.
    } catch (err) {
      setPanel((p) => (p ? { ...p, error: apiError(err) } : p));
    }
  }

  // --- Manual roadmap editing (SRS v1.1 §3.2.5) ---
  // Each save creates a NEW version on the backend; the old version
  // is kept (its change reason/summary are stored with it).
  async function saveRoadmapEdits(e) {
    e.preventDefault();
    if (!shown) return;
    const body = {};
    if (editTitle !== null && editTitle.trim()) body.title = editTitle.trim();
    if (editGoal !== null && editGoal.trim()) body.goal = editGoal.trim();
    if (!Object.keys(body).length) { setEditTitle(null); setEditGoal(null); return; }
    await saveEdit(() => api.patch(`/roadmaps/${shown.id}/`, body), 'Roadmap saved');
  }

  // Save the 3-line description (click the description to edit it).
  async function saveDescription(e) {
    e.preventDefault();
    if (!shown || editDesc === null) return;
    await saveEdit(
      () => api.patch(`/roadmaps/${shown.id}/`, { description: editDesc }),
      'Description saved');
  }

  // Save one milestone's edits: heading, description, duration in days,
  // and modules (preserving existing subtopics/docs while updating title, minutes, and video_url).
  async function saveMilestoneEdits(e) {
    e.preventDefault();
    if (!editMs) return;
    const items = (editMs.modules || [])
      .filter((row) => (row?.title || '').trim())
      .map((row) => {
        const base = row.orig && typeof row.orig === 'object' ? { ...row.orig } : {};
        const title = row.title.trim();
        const rawUrl = (row.video_url || '').trim();
        const canonUrl = rawUrl ? normalizeYouTubeUrl(rawUrl) : '';
        return {
          ...base,
          title,
          minutes: Number(row.minutes) || base.minutes || 120,
          video_url: canonUrl,
          video_title: canonUrl ? (base.video_title || title) : '',
        };
      });
    await saveEdit(
      () => api.patch(
        `/roadmaps/${shown.id}/milestones/${editMs.id}/`,
        {
          title: editMs.title.trim(), description: editMs.description,
          duration_days: Number(editMs.duration_days) || undefined, items,
        }),
      'Milestone saved');
  }

  // Add a new module (with optional YouTube URL & sub-topics) directly inside a milestone.
  async function addModuleToMilestone(m, modForm) {
    if (!shown || !m || !modForm.title.trim()) return;
    const existing = Array.isArray(m.items) ? m.items : [];
    const subtopics = (modForm.subtopicsText || '')
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const title = modForm.title.trim();
    const videoUrl = normalizeYouTubeUrl(modForm.video_url || '');
    const nextItems = [
      ...existing,
      {
        title,
        description: (modForm.description || '').trim(),
        minutes: Number(modForm.minutes) || 120,
        video_url: videoUrl,
        video_title: videoUrl ? title : '',
        subtopics,
      },
    ];
    await saveEdit(
      () => api.patch(`/roadmaps/${shown.id}/milestones/${m.id}/`, { items: nextItems }),
      `Module "${title}" added`,
    );
  }

  // Delete a milestone — always asks first. Its topics' Pending tasks
  // are deleted by the backend; Done tasks stay as history.
  async function deleteMilestone(m) {
    if (!shown || !window.confirm(`Delete this milestone?\n\n"${m.title}"`)) return;
    await saveEdit(
      () => api.delete(`/roadmaps/${shown.id}/milestones/${m.id}/`),
      `Milestone "${m.title}" deleted`);
  }

  // Move a milestone one step up or down (0-based order in the roadmap).
  async function moveMilestone(m, mi, dir) {
    if (!shown) return;
    const to = mi + dir;
    if (to < 0 || to >= milestones.length) return;
    await saveEdit(
      () => api.patch(`/roadmaps/${shown.id}/milestones/${m.id}/`, { order: to }),
      `Milestone "${m.title}" moved`);
  }

  // Add a whole milestone at the end of the roadmap.
  async function addMilestone(e) {
    e.preventDefault();
    if (!shown || !newMs.title.trim()) return;
    await saveEdit(
      () => api.post(`/roadmaps/${shown.id}/milestones/`, {
        title: newMs.title.trim(), description: newMs.description,
        duration_days: Number(newMs.duration_days) || 7,
      }),
      `Milestone "${newMs.title.trim()}" added`);
  }

  // Save one topic's edits: title, description, minutes a day.
  async function saveTopicEdit(e) {
    e.preventDefault();
    if (!editTopic || !shown) return;
    await saveEdit(
      () => api.patch(
        `/roadmaps/${shown.id}/milestones/${editTopic.mid}/topics/${editTopic.idx}/`,
        {
          title: editTopic.title.trim(),
          description: editTopic.description,
          minutes: Number(editTopic.minutes) || undefined,
        }),
      `Topic "${editTopic.title.trim()}" saved`);
  }

  // Delete a topic — always asks first. Its Pending tasks are deleted
  // by the backend; Done tasks stay as history.
  async function deleteTopic(m, topic) {
    if (!shown || !window.confirm(`Delete this topic?\n\n"${topic.title}"`)) return;
    await saveEdit(
      () => api.delete(`/roadmaps/${shown.id}/milestones/${m.id}/topics/${topic.index}/`),
      `Topic "${topic.title}" deleted`);
  }

  // Move a topic one step up or down inside its milestone (0-based
  // position; the other topics shift around it).
  async function moveTopic(m, topic, dir) {
    if (!shown) return;
    const items = m.items || [];
    const to = topic.index + dir;
    if (to < 0 || to >= items.length) return;
    await saveEdit(
      () => api.patch(`/roadmaps/${shown.id}/milestones/${m.id}/topics/${topic.index}/`, { order: to }),
      `Topic "${topic.title}" moved`);
  }

  // Add a topic to one day (the day belongs to that milestone).
  async function addTopic(e) {
    e.preventDefault();
    if (!newTopic || !shown || !newTopic.title.trim()) return;
    const subs = (newTopic.subtopicsText || '').split('\n')
      .map((t) => t.trim()).filter(Boolean);
    await saveEdit(
      () => api.post(
        `/roadmaps/${shown.id}/milestones/${newTopic.mid}/days/${newTopic.day}/topics/`,
        {
          title: newTopic.title.trim(), description: '',
          minutes: Number(newTopic.minutes) || 60, subtopics: subs,
        }),
      `Topic "${newTopic.title.trim()}" added to day ${newTopic.day}`);
  }

  // Rename one sub-topic.
  async function saveSubEdit(e) {
    e.preventDefault();
    if (!editSub || !shown) return;
    await saveEdit(
      () => api.patch(
        `/roadmaps/${shown.id}/milestones/${editSub.mid}/topics/${editSub.idx}/subtopics/${editSub.sidx}/`,
        { title: editSub.title.trim() }),
      `Sub-topic "${editSub.title.trim()}" saved`);
  }

  // Delete a sub-topic — always asks first.
  async function deleteSub(m, topic, sub) {
    if (!shown || !window.confirm(`Delete this sub-topic?\n\n"${subTitle(sub)}"`)) return;
    await saveEdit(
      () => api.delete(`/roadmaps/${shown.id}/milestones/${m.id}/topics/${topic.index}/subtopics/${sub.index}/`),
      `Sub-topic "${subTitle(sub)}" deleted`);
  }

  // Add a sub-topic to one topic.
  async function addSub(e) {
    e.preventDefault();
    if (!newSub || !shown || !newSub.title.trim()) return;
    await saveEdit(
      () => api.post(
        `/roadmaps/${shown.id}/milestones/${newSub.mid}/topics/${newSub.idx}/subtopics/`,
        { title: newSub.title.trim() }),
      `Sub-topic "${newSub.title.trim()}" added`);
  }

  // Plain-English label for a stored roadmap style.
  function styleLabel(s) {
    if (!s) return '';
    const v = String(s).toLowerCase();
    if (v.includes('80')) return 'Important 80/20';
    if (v.includes('custom')) return 'Custom';
    if (v.includes('detail')) return 'Detailed';
    return s;
  }

  // --- One day inside a module's day plan ------------------------------
  // The SAME day layout the page has always used: topics (click to
  // open the TopicPanel, expand for sub-topics + interview questions,
  // edit/move/delete/add), then the day's resources, practice
  // session and interview questions. Extracted unchanged from the
  // old timeline so every edit flow keeps working; ModuleCard just
  // calls it for each of its days.
  function renderDay(m, mi, day) {
    const items = m.items || [];
    const isCurrent = m === currentMs;
    // The first not-done item is the next one to do.
    const nextIdx = items.findIndex((i) => !i.done && i.status !== 'Done' && !i.completed);
    const dayKey = `${mi}:${day.day_number}`;
    const dayOpen = !!openDays[dayKey];
    const topics = day.topics || [];
    // The day's own content (MilestoneSerializer.get_days ->
    // agents/roadmap_engine.day_content): its resources, its
    // practice session and its interview questions. Older roadmaps
    // carry none of these — each one defaults to empty here, and
    // the sections below show a plain "not yet" note instead of
    // crashing.
    const dayResources = Array.isArray(day.resources) ? day.resources : [];
    const dayVideo = day.day_video || dayResources.find((r) => r && r.type === 'video') || null;
    const dayDocs = Array.isArray(day.day_docs) && day.day_docs.length
      ? day.day_docs
      : dayResources.filter((r) => r && r.type !== 'video');
    const dayQuestions = questionList(day.interview_questions);
    const dayPractice = typeof day.practice_session === 'string' ? day.practice_session.trim() : '';
    const dayLearnSummary = typeof day.learn_summary === 'string' ? day.learn_summary.trim() : '';
    const totalSubCount = topics.reduce((acc, t) => acc + (Array.isArray(t.subtopics) ? t.subtopics.length : 0), 0);
    const addingHere = newTopic && newTopic.mi === mi && newTopic.day === day.day_number;
    return (
      <div key={day.day_number} className="rm-day-card">
        <div className="rm-day-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className="pill pill-b">Day {day.day_number}</span>
            {day.status === 'carried' && day.carried_to_day && (
              <span className="pill pill-a">Skipped — moved to Day {day.carried_to_day}</span>
            )}
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <button
              type="button" className="btn btn-ghost btn-sm"
              aria-expanded={dayOpen} aria-label={dayOpen ? `Hide day ${day.day_number} topics` : `Show day ${day.day_number} topics`}
              onClick={() => toggleIn(setOpenDays, dayKey)}
            >
              {dayOpen ? '▾ Hide today’s topics' : '▸ Show today’s topics'} ({topics.length}{totalSubCount ? ` • ${totalSubCount} sub-topics` : ''})
            </button>
            <button
              type="button" className="btn btn-ghost btn-sm"
              onClick={() => setNewTopic(addingHere ? null : {
                mi, mid: m.id, day: day.day_number,
                title: '', minutes: 60, subtopicsText: '',
              })}
            >{addingHere ? 'Cancel' : '+ Add topic'}</button>
          </div>
        </div>

        {/* Learn: brief summary of what you will learn today */}
        {dayLearnSummary && (
          <div className="rm-day-learn">
            <b>📘 Learn:</b> {dayLearnSummary}
          </div>
        )}

        {/* Clear sequential list of ALL topics/sub-topics to cover today (always visible) */}
        {topics.length > 0 && (
          <div className="rm-day-topics-box">
            <div className="rm-day-topics-label">
              📋 Topics to cover today ({totalSubCount || topics.length})
            </div>
            <ol className="rm-day-topics-list">
              {topics.flatMap((t) => {
                const subs = Array.isArray(t.subtopics) && t.subtopics.length ? t.subtopics : [{ index: 0, title: t.title, status: t.status, _isMain: true }];
                return subs.map((s, si) => (
                  <li key={`${t.index}-${si}`}>
                    <button
                      type="button"
                      className="rm-day-topic-btn"
                      title="Tap for Hunar AI Study Brief & deep-study resources"
                      onClick={() => (s._isMain
                        ? openTopic(m, mi, t, t.index, day.day_number)
                        : openSubtopic(m, mi, t, t.index, s.index ?? si, day.day_number))}
                    >
                      <span className="rm-day-topic-num">{si + 1}</span>
                      <span className="rm-day-topic-text">{s.title}</span>
                      <span className="rm-day-topic-chevron" aria-hidden="true">›</span>
                    </button>
                  </li>
                ));
              })}
            </ol>
          </div>
        )}

        {/* Today's study kit: Video, Docs, Practice Exercise, and Interview Questions specific ONLY to today */}
        <div className="rm-day-kit">
          <div className="rm-day-kit-box">
            <h4>▶ Today’s Video</h4>
            {dayVideo?.url ? (
              <a href={dayVideo.url} target="_blank" rel="noreferrer">{dayVideo.title || 'Watch recent tutorial'} ↗</a>
            ) : (
              <span className="sub">No video linked yet.</span>
            )}
          </div>
          <div className="rm-day-kit-box">
            <h4>📄 Today’s Docs</h4>
            {dayDocs.length === 0 ? (
              <span className="sub">No docs listed yet.</span>
            ) : (
              <ul className="tp-docs" style={{ margin: 0 }}>
                {dayDocs.slice(0, 3).map((r, i) => {
                  const rTitle = typeof r === 'string' ? r : (r.title || r.url || '');
                  const rUrl = r && typeof r === 'object' ? (r.url || '') : '';
                  return (
                    <li key={i} style={{ padding: '2px 0', border: 'none' }}>
                      {rUrl ? <a href={rUrl} target="_blank" rel="noreferrer">{rTitle} ↗</a> : <span>{rTitle}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
          <div className="rm-day-kit-box">
            <h4>🛠️ Practice Exercise</h4>
            <p style={{ margin: 0, color: '#CBD5E1', lineHeight: 1.5 }}>
              {dayPractice || 'No practice exercise yet for this day.'}
            </p>
          </div>
          <div className="rm-day-kit-box">
            <h4>❓ Today’s Interview Questions</h4>
            {dayQuestions.length === 0 ? (
              <span className="sub">No interview questions yet for this day.</span>
            ) : (
              <ol className="subtopics" style={{ margin: 0, paddingLeft: 18 }}>
                {dayQuestions.map((q, i) => <li key={i}>{q}</li>)}
              </ol>
            )}
          </div>
        </div>
        {addingHere && (
          <form onSubmit={addTopic} style={{ margin: '10px 0 6px' }}>
            <div className="field"><label>Topic title</label>
              <input value={newTopic.title} onChange={(e) => setNewTopic({ ...newTopic, title: e.target.value })} placeholder="e.g. React hooks" required />
            </div>
            <div className="field"><label>Minutes</label>
              <input type="number" min={15} max={480} value={newTopic.minutes} onChange={(e) => setNewTopic({ ...newTopic, minutes: e.target.value })} />
            </div>
            <div className="field"><label>Sub-topics — one per line (optional)</label>
              <textarea rows={3} value={newTopic.subtopicsText} onChange={(e) => setNewTopic({ ...newTopic, subtopicsText: e.target.value })} placeholder={'useState\nuseEffect\nCustom hooks'} />
            </div>
            <button className="btn btn-sm" type="submit" disabled={busy}>Add topic to day {day.day_number}</button>
          </form>
        )}
        {dayOpen && (
          <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
            {topics.length === 0 ? (
              <p className="empty">No topics this day</p>
            ) : (
              <div>
                {topics.map((t) => {
                  const done = t.status === 'Done';
                  const isNext = t.index === nextIdx && isCurrent;
                  const topicKey = `${mi}:${day.day_number}:${t.index}`;
                  const topicOpen = !!openTopics[topicKey];
                  const subs = t.subtopics || [];
                  const topicQuestions = questionList(t.interview_questions);
                  const editingTopic = editTopic && editTopic.mi === mi && editTopic.idx === t.index;
                  return (
                    <div key={t.index}>
                      <div className="item item-clickable">
                        <button
                          type="button" className="btn btn-ghost btn-sm"
                          aria-expanded={topicOpen} aria-label={topicOpen ? 'Collapse topic' : 'Expand topic'}
                          onClick={(e) => { e.stopPropagation(); toggleIn(setOpenTopics, topicKey); }}
                        >{topicOpen ? '▾' : '▸'}</button>
                        <button
                          type="button" className="link-btn"
                          style={{ flex: 1, textAlign: 'left', textDecoration: 'none', fontWeight: 600 }}
                          title="Open this topic in Hunar AI Study Panel"
                          onClick={() => openTopic(m, mi, t, t.index, day.day_number)}
                        >{done ? '✓ ' : ''}{t.title} — {t.minutes || ''} min{t.carried && t.carried_from_day ? ` • Carried from Day ${t.carried_from_day}` : ''}</button>
                        <span className={`st ${done ? 'g' : 'b'}`}>{done ? '✓ Done' : isNext ? 'Next' : 'Not done'}</span>
                        <span style={{ display: 'flex', gap: 4 }}>
                          <button type="button" className="btn btn-ghost btn-sm" disabled={busy || t.index === 0} title="Move this topic one step earlier" onClick={(e) => { e.stopPropagation(); moveTopic(m, t, -1); }}>↑</button>
                          <button type="button" className="btn btn-ghost btn-sm" disabled={busy || t.index === items.length - 1} title="Move this topic one step later" onClick={(e) => { e.stopPropagation(); moveTopic(m, t, 1); }}>↓</button>
                          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={(e) => { e.stopPropagation(); setEditTopic(editingTopic ? null : { mi, mid: m.id, idx: t.index, day: day.day_number, title: t.title || '', description: t.description || '', minutes: t.minutes || 60 }); }}>Edit</button>
                          <button type="button" className="btn btn-ghost btn-sm rm-btn-danger" disabled={busy} onClick={(e) => { e.stopPropagation(); deleteTopic(m, t); }}>Delete</button>
                        </span>
                      </div>
                      {editingTopic && (
                        <form onSubmit={saveTopicEdit} style={{ margin: '4px 0 12px 24px' }}>
                          <div className="field"><label>Topic title</label>
                            <input value={editTopic.title} onChange={(e) => setEditTopic({ ...editTopic, title: e.target.value })} required />
                          </div>
                          <div className="field"><label>Description</label>
                            <textarea rows={2} value={editTopic.description} onChange={(e) => setEditTopic({ ...editTopic, description: e.target.value })} />
                          </div>
                          <div className="field"><label>Minutes</label>
                            <input type="number" min={15} max={480} value={editTopic.minutes} onChange={(e) => setEditTopic({ ...editTopic, minutes: e.target.value })} />
                          </div>
                          <div style={{ display: 'flex', gap: 10 }}>
                            <button className="btn btn-sm" type="submit" disabled={busy}>Save topic</button>
                            <button className="btn btn-ghost btn-sm" type="button" onClick={() => setEditTopic(null)}>Cancel</button>
                          </div>
                          <p className="sub mt-16">Saving creates a new version — the old one is kept.</p>
                        </form>
                      )}
                      {!editingTopic && subs.length > 0 && (
                        <div style={{ margin: '4px 0 10px 28px' }}>
                          <ol className="subtopics" style={{ margin: 0 }}>
                            {subs.map((s) => {
                              const editingSub = editSub && editSub.mi === mi && editSub.idx === t.index && editSub.sidx === s.index;
                              return (
                                <li key={s.index}>
                                  {editingSub ? (
                                    <form onSubmit={saveSubEdit} style={{ display: 'inline-flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                                      <input value={editSub.title} onChange={(e) => setEditSub({ ...editSub, title: e.target.value })} aria-label="Sub-topic title" required />
                                      <button className="btn btn-sm" type="submit" disabled={busy}>Save</button>
                                      <button className="btn btn-ghost btn-sm" type="button" onClick={() => setEditSub(null)}>Cancel</button>
                                    </form>
                                  ) : (
                                    <>
                                      <button
                                        type="button" className="link-btn"
                                        title="Click for Hunar AI Brief & deep-study resources"
                                        onClick={() => openSubtopic(m, mi, t, t.index, s.index, day.day_number)}
                                      >{s.title}</button>
                                      {' '}
                                      <span className={`st ${s.status === 'Done' ? 'g' : 'b'}`} style={{ fontWeight: 700 }}>{s.status === 'Done' ? '✓ Done' : 'Not done'}</span>
                                      {' '}
                                      <button type="button" className="link-btn" onClick={() => setEditSub({ mi, mid: m.id, idx: t.index, day: day.day_number, sidx: s.index, title: s.title || '' })}>Edit</button>
                                      {' '}
                                      <button type="button" className="link-btn" onClick={() => deleteSub(m, t, s)}>Delete</button>
                                    </>
                                  )}
                                </li>
                              );
                            })}
                          </ol>
                          {topicOpen && topicQuestions.length > 0 && (
                            <div style={{ marginTop: 8 }}>
                              <p className="sub" style={{ margin: '4px 0' }}><b>❓ Topic interview questions</b></p>
                              <ol className="subtopics" style={{ margin: 0 }}>
                                {topicQuestions.map((q, qi) => <li key={qi}>{q}</li>)}
                              </ol>
                            </div>
                          )}
                          {newSub && newSub.mi === mi && newSub.idx === t.index && newSub.day === day.day_number ? (
                            <form onSubmit={addSub} style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                              <input
                                value={newSub.title}
                                onChange={(e) => setNewSub({ ...newSub, title: e.target.value })}
                                placeholder="New sub-topic"
                                aria-label="New sub-topic title"
                                required
                              />
                              <button className="btn btn-sm" type="submit" disabled={busy}>Add sub-topic</button>
                              <button className="btn btn-ghost btn-sm" type="button" onClick={() => setNewSub(null)}>Cancel</button>
                            </form>
                          ) : (
                            <button
                              type="button" className="btn btn-ghost btn-sm" style={{ marginTop: 8 }}
                              onClick={() => setNewSub({ mi, mid: m.id, idx: t.index, day: day.day_number, title: '' })}
                            >+ Add sub-topic</button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  // The generation steps to show while a roadmap is being built:
  // the row's own steps when the backend sends them, else the three
  // plain steps the task names. The current step is the one marked
  // active, or the one named by current_step.
  const genSteps = Array.isArray(gen?.steps) && gen.steps.length
    ? gen.steps
    : ['Searching the web', 'Reading sources', 'Building roadmap'].map((label) => ({ label, status: 'pending' }));
  const generating = gen && (gen.status === 'queued' || gen.status === 'processing');
  const genFailed = gen && gen.status === 'failed';

  if (loading) return <div className="main"><RoadmapSkeleton /></div>;

  const sources = normalizeSources(shown?.sources);

  // The h1 + inline editors, slotted into RoadmapHeader so there is
  // still exactly one title on the page (kept verbatim from before).
  const titleBlock = (
    <>
      <h1>{shown ? `${shown.title || 'Your Roadmap'} — ${totalDays} days` : 'Your Roadmap'}</h1>
      <p className="sub">
        {shown
          ? `Personal plan • ${shown.daily_minutes || 60} minutes a day • Version ${shown.version || 1}${shown.style || shown.custom_style ? ` • Style: ${styleLabel(shown.style)}${shown.custom_style ? ` — ${shown.custom_style}` : ''}` : ''}${shown.goal ? ` • Goal: ${shown.goal}` : ''}${shown.updated_at ? ` • Updated ${new Date(shown.updated_at).toLocaleDateString()}` : ''}`
          : 'No roadmap yet.'}
      </p>
      {shown && (
        <p className="sub" style={{ marginTop: 6 }}>
          {editGoal === null ? (
            <>Goal: <b>{shown.goal || 'Not set'}</b> <button type="button" className="link-btn" onClick={() => setEditGoal(shown.goal || '')}>Edit goal</button></>
          ) : (
            <span style={{ display: 'inline-flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <input value={editGoal} onChange={(e) => setEditGoal(e.target.value)} style={{ minWidth: 220 }} aria-label="Career goal" />
              <button type="button" className="btn btn-sm" disabled={busy} onClick={saveRoadmapEdits}>Save goal</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditGoal(null)}>Cancel</button>
            </span>
          )}
          {' • '}
          {editTitle === null ? (
            <>Title: <b>{shown.title || 'Untitled'}</b> <button type="button" className="link-btn" onClick={() => setEditTitle(shown.title || '')}>Edit title</button></>
          ) : (
            <span style={{ display: 'inline-flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} style={{ minWidth: 220 }} aria-label="Roadmap title" />
              <button type="button" className="btn btn-sm" disabled={busy} onClick={saveRoadmapEdits}>Save title</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditTitle(null)}>Cancel</button>
            </span>
          )}
          {(editTitle !== null || editGoal !== null) && (
            <span className="sub"> Saving creates a new version — the old one is kept.</span>
          )}
        </p>
      )}
      {/* The brief description — exactly 3 lines about the roadmap.
          Click to edit it inline; saving creates a new version. */}
      {shown && (
        <div style={{ marginTop: 10 }}>
          {editDesc === null ? (
            <>
              <p className="sub" style={{ whiteSpace: 'pre-line', margin: 0 }}>
                {shown.description || 'No description yet — add a short one (3 lines) about this roadmap.'}
              </p>
              <button type="button" className="link-btn" onClick={() => setEditDesc(shown.description || '')}>Edit description</button>
            </>
          ) : (
            <form onSubmit={saveDescription}>
              <div className="field"><label>Roadmap description — 3 short lines</label>
                <textarea
                  rows={3}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  placeholder={'Line 1: what this roadmap teaches.\nLine 2: who it is for and how long it takes.\nLine 3: what you will be able to do at the end.'}
                  aria-label="Roadmap description (3 lines)"
                />
              </div>
              <div style={{ display: 'flex', gap: 10 }}>
                <button className="btn btn-sm" type="submit" disabled={busy}>Save description</button>
                <button className="btn btn-ghost btn-sm" type="button" onClick={() => setEditDesc(null)}>Cancel</button>
              </div>
              <p className="sub mt-16">Saving creates a new version — the old one is kept.</p>
            </form>
          )}
        </div>
      )}
    </>
  );

  return (
    <section id="view-roadmap" className="tab-view shrink-0 max-w-5xl w-full mx-auto px-4 md:px-8 pt-8 pb-28">
      {shown && (
        <RoadmapHeader
          roadmap={shown}
          overallProgress={overallProgress}
          titleBlock={titleBlock}
          actions={(
            <div className="top-actions">
              {/* New roadmaps are built in Chat — this just goes there. */}
              <button className="btn btn-ghost" onClick={() => onSwitchTab('chat')}>
                {roadmap ? 'New roadmap' : 'Create roadmap'}
              </button>
            </div>
          )}
        />
      )}
      {!shown && (
        <div className="top">
          <div>{titleBlock}</div>
          <div className="top-actions">
            <button className="btn btn-ghost" onClick={() => onSwitchTab('chat')}>
              Create roadmap
            </button>
          </div>
        </div>
      )}

      {error && <div className="error mt-16">{error}</div>}
      {okMsg && <div className="ok-msg mt-16">{okMsg}</div>}

      {/* Live async deep-reasoning build progress (SSE + polling fallback) */}
      {generating && (
        <div className="card mt-16" role="status" aria-label="Your roadmap is being built">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <div>
              <h2 style={{ margin: 0 }}>Building your roadmap{gen.goal ? ` — ${gen.goal}` : ''}…</h2>
              <p className="sub" style={{ margin: '4px 0 0' }}>
                {gen.percent ?? 0}% complete • Elapsed {Math.floor(genElapsed / 60)}:{String(genElapsed % 60).padStart(2, '0')}
                {' '}• You can leave this page; we&apos;ll notify you when ready.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm rm-btn-danger"
              disabled={genCancelling}
              onClick={cancelGeneration}
            >
              {genCancelling ? 'Cancelling…' : 'Cancel build'}
            </button>
          </div>

          <div style={{ marginTop: 12, width: '100%', height: 8, borderRadius: 999, background: 'rgba(148,163,184,0.16)', overflow: 'hidden' }}>
            <div style={{ width: `${Math.min(100, Math.max(4, gen.percent || 4))}%`, height: '100%', background: 'linear-gradient(90deg, #10B981, #2DD4BF)', transition: 'width .35s ease' }} />
          </div>

          <div style={{ marginTop: 14 }}>
            {genSteps.map((s, i) => {
              const label = typeof s === 'string' ? s : (s.label || '');
              const status = typeof s === 'object' ? s.status : 'pending';
              const note = typeof s === 'object' ? (s.note || '') : '';
              const isCurrent = status === 'active' || gen.current_step === label;
              const isDone = status === 'done';
              const isFailed = status === 'failed';
              return (
                <div key={i} className="step" style={{ alignItems: 'flex-start' }}>
                  <span className={isDone ? 'tick' : isCurrent ? 'pulse' : 'todo'} aria-hidden="true">
                    {isDone ? '✓' : isFailed ? '!' : ''}
                  </span>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: isCurrent ? 700 : 500, color: isFailed ? '#FCA5A5' : undefined }}>
                      {label}{isCurrent ? ' — working…' : ''}
                    </div>
                    {note && <div className="sub" style={{ margin: '2px 0 0', fontSize: 12 }}>{note}</div>}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Collapsible "What I found" live research & proven-path preview */}
          {gen.notes && (gen.notes.sources_count || gen.notes.proven_path_preview) && (
            <div style={{ marginTop: 14, padding: 12, borderRadius: 12, background: 'rgba(7, 12, 20, .55)', border: '1px solid var(--border)' }}>
              <button
                type="button"
                className="link-btn"
                onClick={() => setShowFoundPanel((v) => !v)}
                style={{ fontWeight: 700 }}
              >
                {showFoundPanel ? '▾ Hide' : '▸ Show'} What I found ({gen.notes.sources_count || 0} sources
                {gen.notes.job_postings_count ? `, ${gen.notes.job_postings_count} job signals` : ''})
              </button>
              {showFoundPanel && (
                <div style={{ marginTop: 8, fontSize: 13 }}>
                  {Array.isArray(gen.notes.top_sources) && gen.notes.top_sources.length > 0 && (
                    <ul className="tp-docs" style={{ margin: '0 0 8px' }}>
                      {gen.notes.top_sources.slice(0, 4).map((src, si) => (
                        <li key={si}>
                          <a href={src.url} target="_blank" rel="noreferrer">{src.title || src.url} ↗</a>
                        </li>
                      ))}
                    </ul>
                  )}
                  {gen.notes.proven_path_preview && (
                    <div style={{ color: '#CBD5E1' }}>
                      <b>Proven path preview</b> ({gen.notes.proven_path_preview.confidence || 'medium'} confidence)
                      {gen.notes.proven_path_preview.typical_duration_range ? ` • ${gen.notes.proven_path_preview.typical_duration_range}` : ''}
                      {Array.isArray(gen.notes.proven_path_preview.must_have_projects) && gen.notes.proven_path_preview.must_have_projects.length > 0 && (
                        <div className="sub" style={{ marginTop: 4 }}>
                          Key projects: {gen.notes.proven_path_preview.must_have_projects.join(' · ')}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* A failed generation: the row's error, plus a retry hint. */}
      {genFailed && (
        <div className="card mt-16">
          <h2>That roadmap could not be built</h2>
          <p className="error" style={{ marginTop: 10 }}>{gen.error || 'The generation failed. Please try again.'}</p>
          <p className="sub">Try again from Chat — e.g. “Make my roadmap to become a frontend developer in 84 days, 2 hours a day”.</p>
          <button className="btn btn-ghost" type="button" onClick={() => onSwitchTab('chat')} style={{ marginTop: 10 }}>Go to Chat to retry</button>
        </div>
      )}

      {/* No roadmap yet — and none building either. */}
      {!roadmap && !generating && !genFailed && (
        <div className="card rm-hero mt-16" style={{ textAlign: 'center', padding: '42px 24px' }}>
          <h2 style={{ fontSize: 22, marginBottom: 8 }}>Build your personalised career roadmap</h2>
          <p className="sub" style={{ maxWidth: 520, margin: '0 auto 18px' }}>
            You don&apos;t have a roadmap yet. Ask in Chat — e.g. “Make my roadmap to become a frontend developer in 84 days, 2 hours a day”.
          </p>
          <button type="button" className="btn" onClick={() => onSwitchTab('chat')}>
            Start in Chat →
          </button>
        </div>
      )}

      {/* The roadmap itself: phases, modules, days, topics, sub-topics.
          There is NO "My roadmaps" list on this page any more (Nov
          2026 cleanup) — the Active roadmap is always what is shown,
          and "Set active" is gone with the list. The backend
          /roadmaps/ list is still fetched (see load()) because the
          page's edit flows refresh it, but nothing on screen lists it. */}
      {shown && (
        <>
          {/* Highlighted "Up Next" banner with one-click jump to the TopicPanel. */}
          {nextItem && (
            <div className="rm-next-banner">
              <div className="rm-next-banner-left">
                <span className="rm-next-dot" aria-hidden="true" />
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 11.5, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.7px', color: 'var(--emerald-light)' }}>
                    Up Next
                  </div>
                  <p style={{ margin: '2px 0 0', fontSize: 14.5, color: 'var(--text)' }}>
                    Next: <b className="next-item">{nextItem.title}, {nextItem.minutes || ''} min</b>
                  </p>
                </div>
              </div>
              {currentMs && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => openTopic(
                    currentMs,
                    currentMi,
                    nextItem,
                    (currentMs.items || []).indexOf(nextItem),
                  )}
                >
                  Open topic →
                </button>
              )}
            </div>
          )}

          {/* Effort Completion vs. Diagnostic Skill Mastery Bar */}
          {mastery && (
            <div className="card" style={{ marginBottom: 16, padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'center' }}>
                  <div>
                    <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.6px', color: '#94A3B8' }}>
                      Effort Completion
                    </div>
                    <div style={{ fontSize: 16, fontWeight: 700, color: '#E2E8F0' }}>
                      {mastery.completion_percent ?? 0}%{' '}
                      <span style={{ fontSize: 12, fontWeight: 400, color: '#94A3B8' }}>
                        ({mastery.activities_completed ?? 0}/{mastery.activities_total_required ?? 0} activities)
                      </span>
                    </div>
                  </div>
                  <div>
                    <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.6px', color: '#94A3B8' }}>
                      Verified Skill Mastery
                    </div>
                    <div style={{ fontSize: 16, fontWeight: 700, color: '#34D399' }}>
                      {mastery.skill_mastery_percent ?? 0}%
                    </div>
                  </div>
                  {mastery.needs_review_count > 0 && (
                    <span className="pill pill-a" style={{ fontSize: 11.5 }}>
                      ⚠ {mastery.needs_review_count} Needs Review
                    </span>
                  )}
                </div>

                {mastery.next_recommended_activity && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => openExplainTopic({
                      topic: mastery.next_recommended_activity.topic_title,
                      moduleTitle: mastery.next_recommended_activity.module_title,
                      milestoneIndex: mastery.next_recommended_activity.milestone_index || 0,
                    })}
                  >
                    Recommended Next: {mastery.next_recommended_activity.topic_title} ({mastery.next_recommended_activity.activity_type}) →
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Deep-reasoning summary + Proven Path card (how real people reached this goal) */}
          {(shown.reasoning_summary || (shown.proven_path && Object.keys(shown.proven_path).length > 0)) && (
            <div className="card" style={{ marginBottom: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <h2 style={{ margin: 0, fontSize: 17 }}>🧭 Proven Path &amp; Plan Rationale</h2>
                {shown.confidence && (
                  <span className={`pill ${shown.confidence === 'high' ? 'pill-g' : shown.confidence === 'medium' ? 'pill-b' : 'pill-a'}`}>
                    Confidence: {shown.confidence}
                  </span>
                )}
              </div>
              {shown.reasoning_summary && (
                <p className="sub" style={{ marginTop: 8, color: '#E2E8F0', lineHeight: 1.55 }}>
                  <b>Key planning decisions:</b> {shown.reasoning_summary}
                </p>
              )}
              {shown.proven_path && Object.keys(shown.proven_path).length > 0 && (
                <div className="rm-day-kit" style={{ marginTop: 12 }}>
                  {Array.isArray(shown.proven_path.common_sequence) && shown.proven_path.common_sequence.length > 0 && (
                    <div className="rm-day-kit-box">
                      <h4>Common sequence ({shown.proven_path.typical_duration_range || 'typical pace'})</h4>
                      <ol style={{ margin: 0, paddingLeft: 18 }}>
                        {shown.proven_path.common_sequence.map((step, i) => <li key={i}>{step}</li>)}
                      </ol>
                    </div>
                  )}
                  {Array.isArray(shown.proven_path.must_have_projects) && shown.proven_path.must_have_projects.length > 0 && (
                    <div className="rm-day-kit-box">
                      <h4>Must-have projects</h4>
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {shown.proven_path.must_have_projects.map((pr, i) => <li key={i}>{pr}</li>)}
                      </ul>
                    </div>
                  )}
                  {Array.isArray(shown.proven_path.frequent_mistakes) && shown.proven_path.frequent_mistakes.length > 0 && (
                    <div className="rm-day-kit-box">
                      <h4>Frequent mistakes to avoid</h4>
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {shown.proven_path.frequent_mistakes.map((mk, i) => <li key={i}>{mk}</li>)}
                      </ul>
                    </div>
                  )}
                  {Array.isArray(shown.proven_path.evidence) && shown.proven_path.evidence.length > 0 && (
                    <div className="rm-day-kit-box">
                      <h4>Evidence ({shown.proven_path.accounts_analyzed || shown.proven_path.evidence.length} accounts)</h4>
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {shown.proven_path.evidence.slice(0, 5).map((ev, i) => (
                          <li key={i}>
                            {ev.claim}{' '}
                            {ev.source_url && (
                              <a href={ev.source_url} target="_blank" rel="noreferrer">[source ↗]</a>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
              {shown.proven_path?.confidence_note && (
                <p className="sub" style={{ marginTop: 8, fontSize: 12 }}>
                  Note: {shown.proven_path.confidence_note}
                </p>
              )}
            </div>
          )}

          {/* Timeline (default), Graph, or Personalized Skill Tree */}
          <div className="rm-toolbar">
            <div className="view-toggle" role="group" aria-label="Roadmap view" style={{ margin: 0 }}>
              <button type="button" className={view === 'timeline' ? 'on' : ''} onClick={() => setView('timeline')}>Timeline</button>
              <button type="button" className={view === 'graph' ? 'on' : ''} onClick={() => setView('graph')}>Graph</button>
              <button type="button" className={view === 'personalized' ? 'on' : ''} onClick={() => setView('personalized')}>Skill Tree</button>
            </div>
            <span className="sub" style={{ margin: 0 }}>
              {doneModules} of {totalModules} module{totalModules === 1 ? '' : 's'} completed
            </span>
          </div>
          {view === 'personalized' ? (
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                <div>
                  <h2 style={{ marginBottom: 4 }}>Personalized Skill Tree (Delta Engine)</h2>
                  <p className="sub" style={{ margin: 0 }}>
                    Mastered skills are skipped, weaknesses get targeted remedial nodes, and completing a node unlocks the next.
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={personalizedBusy}
                  onClick={() => generatePersonalized(shown?.goal)}
                >
                  {personalizedBusy ? 'Updating…' : personalized ? '↻ Re-run Delta Personalization' : 'Generate Skill Tree'}
                </button>
              </div>
              {!personalized ? (
                <p className="empty" style={{ marginTop: 16 }}>
                  Click &ldquo;Generate Skill Tree&rdquo; to apply delta personalization for <b>{shown?.goal || 'your goal'}</b>.
                </p>
              ) : (
                <div style={{ marginTop: 16 }}>
                  <p className="sub" style={{ marginBottom: 12 }}>
                    <b>{personalized.role_title}</b> (Core v{personalized.core_version}) •{' '}
                    Est. {personalized.personalized_data?.calculated_timeline_weeks || '—'} weeks •{' '}
                    <b>{personalized.progress_percentage}%</b> complete
                  </p>
                  {(personalized.personalized_data?.personalized_phases || []).map((ph, pi) => (
                    <div key={ph.phase_id || pi} style={{ marginBottom: 16 }}>
                      <span className="rm-phase-badge">Phase {pi + 1}</span>
                      <h3 style={{ margin: '0 0 10px', fontSize: 16 }}>{ph.phase_name}</h3>
                      <div style={{ display: 'grid', gap: 10 }}>
                        {(ph.nodes || []).map((node) => {
                          const st = node.status || 'locked';
                          const pillCls = st === 'completed' || st === 'skipped' ? 'pill-g' : st === 'unlocked' || st === 'in_progress' ? 'pill-b' : 'pill-a';
                          return (
                            <div key={node.node_id} className={`rm-module-card${st === 'completed' || st === 'skipped' ? ' is-done' : ''}`} style={{ marginBottom: 0 }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                                <div>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                                    <b>{node.title}</b>
                                    <span className={`pill ${pillCls}`}>{st.replace('_', ' ')}</span>
                                    {node.is_remedial && <span className="pill pill-a">Remedial</span>}
                                    {node.estimated_hours ? <span className="pill pill-b">{node.estimated_hours} h</span> : null}
                                  </div>
                                  {node.reason && <p className="sub" style={{ margin: '4px 0 0' }}>{node.reason}</p>}
                                  {Array.isArray(node.key_topics) && node.key_topics.length > 0 && (
                                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                                      {node.key_topics.map((t, ti) => <span key={ti} className="pill pill-b">{t}</span>)}
                                    </div>
                                  )}
                                </div>
                                <div style={{ display: 'flex', gap: 6 }}>
                                  {st === 'unlocked' && (
                                    <button type="button" className="btn btn-ghost btn-sm" disabled={personalizedBusy} onClick={() => setPersonalizedNodeStatus(node.node_id, 'in_progress')}>
                                      Start
                                    </button>
                                  )}
                                  {(st === 'unlocked' || st === 'in_progress') && (
                                    <button type="button" className="btn btn-sm" disabled={personalizedBusy} onClick={() => setPersonalizedNodeStatus(node.node_id, 'completed')}>
                                      ✓ Complete
                                    </button>
                                  )}
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : view === 'graph' ? (
            <RoadmapGraph
              milestones={milestones}
              onTopicClick={(m, mi, it, ii) => openTopic(m, mi, it, ii)}
              isDone={itemDone}
              isNext={(m, mi, it, ii) => m === currentMs && ii === (m.items || []).findIndex((x) => !itemDone(x))}
            />
          ) : (
            <div className="rm-layout">
              <PhaseNav
                phases={phases}
                selectedIndex={activePhaseIdx}
                onSelectPhase={(idx) => setSelectedPhase({ roadmapId: shown?.id, idx })}
              />
              <div className="rm-phases">
                {phases.length === 0 && <p className="empty">This roadmap has no milestones yet.</p>}
                {selectedPhaseObj && (
                  <div className="card" style={{ marginBottom: 14 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
                      <div>
                        <b style={{ fontSize: 14 }}>Stage-B Module Details & Day Plan (Date-Free)</b>
                        <p className="sub" style={{ margin: '2px 0 0' }}>
                          Expand any module for ordered topics (`D1`, `D2`...) or run Detail All on the single worker.
                        </p>
                      </div>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={v2QueueBusy || !shown?.id}
                          onClick={async () => {
                            if (!shown?.id) return;
                            setV2QueueBusy(true);
                            try {
                              await api.post(`/roadmaps/${shown.id}/details/all/`, {});
                            } finally {
                              setV2QueueBusy(false);
                            }
                          }}
                        >
                          Detail all
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          disabled={!shown?.id}
                          onClick={() => shown?.id && api.post(`/roadmaps/${shown.id}/modules/all/details/cancel/`, {}).catch(() => {})}
                        >
                          Cancel queue
                        </button>
                      </div>
                    </div>
                    <div style={{ display: 'grid', gap: 8 }}>
                      {(selectedPhaseObj.modules || []).map((mod, mIdx) => {
                        const mid = String(mod.module_id || mod.id || `m_${mIdx}`);
                        const liveJob = v2ModuleJobs[mid];
                        const storedDetail = shown?.extras?.module_details?.[mid] || liveJob?.details;
                        return (
                          <div key={mid} style={{ padding: 10, border: '1px solid var(--border, #1e293b)', borderRadius: 10 }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                              <div>
                                <b>M{mIdx + 1} {mod.title}</b>
                                {mod.brief_explanation && <p className="sub" style={{ margin: '2px 0 0' }}>{mod.brief_explanation}</p>}
                              </div>
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                onClick={async () => {
                                  if (!shown?.id) return;
                                  const res = await api.post(`/roadmaps/${shown.id}/modules/${encodeURIComponent(mid)}/details/`, { sync: true });
                                  const st = await api.get(`/roadmaps/${shown.id}/modules/${encodeURIComponent(mid)}/details/`);
                                  setV2ModuleJobs((prev) => ({ ...prev, [mid]: { ...(res?.data || {}), ...(st?.data || {}) } }));
                                }}
                              >
                                {liveJob?.status === 'processing' ? 'Researching…' : 'Get details'}
                              </button>
                            </div>
                            {storedDetail && Array.isArray(storedDetail.days) && storedDetail.days.length > 0 && (
                              <div style={{ marginTop: 8, paddingLeft: 10 }}>
                                {storedDetail.days.map((d) => (
                                  <div key={d.day_index} style={{ fontSize: 12, marginTop: 3 }}>
                                    <code>{d.day_label}</code> — <span>{d.title}</span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {selectedPhaseObj && (
                  <PhaseSection
                    key={`${shown?.id ?? 'rm'}-${selectedPhaseObj.phase_number ?? activePhaseIdx}`}
                    phase={selectedPhaseObj}
                    phaseRange={(shown.phase_ranges || []).find((pr) => pr.phase_number === (selectedPhaseObj.phase_number ?? activePhaseIdx + 1))}
                    moduleMeta={shown.module_meta || {}}
                    milestone={milestones[activePhaseIdx]}
                    mi={activePhaseIdx}
                    editMs={editMs}
                    setEditMs={setEditMs}
                    saveMilestoneEdits={saveMilestoneEdits}
                    addModuleToMilestone={addModuleToMilestone}
                    deleteMilestone={deleteMilestone}
                    busy={busy}
                    onToggleModule={toggleModuleDone}
                    onExplainTopic={openExplainTopic}
                    onTopic={openTopic}
                    isCurrent={activePhaseIdx === currentMi}
                  />
                )}
                {/* Add a whole milestone at the end of the roadmap. */}
                {milestones.length > 0 && (
                  <div className="mt-16">
                    {showAddMs ? (
                      <form onSubmit={addMilestone} className="card" style={{ marginTop: 0 }}>
                        <h2>Add a milestone</h2>
                        <div className="field"><label>Milestone heading</label>
                          <input value={newMs.title} onChange={(e) => setNewMs({ ...newMs, title: e.target.value })} placeholder="e.g. React in depth" required />
                        </div>
                        <div className="field"><label>Description</label>
                          <textarea value={newMs.description} onChange={(e) => setNewMs({ ...newMs, description: e.target.value })} />
                        </div>
                        <div className="field"><label>Duration (days)</label>
                          <input type="number" min={1} max={365} value={newMs.duration_days} onChange={(e) => setNewMs({ ...newMs, duration_days: e.target.value })} />
                        </div>
                        <div style={{ display: 'flex', gap: 10 }}>
                          <button className="btn btn-sm" type="submit" disabled={busy}>Add milestone</button>
                          <button className="btn btn-ghost btn-sm" type="button" onClick={() => setShowAddMs(false)}>Cancel</button>
                        </div>
                        <p className="sub mt-16">Saving creates a new version — the old one is kept.</p>
                      </form>
                    ) : (
                      <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setShowAddMs(true)}>+ Add milestone</button>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="card sources" style={{ marginTop: 20 }}>
            <h2>📚 Sources for this roadmap</h2>
            {sources.length === 0 ? (
              <p className="empty">No sources listed for this roadmap.</p>
            ) : (
              <div className="rm-sources-grid">
                {sources.map((s, i) => {
                  const entry = typeof s === 'string'
                    ? { kind: s, url: '', status: '', detail: '' }
                    : s;
                  return (
                    <div key={i} className="rm-source-item">
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, marginBottom: 4 }}>
                        <b style={{ color: 'var(--text)' }}>{entry.kind || 'Source'}</b>
                        {entry.status && (
                          <span className={`pill ${entry.status === 'used' ? 'pill-g' : entry.status === 'failed' ? 'pill-a' : 'pill-b'}`}>
                            {entry.status}
                          </span>
                        )}
                      </div>
                      {entry.detail && <div style={{ color: 'var(--muted)', fontSize: 12.5 }}>{entry.detail}</div>}
                      {entry.url && (
                        <div style={{ marginTop: 4 }}>
                          <a href={entry.url} target="_blank" rel="noreferrer">{entry.url} ↗</a>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}

      {/* Docked topic side panel (replaces the old centred Details
          modal): topic video/docs/sub-topics + AI Tutor, or the
          milestone's researched topic list. */}
      {panel && (
        <TopicPanel
          panel={panel}
          goal={shown?.goal}
          roadmapId={shown?.id}
          onClose={() => setPanel(null)}
          onStatusChange={setTopicStatus}
          onOpenTopic={openDetailTopic}
          onOpenSubtopic={(s, i) => {
            if (!panel || panel.kind !== 'topic' || panel.ii == null || !panel.item) return;
            openSubtopic(panel.milestone, panel.mi, panel.item, panel.ii, i, panel.day);
          }}
        />
      )}
      {explainDrawer && (
        <TopicExplainDrawer
          drawer={explainDrawer}
          roadmapId={shown?.id}
          milestoneIndex={explainDrawer.milestoneIndex || 0}
          onMasteryUpdated={(summary) => summary && setMastery(summary)}
          onClose={() => setExplainDrawer(null)}
        />
      )}
    </section>
  );
}
