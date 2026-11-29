// Pure data-mapping helpers for the Home page (HomeView.jsx).
//
// No React imports here on purpose: these are plain functions over
// the exact shapes the API already returns, so they can be tested
// with plain node (see homeData.test.js). HomeView only fetches and
// renders — every number on the page comes through these helpers,
// so nothing on the page is a hardcoded demo value.
//
// Run with: node --test src/homeData.test.js (from frontend/).

// The greeting by hour of day — the SAME rule DashboardView uses
// (hour < 12 morning, < 18 afternoon, else evening). Using the
// local hour here is what fixes the old "Good morning!" in the
// evening bug: the greeting follows the clock, not a fixed word.
export function greetingForHour(hour) {
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

// First name only for the greeting ("Good morning, Ayesha") — the
// profile stores the full name, so take the first word.
export function firstName(fullName) {
  return (fullName || '').trim().split(/\s+/)[0] || '';
}

// The user's initial for the avatar circle — same as the rail.
export function userInitial(fullName) {
  return (firstName(fullName) || 'H').charAt(0).toUpperCase();
}

// One milestone item counts as done when the API says so. The
// Dashboard uses the same three checks (see DashboardView.jsx:
// nextMs), so Home and Dashboard always agree about what is done.
export function isItemDone(item) {
  return Boolean(item?.done || item?.status === 'Done' || item?.completed);
}

// Today's task counts: how many of today's real tasks are Done.
export function taskCounts(tasks) {
  const list = Array.isArray(tasks) ? tasks : [];
  const done = list.filter((t) => t.status === 'Done').length;
  return { done, total: list.length };
}

// The next thing to do: the first of today's tasks that is not
// Done yet (same pick as DashboardView's nextTask). Null when
// there is nothing left today.
export function nextTask(tasks) {
  const list = Array.isArray(tasks) ? tasks : [];
  return list.find((t) => t.status !== 'Done') || null;
}

// The next milestone: the first milestone that still has an
// incomplete item (same pick as DashboardView's nextMs). Null
// when every milestone is done, or there is no roadmap.
export function nextMilestone(milestones) {
  const list = Array.isArray(milestones) ? milestones : [];
  return (
    list.find((m) => (m.items || []).some((i) => !isItemDone(i))) || null
  );
}

// How far through one milestone the user is: done items / all
// items, as a whole percent. Labelled on the page as "milestone
// progress" — it is a share of the milestone's own items, never a
// made-up practice/interview score (the API has no such number).
export function milestoneProgress(milestone) {
  const items = milestone?.items || [];
  const total = items.length;
  const done = items.filter(isItemDone).length;
  return { done, total, percent: total ? Math.round((done / total) * 100) : 0 };
}

// Steps still to do in a milestone: its incomplete items.
export function stepsRemaining(milestone) {
  const items = milestone?.items || [];
  return items.filter((i) => !isItemDone(i)).length;
}

// The roadmap progress percent for the ring.
//
// AUTHORITATIVE SOURCE: GET /progress/ `roadmap_percent` (0–100).
// That is the number the Dashboard shows as "Roadmap Done", the
// number the Tracker agent quotes, and the number the reports use
// — all three read Done tasks / all tasks on the active roadmap.
// The roadmap serializer's `overall_progress` is a different
// measure (a 0–1 fraction of milestone ITEMS done, where an item
// only counts when every one of its tasks is Done), so using it
// would make Home disagree with the Dashboard. It is only the
// fallback, converted to 0–100, when the progress reply is missing.
export function roadmapProgressPercent(progress, roadmap) {
  if (progress?.roadmap_percent != null) return Math.round(progress.roadmap_percent);
  if (roadmap?.overall_progress != null) return Math.round(roadmap.overall_progress * 100);
  return 0;
}

// The milestone's due date, honestly derived — never invented.
// The API sends start_date / end_date on each milestone, and each
// derived day carries its own date, so the due date is:
//   1. end_date when the milestone has one, else
//   2. the date of its last derived day, else
//   3. null (no due date exists — the page shows steps only).
// `todayISO` is a YYYY-MM-DD string so tests can fix "today".
// Returns { label, daysLeft } or null.
export function milestoneDue(milestone, todayISO) {
  const endDate =
    milestone?.end_date ||
    (milestone?.days?.length
      ? milestone.days[milestone.days.length - 1].date
      : null);
  if (!endDate) return null;
  const today = todayISO || new Date().toISOString().slice(0, 10);
  const daysLeft = Math.round(
    (new Date(endDate + 'T12:00:00') - new Date(today + 'T12:00:00')) /
      (1000 * 60 * 60 * 24)
  );
  if (daysLeft < 0) return null; // already past: do not show a stale due date
  if (daysLeft === 0) return { label: 'Due today', daysLeft };
  return { label: `Due in ${daysLeft} ${daysLeft === 1 ? 'day' : 'days'}`, daysLeft };
}
