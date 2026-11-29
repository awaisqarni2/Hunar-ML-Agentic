// PhaseSection — one clearly separated section per phase: phase
// number, title, description, duration (weeks + days), phase
// ProgressBar, and its ModuleCards in order. The sections are
// connected by a vertical timeline line (the left border + dot)
// so the sequence is obvious. The phase's milestone edit controls
// (edit / move / delete / research details) live here too, so the
// page's existing edit flows keep working from the new layout.
// Props: the phase object + the milestone behind it (a phase IS
// one milestone) + the page's handlers.

import { useState } from 'react';
import { renderMarkdown } from '../../markdown.js';
import { extractYouTubeId } from '../../utils/youtube.js';
import ProgressBar from './ProgressBar.jsx';
import ModuleCard from './ModuleCard.jsx';

export default function PhaseSection({
  phase,
  phaseRange,
  moduleMeta,
  milestone,
  mi,
  editMs,
  setEditMs,
  saveMilestoneEdits,
  addModuleToMilestone,
  deleteMilestone,
  busy,
  onToggleModule,
  onExplainTopic,
  onTopic,
  isCurrent,
}) {
  const [addingMod, setAddingMod] = useState(false);
  const [showTips, setShowTips] = useState(false);
  const [newMod, setNewMod] = useState({ title: '', description: '', minutes: 120, video_url: '', subtopicsText: '' });
  if (!phase) return null;

  const modules = Array.isArray(phase.modules) ? phase.modules : [];
  const doneCount = modules.filter((m) => m.done).length;
  const isDone = modules.length > 0 && doneCount === modules.length;
  const durationDays = phase.duration_days ?? milestone?.duration_days ?? null;
  const durationWeeks = phase.duration_weeks
    ?? (durationDays ? Math.ceil(durationDays / 7) : null);
  const editingThis = editMs && String(editMs.id) === String(milestone?.id ?? mi);
  const badge = isDone
    ? ['pill-g', '✓ Done']
    : isCurrent
      ? ['pill-b', 'In progress']
      : ['pill-b', 'Upcoming'];

  return (
    <section
      id={`phase-${phase.phase_number}`}
      aria-labelledby={`phase-${phase.phase_number}-title`}
      className={`card rm-phase${isDone ? ' rm-phase-done' : isCurrent ? ' rm-phase-now' : ''}`}
      style={{ scrollMarginTop: 16 }}
    >
      {/* The timeline line + dot live in the <style> below. */}
      <style>{`
        .rm-phase { position: relative; border-left: 3px solid var(--blue-bg); }
        .rm-phase::before { content: ""; position: absolute; left: -11px; top: 22px; width: 18px; height: 18px; border-radius: 50%; background: var(--blue); border: 3px solid var(--bg); }
        .rm-phase.rm-phase-done::before { background: var(--emerald); }
        .rm-phase.rm-phase-now::before { background: var(--blue); box-shadow: 0 0 0 3px var(--blue-bg); }
        @media (max-width: 767px) {
          .rm-phase { border-left: 1px solid var(--border); }
          .rm-phase::before { display: none; }
        }
      `}</style>

      {editingThis ? (
        <form onSubmit={saveMilestoneEdits}>
          <div className="field"><label>Milestone heading</label>
            <input value={editMs.title} onChange={(e) => setEditMs({ ...editMs, title: e.target.value })} required />
          </div>
          <div className="field"><label>Description</label>
            <textarea value={editMs.description} onChange={(e) => setEditMs({ ...editMs, description: e.target.value })} />
          </div>
          <div className="field"><label>Duration (days)</label>
            <input type="number" min={1} max={365} value={editMs.duration_days} onChange={(e) => setEditMs({ ...editMs, duration_days: e.target.value })} />
          </div>

          <div className="field">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 8 }}>
              <label style={{ margin: 0 }}>Modules &amp; YouTube Video URLs</label>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setEditMs({
                  ...editMs,
                  modules: [
                    ...(editMs.modules || []),
                    { orig: null, title: '', video_url: '', minutes: 120 },
                  ],
                })}
              >
                + Add module
              </button>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {(editMs.modules || []).map((modRow, mIdx) => {
                const parsedId = modRow.video_url ? extractYouTubeId(modRow.video_url) : '';
                return (
                  <div
                    key={mIdx}
                    style={{
                      padding: 12,
                      borderRadius: 12,
                      background: 'rgba(7, 12, 20, .55)',
                      border: '1px solid var(--border)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 8,
                    }}
                  >
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                      <span className="pill pill-b" style={{ fontSize: 11 }}>M{mIdx + 1}</span>
                      <input
                        style={{ flex: '1 1 180px' }}
                        value={modRow.title}
                        placeholder="Module title (e.g. Python for AI)"
                        onChange={(e) => {
                          const next = [...(editMs.modules || [])];
                          next[mIdx] = { ...next[mIdx], title: e.target.value };
                          setEditMs({ ...editMs, modules: next });
                        }}
                        required
                      />
                      <input
                        type="number"
                        min={15}
                        max={420}
                        title="Estimated minutes"
                        style={{ width: 92 }}
                        value={modRow.minutes}
                        onChange={(e) => {
                          const next = [...(editMs.modules || [])];
                          next[mIdx] = { ...next[mIdx], minutes: e.target.value };
                          setEditMs({ ...editMs, modules: next });
                        }}
                      />
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm rm-btn-danger"
                        title="Remove module"
                        onClick={() => {
                          const next = (editMs.modules || []).filter((_, i) => i !== mIdx);
                          setEditMs({ ...editMs, modules: next });
                        }}
                      >
                        ✕
                      </button>
                    </div>
                    <div>
                      <input
                        value={modRow.video_url}
                        placeholder="YouTube URL (https://www.youtube.com/watch?v=... or /live/...)"
                        onChange={(e) => {
                          const next = [...(editMs.modules || [])];
                          next[mIdx] = { ...next[mIdx], video_url: e.target.value };
                          setEditMs({ ...editMs, modules: next });
                        }}
                      />
                      {modRow.video_url && modRow.video_url.trim() && (
                        <div className="sub" style={{ marginTop: 4, fontSize: 11.5, color: parsedId ? '#6EE7B7' : '#FCD34D' }}>
                          {parsedId
                            ? `✓ Video ID extracted: ${parsedId}`
                            : 'Paste a valid YouTube link (watch?v=..., /live/..., or youtu.be/...)'}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div style={{ display: 'flex', gap: 10 }}>
            <button className="btn btn-sm" type="submit" disabled={busy}>Save milestone</button>
            <button className="btn btn-ghost btn-sm" type="button" onClick={() => setEditMs(null)}>Cancel</button>
          </div>
          <p className="sub mt-16">Saving creates a new version — the old one is kept.</p>
        </form>
      ) : (
        <>
          <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', justifyContent: 'space-between', flexWrap: 'wrap' }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <span className="rm-phase-badge">Phase {phase.phase_number}</span>
              <h2 id={`phase-${phase.phase_number}-title`} style={{ margin: 0, fontSize: 19, lineHeight: 1.3, overflowWrap: 'anywhere' }}>
                {isDone ? '✓ ' : ''}Phase {phase.phase_number} — {phase.title}
              </h2>
            </div>
            <span className={`pill ${badge[0]}`}>{badge[1]}</span>
          </div>
          <p className="sub" style={{ marginTop: 6 }}>
            {phaseRange?.day_range ? `${phaseRange.day_range} • ` : ''}
            {durationDays ? `${durationDays} days` : ''}
            {durationWeeks ? ` (about ${durationWeeks} week${durationWeeks === 1 ? '' : 's'}) • ` : ' • '}
            {modules.length} module{modules.length === 1 ? '' : 's'}
            {isCurrent ? ` • In progress — ${doneCount} of ${modules.length} done` : ''}
          </p>
          {phase.description && (
            <p
              className="sub"
              style={{ marginTop: 8, whiteSpace: 'pre-line', color: '#CBD5E1' }}
              dangerouslySetInnerHTML={{ __html: renderMarkdown(phase.description) }}
            />
          )}

          <div style={{ marginTop: 14 }}>
            <ProgressBar value={phase.progress ?? (modules.length ? doneCount / modules.length : 0)} label="Phase progress" />
          </div>

          {/* Phase actions: Tips toggle, Edit, + Add module, Delete (no Move up/down). */}
          <div className="rm-phase-actions">
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-expanded={showTips}
              onClick={() => setShowTips((v) => !v)}
              style={showTips ? { borderColor: 'rgba(16, 185, 129, .55)', color: '#6EE7B7', background: 'rgba(16, 185, 129, .08)' } : undefined}
              title="Mistakes to avoid and effective ways to complete this phase and its modules"
            >
              💡 Tips
            </button>
            <button
              type="button" className="btn btn-ghost btn-sm"
              onClick={() => setEditMs({
                id: milestone?.id ?? mi,
                title: milestone?.title || phase.title || '',
                description: milestone?.description || phase.description || '',
                duration_days: durationDays || '',
                modules: (milestone?.items || []).map((it) => ({
                  orig: it,
                  title: it?.title || '',
                  video_url: it?.video_url || '',
                  minutes: it?.minutes || 120,
                })),
              })}
            >Edit</button>
            <button
              type="button" className="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={() => setAddingMod((v) => !v)}
            >{addingMod ? 'Cancel' : '+ Add module'}</button>
            <button
              type="button" className="btn btn-ghost btn-sm rm-btn-danger"
              disabled={busy}
              onClick={() => deleteMilestone(milestone)}
            >Delete</button>
          </div>
          {addingMod && (
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (!newMod.title.trim() || !addModuleToMilestone) return;
                await addModuleToMilestone(milestone, newMod);
                setNewMod({ title: '', description: '', minutes: 120, video_url: '', subtopicsText: '' });
                setAddingMod(false);
              }}
              style={{ marginTop: 12, padding: 14, borderRadius: 12, background: 'rgba(7, 12, 20, .55)', border: '1px solid var(--border-strong)' }}
            >
              <div className="grid2">
                <div className="field"><label>New module title</label>
                  <input value={newMod.title} onChange={(e) => setNewMod({ ...newMod, title: e.target.value })} placeholder="e.g. Async JavaScript & Promises" required />
                </div>
                <div className="field"><label>Total minutes</label>
                  <input type="number" min={15} max={420} value={newMod.minutes} onChange={(e) => setNewMod({ ...newMod, minutes: e.target.value })} />
                </div>
              </div>
              <div className="field"><label>YouTube Video URL (optional)</label>
                <input
                  value={newMod.video_url}
                  onChange={(e) => setNewMod({ ...newMod, video_url: e.target.value })}
                  placeholder="https://www.youtube.com/watch?v=... or https://www.youtube.com/live/..."
                />
                {newMod.video_url && newMod.video_url.trim() && (
                  <p className="sub" style={{ margin: '4px 0 0', fontSize: 11.5, color: extractYouTubeId(newMod.video_url) ? '#6EE7B7' : '#FCD34D' }}>
                    {extractYouTubeId(newMod.video_url)
                      ? `✓ Video ID extracted: ${extractYouTubeId(newMod.video_url)}`
                      : 'Paste a valid YouTube link (watch?v=..., /live/..., or youtu.be/...)'}
                  </p>
                )}
              </div>
              <div className="field"><label>Brief description</label>
                <input value={newMod.description} onChange={(e) => setNewMod({ ...newMod, description: e.target.value })} placeholder="What this module covers" />
              </div>
              <div className="field"><label>Sub-topics — one per line (divided across days automatically)</label>
                <textarea rows={3} value={newMod.subtopicsText} onChange={(e) => setNewMod({ ...newMod, subtopicsText: e.target.value })} placeholder={'Event loop & call stack\nPromises & async/await\nError handling & fetch API'} />
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <button className="btn btn-sm" type="submit" disabled={busy}>Add module to milestone</button>
                <button className="btn btn-ghost btn-sm" type="button" onClick={() => setAddingMod(false)}>Cancel</button>
              </div>
            </form>
          )}

          {/* Study tips & module completion guide — toggled by the Tips button. */}
          {showTips && (
            <div className="guidance">
              <p>
                <b>⚠ Mistakes to avoid:</b>{' '}
                {milestone?.mistakes_to_avoid || `Skipping hands-on exercises and only passively watching videos — each module in "${phase.title}" sticks only when you build and test code yourself.`}
              </p>
              <p>
                <b>✓ Effective way to complete this phase:</b>{' '}
                {milestone?.effective_way || `Work through each module in order, watch the matched video at highlighted timestamps, open non-video topics in the right study sidebar for examples and docs, and explain core ideas out loud before moving on.`}
              </p>
              {modules.length > 0 && (
                <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid rgba(251, 191, 36, 0.2)' }}>
                  <p style={{ margin: '0 0 6px' }}><b>🎯 Best way to complete these modules:</b></p>
                  <ul style={{ margin: 0, paddingLeft: 18, color: '#CBD5E1', fontSize: 13, lineHeight: 1.5 }}>
                    {modules.map((m, idx) => (
                      <li key={m.module_number ?? idx}>
                        <b>M{m.module_number ?? idx + 1}: {m.title}</b> — Watch the video timestamps on highlighted topics, inspect remaining topics in the right study guide + official docs, and finish {m.project ? `its project (${m.project})` : 'a small hands-on exercise'} before ticking done.
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* The modules, in order. The first not-done module starts
          expanded so the learner lands on what to do next. */}
      {!editingThis && (
        <div className="rm-phase-modules" style={{ marginTop: 16 }}>
          {modules.length === 0 && <p className="empty">This phase has no modules yet.</p>}
          {modules.map((mod, modIdx) => (
            <ModuleCard
              key={mod.module_number ?? modIdx}
              module={mod}
              moduleMeta={moduleMeta?.[`${phase.phase_number}:${mod.module_number ?? (modIdx + 1)}`]}
              milestone={milestone}
              mi={mi}
              defaultExpanded={modIdx === modules.findIndex((m) => !m.done)}
              onToggleModule={(m, done) => onToggleModule && onToggleModule(mi, m, done)}
              onExplainTopic={onExplainTopic}
              onTopic={onTopic}
            />
          ))}
        </div>
      )}
    </section>
  );
}
