// Today view: today's REAL tasks (GET /tasks/week/ — today's day
// from the 7-day week) and Done / Dismissed toggles that save to the
// backend (PATCH /tasks/<id>/). Task status is only Pending / Done /
// Dismissed. Carry-over creates a NEW Pending task for tomorrow and
// marks the old one Dismissed — it is never a status. No hardcoded
// tasks, dates or tips.
// NOTE: the "This week" 7-day strip and the "Your goal" card used to
// live on this page too — both were removed (Nov 2026 cleanup). The
// week endpoint is still fetched because today's tasks come from it.

import React, { useEffect, useRef, useState } from 'react';
import { api, apiError, asList, todayStr, addDaysStr } from '../api.js';
import CarryOverPopup from '../components/CarryOverPopup.jsx';

const STATUSES = ['Pending', 'Done', 'Dismissed'];

export default function TodayView({
  onSwitchTab,
  onSendQuickPrompt,
  userProfile,
  showToast,
  refreshKey,
}) {
  const [week, setWeek] = useState([]); // 7 days from GET /tasks/week/
  const [hasRoadmap, setHasRoadmap] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [okMsg, setOkMsg] = useState('');
  const [busyId, setBusyId] = useState(null);
  const [expandedId, setExpandedId] = useState(null);
  // Multi-day progression: starts on Today; when a day's tasks are all done,
  // user can advance to tomorrow -> next day -> and so on.
  const [activeDate, setActiveDate] = useState(todayStr());
  const [futureTasks, setFutureTasks] = useState(null); // null = use today's tasks from week
  const [loadingNextDay, setLoadingNextDay] = useState(false);
  const [completedDates, setCompletedDates] = useState([]);
  // Manual "Add task" form (title, date default activeDate, minutes).
  const [showAdd, setShowAdd] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newDate, setNewDate] = useState(todayStr());
  const [newMinutes, setNewMinutes] = useState(60);
  // Carry-over popup: pending tasks from the last 7 days
  // (GET /tasks/carryover/). Shown when Today opens if any exist.
  const [carryOverTasks, setCarryOverTasks] = useState([]);
  const [showCarryOver, setShowCarryOver] = useState(false);
  const [v2Today, setV2Today] = useState(null);
  const carryOverCheckedRef = useRef(false);

  const today = todayStr();
  const tomorrow = addDaysStr(today, 1);

  function load(quiet) {
    if (!quiet) setLoading(true);
    api.get('/tracker/today/')
      .then((res) => { if (res?.data) setV2Today(res.data); })
      .catch(() => {});
    api.get('/tasks/week/')
      .then((r) => {
        const rmExists = r.data?.has_roadmap !== false;
        setHasRoadmap(rmExists);
        if (!rmExists) {
          setWeek([]);
          setFutureTasks(null);
          setActiveDate(today);
          setShowAdd(false);
          setCarryOverTasks([]);
          setShowCarryOver(false);
        } else {
          setWeek(asList(r.data?.days));
          if (!carryOverCheckedRef.current) {
            carryOverCheckedRef.current = true;
            api.get('/tasks/carryover/')
              .then((cr) => {
                const list = asList(cr.data);
                if (list.length) {
                  setCarryOverTasks(list);
                  setShowCarryOver(true);
                }
              })
              .catch(() => { /* No candidates (or backend down): just no popup. */ });
          }
          if (activeDate !== today) {
            api.get(`/tasks/?from=${activeDate}&to=${activeDate}`)
              .then((fr) => setFutureTasks(asList(fr.data).filter((t) => t.status !== 'Dismissed')))
              .catch(() => {});
          }
        }
        setError('');
      })
      .catch((e) => setError(apiError(e)))
      .finally(() => { if (!quiet) setLoading(false); });
  }
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A chat command may have changed tasks (the shell bumps
  // refreshKey after every successful chat reply). Re-fetch quietly.
  useEffect(() => {
    if (refreshKey) load(true);
  }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Tasks for the currently shown day (empty if the user has no active roadmap)
  const todayDay = week.find((d) => d.is_today) || week.find((d) => d.date === today);
  const isViewingToday = activeDate === today;
  const isViewingTomorrow = activeDate === tomorrow;
  const todaysTasks = !hasRoadmap
    ? []
    : (isViewingToday
      ? (todayDay?.tasks || [])
      : (futureTasks ?? (week.find((d) => d.date === activeDate)?.tasks || [])));
  const doneToday = todaysTasks.filter((t) => t.status === 'Done').length;
  const allCurrentDayDone = todaysTasks.length > 0 && doneToday === todaysTasks.length;
  const totalMinutes = todaysTasks.reduce((s, t) => s + (t.minutes || 0), 0);

  function formatDayTitle(isoStr) {
    const dt = new Date(`${isoStr}T12:00:00`);
    return dt.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  }
  const activeDayFullLabel = formatDayTitle(activeDate);
  const activeHeading = isViewingToday
    ? "Today's Plan"
    : isViewingTomorrow
      ? "Tomorrow's Plan"
      : `${new Date(`${activeDate}T12:00:00`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })} Plan`;
  const activeSectionTitle = isViewingToday
    ? "Today's tasks"
    : isViewingTomorrow
      ? "Tomorrow's tasks"
      : `${new Date(`${activeDate}T12:00:00`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })} tasks`;
  const nextDayButtonLabel = isViewingToday
    ? "Show tomorrow's tasks →"
    : "Show next day's tasks →";

  // Advance to tomorrow / next scheduled day once the current day's tasks are all Done
  async function showNextDayTasks() {
    setLoadingNextDay(true);
    setError('');
    setOkMsg('');
    try {
      if (allCurrentDayDone && !completedDates.includes(activeDate)) {
        setCompletedDates((prev) => [...prev, activeDate]);
      }
      const { data } = await api.get(`/tasks/next-day/?after=${encodeURIComponent(activeDate)}`);
      const nextDate = data?.date || addDaysStr(activeDate, 1);
      const nextTasks = asList(data?.tasks);
      setActiveDate(nextDate);
      setFutureTasks(nextTasks);
      setNewDate(nextDate);
      setExpandedId(null);
      const label = nextDate === tomorrow
        ? 'Tomorrow'
        : new Date(`${nextDate}T12:00:00`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
      setOkMsg(`Day marked done! Now showing ${label}'s tasks.`);
    } catch (e) {
      setError(apiError(e));
    } finally {
      setLoadingNextDay(false);
    }
  }

  function backToToday() {
    setActiveDate(today);
    setFutureTasks(null);
    setNewDate(today);
    setExpandedId(null);
  }

  // Change one task's status on the backend, then update the strip.
  async function setStatus(task, status) {
    setBusyId(task.id); setError(''); setOkMsg('');
    try {
      await api.patch(`/tasks/${task.id}/`, { status });
      const patch = (t) => (t.id === task.id ? { ...t, status } : t);
      setWeek((days) => days.map((d) => ({ ...d, tasks: (d.tasks || []).map(patch) })));
      if (!isViewingToday) {
        setFutureTasks((prev) => (Array.isArray(prev) ? prev.map(patch) : prev));
      }
      setOkMsg(`"${task.title}" is now ${status}.`);
    } catch (e) { setError(apiError(e)); } finally { setBusyId(null); }
  }

  // Add a task by hand: title, date (today by default), minutes.
  async function addTask(e) {
    e.preventDefault();
    if (!newTitle.trim()) return;
    setBusyId('new'); setError(''); setOkMsg('');
    try {
      await api.post('/tasks/', {
        title: newTitle.trim(), date: newDate, minutes: Number(newMinutes) || 60,
      });
      setOkMsg(`Task added for ${newDate}.`);
      setNewTitle(''); setNewDate(today); setNewMinutes(60); setShowAdd(false);
      load();
    } catch (err) { setError(apiError(err)); } finally { setBusyId(null); }
  }

  // Delete a task — always asks first.
  async function deleteTask(task) {
    if (!window.confirm(`Delete this task?\n\n"${task.title}" (${task.date || ''})`)) return;
    setBusyId(task.id); setError(''); setOkMsg('');
    try {
      await api.delete(`/tasks/${task.id}/`);
      setOkMsg('Task deleted.');
      setWeek((days) => days.map((d) => ({ ...d, tasks: (d.tasks || []).filter((t) => t.id !== task.id) })));
      if (!isViewingToday) {
        setFutureTasks((prev) => (Array.isArray(prev) ? prev.filter((t) => t.id !== task.id) : prev));
      }
    } catch (err) { setError(apiError(err)); } finally { setBusyId(null); }
  }

  // Carry over: create a NEW Pending task for tomorrow with the same
  // title/minutes, and mark the old one Dismissed. Carry-over is a
  // new task, never a status.
  async function carryOver(task) {
    const nextDate = addDaysStr(task.date || today, 1);
    setBusyId(task.id); setError(''); setOkMsg('');
    try {
      await api.post('/tasks/', {
        title: task.title, date: nextDate, minutes: task.minutes || 60,
      });
      await api.patch(`/tasks/${task.id}/`, { status: 'Dismissed' });
      setOkMsg(`Carried over to ${nextDate} as a new task.`);
      load();
    } catch (err) { setError(apiError(err)); } finally { setBusyId(null); }
  }

  // Answer one task in the carry-over popup: "carry_over" copies
  // it into today's tasks (old row marked Dismissed), "decline"
  // marks it Dismissed. Either way it leaves the popup list; when
  // the list empties the popup closes. After a carry-over, today's
  // task list is re-fetched (same quiet reload the page uses when
  // chat changes tasks).
  async function answerCarryOver(task, action) {
    setBusyId(task.id); setError('');
    try {
      if (action === 'complete') {
        await api.post(`/tracker/tasks/${task.id}/complete/`, { method: 'Calendar' });
      } else {
        await api.post(`/tasks/${task.id}/carryover/`, { action });
      }
      const rest = carryOverTasks.filter((t) => t.id !== task.id);
      setCarryOverTasks(rest);
      if (rest.length === 0) setShowCarryOver(false);
      if (action === 'complete') {
        setOkMsg(`"${task.title}" marked done — progress updated.`);
        load(true);
      } else if (action === 'carry_over') {
        setOkMsg(`"${task.title}" added to today's tasks.`);
        load(true);
      } else if (action === 'swap') {
        setOkMsg(`"${task.title}" moved to today (today's tasks shifted to next working day).`);
        load(true);
      }
    } catch (err) { setError(apiError(err)); } finally { setBusyId(null); }
  }

  function toggleExpand(id) {
    setExpandedId((prev) => (prev === id ? null : id));
  }

  return (
    <section id="view-today" className="tab-view flex-1 max-w-5xl w-full mx-auto px-4 md:px-8 py-8 space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-slate-900/60 p-6 rounded-3xl border border-slate-800">
        <div>
          <div className="flex items-center gap-2 text-emerald-400 text-xs font-semibold uppercase tracking-wider mb-1">
            <i data-lucide="calendar" className="w-4 h-4"></i> {activeDayFullLabel}
            {allCurrentDayDone && (
              <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[10.5px] font-bold">
                ✓ Day Done
              </span>
            )}
          </div>
          <h2 className="text-2xl font-bold text-white">{activeHeading}</h2>
          <p className="text-sm text-slate-400 mt-1">
            {userProfile?.role ? `Working towards: ${userProfile.role}` : 'Set your goal in chat or in Settings, then Hunar builds your plan.'}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <div id="today-tasks-counter" className="text-2xl font-bold text-emerald-400">
              {doneToday} / {todaysTasks.length}
            </div>
            <div className="text-[11px] text-slate-400">Tasks Completed</div>
          </div>
          <div className="w-12 h-12 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
            <i data-lucide="trophy" className="w-6 h-6"></i>
          </div>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">{error}</div>}
      {okMsg && <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs">{okMsg}</div>}

      {/* Pending tasks from recent days: one choice per task.
          "Not now" only hides the popup for this visit — the tasks
          stay pending and will show again next time Today opens. */}
      {showCarryOver && (
        <CarryOverPopup
          tasks={carryOverTasks}
          busyId={busyId}
          onAction={answerCarryOver}
          onNotNow={() => setShowCarryOver(false)}
        />
      )}

      {loading && <p className="text-sm text-slate-400">Loading your tasks…</p>}

      {/* Today's tasks take the full width now that the "This week"
          strip and the "Your goal" card are gone (Nov 2026 cleanup). */}
      <div className="space-y-3">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2 flex-wrap">
              <h3 className="text-sm font-bold text-slate-300 uppercase tracking-wider">{activeSectionTitle}</h3>
              {completedDates.length > 0 && (
                <span className="px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-[11px] font-semibold">
                  ✓ {completedDates.length} day{completedDates.length === 1 ? '' : 's'} done
                </span>
              )}
              {!isViewingToday && (
                <button
                  type="button"
                  onClick={backToToday}
                  className="text-xs font-semibold text-slate-400 hover:text-emerald-400 transition cursor-pointer"
                >
                  ← Back to Today
                </button>
              )}
            </div>
            {hasRoadmap && (
              <div className="flex items-center gap-2 flex-wrap">
                {allCurrentDayDone && (
                  <button
                    type="button"
                    disabled={loadingNextDay}
                    onClick={showNextDayTasks}
                    className="px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer disabled:opacity-50"
                  >
                    {loadingNextDay ? 'Loading next day…' : nextDayButtonLabel}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setNewDate(activeDate);
                    setShowAdd(!showAdd);
                  }}
                  className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-emerald-400 transition cursor-pointer"
                >
                  {showAdd ? 'Close' : '+ Add task'}
                </button>
              </div>
            )}
          </div>

          {showAdd && (
            <form onSubmit={addTask} className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Task title</label>
                <input
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g. Revise React hooks"
                  required
                  className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-400 mb-1">Date</label>
                  <input
                    type="date"
                    value={newDate}
                    onChange={(e) => setNewDate(e.target.value)}
                    className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-400 mb-1">Minutes</label>
                  <input
                    type="number"
                    min="5"
                    max="480"
                    value={newMinutes}
                    onChange={(e) => setNewMinutes(e.target.value)}
                    className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={busyId === 'new' || !newTitle.trim()}
                className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition cursor-pointer"
              >
                Add task
              </button>
            </form>
          )}

          {!loading && (!hasRoadmap || todaysTasks.length === 0) && (
            <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800">
              <p className="text-sm font-semibold text-slate-200">
                {!hasRoadmap ? 'No roadmap yet — no tasks for today.' : 'No tasks for today yet.'}
              </p>
              <p className="text-xs text-slate-400 mt-1">
                {!hasRoadmap
                  ? 'Create your personalised roadmap first, and Hunar will automatically plan your daily tasks here.'
                  : 'Build a roadmap or ask in Chat — e.g. “Make my roadmap to become a frontend developer in 84 days”.'}
              </p>
              <div className="flex gap-2 mt-3 flex-wrap">
                {!hasRoadmap ? (
                  <>
                    <button
                      type="button"
                      onClick={() => onSwitchTab('chat')}
                      className="px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer"
                    >
                      Create Roadmap in Chat →
                    </button>
                    <button
                      type="button"
                      onClick={() => onSwitchTab('roadmap')}
                      className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-slate-200 transition cursor-pointer"
                    >
                      Go to Roadmap
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => onSwitchTab('roadmap')}
                      className="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition cursor-pointer"
                    >
                      Go to Roadmap
                    </button>
                    <button
                      type="button"
                      onClick={() => { onSwitchTab('chat'); onSendQuickPrompt('What should I do today?'); }}
                      className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-slate-200 transition cursor-pointer"
                    >
                      Ask in Chat
                    </button>
                  </>
                )}
              </div>
            </div>
          )}

          {todaysTasks.map((t) => {
            const done = t.status === 'Done';
            const expanded = expandedId === t.id;
            return (
              <div key={t.id} className={`rounded-2xl bg-slate-900/80 border ${done ? 'border-emerald-500/30' : 'border-slate-800'} overflow-hidden transition-all duration-200`}>
                <div onClick={() => toggleExpand(t.id)} className="p-4 flex items-start gap-3 cursor-pointer hover:bg-slate-800/40 select-none">
                  <input
                    type="checkbox"
                    checked={done}
                    onChange={() => setStatus(t, done ? 'Pending' : 'Done')}
                    onClick={(e) => e.stopPropagation()}
                    disabled={busyId === t.id}
                    aria-label={`Mark "${t.title}" done`}
                    className="mt-1 w-4 h-4 rounded text-emerald-500 bg-slate-800 border-slate-700 focus:ring-emerald-400 cursor-pointer"
                  />
                  <div className="flex-1">
                    <div className="flex items-center justify-between">
                      <h4 className={`text-sm font-semibold text-slate-200 ${done ? 'line-through' : ''}`}>{t.title}</h4>
                      <i data-lucide="chevron-down" className={`w-4 h-4 text-slate-400 transition-transform duration-200 ${expanded ? 'rotate-180' : ''}`}></i>
                    </div>
                    <p className="text-xs text-slate-400 mt-0.5">
                      {t.milestone_title || ''}{t.description ? ` • ${t.description}` : ''}
                    </p>
                    <div className="flex items-center gap-2 mt-2">
                      <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 text-[11px] font-mono font-medium">{t.minutes || ''} mins</span>
                      <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${done ? 'bg-emerald-500/10 text-emerald-400' : t.status === 'Dismissed' ? 'bg-amber-500/10 text-amber-400' : 'bg-slate-800 text-slate-300'}`}>
                        {t.status || 'Pending'}
                      </span>
                    </div>
                  </div>
                </div>

                {expanded && (
                  <div className="border-t border-slate-800/80 bg-slate-950/60 p-4 space-y-3">
                    <div className="flex items-center gap-2 flex-wrap" onClick={(e) => e.stopPropagation()}>
                      <select
                        value={t.status || 'Pending'}
                        disabled={busyId === t.id}
                        onChange={(e) => setStatus(t, e.target.value)}
                        aria-label={`Status of ${t.title}`}
                        className="px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-xs font-semibold focus:outline-none focus:border-emerald-500"
                      >
                        {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                      {t.status === 'Pending' && (
                        <button
                          type="button"
                          disabled={busyId === t.id}
                          onClick={() => carryOver(t)}
                          className="px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-slate-200 transition cursor-pointer"
                        >
                          Carry over to tomorrow
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busyId === t.id}
                        onClick={() => deleteTask(t)}
                        className="px-3 py-2 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-rose-300 text-xs font-semibold transition cursor-pointer"
                      >
                        Delete
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={() => { onSwitchTab('chat'); onSendQuickPrompt(`Help me with this task: ${t.title}`); }}
                      className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-xs font-semibold text-slate-300 hover:text-white border border-slate-800 transition flex items-center gap-1.5 cursor-pointer"
                    >
                      <i data-lucide="message-square" className="w-3.5 h-3.5 text-emerald-400"></i> Ask Hunar about this task
                    </button>
                  </div>
                )}
              </div>
            );
          })}

          {v2Today && v2Today.forecast && (
            <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-1">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <strong className="text-sm text-slate-100">
                  Day {v2Today.plan_day} • {v2Today.roadmap_title || 'Active Plan'}
                </strong>
                <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 text-xs font-semibold">
                  {v2Today.forecast.completion_percent}% done • Streak {v2Today.forecast.streak}d
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Forecast remaining: Best {v2Today.forecast.confidence_band?.best?.days ?? '-'}d • Likely {v2Today.forecast.confidence_band?.likely?.days ?? '-'}d • Worst {v2Today.forecast.confidence_band?.worst?.days ?? '-'}d
                {Array.isArray(v2Today.carried_over_tasks) && v2Today.carried_over_tasks.length > 0 ? ` • ${v2Today.carried_over_tasks.length} carried over` : ''}
              </p>
            </div>
          )}

          {todaysTasks.length > 0 && (
            <p className="text-xs text-slate-500">
              Total planned: {Math.floor(totalMinutes / 60)} hr {totalMinutes % 60} min • {activeDate}
            </p>
          )}
      </div>
    </section>
  );
}
