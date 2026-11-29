// Tests for adminRoadmapsMessages.js — the words the admin sees
// before and after deleting a roadmap.
//
// Run with: node --test src/adminRoadmapsMessages.test.js
// (from the frontend/ folder). Plain node, no test runner needed.
//
// The point of these tests: on 25 Nov 2026 the admin deleted the
// wrong roadmap because two rows shared the title "Frontend
// Developer Roadmap" and the confirmation did not tell them
// apart. Every test below uses that same pair of look-alike
// rows and checks the message names owner + version + status
// (user roadmaps) or source + state + key (standard roadmaps),
// so a future edit that drops one of those fields fails loudly
// instead of silently bringing the mix-up back.

import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  describeUserRoadmap,
  describeStandardRoadmap,
  userRoadmapDeleteConfirm,
  userRoadmapDeletedMessage,
  standardRoadmapDeleteConfirm,
  standardRoadmapDeletedMessage,
} from './adminRoadmapsMessages.js';

// The two rows from the real incident: same title, different
// owner / version / status.
const ayeshaActiveV1 = {
  id: 1, title: 'Frontend Developer Roadmap',
  owner: 'ayesha', version: 1, status: 'Active',
};
const adminArchivedV2 = {
  id: 4, title: 'Frontend Developer Roadmap',
  owner: 'admin', version: 2, status: 'Archived',
};

describe('user roadmap delete messages', () => {
  it('confirmation names owner, version and status', () => {
    const msg = userRoadmapDeleteConfirm(adminArchivedV2);
    assert.match(msg, /by admin/);
    assert.match(msg, /Version 2/);
    assert.match(msg, /Archived/);
    assert.match(msg, /Frontend Developer Roadmap/);
  });

  it('confirmation tells the two look-alike rows apart', () => {
    const one = userRoadmapDeleteConfirm(ayeshaActiveV1);
    const two = userRoadmapDeleteConfirm(adminArchivedV2);
    assert.notEqual(one, two);
    assert.match(one, /by ayesha, Version 1, Active/);
    assert.match(two, /by admin, Version 2, Archived/);
  });

  it('confirmation keeps the Pending/Done-tasks note', () => {
    const msg = userRoadmapDeleteConfirm(adminArchivedV2);
    assert.match(msg, /Pending tasks will be dismissed/);
    assert.match(msg, /Done tasks stay as history/);
    assert.match(msg, /cannot be undone/);
  });

  it('success message names owner, version and status too', () => {
    const msg = userRoadmapDeletedMessage(ayeshaActiveV1);
    assert.match(msg, /"Frontend Developer Roadmap" — by ayesha, Version 1, Active deleted/);
  });

  it('missing fields are spelled out, not left blank', () => {
    const msg = describeUserRoadmap({ title: 'Some Roadmap' });
    assert.match(msg, /unknown owner/);
    assert.match(msg, /unknown version/);
    assert.match(msg, /unknown status/);
  });
});

describe('standard roadmap delete messages', () => {
  it('confirmation names source, state and key', () => {
    const msg = standardRoadmapDeleteConfirm({
      key: 'frontend-developer', title: 'Frontend Developer Roadmap',
      source: 'agent', is_active: true,
    });
    assert.match(msg, /Agent-built/);
    assert.match(msg, /Active/);
    assert.match(msg, /key "frontend-developer"/);
    assert.match(msg, /keep their copy/);
  });

  it('confirmation tells an active row from a hidden one', () => {
    const active = standardRoadmapDeleteConfirm({
      key: 'frontend-developer', title: 'Frontend Developer Roadmap',
      source: 'agent', is_active: true,
    });
    const hidden = standardRoadmapDeleteConfirm({
      key: 'frontend-developer', title: 'Frontend Developer Roadmap',
      source: 'uploaded', is_active: false, uploaded_by: 'admin',
    });
    assert.notEqual(active, hidden);
    assert.match(hidden, /Uploaded, Hidden/);
    assert.match(hidden, /uploaded by admin/);
  });

  it('success message names the same row again', () => {
    const msg = standardRoadmapDeletedMessage({
      key: 'frontend-developer', title: 'Frontend Developer Roadmap',
      source: 'agent', is_active: true,
    });
    assert.match(msg, /"Frontend Developer Roadmap" — Agent-built, Active, key "frontend-developer" deleted/);
  });
});
