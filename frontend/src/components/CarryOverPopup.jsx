// Carry-over popup (Nov 2026).
// What it does: lists the pending tasks from the last 7 days
// (GET /tasks/carryover/) and lets the user answer each one:
// "Add to today's tasks" copies it into today (the old row is
// marked Dismissed by the backend), or "Decline" marks it
// Dismissed. Nothing is ever deleted.
// The parent (TodayView) owns the list and the API calls — this
// popup only shows the tasks and reports which button was pressed.

import React from 'react';

export default function CarryOverPopup({ tasks, busyId, onAction, onNotNow }) {
  // No tasks left: nothing to show (the parent closes the popup).
  if (!tasks || tasks.length === 0) return null;

  return (
    // Fixed overlay over the whole page, dark navy like the rest.
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4">
      <div className="w-full max-w-lg rounded-3xl bg-slate-900 border border-slate-800 p-6 space-y-4 shadow-2xl">
        <div>
          <h3 className="text-lg font-bold text-white">Tasks from recent days</h3>
          <p className="text-sm text-slate-400 mt-1">
            These tasks are still pending from the last few days.
            Add the ones you still want to today&apos;s plan, or decline the rest.
          </p>
        </div>

        <div className="space-y-3 max-h-80 overflow-y-auto pr-1">
          {tasks.map((t) => (
            <div key={t.id} className="p-4 rounded-2xl bg-slate-950/60 border border-slate-800 space-y-2">
              <p className="text-sm font-semibold text-slate-100">{t.title}</p>
              <p className="text-xs text-slate-500">
                Was due {t.date || ''}{t.minutes ? ` • ${t.minutes} mins` : ''}
              </p>
              <div className="flex gap-2 flex-wrap">
                <button
                  type="button"
                  disabled={busyId === t.id}
                  onClick={() => onAction(t, 'complete')}
                  className="px-3 py-1.5 rounded-xl bg-teal-500/20 hover:bg-teal-500/30 border border-teal-500/40 text-teal-200 text-xs font-bold transition cursor-pointer disabled:opacity-50"
                >
                  ✓ Mark done
                </button>
                <button
                  type="button"
                  disabled={busyId === t.id}
                  onClick={() => onAction(t, 'carry_over')}
                  className="px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer disabled:opacity-50"
                >
                  Add to today&apos;s tasks
                </button>
                <button
                  type="button"
                  disabled={busyId === t.id}
                  onClick={() => onAction(t, 'swap')}
                  className="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                >
                  Do instead of today
                </button>
                <button
                  type="button"
                  disabled={busyId === t.id}
                  onClick={() => onAction(t, 'decline')}
                  className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-slate-200 transition cursor-pointer disabled:opacity-50"
                >
                  Skip
                </button>
              </div>
            </div>
          ))}
        </div>

        {/* "Not now" only hides the popup for this visit. The tasks
            stay Pending, so they will show again next time Today
            opens — nothing is dismissed or deleted here. */}
        <button
          type="button"
          onClick={onNotNow}
          className="w-full py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-slate-300 transition cursor-pointer"
        >
          Not now — ask me again later
        </button>
      </div>
    </div>
  );
}
