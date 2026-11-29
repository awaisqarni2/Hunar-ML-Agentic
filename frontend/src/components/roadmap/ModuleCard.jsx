// ModuleCard — one module inside a phase. A module IS one milestone
// item: its topics are that item's sub-topics, its days are the days
// holding that item's topic.
// Shows: title, description, difficulty badge, estimated hours,
// topics as chips (with each topic's done state), resources,
// outcomes, and the project block (only when the project is
// non-empty). A checkbox toggles the whole module done via the
// progress endpoint (optimistic — the page reverts it on error).
// The card expands (aria-expanded, keyboard accessible) to show the
// module's DAYS with the same day layout the page has always used
// (topics, practice session, interview questions, resources), and
// clicking a topic still opens the existing TopicPanel through the
// onTopic callback.

import { useEffect, useRef, useState } from 'react';
import { renderMarkdown } from '../../markdown.js';
import { extractYouTubeId } from '../../utils/youtube.js';
import ProgressBar from './ProgressBar.jsx';
import ResourceList from './ResourceList.jsx';

function formatClock(sec) {
  const total = Math.max(0, Math.floor(Number(sec) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${m}:${String(s).padStart(2, '0')}`;
}

// Pill colour for each difficulty — green = easiest, blue = middle,
// amber = hardest. Same palette as the rest of the app.
function difficultyPill(difficulty) {
  if (difficulty === 'advanced') return 'pill-a';
  if (difficulty === 'intermediate') return 'pill-b';
  return 'pill-g';
}

function difficultyLabel(difficulty) {
  if (difficulty === 'advanced') return 'Advanced';
  if (difficulty === 'intermediate') return 'Intermediate';
  return 'Beginner';
}

export default function ModuleCard({
  module,
  moduleMeta,
  milestone,
  mi,
  defaultExpanded,
  onToggleModule,
  onExplainTopic,
  onTopic,
}) {
  const [expanded, setExpanded] = useState(!!defaultExpanded);
  const [seekState, setSeekState] = useState(null); // { videoId: string, sec: number, nonce: number }
  const [selectedVideoId, setSelectedVideoId] = useState('');
  const [playingVideoId, setPlayingVideoId] = useState(null);
  const [controlsVisible, setControlsVisible] = useState(false);
  const [playerState, setPlayerState] = useState({
    videoId: '',
    playing: false,
    muted: false,
    currentTime: 0,
    duration: 0,
  });
  const videoBoxRef = useRef(null);
  const frameRef = useRef(null);
  const iframeRef = useRef(null);
  const controlsTimerRef = useRef(null);

  const moduleVideos = (() => {
    const rawList = [];
    if (moduleMeta?.video) rawList.push(moduleMeta.video);
    if (Array.isArray(moduleMeta?.videos)) rawList.push(...moduleMeta.videos);
    const out = [];
    const seen = new Set();
    for (const v of rawList) {
      if (!v) continue;
      const vidId = v.video_id || extractYouTubeId(v.embed_url || v.url);
      if (!vidId || seen.has(vidId)) continue;
      seen.add(vidId);
      out.push({
        ...v,
        video_id: vidId,
        embed_url: v.embed_url || `https://www.youtube.com/embed/${vidId}?rel=0`,
        url: v.url || `https://www.youtube.com/watch?v=${vidId}`,
      });
      if (out.length >= 3) break;
    }
    return out;
  })();

  const primaryVideo = moduleVideos[0] || null;
  const activeVideo = moduleVideos.find((v) => v.video_id === selectedVideoId) || primaryVideo;
  const activeVidId = activeVideo?.video_id || '';

  useEffect(() => {
    const onMessage = (e) => {
      if (e.origin !== 'https://www.youtube.com' && e.origin !== 'https://www.youtube-nocookie.com') return;
      if (!iframeRef.current || e.source !== iframeRef.current.contentWindow) return;
      let msg = e.data;
      if (typeof msg === 'string') {
        try {
          msg = JSON.parse(msg);
        } catch {
          return;
        }
      }
      if (!msg || (msg.event !== 'infoDelivery' && msg.event !== 'initialDelivery') || !msg.info) return;
      const info = msg.info;
      setPlayerState((prev) => {
        const sameVid = prev.videoId === activeVidId;
        const nextDuration = info.duration != null ? Number(info.duration) || 0 : (sameVid ? prev.duration : 0);
        const nextTime = info.currentTime != null ? Number(info.currentTime) || 0 : (sameVid ? prev.currentTime : 0);
        const nextMuted = typeof info.muted === 'boolean' ? info.muted : (sameVid ? prev.muted : false);
        const nextPlaying = info.playerState != null
          ? info.playerState === 1
          : (sameVid ? prev.playing : false);
        return {
          videoId: activeVidId,
          playing: nextPlaying,
          muted: nextMuted,
          currentTime: nextTime,
          duration: nextDuration,
        };
      });
    };
    window.addEventListener('message', onMessage);
    return () => {
      window.removeEventListener('message', onMessage);
      if (controlsTimerRef.current) clearTimeout(controlsTimerRef.current);
    };
  }, [activeVidId]);

  if (!module) return null;

  const done = !!module.done;
  // The milestone item behind this module (module N = item N-1),
  // used for the "no days yet" fallback row below.
  const item = milestone && Array.isArray(milestone.items)
    ? milestone.items[(module.module_number || 1) - 1]
    : null;
  // Per-topic done state: match each topic name against the
  // sub-topics of this module's days (and of its milestone item) —
  // a topic is done when its sub-topic is Done. Anything that does
  // not match is shown as not done; nothing is guessed.
  const subDone = {};
  const collectSubs = (subs) => {
    for (const s of subs || []) {
      const title = typeof s === 'string' ? s : (s.title || s.topic || '');
      if (title) subDone[title.toLowerCase()] = s.status === 'Done' || !!s.done;
    }
  };
  for (const day of module.days || []) {
    for (const t of day.topics || []) collectSubs(t.subtopics || t.sub_topics);
  }
  if (item) collectSubs(item.subtopics || item.sub_topics);

  const topics = Array.isArray(moduleMeta?.topics) && moduleMeta.topics.length
    ? moduleMeta.topics
    : (Array.isArray(module.topics) ? module.topics : []);
  const videoTopics = Array.isArray(moduleMeta?.video_topics) ? moduleMeta.video_topics : [];
  const missingTopics = Array.isArray(moduleMeta?.missing_topics) ? moduleMeta.missing_topics : [];
  // Single unified list of all unique topics in this module in strict
  // student learning sequence:
  // prefers backend-sequenced `moduleMeta.ordered_topics` when provided,
  // with an identical client-side fallback for older payloads.
  const unifiedTopics = (() => {
    if (Array.isArray(moduleMeta?.ordered_topics) && moduleMeta.ordered_topics.length > 0) {
      return moduleMeta.ordered_topics
        .filter((entry) => entry && entry.title)
        .map((entry) => ({
          title: String(entry.title).trim(),
          inVideo: !!entry.in_video,
          startSeconds: Number(entry.start_seconds || 0),
          timestamp: entry.timestamp || '',
        }));
    }
    const normalize = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
    const vtList = videoTopics
      .filter((vt) => vt && vt.title)
      .map((vt) => ({
        title: String(vt.title).trim(),
        norm: normalize(vt.title),
        startSeconds: Number(vt.start_seconds || 0),
        timestamp: vt.timestamp || '00:00',
      }));
    const findVideoMatch = (title) => {
      const n = normalize(title);
      if (!n) return null;
      return vtList.find((v) => v.norm === n || v.norm.includes(n) || n.includes(v.norm)) || null;
    };
    const merged = [];
    const seen = new Set();
    const addEntry = (rawTitle, forcedVideo = null) => {
      const title = typeof rawTitle === 'string' ? rawTitle.trim() : String(rawTitle?.title || '').trim();
      const key = title.toLowerCase();
      if (!title || seen.has(key)) return;
      seen.add(key);
      const match = forcedVideo || findVideoMatch(title);
      merged.push({
        title,
        inVideo: !!match,
        startSeconds: match ? match.startSeconds : 0,
        timestamp: match ? match.timestamp : '',
      });
    };
    for (const t of topics) addEntry(t);
    for (const m of missingTopics) addEntry(m);
    for (const vt of vtList) addEntry(vt.title, vt);
    return merged;
  })();
  const outcomes = Array.isArray(module.outcomes) ? module.outcomes : [];
  const hours = module.estimated_hours;
  const learningMins = moduleMeta?.learning_minutes
    ?? (hours != null ? Math.round(Number(hours) * 60) : null);
  const video = activeVideo;
  const videoSummary = moduleMeta?.video_summary || '';
  const transcriptExtracted = !!moduleMeta?.transcript_extracted;
  const docsList = (Array.isArray(moduleMeta?.docs) && moduleMeta.docs.length
    ? moduleMeta.docs
    : (Array.isArray(module.resources) ? module.resources.filter((r) => r && r.type !== 'video') : [])
  ).slice(0, 4);
  const itemIdx = (module.module_number || 1) - 1;
  // Standard concise module name: "M1: Python for AI Engineer"
  // (strips verbose "Module 1 —" prefixes or colon-separated subtopic dumps)
  const rawDisplayTitle = (moduleMeta?.clean_title || module.title || '').trim();
  const displayTitle = rawDisplayTitle
    .replace(/^(?:module\s*\d+\s*[-—:–]\s*|m\d+\s*[-—:–]\s*)/i, '')
    .split(/:\s+|\s+[—–-]\s+/)[0]
    .trim() || rawDisplayTitle;
  const displayHours = learningMins != null
    ? Math.round((learningMins / 60) * 10) / 10
    : hours;

  const embedBase = video?.embed_url || '';
  const videoId = activeVidId;
  const isPlaying = !!videoId && playingVideoId === videoId;
  const activeSeek = seekState && seekState.videoId === videoId ? seekState : null;
  const activePlayerState = playerState.videoId === videoId
    ? playerState
    : { videoId, playing: false, muted: false, currentTime: 0, duration: 0 };

  const activeEmbedUrl = (() => {
    if (!embedBase) return '';
    try {
      const parsed = new URL(embedBase);
      parsed.searchParams.set('rel', '0');
      parsed.searchParams.set('controls', '1');
      parsed.searchParams.set('fs', '1');
      parsed.searchParams.set('playsinline', '1');
      parsed.searchParams.set('modestbranding', '1');
      parsed.searchParams.set('enablejsapi', '1');
      if (typeof window !== 'undefined' && window.location?.origin) {
        parsed.searchParams.set('origin', window.location.origin);
      }
      if (isPlaying || activeSeek) {
        parsed.searchParams.set('autoplay', '1');
      }
      if (activeSeek) {
        parsed.searchParams.set('start', String(activeSeek.sec));
      }
      return parsed.toString();
    } catch {
      const sep = embedBase.includes('?') ? '&' : '?';
      const baseWithMobile = `${embedBase}${sep}controls=1&fs=1&playsinline=1&modestbranding=1&enablejsapi=1`;
      if (activeSeek) return `${baseWithMobile}&start=${activeSeek.sec}&autoplay=1`;
      if (isPlaying) return `${baseWithMobile}&autoplay=1`;
      return baseWithMobile;
    }
  })();

  function sendPlayerCommand(func, args = []) {
    const win = iframeRef.current?.contentWindow;
    if (!win) return;
    try {
      win.postMessage(JSON.stringify({ event: 'command', func, args }), '*');
    } catch {
      // ignore cross-origin postMessage failures
    }
  }

  function subscribeToPlayer() {
    const postListen = () => {
      const win = iframeRef.current?.contentWindow;
      if (!win) return;
      try {
        win.postMessage(JSON.stringify({ event: 'listening', channel: 'widget' }), '*');
      } catch {
        // ignore cross-origin postMessage failures
      }
    };
    postListen();
    setTimeout(postListen, 600);
  }

  function revealMobileControls(autoHideMs = 0) {
    setControlsVisible(true);
    if (controlsTimerRef.current) {
      clearTimeout(controlsTimerRef.current);
      controlsTimerRef.current = null;
    }
    if (autoHideMs > 0) {
      controlsTimerRef.current = setTimeout(() => {
        setControlsVisible(false);
      }, autoHideMs);
    }
  }

  function togglePlayPause() {
    revealMobileControls(3500);
    if (videoId && !isPlaying) {
      setPlayingVideoId(videoId);
      setPlayerState((prev) => ({ ...prev, videoId, playing: true }));
      return;
    }
    if (activePlayerState.playing) {
      sendPlayerCommand('pauseVideo');
      setPlayerState((prev) => ({ ...prev, videoId, playing: false }));
    } else {
      sendPlayerCommand('playVideo');
      setPlayerState((prev) => ({ ...prev, videoId, playing: true }));
    }
  }

  function seekRelative(deltaSec) {
    revealMobileControls(3500);
    const targetSec = Math.max(0, Math.floor((activePlayerState.currentTime || 0) + deltaSec));
    if (videoId && !isPlaying) {
      jumpToTimestamp(targetSec);
      return;
    }
    sendPlayerCommand('seekTo', [targetSec, true]);
    setPlayerState((prev) => ({ ...prev, videoId, currentTime: targetSec }));
  }

  function handleScrub(secValue) {
    revealMobileControls(3500);
    const sec = Math.max(0, Number(secValue) || 0);
    if (videoId && !isPlaying) {
      jumpToTimestamp(sec);
      return;
    }
    sendPlayerCommand('seekTo', [sec, true]);
    setPlayerState((prev) => ({ ...prev, videoId, currentTime: sec }));
  }

  function toggleMute() {
    revealMobileControls(3500);
    if (videoId && !isPlaying) setPlayingVideoId(videoId);
    const nextMuted = !activePlayerState.muted;
    sendPlayerCommand(nextMuted ? 'mute' : 'unMute');
    setPlayerState((prev) => ({ ...prev, videoId, muted: nextMuted }));
  }

  function toggleFullscreen() {
    revealMobileControls(3500);
    if (typeof document === 'undefined') return;
    if (document.fullscreenElement) {
      document.exitFullscreen?.().catch(() => {});
      return;
    }
    const target = frameRef.current || iframeRef.current;
    target?.requestFullscreen?.().catch(() => {});
  }

  function jumpToTimestamp(startSec) {
    const sec = Math.max(0, Number(startSec) || 0);
    const targetVid = primaryVideo?.video_id || videoId;
    if (targetVid) {
      setSelectedVideoId(targetVid);
      setPlayingVideoId(targetVid);
      setPlayerState((prev) => ({ ...prev, videoId: targetVid, playing: true, currentTime: sec }));
      setSeekState({ videoId: targetVid, sec, nonce: Date.now() });
    }
    if (videoBoxRef.current) {
      videoBoxRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  return (
    <article className={`rm-module-card${done ? ' is-done' : ''}`} aria-label={`M${module.module_number}: ${displayTitle}`}>
      {/* Header row: checkbox + standard M1: Title + Day X - Y + realistic learning time + badges. */}
      <div className="rm-mod-head" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <input
          type="checkbox"
          checked={done}
          onChange={(e) => onToggleModule && onToggleModule(module, e.target.checked)}
          aria-label={`Mark module "${displayTitle}" as done`}
          style={{ width: 20, height: 20, marginTop: 2, accentColor: 'var(--emerald)', flexShrink: 0, cursor: 'pointer' }}
        />
        <h3 className="rm-mod-title" style={{ flex: '1 1 160px', minWidth: 0, fontSize: 15.5, fontWeight: 700, margin: 0, overflowWrap: 'anywhere', color: done ? 'var(--emerald-light)' : 'var(--text)' }}>
          {done ? '✓ ' : ''}M{module.module_number}: {displayTitle}
        </h3>
        <div className="rm-mod-pills" style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          {moduleMeta?.day_range && <span className="pill pill-b">{moduleMeta.day_range}</span>}
          {learningMins != null && (
            <span className="pill pill-b">
              ⏱ {learningMins} min{displayHours != null ? ` (${displayHours}h)` : ''}
            </span>
          )}
          {moduleMeta && (
            <span className={`pill ${moduleMeta.must_have ? 'pill-g' : 'pill-a'}`}>
              {moduleMeta.must_have ? 'Must-have' : 'Optional'}
            </span>
          )}
          <span className={`pill ${difficultyPill(module.difficulty)}`}>{difficultyLabel(module.difficulty)}</span>
          {done && <span className="pill pill-g">✓ Done</span>}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            aria-expanded={expanded}
            aria-label={expanded ? `Collapse ${displayTitle}` : `Expand ${displayTitle}`}
            onClick={() => setExpanded((v) => !v)}
            style={{ padding: '4px 8px', minWidth: 28, lineHeight: 1 }}
            title={expanded ? 'Collapse module' : 'Expand module'}
          >
            {expanded ? '▾' : '▸'}
          </button>
        </div>
      </div>

      {moduleMeta?.why_this && (
        <div className="rm-mod-why">
          <b>💡 Why this?</b> {moduleMeta.why_this.replace(/^why this:\s*/i, '')}
          {moduleMeta.confidence && <span className="pill pill-b">Confidence: {moduleMeta.confidence}</span>}
          {Array.isArray(moduleMeta.evidence) && moduleMeta.evidence.slice(0, 3).map((ev, i) => (
            <span key={i} className="pill pill-t">{typeof ev === 'string' ? ev : (ev.claim || ev.title || 'Evidence')}</span>
          ))}
        </div>
      )}

      {module.description && (
        <p
          className="sub"
          style={{ marginTop: 8, whiteSpace: 'pre-line' }}
          dangerouslySetInnerHTML={{ __html: renderMarkdown(module.description) }}
        />
      )}

      <div style={{ marginTop: 10 }}>
        <ProgressBar value={module.progress ?? (done ? 1 : 0)} label="Module progress" />
      </div>

      {/* Prerequisites, when the backend lists any. */}
      {Array.isArray(module.prerequisites) && module.prerequisites.length > 0 && (
        <p className="sub" style={{ marginTop: 10 }}>
          <b>Before you start:</b> {module.prerequisites.join(', ')}
        </p>
      )}

      {expanded && (
        <div className="rm-mod-body">
          {/* 1. Embedded Recommended YouTube Video Player (only when a verified video is matched) */}
          {activeEmbedUrl && (
            <div ref={videoBoxRef} className="rm-video-box">
              <div className="tp-video" style={{ marginTop: 0 }}>
                <div
                  ref={frameRef}
                  className={`rm-video-frame${controlsVisible ? ' controls-visible' : ''}`}
                  onMouseEnter={() => revealMobileControls(0)}
                  onMouseLeave={() => {
                    if (controlsTimerRef.current) clearTimeout(controlsTimerRef.current);
                    setControlsVisible(false);
                  }}
                  onTouchStart={() => revealMobileControls(3500)}
                >
                  {videoId && !isPlaying ? (
                    <button
                      type="button"
                      className="rm-video-facade"
                      onClick={() => {
                        revealMobileControls(3500);
                        setPlayingVideoId(videoId);
                        setPlayerState((prev) => ({ ...prev, videoId, playing: true }));
                      }}
                      aria-label={`Play video: ${video?.title || displayTitle}`}
                    >
                      <img
                        src={`https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`}
                        alt={video?.title || displayTitle}
                        className="rm-video-thumb"
                        loading="lazy"
                        onError={(e) => { e.currentTarget.style.display = 'none'; }}
                      />
                      <span className="rm-video-play-btn" aria-hidden="true">
                        <svg viewBox="0 0 68 48" width="68" height="48">
                          <path
                            d="M66.52 7.74c-.78-2.93-2.49-5.41-5.42-6.19C55.79.13 34 0 34 0S12.21.13 6.9 1.55c-2.93.78-4.63 3.26-5.42 6.19C.06 13.05 0 24 0 24s.06 10.95 1.48 16.26c.78 2.93 2.49 5.41 5.42 6.19C12.21 47.87 34 48 34 48s21.79-.13 27.1-1.55c2.93-.78 4.64-3.26 5.42-6.19C67.94 34.95 68 24 68 24s-.06-10.95-1.48-16.26z"
                            fill="#FF0000"
                          />
                          <path d="M45 24 27 14v20" fill="#FFFFFF" />
                        </svg>
                      </span>
                    </button>
                  ) : (
                    <iframe
                      ref={iframeRef}
                      key={activeSeek ? `${videoId}-${activeSeek.sec}-${activeSeek.nonce}` : `${videoId || embedBase}-play`}
                      src={activeEmbedUrl}
                      title={video?.title || displayTitle}
                      onLoad={subscribeToPlayer}
                      allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                      referrerPolicy="strict-origin-when-cross-origin"
                      allowFullScreen
                    />
                  )}
                  {/* Mobile hover/focus video control bar (hidden on desktop >= 768px) */}
                  <div
                    className="rm-video-controls"
                    role="group"
                    aria-label="Mobile video playback controls"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <input
                      type="range"
                      className="rm-vc-range"
                      aria-label="Seek video position"
                      min={0}
                      max={activePlayerState.duration > 0 ? Math.floor(activePlayerState.duration) : 100}
                      value={Math.min(
                        Math.floor(activePlayerState.currentTime || 0),
                        activePlayerState.duration > 0 ? Math.floor(activePlayerState.duration) : 100,
                      )}
                      onChange={(e) => handleScrub(e.target.value)}
                    />
                    <div className="rm-vc-row">
                      <button
                        type="button"
                        className="rm-vc-btn"
                        onClick={togglePlayPause}
                        aria-label={isPlaying && activePlayerState.playing ? 'Pause video' : 'Play video'}
                        title={isPlaying && activePlayerState.playing ? 'Pause' : 'Play'}
                      >
                        {isPlaying && activePlayerState.playing ? '⏸' : '▶'}
                      </button>
                      <button
                        type="button"
                        className="rm-vc-btn"
                        onClick={() => seekRelative(-10)}
                        aria-label="Rewind 10 seconds"
                        title="Back 10s"
                      >
                        -10s
                      </button>
                      <button
                        type="button"
                        className="rm-vc-btn"
                        onClick={() => seekRelative(10)}
                        aria-label="Forward 10 seconds"
                        title="Forward 10s"
                      >
                        +10s
                      </button>
                      <span className="rm-vc-time">
                        {activePlayerState.duration > 0
                          ? `${formatClock(activePlayerState.currentTime)} / ${formatClock(activePlayerState.duration)}`
                          : (isPlaying ? 'Playing' : 'Tap ▶ to play')}
                      </span>
                      <button
                        type="button"
                        className="rm-vc-btn"
                        onClick={toggleMute}
                        aria-label={activePlayerState.muted ? 'Unmute video' : 'Mute video'}
                        title={activePlayerState.muted ? 'Unmute' : 'Mute'}
                      >
                        {activePlayerState.muted ? '🔇' : '🔊'}
                      </button>
                      <button
                        type="button"
                        className="rm-vc-btn"
                        onClick={toggleFullscreen}
                        aria-label="Toggle fullscreen"
                        title="Fullscreen"
                      >
                        ⛶
                      </button>
                    </div>
                  </div>
                </div>
                <div className="rm-video-meta">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    {video.title && <p className="sub" style={{ margin: 0, fontSize: 12.5 }}>{video.title}</p>}
                    {video.url && (
                      <a href={video.url} target="_blank" rel="noreferrer" style={{ fontSize: 12 }}>
                        Watch on YouTube ↗
                      </a>
                    )}
                  </div>
                  {video.selection_reason && (
                    <p className="sub" style={{ margin: '4px 0 0', fontSize: 11.5, color: '#A7F3D0' }}>
                      ✓ {video.selection_reason}
                    </p>
                  )}
                  {moduleVideos.length > 1 && (
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                      {moduleVideos.map((mv, vi) => {
                        const isActiveVid = mv.video_id === videoId;
                        return (
                          <button
                            key={mv.video_id}
                            type="button"
                            className={`btn btn-sm ${isActiveVid ? '' : 'btn-ghost'}`}
                            style={{ padding: '4px 10px', fontSize: 11.5 }}
                            onClick={() => {
                              setSelectedVideoId(mv.video_id);
                              setPlayingVideoId(mv.video_id);
                              setSeekState(null);
                              setPlayerState((prev) => ({ ...prev, videoId: mv.video_id, playing: true, currentTime: 0 }));
                            }}
                            title={mv.title || `Switch to Video ${vi + 1}`}
                          >
                            ▶ Video {vi + 1}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* 2. Brief Description of the Video / Module */}
          {videoSummary && (
            <div className="rm-day-learn" style={{ marginTop: 0 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 4 }}>
                <b>📝 Brief Description</b>
                <span className="pill pill-b" style={{ fontSize: 11 }}>
                  {transcriptExtracted ? 'From video transcript' : 'Researched brief'}
                </span>
              </div>
              <div>{videoSummary}</div>
            </div>
          )}

          {/* 3. Single Unified List: Topics in Module (N)
              - Orange-highlighted topics are discussed in the YouTube video (click jumps to timestamp)
              - Non-video topics open the right-side explanation + examples + docs/YouTube sidebar */}
          {unifiedTopics.length > 0 && (
            <div className="rm-day-topics-box" style={{ marginTop: 0 }}>
              <div className="rm-day-topics-label" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span>Topics in Module ({unifiedTopics.length}):</span>
                <span style={{ fontSize: 11, fontWeight: 600, color: '#94A3B8', textTransform: 'none', letterSpacing: 0 }}>
                  Click any topic for AI lesson &amp; examples
                  {activeEmbedUrl && unifiedTopics.some((t) => t.inVideo) ? ' · ▶ jumps video' : ''}
                </span>
              </div>
              <ol className="rm-day-topics-list">
                {unifiedTopics.map((ut, ti) => {
                  const isTopicDone = !!subDone[ut.title.toLowerCase()];
                  const isInVideo = ut.inVideo && !!activeEmbedUrl;
                  const isActiveTs = isInVideo && activeSeek && activeSeek.sec === ut.startSeconds;
                  const openTopicLesson = () => {
                    if (onExplainTopic) {
                      onExplainTopic({
                        topic: ut.title,
                        moduleTitle: displayTitle,
                        notInVideo: !isInVideo,
                        fallbackDocs: docsList,
                        moduleVideo: isInVideo && (primaryVideo?.video_id || videoId)
                          ? {
                              video_id: primaryVideo?.video_id || videoId,
                              url: primaryVideo?.url || video?.url || `https://www.youtube.com/watch?v=${primaryVideo?.video_id || videoId}`,
                              title: primaryVideo?.title || video?.title || displayTitle,
                              start_seconds: ut.startSeconds,
                              timestamp: ut.timestamp,
                            }
                          : null,
                      });
                    } else if (isInVideo) {
                      jumpToTimestamp(ut.startSeconds);
                    } else if (item && onTopic) {
                      onTopic(milestone, mi, item, itemIdx);
                    }
                  };
                  return (
                    <li key={ti}>
                      <div
                        className="rm-day-topic-btn rm-topic-row"
                        style={
                          isInVideo
                            ? {
                                background: isActiveTs ? 'rgba(249, 115, 22, 0.22)' : 'rgba(249, 115, 22, 0.11)',
                                borderColor: isActiveTs ? 'rgba(249, 115, 22, 0.65)' : 'rgba(249, 115, 22, 0.35)',
                              }
                            : undefined
                        }
                      >
                        <button
                          type="button"
                          className="rm-topic-row-main"
                          onClick={openTopicLesson}
                          title="Open Supervisor AI Tutor: video, easy explanation, code examples & docs"
                        >
                          <span
                            className="rm-day-topic-num"
                            style={
                              isInVideo
                                ? { background: 'rgba(249, 115, 22, 0.24)', color: '#FED7AA' }
                                : undefined
                            }
                          >
                            {isTopicDone ? '✓' : ti + 1}
                          </span>
                          <span className="rm-day-topic-text">{ut.title}</span>
                        </button>
                        {isInVideo && (
                          <button
                            type="button"
                            className="pill rm-topic-ts-btn"
                            onClick={() => jumpToTimestamp(ut.startSeconds)}
                            title={`Jump module video to ${ut.timestamp}`}
                            style={{
                              fontSize: 11,
                              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
                              flexShrink: 0,
                              background: 'rgba(249, 115, 22, 0.22)',
                              border: '1px solid rgba(249, 115, 22, 0.45)',
                              color: '#FED7AA',
                              cursor: 'pointer',
                            }}
                          >
                            ▶ {ut.timestamp}
                          </button>
                        )}
                        <button
                          type="button"
                          className="rm-topic-open-arrow"
                          onClick={openTopicLesson}
                          aria-label={`Learn ${ut.title} with AI Tutor`}
                        >
                          ›
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </div>
          )}

          {/* 4. Official Docs & Study Resources */}
          {docsList.length > 0 && (
            <div>
              <p className="sub" style={{ margin: '0 0 4px' }}><b>📄 Docs &amp; Study Resources</b></p>
              <ResourceList resources={docsList} />
            </div>
          )}

          {/* 5. Outcomes & Hands-on Project */}
          {outcomes.length > 0 && (
            <div>
              <p className="sub" style={{ margin: '0 0 4px' }}><b>🎯 By the end of this module you will be able to:</b></p>
              <ul className="subtopics" style={{ margin: 0 }}>
                {outcomes.map((o, i) => <li key={i}>{typeof o === 'string' ? o : (o.title || '')}</li>)}
              </ul>
            </div>
          )}
          {module.project && (
            <div className="rm-mod-project">
              <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.55, color: '#A7F3D0' }}>
                <b>🛠️ Module Project:</b> {module.project}
              </p>
            </div>
          )}
          <p className="sub" style={{ margin: 0, fontSize: 12 }}>
            📅 Your Progress Tracker automatically divides this module ({learningMins || 60} min · {moduleMeta?.day_range || 'auto-paced'}) into daily tasks on the <b>Today</b> tab based on your daily study time.
          </p>
        </div>
      )}
    </article>
  );
}
