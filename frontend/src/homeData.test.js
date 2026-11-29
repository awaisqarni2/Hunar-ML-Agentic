// Tests for homeData.js — the pure mapping behind the Home page.
//
// Run with: node --test src/homeData.test.js (from frontend/).
// Plain node, no test runner, same pattern as
// adminRoadmapsMessages.test.js.
//
// The point of these tests: every number on the Home page must come
// from the API-shaped inputs (a /progress/ reply, today's task list,
// the active roadmap), never from a hardcoded demo value. Each test
// below feeds in API-shaped data and checks the helper returns the
// right number from THAT data — change the input and the answer must
// change with it.

import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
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
} from './homeData.js';

// API-shaped fixtures: a /progress/ reply, today's tasks, and the
// active roadmap's milestones (items carry done/status like the
// real serializer sends them).
const progressReply = { roadmap_percent: 68, streak: 7, avg_score: 82, completion_rate_7d: 60 };
const todaysTasks = [
  { id: 1, title: 'Python for AI', status: 'Done', minutes: 60 },
  { id: 2, title: 'Update LinkedIn profile', status: 'Done', minutes: 30 },
  { id: 3, title: 'Review resume summary', status: 'Pending', minutes: 45 },
  { id: 4, title: 'Read SQL joins doc', status: 'Pending', minutes: 30 },
  { id: 5, title: 'Practice interview Qs', status: 'Dismissed', minutes: 20 },
];
const milestones = [
  { id: 1, title: 'Python Basics', items: [{ title: 'Variables', done: true }, { title: 'Loops', done: true }] },
  {
    id: 2, title: 'Senior PM Role', end_date: '2026-12-07',
    items: [
      { title: 'Stakeholder mapping', done: true },
      { title: 'Roadmap planning', status: 'Pending' },
      { title: 'Metrics', status: 'Pending' },
      { title: 'Interview prep', completed: false },
    ],
  },
];

describe('greeting', () => {
  it('follows the clock: morning, afternoon, evening', () => {
    assert.equal(greetingForHour(8), 'Good morning');
    assert.equal(greetingForHour(11), 'Good morning');
    assert.equal(greetingForHour(12), 'Good afternoon');
    assert.equal(greetingForHour(17), 'Good afternoon');
    assert.equal(greetingForHour(18), 'Good evening');
    assert.equal(greetingForHour(22), 'Good evening');
  });

  it('uses the first name only', () => {
    assert.equal(firstName('Ayesha Khan'), 'Ayesha');
    assert.equal(firstName('Ayesha'), 'Ayesha');
    assert.equal(firstName(''), '');
  });

  it('avatar initial comes from the name', () => {
    assert.equal(userInitial('Ayesha Khan'), 'A');
    assert.equal(userInitial(''), 'H');
  });
});

describe('today\'s tasks', () => {
  it('counts done / total from the real task list', () => {
    assert.deepEqual(taskCounts(todaysTasks), { done: 2, total: 5 });
    // The count follows the input, not a fixed demo number.
    assert.deepEqual(taskCounts([{ status: 'Done' }]), { done: 1, total: 1 });
    assert.deepEqual(taskCounts([]), { done: 0, total: 0 });
  });

  it('next task is the first one not Done', () => {
    assert.equal(nextTask(todaysTasks).title, 'Review resume summary');
    assert.equal(nextTask([{ status: 'Done', title: 'All done' }]), null);
    assert.equal(nextTask([]), null);
  });
});

describe('next milestone', () => {
  it('skips a fully-done milestone and picks the next incomplete one', () => {
    assert.equal(nextMilestone(milestones).title, 'Senior PM Role');
    assert.equal(nextMilestone([milestones[0]]), null);
    assert.equal(nextMilestone([]), null);
  });

  it('counts steps remaining and milestone progress from its items', () => {
    const ms = milestones[1];
    assert.equal(stepsRemaining(ms), 3);
    assert.deepEqual(milestoneProgress(ms), { done: 1, total: 4, percent: 25 });
    assert.deepEqual(milestoneProgress(milestones[0]), { done: 2, total: 2, percent: 100 });
    assert.deepEqual(milestoneProgress({ items: [] }), { done: 0, total: 0, percent: 0 });
  });

  it('due date comes from end_date, counted from today', () => {
    // 2026-11-25 -> 2026-12-07 is 12 days.
    assert.deepEqual(milestoneDue(milestones[1], '2026-11-25'), { label: 'Due in 12 days', daysLeft: 12 });
    assert.deepEqual(milestoneDue(milestones[1], '2026-12-07'), { label: 'Due today', daysLeft: 0 });
    // No end_date and no days: no due date is shown, not an invented one.
    assert.equal(milestoneDue({ title: 'No dates', items: [] }, '2026-11-25'), null);
    // A past end_date is not shown either.
    assert.equal(milestoneDue(milestones[1], '2026-12-08'), null);
  });

  it('falls back to the last derived day date when end_date is missing', () => {
    const ms = { title: 'Dated by days', items: [{ title: 'A' }], days: [{ date: '2026-11-28' }, { date: '2026-12-01' }] };
    assert.deepEqual(milestoneDue(ms, '2026-11-25'), { label: 'Due in 6 days', daysLeft: 6 });
  });
});

describe('roadmap progress', () => {
  it('prefers the /progress/ roadmap_percent (the Dashboard number)', () => {
    assert.equal(roadmapProgressPercent(progressReply, { overall_progress: 0.5 }), 68);
    assert.equal(roadmapProgressPercent({ roadmap_percent: 0 }, { overall_progress: 0.9 }), 0);
  });

  it('falls back to overall_progress (0-1) only when roadmap_percent is missing', () => {
    assert.equal(roadmapProgressPercent(null, { overall_progress: 0.5 }), 50);
    assert.equal(roadmapProgressPercent({}, { overall_progress: 0.68 }), 68);
    assert.equal(roadmapProgressPercent(null, null), 0);
  });
});
