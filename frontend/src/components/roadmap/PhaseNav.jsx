// PhaseNav — jump links for the roadmap's phases. On desktop it is
// a sticky sidebar on the left of the content; below 768px it
// becomes a horizontal stepper across the top (same buttons, same
// order). Every phase is a real <button>, so keyboard users can
// tab to it and press Enter — clicking scrolls to that phase's
// section (each PhaseSection has id `phase-<number>`).
// The layout classes (.rm-layout, .rm-phase-nav, .rm-phases) are
// defined in the <style> below so no other CSS file is touched.

export default function PhaseNav({ phases, selectedIndex = 0, onSelectPhase }) {
  const list = Array.isArray(phases) ? phases : [];
  if (list.length === 0) return null;

  function handleSelect(idx, phaseNumber) {
    if (onSelectPhase) {
      onSelectPhase(idx, phaseNumber);
      return;
    }
    const el = document.getElementById(`phase-${phaseNumber}`);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  return (
    <>
      <style>{`
        /* Desktop: nav + content side by side, nav stuck AND independently scrollable so last phase is always reachable. */
        .rm-layout { display: flex; gap: 22px; align-items: flex-start; }
        .rm-phase-nav { width: 248px; flex-shrink: 0; position: sticky; top: 18px; max-height: calc(100vh - 36px); overflow-y: auto; padding: 16px; }
        .rm-phase-nav-head { font-size: 11.5px; font-weight: 800; letter-spacing: .8px; text-transform: uppercase; color: var(--muted); margin: 0 0 12px 4px; }
        .rm-phase-nav-list { display: flex; flex-direction: column; gap: 8px; }
        .rm-phase-nav-btn { display: flex; flex-direction: column; gap: 6px; align-items: stretch; text-align: left; width: 100%; padding: 11px 12px; border-radius: 12px; background: rgba(7, 12, 20, .55); border: 1px solid var(--border); color: var(--text); font-size: 13px; font-weight: 600; cursor: pointer; transition: border-color .15s ease, background .15s ease, transform .15s ease, box-shadow .15s ease; }
        .rm-phase-nav-btn:hover { border-color: rgba(16, 185, 129, .55); background: rgba(16, 185, 129, .06); transform: translateX(2px); }
        .rm-phase-nav-btn.is-selected { border-color: var(--emerald); background: rgba(16, 185, 129, .10); box-shadow: 0 0 0 1px rgba(16, 185, 129, .45); }
        .rm-phase-nav-btn:focus-visible { outline: 2px solid var(--emerald); outline-offset: 2px; }
        .rm-phase-nav-top { display: flex; align-items: center; gap: 8px; }
        .rm-phase-num { width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 800; flex-shrink: 0; background: var(--blue-bg); color: #93C5FD; }
        .rm-phase-num.done { background: var(--green-bg); color: var(--emerald-light); }
        .rm-phase-nav-title { flex: 1; min-width: 0; line-height: 1.3; }
        .rm-phase-nav-meta { display: flex; justify-content: space-between; color: var(--muted); font-weight: 500; font-size: 11.5px; }
        .rm-phase-mini-bar { height: 4px; border-radius: 999px; background: rgba(148, 163, 184, .14); overflow: hidden; }
        .rm-phase-mini-bar i { display: block; height: 100%; background: linear-gradient(90deg, #10B981, #2DD4BF); border-radius: 999px; }
        .rm-phases { flex: 1; min-width: 0; }
        /* Small screens: the nav becomes a smooth scroll-snap stepper
           across the top of the roadmap. */
        @media (max-width: 900px) {
          .rm-layout { flex-direction: column; gap: 14px; }
          .rm-phase-nav { width: 100%; position: static; padding: 12px; }
          .rm-phase-nav-head { margin: 0 0 8px 2px; }
          .rm-phase-nav-list {
            flex-direction: row;
            overflow-x: auto;
            scroll-snap-type: x mandatory;
            -webkit-overflow-scrolling: touch;
            padding-bottom: 4px;
            scrollbar-width: none;
          }
          .rm-phase-nav-list::-webkit-scrollbar { display: none; }
          .rm-phase-nav-btn { width: 190px; flex-shrink: 0; scroll-snap-align: start; padding: 10px; }
          .rm-phase-nav-btn:hover { transform: none; }
        }
        @media (max-width: 767px) {
          .rm-layout { gap: 10px; }
          .rm-phase-nav { padding: 8px; border-radius: 12px; margin-bottom: 0; }
          .rm-phase-nav-head { font-size: 11px; margin: 0 0 6px 2px; }
          .rm-phase-nav-list { gap: 6px; padding-bottom: 2px; }
          .rm-phase-nav-btn { width: 168px; padding: 8px 10px; font-size: 12.5px; border-radius: 10px; gap: 5px; }
        }
      `}</style>
      <nav className="rm-phase-nav card" aria-label="Roadmap phases">
        <p className="rm-phase-nav-head">Phases ({list.length})</p>
        <div className="rm-phase-nav-list">
          {list.map((p, idx) => {
            const pct = Math.round((Number(p.progress) || 0) * 100);
            const isDone = pct === 100 && (p.modules || []).length > 0;
            const isSelected = idx === selectedIndex;
            return (
              <button
                key={p.phase_number ?? idx}
                type="button"
                className={`rm-phase-nav-btn${isSelected ? ' is-selected' : ''}`}
                aria-current={isSelected ? 'step' : undefined}
                onClick={() => handleSelect(idx, p.phase_number)}
                title={`View Phase ${p.phase_number} — ${p.title}`}
              >
                <span className="rm-phase-nav-top">
                  <span className={`rm-phase-num${isDone ? ' done' : ''}`}>{isDone ? '✓' : p.phase_number}</span>
                  <span className="rm-phase-nav-title">Phase {p.phase_number} — {p.title}</span>
                </span>
                <span className="rm-phase-nav-meta">
                  <span>{(p.modules || []).length} modules</span>
                  <span>{pct}% done</span>
                </span>
                <span className="rm-phase-mini-bar" aria-hidden="true">
                  <i style={{ width: `${pct}%` }} />
                </span>
              </button>
            );
          })}
        </div>
      </nav>
    </>
  );
}
