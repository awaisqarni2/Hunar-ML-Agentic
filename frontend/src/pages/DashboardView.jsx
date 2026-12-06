// Dashboard view: real numbers only.
// GET /api/v1/progress/ + today's tasks (GET /tasks/?from=today&to=today)
// + the active roadmap + the latest report (GET /reports/).
// A new user sees zeros and blank states — never demo stats.
// The "Your Progress" section at the bottom IS the old Skills &
// Progress page (Nov 2026 cleanup): same GET /progress/ data, same
// div bar charts and milestone bars, same wording — one fewer page.
// The four stat cards at the top already show its other numbers
// (roadmap %, streak, avg score; the 7-day rate is under "Next
// milestone"), so only the charts, the summary and the weak-area
// card moved here.

import React, { useEffect, useRef, useState } from 'react';
import { api, apiError, asList, todayStr } from '../api.js';

// How the Dashboard polls a report request: check the detail
// endpoint this many times, this far apart, while it is not done.
// (Generation runs inside the POST for now, so it is usually done
// on the first reply — polling is only a safety net.)
const POLL_TRIES = 5;
const POLL_DELAY_MS = 2000;

export default function DashboardView({
  onSwitchTab,
  onSendQuickPrompt,
  userProfile,
  availableModels = [],
  modelsLoading = false,
  selectedModel = 'auto',
  onSelectModel,
  thinkingLevel = 'medium',
  onSelectThinkingLevel,
  onFetchModels,
}) {
  const [progress, setProgress] = useState(null);
  const [tasks, setTasks] = useState([]);
  const [roadmap, setRoadmap] = useState(null);
  const [mastery, setMastery] = useState(null);
  const [modelStatus, setModelStatus] = useState(null);
  const [latestReport, setLatestReport] = useState(null);
  const [forecast, setForecast] = useState(null);
  const [simMinutes, setSimMinutes] = useState(60);
  const [simForecast, setSimForecast] = useState(null);
  const [replanBusy, setReplanBusy] = useState(false);
  const [replanMsg, setReplanMsg] = useState('');
  const [loading, setLoading] = useState(true);
  // On-demand report queue: the request the user asked for, its
  // status (queued → processing → done / failed), and any error.
  const [reportRequest, setReportRequest] = useState(null);
  const [requestingReport, setRequestingReport] = useState(false);
  const [reportError, setReportError] = useState('');
  // Stops polling if the user leaves the Dashboard mid-poll.
  const stillHere = useRef(true);
  useEffect(() => () => { stillHere.current = false; }, []);

  useEffect(() => {
    async function load() {
      try {
        const [p, t, r, reps, fc, ms] = await Promise.all([
          api.get('/progress/').catch(() => null),
          api.get(`/tasks/?from=${todayStr()}&to=${todayStr()}`).catch(() => null),
          api.get('/roadmaps/active/').catch(() => null),
          api.get('/reports/').catch(() => null),
          api.get('/tracker/forecast/').catch(() => null),
          api.get('/system/model-status/').catch(() => null),
        ]);
        if (p?.data) setProgress(p.data);
        if (t?.data) setTasks(asList(t.data));
        if (r?.data) {
          setRoadmap(r.data);
          if (r.data.id) {
            api.get(`/roadmaps/${r.data.id}/mastery/`)
              .then((mr) => mr?.data && setMastery(mr.data))
              .catch(() => null);
          }
        }
        if (ms?.data) setModelStatus(ms.data);
        if (fc?.data) {
          setForecast(fc.data);
          setSimMinutes(Math.round(fc.data.planned_daily_minutes || fc.data.current_pace || 60));
        }
        const list = reps?.data ? asList(reps.data) : [];
        if (list.length) setLatestReport(list[0]);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  // Ask for today's report: POST /reports/request/. One request
  // per user per day — asking twice returns the same entry, and a
  // failed entry can be retried with the same call.
  async function requestReport() {
    setRequestingReport(true); setReportError('');
    try {
      const r = await api.post('/reports/request/', {});
      handleReportEntry(r.data);
    } catch (e) {
      setReportError(apiError(e));
      setRequestingReport(false);
    }
  }

  // Take a queue entry from POST /reports/request/ or from polling:
  // done + a report attached -> show it in the existing display;
  // failed -> plain error with a retry button; still queued or
  // processing -> poll the detail endpoint a few times.
  function handleReportEntry(entry) {
    setReportRequest(entry);
    if (entry?.status === 'done' && entry.report) {
      setLatestReport(entry.report);
      setRequestingReport(false);
    } else if (entry?.status === 'failed') {
      setReportError('Report generation failed. Try again.');
      setRequestingReport(false);
    } else if (entry?.id) {
      pollReport(entry.id, 0);
    } else {
      setRequestingReport(false);
    }
  }

  // Poll GET /reports/queue/<id>/ until the request is done or
  // failed, or we run out of tries (then say so plainly).
  async function pollReport(requestId, tries) {
    if (tries >= POLL_TRIES) {
      setReportError('The report is taking a while. Try again in a moment.');
      setRequestingReport(false);
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_DELAY_MS));
    if (!stillHere.current) return;
    try {
      const r = await api.get(`/reports/queue/${requestId}/`);
      handleReportEntry(r.data);
    } catch (e) {
      setReportError(apiError(e));
      setRequestingReport(false);
    }
  }

  // Pace slider simulation: preview finish date at N min/day without saving
  async function handlePaceSlide(val) {
    const mins = Number(val) || 60;
    setSimMinutes(mins);
    setReplanMsg('');
    try {
      const { data } = await api.get(`/tracker/forecast/?daily_minutes=${mins}`);
      setSimForecast(data || null);
    } catch {
      // ignore transient slider error
    }
  }

  async function handleConfirmedReplan() {
    if (!window.confirm(`Re-plan remaining tasks at ${simMinutes} min/day? This updates day assignments only (no new research).`)) return;
    setReplanBusy(true);
    setReplanMsg('');
    try {
      const { data } = await api.post('/tracker/replan/', {
        confirmed: true,
        daily_minutes: simMinutes,
      });
      if (data?.forecast) {
        setForecast(data.forecast);
        setSimForecast(null);
      }
      setReplanMsg(`Re-planned ${data?.reassigned_count ?? 0} remaining task(s) at ${simMinutes} min/day.`);
    } catch (e) {
      setReplanMsg(apiError(e));
    } finally {
      setReplanBusy(false);
    }
  }

  const shownForecast = simForecast || forecast;

  const done = tasks.filter((t) => t.status === 'Done').length;
  const totalMinutes = tasks.reduce((s, t) => s + (t.minutes || 0), 0);
  const pct = progress?.roadmap_percent ?? 0;
  const streak = progress?.streak ?? 0;
  const avgScore = progress?.avg_score;
  const rate7 = progress?.completion_rate_7d;
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  const name = userProfile?.name || '';
  const nextTask = tasks.find((t) => t.status !== 'Done');
  const milestones = roadmap?.milestones || roadmap?.milestone_set || [];
  const nextMs = milestones.find((m) => (m.items || []).some((i) => !i.done && i.status !== 'Done' && !i.completed));

  // Roadmap position in DAYS: prefer total_days/current_day,
  // fall back to weeks (1 week = 7 days) for older data.
  // No day number until the roadmap actually says which day it
  // is — "Day ? of 84" is a placeholder, not a real position.
  const totalDays = roadmap?.total_days ?? (roadmap?.total_weeks ? roadmap.total_weeks * 7 : null);
  const currentDay = roadmap?.current_day ?? (roadmap?.current_week ? (roadmap.current_week - 1) * 7 + 1 : null);
  const dayLabel = totalDays && currentDay ? `Day ${currentDay} of ${totalDays}` : null;

  // Progress charts (moved here from the old Progress page): the
  // same GET /progress/ reply the stat cards above already use.
  const perDay = progress?.per_day || [];
  const perMilestone = progress?.per_milestone || [];
  const weekRate = progress?.completion_rate_7d ?? null;

  return (
    <section
      id="view-dashboard"
      className="tab-view flex-1 max-w-6xl w-full mx-auto px-4 md:px-8 py-8 space-y-6"
    >
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div>
          <h2 className="text-2xl font-bold text-white">{greeting}{name ? `, ${name}` : ''}</h2>
          <p className="text-sm text-slate-400 mt-1">
            {new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })}
            {dayLabel ? ` • ${dayLabel} of your ${roadmap?.title || 'roadmap'}` : ''}
          </p>
        </div>
        {modelStatus && (
          <div
            className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-semibold border ${
              modelStatus.reachable
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                : 'bg-amber-500/10 border-amber-500/30 text-amber-300'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${modelStatus.reachable ? 'bg-emerald-400' : 'bg-amber-400'}`}
              aria-hidden="true"
            />
            <span>
              {modelStatus.reachable
                ? (modelStatus.mode === 'kaggle_tunnel'
                  ? 'Hunar-Qwen2.5-3B (Kaggle GPU)'
                  : modelStatus.mode === 'local_ollama'
                    ? 'Hunar-Qwen2.5-3B (Offline Ollama)'
                    : modelStatus.active_engine)
                : 'Local HunarML + Hybrid RAG'}
              {modelStatus.reachable && modelStatus.latency_ms != null ? ` • ${modelStatus.latency_ms}ms` : ''}
            </span>
          </div>
        )}
      </div>

      {loading && <p className="text-sm text-slate-400">Loading your dashboard…</p>}

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 flex items-center gap-4">
          <div className="w-12 h-12 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
            <i data-lucide="zap" className="w-6 h-6"></i>
          </div>
          <div>
            <div className="text-2xl font-bold text-white">{pct}%</div>
            <div className="text-xs text-slate-400">Roadmap Done</div>
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 flex items-center gap-4">
          <div className="w-12 h-12 rounded-xl bg-indigo-500/10 border border-indigo-500/30 flex items-center justify-center text-indigo-400">
            <i data-lucide="flame" className="w-6 h-6"></i>
          </div>
          <div>
            <div className="text-2xl font-bold text-white">{streak} {streak === 1 ? 'Day' : 'Days'}</div>
            <div className="text-xs text-slate-400">Active Streak</div>
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 flex items-center gap-4">
          <div className="w-12 h-12 rounded-xl bg-teal-500/10 border border-teal-500/30 flex items-center justify-center text-teal-400">
            <i data-lucide="code" className="w-6 h-6"></i>
          </div>
          <div>
            <div className="text-2xl font-bold text-white">{done} / {tasks.length}</div>
            <div className="text-xs text-slate-400">Tasks Done Today</div>
          </div>
        </div>

        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 flex items-center gap-4">
          <div className="w-12 h-12 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-400">
            <i data-lucide="award" className="w-6 h-6"></i>
          </div>
          <div>
            <div className="text-2xl font-bold text-white">{avgScore ?? '—'}{avgScore != null ? ' / 100' : ''}</div>
            <div className="text-xs text-slate-400">Avg Verification Score</div>
          </div>
        </div>
      </div>

      {/* Available AI Models & Thinking Level Card */}
      <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 space-y-4">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div>
            <h3 className="text-base font-bold text-white">AI Models &amp; Reasoning</h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Fetch live available models and save them locally so you can pick the right model and thinking level directly in Chat.
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            {onSelectThinkingLevel && (
              <div className="inline-flex items-center rounded-xl bg-slate-950/70 border border-slate-800 p-0.5 text-[11px]">
                {['lite', 'medium', 'high'].map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    onClick={() => onSelectThinkingLevel(lvl)}
                    className={`px-2.5 py-1 rounded-lg font-semibold capitalize transition cursor-pointer ${
                      thinkingLevel === lvl
                        ? 'bg-emerald-500 text-slate-950'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    {lvl}
                  </button>
                ))}
              </div>
            )}
            <button
              type="button"
              disabled={modelsLoading}
              onClick={() => onFetchModels?.()}
              className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer disabled:opacity-50"
            >
              {modelsLoading ? 'Fetching Models…' : '↻ Fetch Available Models'}
            </button>
          </div>
        </div>

        {availableModels.length === 0 ? (
          <p className="text-xs text-slate-400">
            No models cached yet. Click <b className="text-slate-200">Fetch Available Models</b> to load active models and see what each one is best for.
          </p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            <button
              type="button"
              onClick={() => onSelectModel?.('auto')}
              className={`p-3.5 rounded-2xl text-left border transition cursor-pointer ${
                selectedModel === 'auto'
                  ? 'bg-emerald-500/10 border-emerald-500/50'
                  : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <b className="text-sm text-white">Auto</b>
                <span className="text-[10.5px] font-semibold px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">
                  {selectedModel === 'auto' ? 'Active' : 'Adaptive'}
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-1">
                Adapts automatically to your question and selected thinking level.
              </p>
            </button>
            {availableModels.map((m) => {
              const isSelected = selectedModel === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => onSelectModel?.(m.id)}
                  className={`p-3.5 rounded-2xl text-left border transition cursor-pointer ${
                    isSelected
                      ? 'bg-emerald-500/10 border-emerald-500/50'
                      : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <b className="text-sm text-white truncate">{m.name}</b>
                    <span
                      className={`text-[10.5px] font-semibold px-2 py-0.5 rounded-full shrink-0 ${
                        isSelected
                          ? 'bg-emerald-500/20 text-emerald-300'
                          : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {isSelected ? 'Active' : (m.category || 'Model')}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1 leading-snug">
                    {m.description}
                  </p>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Goal-Completion Forecast Card (dynamic working-day pace forecast + slider + confirmed replan) */}
      {shownForecast && shownForecast.has_roadmap && (
        <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 space-y-4">
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div>
              <h3 className="text-base font-bold text-white">📈 Goal-Completion Forecast</h3>
              <p className="text-sm text-slate-300 mt-1">
                You have <b className="text-white">{shownForecast.days_remaining_planned} days</b> left on plan.
                At your current pace ({shownForecast.current_pace} min/day), you&apos;ll finish in{' '}
                <b className="text-emerald-400">{shownForecast.days_remaining_projected} working days</b>{' '}
                (<span className="text-slate-200">{shownForecast.projected_finish_date}</span>).
              </p>
            </div>
            <span
              className={`px-3 py-1 rounded-full text-xs font-bold border ${
                shownForecast.status === 'ahead'
                  ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                  : shownForecast.status === 'behind'
                    ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
                    : 'bg-sky-500/15 border-sky-500/40 text-sky-300'
              }`}
            >
              {shownForecast.delta_days < 0
                ? `${Math.abs(shownForecast.delta_days)} day(s) ahead`
                : shownForecast.delta_days > 0
                  ? `${shownForecast.delta_days} day(s) behind`
                  : 'On track'}
            </span>
          </div>

          <p className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 rounded-xl px-3 py-2">
            💡 {shownForecast.pace_advice}
          </p>

          {shownForecast.confidence_band && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div className="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-slate-400 block">Best case (+25% pace)</span>
                <b className="text-emerald-400">{shownForecast.confidence_band.best?.days} days</b>
                <span className="text-slate-500 block">{shownForecast.confidence_band.best?.finish_date}</span>
              </div>
              <div className="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-slate-400 block">Likely pace</span>
                <b className="text-white">{shownForecast.confidence_band.likely?.days} days</b>
                <span className="text-slate-500 block">{shownForecast.confidence_band.likely?.finish_date}</span>
              </div>
              <div className="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
                <span className="text-slate-400 block">Conservative (-25% pace)</span>
                <b className="text-amber-300">{shownForecast.confidence_band.worst?.days} days</b>
                <span className="text-slate-500 block">{shownForecast.confidence_band.worst?.finish_date}</span>
              </div>
            </div>
          )}

          <div className="pt-2 border-t border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <label className="text-xs text-slate-300 flex-1 space-y-1">
              <span>What if I study <b className="text-white">{simMinutes} min/day</b>?</span>
              <input
                type="range"
                min={60}
                max={1080}
                step={15}
                value={simMinutes}
                onChange={(e) => handlePaceSlide(e.target.value)}
                className="w-full accent-emerald-500"
              />
            </label>
            {(shownForecast.needs_replan || simForecast) && (
              <button
                type="button"
                disabled={replanBusy}
                onClick={handleConfirmedReplan}
                className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer disabled:opacity-50"
              >
                {replanBusy ? 'Re-planning…' : `Re-plan at ${simMinutes} min/day`}
              </button>
            )}
          </div>
          {replanMsg && <p className="text-xs text-emerald-300">{replanMsg}</p>}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="md:col-span-2 p-6 rounded-3xl bg-slate-900/80 border border-slate-800 space-y-4">
          <h3 className="text-base font-bold text-white flex items-center gap-2">
            <i data-lucide="bar-chart-2" className="w-5 h-5 text-emerald-400"></i>
            Today&apos;s tasks
          </h3>
          {/* The empty state only shows once the data has loaded —
              before that, tasks is just the empty initial list and
              this would flash "No tasks" on every visit. */}
          {!loading && tasks.length === 0 && (
            <p className="text-sm text-slate-400">
              No tasks for today yet.
              {' '}
              <button type="button" className="text-emerald-400 hover:underline" onClick={() => onSwitchTab('roadmap')}>
                Build a roadmap
              </button>
              {' '}or ask in chat.
            </p>
          )}
          {tasks.map((t) => {
            const isDone = t.status === 'Done';
            return (
              <div key={t.id} className="flex items-center gap-3 p-3 rounded-2xl bg-slate-950/60 border border-slate-800">
                <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold shrink-0 ${isDone ? 'bg-emerald-500/20 text-emerald-400' : 'bg-slate-800 text-slate-300'}`}>
                  {isDone ? '✓' : '→'}
                </div>
                <div className="flex-1 min-w-0">
                  <b className={`text-sm block truncate ${isDone ? 'line-through text-slate-500' : 'text-slate-100'}`}>{t.title}</b>
                  <small className="text-xs text-slate-500">{t.minutes || ''} min</small>
                </div>
                <em className={`text-xs font-bold not-italic ${isDone ? 'text-emerald-400' : 'text-sky-400'}`}>
                  {isDone ? 'Done' : 'Next'}
                </em>
              </div>
            );
          })}
          {tasks.length > 0 && (
            <p className="text-xs text-slate-500">
              {done} done • {tasks.length - done} to go • {Math.floor(totalMinutes / 60)} hrs planned
            </p>
          )}
        </div>

        <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 space-y-4 flex flex-col justify-between">
          <div>
            <h3 className="text-base font-bold text-white mb-2">Next milestone</h3>
            {/* While loading there is no next step yet — show that
                plainly instead of flashing "No roadmap yet". */}
            <p className="text-sm font-bold text-emerald-400">{loading ? 'Loading…' : (nextMs?.title || nextTask?.title || 'No roadmap yet')}</p>
            <p className="text-xs text-slate-400 leading-relaxed mt-1">
              {loading ? '' : (nextMs?.description || nextTask?.description || 'Build a roadmap and your next step will show here.')}
            </p>
          </div>
          <div>
            <div className="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
              <div className="bg-emerald-400 h-full rounded-full" style={{ width: `${pct}%` }}></div>
            </div>
            <p className="text-xs text-slate-400 mt-2">
              <b className="text-slate-200">{pct}% complete</b>
              {rate7 != null ? ` • 7-day rate ${rate7}%` : ''}
            </p>
          </div>
          <button
            type="button"
            onClick={() => onSwitchTab('today')}
            className="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition cursor-pointer"
          >
            Continue →
          </button>
        </div>
      </div>

      {/* Latest daily report (real): assigned / completed / summary. */}
      <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 space-y-3">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <h3 className="text-base font-bold text-white">Latest daily report</h3>
          {/* On-demand report: one request per day (a repeat returns
              the same entry). Status shows plainly while it runs. */}
          <button
            type="button"
            onClick={requestReport}
            disabled={requestingReport}
            className="px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer disabled:opacity-50"
          >
            {requestingReport ? 'Requesting…' : 'Request report'}
          </button>
        </div>
        {/* Queue status, shown plainly while the request runs. */}
        {requestingReport && reportRequest && (
          <p className="text-xs text-slate-400">
            Report status: {reportRequest.status === 'processing' ? 'Generating…' : 'Queued…'}
          </p>
        )}
        {reportError && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
            {reportError}
            {' '}
            <button type="button" onClick={requestReport} className="underline font-semibold text-rose-200">
              Retry
            </button>
          </div>
        )}
        {!loading && !latestReport && (
          <p className="text-sm text-slate-400">
            No reports yet. Request one from the Dashboard, or ask Hunar in chat to generate one.
          </p>
        )}
        {latestReport && (
          <>
            <p className="text-xs text-slate-400">
              {latestReport.report_date || latestReport.date || ''} • {latestReport.completed ?? '?'} of {latestReport.assigned ?? '?'} tasks done
              {latestReport.streak != null ? ` • Streak ${latestReport.streak} days` : ''}
            </p>
            <p className="text-sm text-slate-300 leading-relaxed">{latestReport.summary || 'No summary for this day yet.'}</p>
            {latestReport.tip && (
              <p className="text-xs text-emerald-300">💡 Tip for tomorrow: {latestReport.tip}</p>
            )}
          </>
        )}
        <button
          type="button"
          onClick={() => { onSwitchTab('chat'); onSendQuickPrompt('Generate my daily report'); }}
          className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-emerald-400 transition cursor-pointer"
        >
          Ask Hunar for today&apos;s report
        </button>
      </div>

      {/* Skill Mastery & Weak Concepts (Completion % != Skill Mastery) */}
      {mastery && (
        <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 space-y-4">
          <div className="flex items-start justify-between gap-4 flex-wrap">
            <div>
              <h3 className="text-base font-bold text-white">Skill Mastery &amp; Diagnostic Verification</h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Effort Completion tracks finished activities, while Skill Mastery comes from graded topic quizzes (≥70% pass bar).
              </p>
            </div>
            <div className="flex items-center gap-4">
              <div className="text-right">
                <div className="text-[11px] uppercase tracking-wider text-slate-400">Completion</div>
                <div className="text-lg font-bold text-slate-100">{mastery.completion_percent ?? 0}%</div>
              </div>
              <div className="text-right">
                <div className="text-[11px] uppercase tracking-wider text-slate-400">Skill Mastery</div>
                <div className="text-lg font-bold text-emerald-400">{mastery.skill_mastery_percent ?? 0}%</div>
              </div>
            </div>
          </div>

          {Array.isArray(mastery.skills) && mastery.skills.length > 0 && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {mastery.skills.map((sk) => {
                const st = sk.status || 'not_started';
                const badgeCls =
                  st === 'mastered'
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                    : st === 'needs_review'
                      ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                      : st === 'learning'
                        ? 'bg-blue-500/15 text-blue-300 border-blue-500/30'
                        : 'bg-slate-800 text-slate-400 border-slate-700';
                return (
                  <div key={sk.skill_key} className="p-4 rounded-2xl bg-slate-950/60 border border-slate-800 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <b className="text-sm text-white truncate">{sk.skill_name}</b>
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badgeCls}`}>
                        {st.replace('_', ' ')}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-xs text-slate-400">
                      <span>Mastery: <b className="text-slate-200">{sk.mastery_score ?? 0}%</b></span>
                      <span>Effort: <b className="text-slate-200">{sk.completion_score ?? 0}%</b></span>
                    </div>
                    {Array.isArray(sk.weak_concepts) && sk.weak_concepts.length > 0 && (
                      <div className="flex flex-wrap gap-1 pt-1">
                        {sk.weak_concepts.map((wc, wi) => (
                          <span
                            key={wi}
                            className="px-2 py-0.5 rounded-md bg-amber-500/10 border border-amber-500/25 text-[11px] text-amber-300"
                          >
                            ⚠ {wc}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Your Progress — the old Skills & Progress page, moved here
          (Nov 2026 cleanup). Same data, same div bar charts, same
          wording. Green = done, blue = still to do. */}
      <div className="space-y-6">
        <div>
          <h3 className="text-base font-bold text-white">Your Progress</h3>
          <p className="text-sm text-slate-400 mt-1">
            {dayLabel}{progress?.roadmap_title ? ` • ${progress.roadmap_title}` : roadmap?.title ? ` • ${roadmap.title}` : ''}
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800">
              <h3 className="text-base font-bold text-white">Daily completion — this week</h3>
              <p className="text-xs text-slate-500 mt-1 mb-4">Green = done tasks, blue = tasks still to do.</p>
              {perDay.length === 0 && <p className="text-sm text-slate-400">{loading ? 'Loading…' : 'No daily data yet — complete a task and it will show here.'}</p>}
              <div className="flex items-end gap-3 h-32">
                {perDay.map((d, i) => {
                  const rate = d.rate ?? d.completion_rate ?? 0;
                  const done = rate >= 100;
                  const label = d.label || (d.date ? new Date(d.date).toLocaleDateString('en-GB', { weekday: 'short' }) : '');
                  return (
                    <div key={d.date || i} className="flex-1 flex flex-col items-center gap-1 h-full justify-end">
                      <b className="text-[11px] text-slate-300">{rate > 0 ? `${rate}%` : '—'}</b>
                      <div
                        className="w-full max-w-8 rounded-t-lg"
                        style={{ height: `${Math.max(rate * 0.9, 6)}px`, background: rate > 0 ? (done ? '#10B981' : '#3B82F6') : '#334155' }}
                      />
                      <span className="text-[11px] text-slate-500">{label}</span>
                    </div>
                  );
                })}
              </div>
            </div>
            <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800 mt-6">
              <h3 className="text-base font-bold text-white">What this means</h3>
              <p className="text-sm leading-relaxed text-slate-300 mt-2">
                {weekRate !== null
                  ? `You are at ${weekRate}% this week. ${weekRate >= 50 ? 'You are on track — keep finishing today’s tasks.' : 'You are behind this week. Hunar can shorten your roadmap if you miss 3 days in a row.'}`
                  : 'Complete some tasks and Hunar will summarise your progress here.'}
              </p>
            </div>
          </div>
          <div>
            <div className="p-6 rounded-3xl bg-slate-900/80 border border-slate-800">
              <h3 className="text-base font-bold text-white">Progress by milestone</h3>
              <p className="text-xs text-slate-500 mt-1 mb-4">Green = done, blue = remaining.</p>
              {perMilestone.length === 0 && <p className="text-sm text-slate-400">{loading ? 'Loading…' : 'No milestone data yet.'}</p>}
              {perMilestone.map((m, i) => (
                <div key={m.title || i} className="mb-4">
                  <div className="flex justify-between text-xs mb-1">
                    <b className="text-slate-200">{m.title}</b>
                    <span className="text-slate-400">{m.percent}%{m.percent === 100 ? ' ✓' : ''}</span>
                  </div>
                  <div className="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
                    <div className="h-full rounded-full" style={{ width: `${Math.max(m.percent, 2)}%`, background: m.percent === 100 ? '#16A34A' : '#3B82F6' }} />
                  </div>
                </div>
              ))}
            </div>
            {progress?.weak_area && (
              <div className="p-6 rounded-3xl bg-amber-500/10 border border-amber-500/30 mt-6">
                <h3 className="text-base font-bold text-amber-300">⚠ Weak area to fix</h3>
                <p className="text-sm text-slate-300 mt-2">
                  <b>{progress.weak_area.title || progress.weak_area.topic} — score {progress.weak_area.score} / 100.</b>
                  {' '}{progress.weak_area.advice || 'Your verification answers here were weaker than other topics. Try the extra practice and redo the exercises.'}
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
