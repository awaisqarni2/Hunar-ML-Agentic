// Home view: the page the Hunar logo opens (dark navy + emerald,
// matching the reference design the user picked).
// Real numbers only — the SAME three calls DashboardView makes:
// GET /progress/ (roadmap_percent, streak) + today's tasks
// (GET /tasks/?from=today&to=today) + the active roadmap
// (GET /roadmaps/active/). Every number on the page is mapped from
// those replies through homeData.js — there are no demo stats.
// A new user sees 0% and blank states, never invented numbers.
// Loading gates the WHOLE page: until all three fetches settle the
// page shows "Loading…" only, so it never flashes empty states
// first (the same bug class fixed earlier in DashboardView.jsx).

import React, { useEffect, useState } from 'react';
import { api, asList, todayStr } from '../api.js';
import {
  greetingForHour,
  firstName,
  userInitial,
  taskCounts,
  nextTask,
  nextMilestone,
  milestoneProgress,
  stepsRemaining,
  roadmapProgressPercent,
  milestoneDue,
} from '../homeData.js';

// The progress ring: an SVG circle whose emerald arc is the real
// roadmap percent. Radius 80 -> circumference ~503; the dash offset
// leaves exactly `percent` of the circle drawn.
const RING_RADIUS = 80;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

export default function HomeView({ onSwitchTab, userProfile }) {
  const [progress, setProgress] = useState(null);
  const [tasks, setTasks] = useState([]);
  const [roadmap, setRoadmap] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        const [p, t, r] = await Promise.all([
          api.get('/progress/').catch(() => null),
          api.get(`/tasks/?from=${todayStr()}&to=${todayStr()}`).catch(() => null),
          api.get('/roadmaps/active/').catch(() => null),
        ]);
        if (p?.data) setProgress(p.data);
        if (t?.data) setTasks(asList(t.data));
        if (r?.data) setRoadmap(r.data);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  // All mapping lives in homeData.js (plain functions, tested in
  // homeData.test.js) — this component only renders what they return.
  const hour = new Date().getHours();
  const name = firstName(userProfile?.name);
  const greeting = greetingForHour(hour);
  const pct = roadmapProgressPercent(progress, roadmap);
  const streak = progress?.streak ?? 0;
  const { done, total } = taskCounts(tasks);
  const next = nextTask(tasks);
  const milestones = roadmap?.milestones || roadmap?.milestone_set || [];
  const nextMs = nextMilestone(milestones);
  const msProgress = nextMs ? milestoneProgress(nextMs) : null;
  const msDue = nextMs ? milestoneDue(nextMs, todayStr()) : null;
  const hasRoadmap = Boolean(roadmap);

  // The whole page waits for the data — one "Loading…" line, no
  // empty states flashing first.
  if (loading) {
    return (
      <section id="view-home" className="tab-view flex-1 max-w-6xl w-full mx-auto px-4 md:px-8 py-8">
        <p className="text-sm text-slate-400 text-center">Loading…</p>
      </section>
    );
  }

  return (
    <section
      id="view-home"
      className="tab-view flex-1 max-w-6xl w-full mx-auto px-4 md:px-8 py-6 space-y-8"
    >
      {/* Top bar (from the design): "Hunar AI" left, the user's
          initial in a circle right — same initial as the rail. */}
      <div className="flex items-center justify-between">
        <p className="text-lg font-black tracking-tight text-white">
          Hunar <span className="text-emerald-400">AI</span>
        </p>
        <div
          className="w-10 h-10 rounded-full bg-slate-800 border border-slate-700 flex items-center justify-center font-bold text-emerald-400 text-base"
          title={userProfile?.name || 'Hunar user'}
        >
          {userInitial(userProfile?.name)}
        </div>
      </div>

      {/* Greeting: time-of-day word + first name (never a fixed
          "Good morning"), then the real roadmap percent. */}
      <div className="text-center">
        <h2 className="text-2xl md:text-3xl font-bold text-white">
          {greeting}{name ? `, ${name}` : ''}
        </h2>
        <p className="text-sm text-slate-400 mt-2">
          {hasRoadmap
            ? <>You&apos;re {pct}% toward your career goal • Keep up the momentum!</>
            : <>No roadmap yet — build one in chat</>}
        </p>
      </div>

      {/* The big emerald progress ring. Scales down on small
          screens (w-40) so nothing overflows horizontally. */}
      <div className="flex flex-col items-center">
        <div className="relative w-40 h-40 md:w-52 md:h-52">
          <svg viewBox="0 0 200 200" className="w-full h-full -rotate-90">
            <circle cx="100" cy="100" r={RING_RADIUS} fill="none" stroke="#1e293b" strokeWidth="12" />
            <circle
              cx="100" cy="100" r={RING_RADIUS} fill="none" stroke="#10b981" strokeWidth="12"
              strokeLinecap="round"
              strokeDasharray={RING_CIRCUMFERENCE}
              strokeDashoffset={RING_CIRCUMFERENCE * (1 - pct / 100)}
            />
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <span className="text-3xl md:text-4xl font-bold text-emerald-400">{pct}%</span>
            <span className="text-xs text-slate-400 mt-1">Career Progress</span>
          </div>
        </div>
        {/* No roadmap yet: honest empty state with a way to fix it. */}
        {!hasRoadmap && (
          <button
            type="button"
            onClick={() => onSwitchTab('chat')}
            className="mt-4 px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition cursor-pointer"
          >
            Build a roadmap in chat →
          </button>
        )}
      </div>

      {/* The three cards: stack vertically below the 768px
          breakpoint (grid-cols-1 md:grid-cols-3). Green = done,
          blue = still to do — the same colour language as the
          rest of the app. */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Today's Tasks — real done/total + the next task to do. */}
        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-3">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <i data-lucide="check-square" className="w-4 h-4 text-emerald-400"></i>
            Today&apos;s Tasks
          </h3>
          <p className="text-xs text-slate-400">{done} of {total} completed</p>
          {next ? (
            <p className="flex items-start gap-2 text-sm text-slate-200">
              <span className="w-5 h-5 rounded-full bg-sky-500/20 text-sky-400 flex items-center justify-center text-xs font-bold shrink-0 mt-0.5">→</span>
              {next.title}
            </p>
          ) : (
            <p className="text-sm text-slate-400">
              {total === 0 ? 'No tasks for today yet.' : 'All of today’s tasks are done.'}
            </p>
          )}
        </div>

        {/* Next Milestone — real title, steps remaining, and a due
            date ONLY when the API gives one (end_date, or the last
            derived day's date). The bar is the milestone's own done
            share, labelled as milestone progress — there is no
            practice/interview percent in the API, so none is shown. */}
        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-3">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <i data-lucide="map-pin" className="w-4 h-4 text-emerald-400"></i>
            Next Milestone
          </h3>
          {nextMs ? (
            <>
              <p className="text-sm font-bold text-slate-100">{nextMs.title}</p>
              <p className="text-xs text-slate-400">
                {msDue ? `${msDue.label} • ` : ''}{stepsRemaining(nextMs)} steps remaining
              </p>
              <div className="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
                <div className="bg-emerald-400 h-full rounded-full" style={{ width: `${msProgress.percent}%` }}></div>
              </div>
              <p className="text-xs text-slate-400">{msProgress.percent}% of this milestone done</p>
            </>
          ) : (
            <p className="text-sm text-slate-400">
              {hasRoadmap ? 'All milestones done.' : 'No roadmap yet — build one in chat.'}
            </p>
          )}
        </div>

        {/* Streak — the real streak from GET /progress/, and the
            real next task as the "keep it going" action. */}
        <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-3">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <i data-lucide="flame" className="w-4 h-4 text-emerald-400"></i>
            Streak
          </h3>
          <p className="text-sm font-bold text-slate-100">
            {streak} {streak === 1 ? 'Day' : 'Days'} Streak
          </p>
          <p className="text-xs text-slate-400">
            {streak > 0 ? 'Keep it going!' : 'Finish a task today to start a streak.'}
          </p>
          {next && (
            <p className="flex items-start gap-2 text-sm text-slate-200">
              <span className="w-5 h-5 rounded-full border border-slate-600 flex items-center justify-center shrink-0 mt-0.5"></span>
              {next.title}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
