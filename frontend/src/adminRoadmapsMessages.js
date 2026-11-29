// Admin Roadmaps — the exact words shown when an admin deletes a
// roadmap, and the notice shown afterwards.
//
// Why this lives in its own plain file (no JSX, no React): on
// 25 Nov 2026 the admin deleted the WRONG roadmap — ayesha's
// Active "Frontend Developer Roadmap" Version 1 instead of
// admin's Archived Version 2. Both rows share the same title,
// and the old confirmation only showed title + owner, so the
// two looked alike in the moment. Every message here names the
// roadmap by title AND by the fields that tell look-alikes
// apart, so the admin can see which row they are about to
// delete before they click OK.
//
// - User roadmaps carry owner, version and status (see the list
//   in AdminRoadmaps.jsx): those three go in every message.
// - Standard roadmaps have no version or status; they carry a
//   unique key, a source (agent-built / uploaded / vendored) and
//   an Active/Hidden flag instead, so those go in instead.
// - A missing field is spelled out ("unknown owner") rather
//   than left blank, so a gap is visible instead of silent.
//
// Kept as pure functions so they can be tested with plain node
// (the frontend has no test runner — see the .test.js file
// next to this one) and reused by AdminRoadmaps.jsx.

// One line that tells a user roadmap apart from any look-alike:
// title, owner, version and status.
export function describeUserRoadmap(row) {
  const title = row.title || 'Untitled roadmap';
  const owner = row.owner || 'unknown owner';
  const version = row.version ?? 'unknown version';
  const status = row.status || 'unknown status';
  return `"${title}" — by ${owner}, Version ${version}, ${status}`;
}

// One line that tells a standard roadmap apart from any
// look-alike: title, source, Active/Hidden and its unique key.
export function describeStandardRoadmap(row) {
  const title = row.title || 'Untitled roadmap';
  const source = row.source === 'agent' ? 'Agent-built'
    : row.source === 'uploaded' ? 'Uploaded'
    : row.source === 'vendored' ? 'Vendored'
    : 'Standard';
  const state = row.is_active ? 'Active' : 'Hidden';
  const key = row.key ? `, key "${row.key}"` : '';
  const by = row.uploaded_by ? `, uploaded by ${row.uploaded_by}` : '';
  return `"${title}" — ${source}, ${state}${key}${by}`;
}

// The window.confirm text before deleting a user roadmap.
// The Pending/Done-tasks note is kept from the old message:
// deleting dismisses Pending tasks and keeps Done ones.
export function userRoadmapDeleteConfirm(row) {
  return `Delete ${describeUserRoadmap(row)}?\n\n`
    + `Its Pending tasks will be dismissed, not deleted. Done tasks stay as history. This cannot be undone.`;
}

// The notice shown after a user roadmap is deleted — it names
// the same roadmap again, so the admin can check the right one
// went.
export function userRoadmapDeletedMessage(row) {
  return `${describeUserRoadmap(row)} deleted — its Pending tasks were dismissed.`;
}

// The window.confirm text before deleting a standard roadmap.
// Users who already built from it keep their own copy.
export function standardRoadmapDeleteConfirm(row) {
  return `Delete ${describeStandardRoadmap(row)}? Users who already built a roadmap from it keep their copy.`;
}

// The notice shown after a standard roadmap is deleted.
export function standardRoadmapDeletedMessage(row) {
  return `${describeStandardRoadmap(row)} deleted.`;
}
