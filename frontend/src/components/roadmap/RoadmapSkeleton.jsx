// RoadmapSkeleton — the loading state for the roadmap page, shaped
// like the real layout (header block + phase blocks) so the page
// does not jump when the data arrives. Shown while the roadmap
// loads, instead of the old plain "Loading your roadmap…" text.
// The shimmer is a plain CSS animation on the existing dark tokens
// — no new dependency, no light mode.

export default function RoadmapSkeleton() {
  return (
    <div role="status" aria-label="Loading your roadmap">
      {/* The keyframes + block styles live here so this component
          needs no new CSS file. */}
      <style>{`
        .rm-skel { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
        .rm-skel-bar { border-radius: 8px; background: var(--card-hover); animation: rm-shimmer 1.4s ease-in-out infinite; }
        @keyframes rm-shimmer { 0%, 100% { opacity: 0.55; } 50% { opacity: 1; } }
      `}</style>
      <p className="sub" style={{ textAlign: 'center' }}>Loading your roadmap…</p>
      {/* Header block: title line, summary lines, progress bar. */}
      <div className="rm-skel" style={{ padding: 22, marginTop: 16 }}>
        <div className="rm-skel-bar" style={{ height: 28, width: '55%' }} />
        <div className="rm-skel-bar" style={{ height: 14, width: '90%', marginTop: 12 }} />
        <div className="rm-skel-bar" style={{ height: 14, width: '70%', marginTop: 8 }} />
        <div className="rm-skel-bar" style={{ height: 10, width: '100%', marginTop: 16 }} />
      </div>
      {/* Two phase blocks, each with two module rows. */}
      {[0, 1].map((p) => (
        <div key={p} className="rm-skel" style={{ padding: 22, marginTop: 16 }}>
          <div className="rm-skel-bar" style={{ height: 20, width: '40%' }} />
          <div className="rm-skel-bar" style={{ height: 14, width: '85%', marginTop: 10 }} />
          <div className="rm-skel-bar" style={{ height: 10, width: '100%', marginTop: 14 }} />
          {[0, 1].map((m) => (
            <div key={m} className="rm-skel-bar" style={{ height: 64, width: '100%', marginTop: 12 }} />
          ))}
        </div>
      ))}
    </div>
  );
}
