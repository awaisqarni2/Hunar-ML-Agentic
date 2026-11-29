// Graph view of a roadmap (Roadmap page): the SAME milestones and
// topics as the timeline, drawn as a connected graph in chronological
// order — milestones as labelled columns left to right, topics as
// nodes stacked inside their milestone, joined in order with lines
// and arrows. Plain SVG + divs, no new library. Green = done,
// blue = not done, "Next" on the next topic only. The graph scrolls
// horizontally on a narrow screen so it stays readable.

export default function RoadmapGraph({ milestones, onTopicClick, isDone, isNext }) {
  // Fixed node geometry, so the SVG connectors always line up with
  // the nodes — no DOM measuring needed.
  const NODE_W = 208;
  const NODE_H = 66;
  const GAP_Y = 12;
  const COL_GAP = 64;
  const HEAD_H = 48;

  // Flatten the milestones into positioned nodes, in order.
  const nodes = [];
  (milestones || []).forEach((m, mi) => {
    (m.items || []).forEach((item, ii) => {
      nodes.push({
        milestone: m, mi, item, ii,
        x: mi * (NODE_W + COL_GAP),
        y: HEAD_H + ii * (NODE_H + GAP_Y),
      });
    });
  });

  const colCount = (milestones || []).length;
  const width = colCount ? colCount * NODE_W + (colCount - 1) * COL_GAP : 0;
  const height = Math.max(
    ...((milestones || []).map((m) => HEAD_H + (m.items || []).length * (NODE_H + GAP_Y))),
    120,
  );

  // Smooth connector path between each topic and the next one in order:
  // straight down inside a column, smooth cubic Bezier curve across columns.
  function edgePath(a, b) {
    if (a.mi === b.mi) {
      const x = a.x + NODE_W / 2;
      return `M ${x} ${a.y + NODE_H} L ${x} ${b.y}`;
    }
    const x1 = a.x + NODE_W;
    const y1 = a.y + NODE_H / 2;
    const x2 = b.x;
    const y2 = b.y + NODE_H / 2;
    const cx = (x1 + x2) / 2;
    return `M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`;
  }

  if (!nodes.length) return <p className="empty">This roadmap has no topics yet.</p>;

  return (
    <div className="rm-graph-canvas">
      <div className="rm-graph-legend">
        <span><i className="dot g" /> Completed</span>
        <span><i className="dot b" /> In progress / Up next</span>
        <span style={{ marginLeft: 'auto', fontSize: 12 }}>Click any node to open video, docs &amp; AI Tutor</span>
      </div>
      <div className="graph-wrap">
        <div className="graph-inner" style={{ width, height }}>
          {/* Connectors sit behind the nodes. */}
          <svg width={width} height={height} className="graph-svg" aria-hidden="true">
            <defs>
              <marker id="graph-arrow" viewBox="0 0 10 10" refX="9" refY="5"
                markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748B" />
              </marker>
              <marker id="graph-arrow-done" viewBox="0 0 10 10" refX="9" refY="5"
                markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M 0 0 L 10 5 L 0 10 z" fill="#10B981" />
              </marker>
            </defs>
            {nodes.slice(0, -1).map((n, i) => {
              const completed = isDone(n.item);
              return (
                <path
                  key={i}
                  d={edgePath(n, nodes[i + 1])}
                  fill="none"
                  stroke={completed ? '#10B981' : '#475569'}
                  strokeWidth="2"
                  strokeDasharray={completed ? '' : '5 4'}
                  markerEnd={completed ? 'url(#graph-arrow-done)' : 'url(#graph-arrow)'}
                />
              );
            })}
          </svg>

          {/* Milestone column headings. */}
          {(milestones || []).map((m, mi) => (
            <div
              key={m.id || mi}
              className="graph-col-head"
              style={{ left: mi * (NODE_W + COL_GAP), width: NODE_W }}
            >
              <b>Phase {mi + 1}</b>
              <span>{m.title}</span>
            </div>
          ))}

          {/* Topic nodes: buttons, so keyboard users can open them too. */}
          {nodes.map((n) => {
            const done = isDone(n.item);
            const next = isNext(n.milestone, n.mi, n.item, n.ii);
            return (
              <button
                key={`${n.mi}-${n.ii}`}
                type="button"
                className={`graph-node${done ? ' done' : ''}${next ? ' next' : ''}`}
                style={{ left: n.x, top: n.y, width: NODE_W, height: NODE_H }}
                onClick={() => onTopicClick(n.milestone, n.mi, n.item, n.ii)}
                title={`${n.item.title} — open this topic`}
              >
                <span className="graph-node-title">{done ? '✓ ' : ''}{n.item.title}</span>
                <span className={`graph-node-st ${done ? 'g' : 'b'}`}>
                  {done ? '✓ Done' : next ? 'Next' : 'Not done'}{n.item.minutes ? ` • ${n.item.minutes} min` : ''}
                </span>
              </button>
            );
          })}
        </div>
      </div>
      <p className="sub" style={{ marginTop: 10 }}>Graph view — phases run left to right, in order. Tap any topic to open it.</p>
    </div>
  );
}
