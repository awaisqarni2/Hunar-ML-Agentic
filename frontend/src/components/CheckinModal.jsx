// Check-in modal (mockup 09). Shown when the user missed days.
// The user ticks the missed tasks they actually did, picks a reason,
// then chooses "Carry Over" or "Assign Again".
// Calls POST /api/v1/checkin/<id>/resolve/ {done_task_ids, reason, choice}.

import { useState } from 'react';
import { api, apiError } from '../api.js';

const REASONS = ['Busy at work', 'Health', 'Forgot', 'Other'];

export default function CheckinModal({ checkin, onDone }) {
  // Missed tasks may come as checkin.tasks, checkin.missed_tasks, or inside recommendations.
  const missed = checkin.tasks || checkin.missed_tasks || checkin.missed || [];
  const [doneIds, setDoneIds] = useState(new Set());
  const [reason, setReason] = useState(REASONS[0]);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  function toggle(id) {
    setDoneIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  // choice: "CarryOver" or "AssignAgain" (CONTRACT §2 CheckIn.choice).
  async function resolve(choice) {
    setBusy(true); setError('');
    try {
      await api.post(`/checkin/${checkin.id}/resolve/`, {
        done_task_ids: [...doneIds],
        reason: note ? `${reason}: ${note}` : reason,
        choice,
      });
      onDone();
    } catch (err) {
      setError(apiError(err));
    } finally { setBusy(false); }
  }

  const recs = checkin.recommendations || [];
  const missedCount = missed.length;

  return (
    <div className="overlay">
      <div className="modal">
        <h2>You missed {missedCount || 'some'} days — let's catch up</h2>
        <p className="sub">No stress. Tell us what happened and we'll fix your plan.</p>
        {error && <div className="error">{error}</div>}

        <div className="missed">
          {missed.length === 0 && <p className="empty">No missed tasks listed.</p>}
          {missed.map((t) => (
            <div className="row" key={t.id}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <button type="button" className={doneIds.has(t.id) ? 'check on' : 'check'}
                  onClick={() => toggle(t.id)} aria-label="I did this">
                  {doneIds.has(t.id) ? '✓' : ''}
                </button>
                <div>
                  {t.title}
                  <small style={{ display: 'block', color: '#94A3B8', fontSize: 12 }}>
                    Was due {t.date || t.due_date || ''}
                  </small>
                </div>
              </div>
              <span style={{ fontSize: 12, color: doneIds.has(t.id) ? '#16A34A' : '#94A3B8', fontWeight: 700 }}>
                {doneIds.has(t.id) ? 'I did this' : 'Not done'}
              </span>
            </div>
          ))}
        </div>

        <div className="sec">Why did you miss?</div>
        <div className="opts">
          {REASONS.map((r) => (
            <button key={r} type="button" className={reason === r ? 'opt sel' : 'opt'}
              onClick={() => setReason(r)}>{r}</button>
          ))}
        </div>
        <textarea placeholder="Anything else? (optional) — e.g. office deadline this week"
          value={note} onChange={(e) => setNote(e.target.value)} />

        {recs.length > 0 && (
          <div className="rec">
            <b>💡 Recommendations from Hunar:</b><br />
            {recs.map((r, i) => <div key={i}>{typeof r === 'string' ? r : r.text || JSON.stringify(r)}</div>)}
          </div>
        )}

        <div className="btns">
          <button className="btn btn-teal" disabled={busy} onClick={() => resolve('CarryOver')}>Carry Over</button>
          <button className="btn btn-outline-blue" disabled={busy} onClick={() => resolve('AssignAgain')}>Assign Again</button>
        </div>
        <button className="later" onClick={onDone}>Remind me later</button>
      </div>
    </div>
  );
}
