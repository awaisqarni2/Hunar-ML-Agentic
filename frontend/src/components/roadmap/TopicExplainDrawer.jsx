// TopicExplainDrawer — LEFT-side Supervisor AI Tutor & Video Workspace sidebar.
// Opened whenever a user clicks ANY topic in a module's topic list:
//   1. Playable YouTube video at the top about the topic (plays inline on desktop & mobile Chrome)
//   2. Detailed easy-wording explanation below the video
//   3. Properly formatted syntax-highlighted code examples (#1D2227 editor box)
//   4. Practical examples, key takeaways & mini practice tip
//   5. Recommended official docs formatted as clean clickable markup title links (open in new tab)

import { useEffect, useState } from 'react';
import { api, apiError } from '../../api.js';
import { renderMarkdown } from '../../markdown.js';
import { extractYouTubeId } from '../../utils/youtube.js';
import CodeExampleBox from './CodeExampleBox.jsx';

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

export default function TopicExplainDrawer({
  drawer,
  onClose,
  roadmapId,
  milestoneIndex = 0,
  onMasteryUpdated,
}) {
  const [selectedVideoKey, setSelectedVideoKey] = useState('');
  const [playingKey, setPlayingKey] = useState('');
  const [completedActs, setCompletedActs] = useState({});
  const [activityBusy, setActivityBusy] = useState('');
  const [activityError, setActivityError] = useState('');
  const [quizAnswers, setQuizAnswers] = useState({});
  const [quizBusy, setQuizBusy] = useState(false);
  const [quizResult, setQuizResult] = useState(null);

  useEffect(() => {
    setCompletedActs({});
    setActivityBusy('');
    setActivityError('');
    setQuizAnswers({});
    setQuizBusy(false);
    setQuizResult(null);
  }, [drawer?.topic]);

  useEffect(() => {
    if (!drawer) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape' && onClose) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [drawer, onClose]);

  if (!drawer) return null;

  const { topic, moduleTitle, loading, error, data, fallbackDocs, moduleVideo } = drawer;
  const isValidHttpUrl = (u) => /^https?:\/\//i.test(String(u || '').trim());

  const studyResources = (Array.isArray(data?.study_resources) && data.study_resources.length > 0
    ? data.study_resources
    : (Array.isArray(fallbackDocs) ? fallbackDocs : [])
  ).filter((r) => r && isValidHttpUrl(r.url)).slice(0, 4);

  const youtubeResources = (Array.isArray(data?.youtube_resources) ? data.youtube_resources : [])
    .filter((yt) => yt && isValidHttpUrl(yt.url))
    .slice(0, 3);

  // Build ordered candidate videos: primary researched video first, then extra researched videos, then moduleVideo
  const videoCandidates = [];
  const seenVidIds = new Set();
  const pushVid = (v) => {
    if (!v) return;
    const vidId = v.video_id || extractYouTubeId(v.embed_url || v.url);
    if (!vidId || seenVidIds.has(vidId)) return;
    seenVidIds.add(vidId);
    const startSec = Math.max(0, Number(v.start_seconds || 0));
    videoCandidates.push({
      video_id: vidId,
      title: v.title || `${topic} — Tutorial`,
      url: v.url || `https://www.youtube.com/watch?v=${vidId}`,
      start_seconds: startSec,
      timestamp: v.timestamp || '',
    });
  };
  pushVid(data?.video);
  for (const yt of youtubeResources) pushVid(yt);
  pushVid(moduleVideo);

  const defaultVideo = videoCandidates[0] || null;
  const currentVideo = (
    videoCandidates.find((v) => `${topic}:${v.video_id}` === selectedVideoKey)
    || defaultVideo
  );
  const currentVidKey = currentVideo ? `${topic}:${currentVideo.video_id}` : '';
  const isVideoPlaying = !!currentVidKey && playingKey === currentVidKey;

  const embedUrl = currentVideo
    ? `https://www.youtube.com/embed/${currentVideo.video_id}?rel=0&controls=1&fs=1&playsinline=1&modestbranding=1${
        currentVideo.start_seconds > 0 ? `&start=${currentVideo.start_seconds}` : ''
      }${isVideoPlaying ? '&autoplay=1' : ''}`
    : '';

  const codeExamples = Array.isArray(data?.code_examples) ? data.code_examples : [];
  const examples = Array.isArray(data?.examples) ? data.examples : [];
  const learningObjectives = Array.isArray(data?.learning_objectives) ? data.learning_objectives : [];
  const activities = Array.isArray(data?.activities) ? data.activities : [];
  const nonQuizActivities = activities.filter((a) => a && a.type !== 'quiz');
  const quizActivity = activities.find((a) => a && a.type === 'quiz' && Array.isArray(a.questions) && a.questions.length > 0) || null;
  const quizQuestions = quizActivity?.questions || [];
  const allQuizAnswered = quizQuestions.length > 0 && quizQuestions.every((_, qi) => quizAnswers[qi] !== undefined);

  async function handleCompleteActivity(act) {
    if (!act?.type || activityBusy) return;
    setActivityError('');
    if (!roadmapId) {
      setCompletedActs((prev) => ({ ...prev, [act.type]: true }));
      return;
    }
    setActivityBusy(act.type);
    try {
      const { data: summary } = await api.post(`/roadmaps/${roadmapId}/activities/progress/`, {
        topic_title: topic,
        module_title: moduleTitle || topic,
        milestone_index: milestoneIndex,
        activity_type: act.type,
        status: 'completed',
        time_spent_minutes: Number(act.est_minutes || 10),
      });
      setCompletedActs((prev) => ({ ...prev, [act.type]: true }));
      if (onMasteryUpdated && summary) onMasteryUpdated(summary);
    } catch (err) {
      setActivityError(apiError(err));
    } finally {
      setActivityBusy('');
    }
  }

  async function handleSubmitQuiz() {
    if (!quizQuestions.length || !allQuizAnswered || quizBusy) return;
    setQuizBusy(true);
    setActivityError('');
    const answersList = quizQuestions.map((_, qi) => Number(quizAnswers[qi]));
    try {
      if (roadmapId) {
        const { data: res } = await api.post(`/roadmaps/${roadmapId}/quizzes/submit/`, {
          topic_title: topic,
          module_title: moduleTitle || topic,
          milestone_index: milestoneIndex,
          answers: answersList,
          questions: quizQuestions,
        });
        setQuizResult(res);
        if (res?.passed) {
          setCompletedActs((prev) => ({ ...prev, quiz: true }));
        }
        if (onMasteryUpdated && res?.summary) onMasteryUpdated(res.summary);
      } else {
        let correct = 0;
        const missed = [];
        quizQuestions.forEach((q, qi) => {
          if (Number(answersList[qi]) === Number(q.correct_index ?? 0)) {
            correct += 1;
          } else if (q.question) {
            missed.push(q.question);
          }
        });
        const localScore = Math.round((correct / quizQuestions.length) * 100);
        const passed = localScore >= 70;
        setQuizResult({
          score: localScore,
          passed,
          needs_review: !passed,
          missed_concepts: missed,
          feedback: passed
            ? `Scored ${localScore}% on ${topic}. Ready to advance.`
            : `Scored ${localScore}% on ${topic} (below 70% mastery bar). Review and retry.`,
        });
      }
    } catch (err) {
      setActivityError(apiError(err));
    } finally {
      setQuizBusy(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Explanation for ${topic}`}
      onClick={(e) => { if (e.target === e.currentTarget && onClose) onClose(); }}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 80,
        background: 'rgba(2, 6, 23, 0.65)',
        backdropFilter: 'blur(4px)',
        display: 'flex',
        justifyContent: 'flex-start',
      }}
    >
      <aside
        className="rm-explain-drawer"
        style={{
          width: 'min(580px, 94vw)',
          height: '100%',
          background: 'linear-gradient(180deg, #0D1524 0%, #090F1A 100%)',
          borderRight: '1px solid rgba(148, 163, 184, 0.22)',
          boxShadow: '12px 0 40px rgba(0, 0, 0, 0.55)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        {/* Header */}
        <div
          style={{
            padding: '16px 18px',
            borderBottom: '1px solid var(--border)',
            display: 'flex',
            alignItems: 'flex-start',
            justifyContent: 'space-between',
            gap: 12,
            flexShrink: 0,
          }}
        >
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
              <span className="pill pill-g" style={{ fontSize: 11 }}>
                ✨ Supervisor AI Tutor
              </span>
              {moduleTitle && (
                <span className="pill pill-b" style={{ fontSize: 11 }}>
                  {moduleTitle}
                </span>
              )}
            </div>
            <h2 style={{ margin: 0, fontSize: 18, lineHeight: 1.3, color: 'var(--text)', overflowWrap: 'anywhere' }}>
              {topic}
            </h2>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onClose}
            aria-label="Close topic explanation"
            style={{ flexShrink: 0 }}
          >
            ✕
          </button>
        </div>

        {/* Scrollable Body */}
        <div
          style={{
            flex: 1,
            minHeight: 0,
            overflowY: 'auto',
            padding: '16px 18px 32px',
            display: 'flex',
            flexDirection: 'column',
            gap: 16,
          }}
        >
          {loading && (
            <div style={{ padding: '16px 14px', borderRadius: 12, background: 'rgba(15, 23, 42, 0.75)', border: '1px solid rgba(16, 185, 129, 0.28)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <span className="pulse" aria-hidden="true" style={{ width: 18, height: 18 }} />
                <span style={{ fontSize: 13.5, fontWeight: 700, color: '#A7F3D0' }}>
                  Supervisor Agent researching &ldquo;{topic}&rdquo;…
                </span>
              </div>
              <p className="sub" style={{ margin: '8px 0 0', fontSize: 12.5 }}>
                Searching official docs, matching a focused video tutorial, and preparing an easy-wording explanation &amp; formatted code examples.
              </p>
            </div>
          )}

          {error && !loading && (
            <div className="error" style={{ margin: 0 }}>
              {error}
            </div>
          )}

          {/* 1. Playable YouTube Video at the TOP */}
          {!loading && currentVideo && (
            <div className="rm-drawer-video-wrap">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 8, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 11.5, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: 'var(--emerald-light)' }}>
                  ▶ Topic Video Walkthrough{currentVideo.timestamp ? ` (${currentVideo.timestamp})` : ''}
                </span>
                <a
                  href={currentVideo.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ fontSize: 12 }}
                >
                  Open on YouTube ↗
                </a>
              </div>
              <div className="rm-video-frame">
                {!isVideoPlaying ? (
                  <button
                    type="button"
                    className="rm-video-facade"
                    onClick={() => setPlayingKey(currentVidKey)}
                    aria-label={`Play topic video: ${currentVideo.title}`}
                  >
                    <img
                      src={`https://i.ytimg.com/vi/${currentVideo.video_id}/hqdefault.jpg`}
                      alt={currentVideo.title}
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
                    key={currentVidKey}
                    src={embedUrl}
                    title={currentVideo.title}
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                    referrerPolicy="strict-origin-when-cross-origin"
                    allowFullScreen
                  />
                )}
              </div>
              <p className="sub" style={{ margin: '6px 0 0', fontSize: 12.5, color: '#E2E8F0' }}>
                {currentVideo.title}
              </p>
              {videoCandidates.length > 1 && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                  {videoCandidates.map((vc, vi) => {
                    const key = `${topic}:${vc.video_id}`;
                    const active = key === currentVidKey;
                    return (
                      <button
                        key={vc.video_id}
                        type="button"
                        className={`btn btn-sm ${active ? '' : 'btn-ghost'}`}
                        style={{ padding: '4px 9px', fontSize: 11.5 }}
                        onClick={() => {
                          setSelectedVideoKey(key);
                          setPlayingKey(key);
                        }}
                      >
                        ▶ Video {vi + 1}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* 2. Detailed Easy-Wording Explanation (below video) */}
          {!loading && (data?.summary || data?.detailed_explanation) && (
            <div style={{ padding: '13px 14px', borderRadius: 12, background: 'rgba(16, 185, 129, 0.08)', border: '1px solid rgba(16, 185, 129, 0.25)' }}>
              <div style={{ fontSize: 11.5, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: 'var(--emerald-light)', marginBottom: 6 }}>
                💡 Easy Concept Explanation
              </div>
              {data?.summary && (
                <p style={{ margin: 0, fontSize: 14, lineHeight: 1.6, color: '#F1F5F9', fontWeight: 500 }}>
                  {data.summary}
                </p>
              )}
              {data?.detailed_explanation && (
                <div
                  style={{ marginTop: data?.summary ? 10 : 0, fontSize: 13.5, lineHeight: 1.65, color: '#E2E8F0', whiteSpace: 'pre-line' }}
                  dangerouslySetInnerHTML={{ __html: renderMarkdown(data.detailed_explanation) }}
                />
              )}
            </div>
          )}

          {/* 3. Formatted Code Examples (#1D2227 box matching sample) */}
          {!loading && codeExamples.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {codeExamples.map((ce, idx) => (
                <CodeExampleBox
                  key={idx}
                  title={ce.title}
                  language={ce.language || 'Python'}
                  code={ce.code}
                  explanation={ce.explanation}
                />
              ))}
            </div>
          )}

          {/* 4. Practical Scenarios / Examples */}
          {!loading && examples.length > 0 && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: '#FDBA74', marginBottom: 8 }}>
                ✨ Real-World Examples
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {examples.map((ex, idx) => (
                  <div
                    key={idx}
                    style={{
                      padding: '10px 12px',
                      borderRadius: 10,
                      background: 'rgba(249, 115, 22, 0.08)',
                      border: '1px solid rgba(249, 115, 22, 0.25)',
                      fontSize: 13,
                      lineHeight: 1.55,
                      color: '#FFEDD5',
                    }}
                    dangerouslySetInnerHTML={{ __html: renderMarkdown(ex) }}
                  />
                ))}
              </div>
            </div>
          )}

          {!loading && data?.study_tip && (
            <div style={{ padding: '12px 14px', borderRadius: 12, background: 'rgba(59, 130, 246, 0.08)', border: '1px solid rgba(59, 130, 246, 0.25)' }}>
              <div style={{ fontSize: 11.5, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: '#93C5FD', marginBottom: 4 }}>
                🛠️ Mini Practice Task
              </div>
              <p style={{ margin: 0, fontSize: 13, lineHeight: 1.55, color: '#DBEAFE' }}>
                {data.study_tip}
              </p>
            </div>
          )}

          {/* 4.5 Learning Objectives, 4-Activity Workspace & Mastery Quiz */}
          {!loading && (learningObjectives.length > 0 || activities.length > 0) && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {learningObjectives.length > 0 && (
                <div style={{ padding: '12px 14px', borderRadius: 12, background: 'rgba(15, 23, 42, 0.85)', border: '1px solid rgba(148, 163, 184, 0.22)' }}>
                  <div style={{ fontSize: 11.5, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: '#A7F3D0', marginBottom: 6 }}>
                    🎯 Learning Objectives
                  </div>
                  <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.55, color: '#E2E8F0' }}>
                    {learningObjectives.map((obj, idx) => (
                      <li key={idx}>{obj}</li>
                    ))}
                  </ul>
                </div>
              )}

              {activityError && (
                <div className="error" style={{ margin: 0 }}>
                  {activityError}
                </div>
              )}

              {nonQuizActivities.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ fontSize: 12, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: '#93C5FD' }}>
                    🧩 Guided Learning Activities
                  </div>
                  {nonQuizActivities.map((act, idx) => {
                    const done = !!completedActs[act.type];
                    const busy = activityBusy === act.type;
                    return (
                      <div
                        key={act.type || idx}
                        style={{
                          padding: '11px 13px',
                          borderRadius: 11,
                          background: done ? 'rgba(16, 185, 129, 0.09)' : 'rgba(15, 23, 42, 0.72)',
                          border: `1px solid ${done ? 'rgba(16, 185, 129, 0.35)' : 'rgba(148, 163, 184, 0.2)'}`,
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                            <span className="pill pill-b" style={{ fontSize: 10.5, textTransform: 'uppercase' }}>
                              {act.type}
                            </span>
                            <b style={{ fontSize: 13.5, color: '#F8FAFC' }}>{act.title || act.type}</b>
                            {act.est_minutes ? (
                              <span style={{ fontSize: 11.5, color: '#94A3B8' }}>• {act.est_minutes} min</span>
                            ) : null}
                          </div>
                          <button
                            type="button"
                            className={`btn btn-sm ${done ? '' : 'btn-ghost'}`}
                            disabled={busy || done}
                            onClick={() => handleCompleteActivity(act)}
                            style={{ fontSize: 11.5, padding: '4px 10px' }}
                          >
                            {busy ? 'Saving…' : done ? 'Completed ✓' : 'Mark Done'}
                          </button>
                        </div>
                        {act.instructions && (
                          <p style={{ margin: '6px 0 0', fontSize: 12.5, lineHeight: 1.5, color: '#CBD5E1' }}>
                            {act.instructions}
                          </p>
                        )}
                        {act.resource_url && isValidHttpUrl(act.resource_url) && (
                          <div style={{ marginTop: 6 }}>
                            <a
                              href={act.resource_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              style={{ fontSize: 12 }}
                            >
                              Open verified resource ↗
                            </a>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {quizActivity && (
                <div
                  style={{
                    padding: '13px 14px',
                    borderRadius: 12,
                    background: 'rgba(15, 23, 42, 0.88)',
                    border: `1px solid ${
                      quizResult
                        ? quizResult.passed
                          ? 'rgba(16, 185, 129, 0.45)'
                          : 'rgba(245, 158, 11, 0.5)'
                        : 'rgba(99, 102, 241, 0.32)'
                    }`,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 10, flexWrap: 'wrap' }}>
                    <span style={{ fontSize: 12, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: '#C7D2FE' }}>
                      📝 Diagnostic Mastery Quiz (≥70% to Master)
                    </span>
                    {quizResult && (
                      <span className={`pill ${quizResult.passed ? 'pill-g' : 'pill-a'}`} style={{ fontSize: 11.5 }}>
                        {quizResult.passed ? `Score: ${quizResult.score}% — Mastered ✓` : `Score: ${quizResult.score}% — Needs Review ⚠`}
                      </span>
                    )}
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    {quizQuestions.map((q, qi) => (
                      <div key={qi} style={{ fontSize: 13 }}>
                        <div style={{ fontWeight: 600, color: '#F1F5F9', marginBottom: 6 }}>
                          {qi + 1}. {q.question}
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          {(q.options || []).map((opt, oi) => {
                            const selected = quizAnswers[qi] === oi;
                            return (
                              <label
                                key={oi}
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: 8,
                                  padding: '6px 9px',
                                  borderRadius: 8,
                                  cursor: 'pointer',
                                  background: selected ? 'rgba(99, 102, 241, 0.18)' : 'rgba(2, 6, 23, 0.45)',
                                  border: `1px solid ${selected ? 'rgba(129, 140, 248, 0.5)' : 'rgba(148, 163, 184, 0.15)'}`,
                                  color: '#E2E8F0',
                                  fontSize: 12.5,
                                }}
                              >
                                <input
                                  type="radio"
                                  name={`hunar-quiz-${topic}-${qi}`}
                                  checked={selected}
                                  onChange={() => {
                                    setQuizAnswers((prev) => ({ ...prev, [qi]: oi }));
                                    if (quizResult) setQuizResult(null);
                                  }}
                                />
                                <span>{opt}</span>
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={!allQuizAnswered || quizBusy}
                      onClick={handleSubmitQuiz}
                    >
                      {quizBusy ? 'Grading Quiz…' : 'Submit Quiz (≥70% to Master)'}
                    </button>
                    {quizResult && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => {
                          setQuizAnswers({});
                          setQuizResult(null);
                        }}
                      >
                        Retake Quiz
                      </button>
                    )}
                  </div>

                  {quizResult && (
                    <div
                      style={{
                        marginTop: 10,
                        padding: '10px 12px',
                        borderRadius: 9,
                        background: quizResult.passed ? 'rgba(16, 185, 129, 0.1)' : 'rgba(245, 158, 11, 0.1)',
                        border: `1px solid ${quizResult.passed ? 'rgba(16, 185, 129, 0.3)' : 'rgba(245, 158, 11, 0.35)'}`,
                        fontSize: 12.5,
                        color: '#E2E8F0',
                      }}
                    >
                      <div>{quizResult.feedback}</div>
                      {Array.isArray(quizResult.missed_concepts) && quizResult.missed_concepts.length > 0 && (
                        <div style={{ marginTop: 6, color: '#FDE68A' }}>
                          Focus areas to review: {quizResult.missed_concepts.join(' · ')}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 5. Recommended Official Docs as clean title links (open in new tab, no descriptions) */}
          {!loading && studyResources.length > 0 && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 800, textTransform: 'uppercase', letterSpacing: '.6px', color: '#94A3B8', marginBottom: 8 }}>
                📚 Recommended Docs &amp; Reading
              </div>
              <ul className="rm-doc-markup-list">
                {studyResources.map((res, idx) => {
                  const host = hostOf(res.url);
                  return (
                    <li key={idx} className="rm-doc-markup-item">
                      <a
                        href={res.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rm-doc-markup-link"
                      >
                        <span>{res.title || host || res.url}</span>
                        <span aria-hidden="true">↗</span>
                      </a>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
