// RoadmapHeader — the top of the roadmap page: the title (with the
// page's inline-edit controls, passed in as `titleBlock`), the
// 3-line summary, the total duration in days AND weeks, how many
// phases and modules the roadmap has, and the overall ProgressBar.
// Props: the roadmap object + overall_progress (0..1). Everything
// else is derived from the roadmap itself, so the header never
// disagrees with the phases below it.

import ProgressBar from './ProgressBar.jsx';

export default function RoadmapHeader({ roadmap, overallProgress, titleBlock, actions }) {
  if (!roadmap) return null;

  // Milestones may arrive as roadmap.milestones or .milestone_set.
  const milestones = Array.isArray(roadmap.milestones)
    ? roadmap.milestones
    : (Array.isArray(roadmap.milestone_set) ? roadmap.milestone_set : []);
  // Prefer the backend's own phases count; fall back to milestones.
  const phaseCount = Array.isArray(roadmap.phases) && roadmap.phases.length
    ? roadmap.phases.length
    : milestones.length;
  const moduleCount = Array.isArray(roadmap.phases) && roadmap.phases.length
    ? roadmap.phases.reduce((n, p) => n + (Array.isArray(p.modules) ? p.modules.length : 0), 0)
    : milestones.reduce((n, m) => n + (Array.isArray(m.items) ? m.items.length : 0), 0);
  // All durations are in days; weeks are days rounded up.
  const totalDays = roadmap.total_days
    ?? (roadmap.total_weeks ? roadmap.total_weeks * 7 : 84);
  const weeks = roadmap.estimated_duration_weeks
    ?? Math.ceil(totalDays / 7);
  // Day X of Y: prefer the API value, else week 1 = day 1.
  const currentDay = roadmap.current_day
    ?? (roadmap.current_week ? (roadmap.current_week - 1) * 7 + 1 : 1);

  return (
    <div className="card rm-hero" style={{ marginTop: 12 }}>
      <div className="top">
        <div style={{ flex: 1, minWidth: 0 }}>
          {/* The h1 + goal/title/description inline editors live in
              the page (RoadmapView) and are slotted in here, so
              there is still exactly one title on the page. */}
          {titleBlock}
        </div>
        {actions}
      </div>

      {/* KPI stat tiles: duration, phases, modules, current day. */}
      <div className="rm-stats-grid" aria-label="Roadmap overview metrics">
        <div className="rm-stat-tile">
          <small>Timeline</small>
          <strong>{totalDays} days</strong>
          <span>about {weeks} week{weeks === 1 ? '' : 's'}</span>
        </div>
        <div className="rm-stat-tile">
          <small>Structure</small>
          <strong>{phaseCount} phase{phaseCount === 1 ? '' : 's'}</strong>
          <span>{moduleCount} module{moduleCount === 1 ? '' : 's'}</span>
        </div>
        <div className="rm-stat-tile">
          <small>Current Pace</small>
          <strong>Day {currentDay} of {totalDays}</strong>
          <span>{roadmap.daily_minutes || 60} min / day</span>
        </div>
        <div className="rm-stat-tile">
          <small>Version</small>
          <strong>v{roadmap.version || 1}</strong>
          <span>{roadmap.updated_at ? `Updated ${new Date(roadmap.updated_at).toLocaleDateString()}` : 'Active plan'}</span>
        </div>
      </div>

      <div style={{ marginTop: 18 }}>
        <ProgressBar value={overallProgress} label="Overall progress" />
      </div>
    </div>
  );
}
