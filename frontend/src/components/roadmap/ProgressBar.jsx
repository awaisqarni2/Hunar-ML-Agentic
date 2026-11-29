// ProgressBar — one labelled progress bar, reused by the roadmap
// header, by every phase and by every module, so progress always
// looks the same. `value` is 0..1 (the API's overall_progress /
// phase progress / module progress). The percent is shown as text
// as well as a bar, and the bar is a real progressbar for screen
// readers. Colours come from the existing tokens (.bar-track).

export default function ProgressBar({ value, label }) {
  // Clamp to 0..100 — a bad value must never stretch the bar.
  const pct = Math.max(0, Math.min(100, Math.round((Number(value) || 0) * 100)));
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}>
        {label ? <span style={{ fontWeight: 700, fontSize: 13, color: '#CBD5E1' }}>{label}</span> : <span />}
        <span style={{ fontWeight: 800, fontSize: 13, color: pct === 100 ? 'var(--emerald-light)' : 'var(--text)' }}>
          {pct}% done
        </span>
      </div>
      <div
        className="bar-track"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label || 'Progress'}
        style={{ marginTop: 7, height: 8, borderRadius: 999, background: 'rgba(148, 163, 184, 0.14)', overflow: 'hidden' }}
      >
        <i
          style={{
            display: 'block',
            height: '100%',
            width: `${pct}%`,
            borderRadius: 999,
            background: 'linear-gradient(90deg, #10B981, #2DD4BF)',
            transition: 'width .35s ease',
          }}
        />
      </div>
    </div>
  );
}
