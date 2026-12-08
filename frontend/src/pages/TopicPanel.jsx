// Topic side panel (Roadmap page): docked to the RIGHT of the page,
// never a centred modal — like the reference screenshots. Top to
// bottom: Done / Learning toggle, topic + milestone names, a playable
// YouTube video, doc resources, sub-topics, and an AI Tutor chat for
// THIS topic at the bottom. Closes with the X or the Escape key.
// Hunar never shows which model answered: the chat reply is shown
// as plain text, and the API's answered_by is never rendered.

import { useEffect, useState } from 'react';
import { api, apiError } from '../api.js';

// One interview question, whether the backend sent a plain string
// or an object with a question/title field.
function questionText(q) {
  if (typeof q === 'string') return q;
  return (q && (q.question || q.title || q.text)) || '';
}

// The cleaned interview-question list for one day or one topic:
// [] when the field is absent (older roadmaps carry none) —
// never a crash, never invented content.
function questionList(value) {
  if (!Array.isArray(value)) return [];
  return value.map(questionText).map((q) => q.trim()).filter(Boolean);
}
// video id out of a watch / embed / shorts / youtu.be link; anything
// else returns null and the panel shows a YouTube search link instead
// — never an embedded guessed URL.
export function youtubeEmbedUrl(url) {
  if (!url) return null;
  const m = String(url).match(
    /(?:youtube\.com\/(?:watch\?[^#]*v=|embed\/|shorts\/|v\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/,
  );
  return m ? `https://www.youtube.com/embed/${m[1]}` : null;
}

export default function TopicPanel({ panel, goal, roadmapId, onClose, onStatusChange, onOpenTopic, onOpenSubtopic }) {
  // AI Tutor chat for this topic: a small message list + input.
  // Reset whenever a different topic opens (keyed by the panel).
  const [tutorMsgs, setTutorMsgs] = useState([]);
  const [tutorText, setTutorText] = useState('');
  const [tutorSending, setTutorSending] = useState(false);
  const [tutorError, setTutorError] = useState('');
  // LLM + Tavily topic brief & deep-study resources.
  const [brief, setBrief] = useState(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [videoChoices, setVideoChoices] = useState([]);
  const [chosenVideoId, setChosenVideoId] = useState(null);
  const [videoNote, setVideoNote] = useState('');
  const [v2Lesson, setV2Lesson] = useState(null);
  const [mcqAnswers, setMcqAnswers] = useState({});
  const [mcqResult, setMcqResult] = useState(null);
  const [mcqBusy, setMcqBusy] = useState(false);

  // Close on Escape.
  useEffect(() => {
    function onKey(e) { if (e.key === 'Escape') onClose(); }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    const tid = panel?.data?.id || panel?.itemIndex;
    if (!roadmapId || !panel || panel.kind !== 'topic' || tid === undefined || tid === null) {
      setV2Lesson(null);
      return;
    }
    setMcqAnswers({});
    setMcqResult(null);
    const topicSlug = panel?.milestoneId != null && panel?.itemIndex != null
      ? `${panel.milestoneId}:${panel.itemIndex}`
      : String(tid);
    api.get(`/roadmaps/${roadmapId}/topics/${encodeURIComponent(topicSlug)}/lesson/`)
      .then((res) => { if (res?.data) setV2Lesson(res.data); })
      .catch(() => setV2Lesson(null));
  }, [roadmapId, panel?.kind, panel?.milestoneId, panel?.itemIndex, panel?.data?.id]);

  async function submitMcqQuiz(e) {
    e.preventDefault();
    if (!roadmapId || !v2Lesson) return;
    const picked = [0, 1, 2].map((i) => Number(mcqAnswers[i] ?? 0));
    setMcqBusy(true);
    try {
      const res = await api.post(
        `/roadmaps/${roadmapId}/topics/${encodeURIComponent(v2Lesson.topic_id || '0')}/quiz/answer/`,
        { answers: picked },
      );
      setMcqResult(res.data);
    } catch {
      // Keep UI responsive offline/on error
    } finally {
      setMcqBusy(false);
    }
  }
  const topicObj = panel?.kind === 'topic' ? panel.data : null;
  const isSub = panel?.subtopicIndex != null && panel?.subtopicIndex !== undefined
    && (topicObj?.subtopic || topicObj?.subtopic_index != null);
  const activeHeading = isSub
    ? (topicObj?.subtopic || topicObj?.topic || topicObj?.title)
    : (topicObj?.topic || topicObj?.title);

  // A new topic/details view clears the tutor conversation and loads the
  // Hunar AI brief + Tavily deep-study resources for this topic.
  useEffect(() => {
    setTutorMsgs([]);
    setTutorText('');
    setTutorError('');
    setBrief(null);
    setVideoChoices([]);
    setChosenVideoId(null);
    setVideoNote('');
    if (panel?.kind !== 'topic' || !activeHeading || panel?.loading) return;
    let alive = true;
    if (roadmapId && panel?.milestone?.id != null && panel?.ii != null) {
      const targetId = `${panel.milestone.id}:${panel.ii}`;
      api.get(`/roadmaps/${roadmapId}/videos/topic/${targetId}/`)
        .then((r) => {
          if (!alive) return;
          setVideoChoices(Array.isArray(r.data?.videos) ? r.data.videos : []);
          setChosenVideoId(r.data?.chosen_video_id || null);
          setVideoNote(r.data?.note || '');
        })
        .catch(() => { if (alive) setVideoChoices([]); });
    }
    setBriefLoading(true);
    api.post('/roadmaps/topic/explain/', {
      topic: activeHeading,
      milestone: panel?.milestone?.title || '',
      goal: goal || '',
      subtopics: topicObj?.sub_topics || topicObj?.subtopics || [],
    })
      .then((r) => { if (alive) setBrief(r.data || null); })
      .catch(() => { if (alive) setBrief(null); })
      .finally(() => { if (alive) setBriefLoading(false); });
    return () => { alive = false; };
  }, [panel?.kind, panel?.loading, activeHeading, panel?.subtopicIndex, panel?.milestone?.title, goal]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!panel) return null;
  const topic = panel.kind === 'topic' ? panel.data : null;
  const details = panel.kind === 'details' ? panel.data : null;

  // Ask the tutor about THIS topic: the question goes to the normal
  // chat endpoint with the topic as context, and the reply is shown
  // with no model or provider name anywhere.
  async function sendTutor(e) {
    e.preventDefault();
    const q = tutorText.trim();
    if (!q || tutorSending || !topic) return;
    setTutorSending(true);
    setTutorError('');
    setTutorText('');
    setTutorMsgs((m) => [...m, { role: 'user', text: q }]);
    try {
      const { data } = await api.post('/chat/', {
        text: `About the topic '${heading}' in my ${goal || 'career'} roadmap: ${q}`,
      });
      setTutorMsgs((m) => [...m, {
        role: 'assistant',
        // answered_by is deliberately NOT kept or shown.
        text: data.reply || 'Hunar did not answer that one — please try again.',
      }]);
    } catch (err) {
      setTutorError(apiError(err));
    } finally {
      setTutorSending(false);
    }
  }

  async function chooseVideo(video) {
    if (!roadmapId || panel?.milestone?.id == null || panel?.ii == null) return;
    const targetId = `${panel.milestone.id}:${panel.ii}`;
    try {
      const { data } = await api.put(`/roadmaps/${roadmapId}/videos/choice/`, {
        target_type: 'topic', target_id: targetId, video_id: video.video_id,
      });
      setChosenVideoId(data.chosen_video_id || video.video_id);
      setVideoNote(data.effect || '');
    } catch (err) {
      setVideoNote(apiError(err));
    }
  }

  const video = topic?.video || null;
  const embedUrl = youtubeEmbedUrl(video?.url);
  const docs = topic?.docs || [];
  const subTopics = topic?.sub_topics || topic?.subtopics || [];
  // The selected day's own content (merged into the panel data by
  // RoadmapView from the nested roadmap): its practice session,
  // interview questions and resources. Any of them may be missing
  // on older roadmaps — each section below falls back to a plain
  // note instead of crashing.
  const dayQuestions = questionList(topic?.day_interview_questions);
  const dayResources = Array.isArray(topic?.day_resources) ? topic.day_resources : [];
  const dayPractice = typeof topic?.day_practice_session === 'string' ? topic.day_practice_session.trim() : '';
  const topicQuestions = questionList(topic?.interview_questions);
  const isDone = topic?.status === 'Done';
  // A sub-topic panel shows the SUB-TOPIC as its heading (the topic
  // stays named just below it); a topic panel shows the topic.
  // The tutor asks about whichever one is on screen.
  const isSubtopic = panel.subtopicIndex != null && panel.subtopicIndex !== undefined
    && (topic?.subtopic || topic?.subtopic_index != null);
  const heading = isSubtopic ? (topic.subtopic || topic.topic || topic.title) : (topic?.topic || topic?.title);

  return (
    <>
      {/* Clicking the dimmed page behind the panel closes it. */}
      <div className="topic-panel-backdrop" onClick={onClose} aria-hidden="true" />
      <aside className="topic-panel" role="dialog" aria-modal="true" aria-label="Topic details">
        <button type="button" className="modal-close" aria-label="Close topic panel" onClick={onClose}>×</button>

        {panel.loading && (
          <>
            <h2>{panel.kind === 'details' ? 'Researching topics…' : 'Loading topic…'}</h2>
            <p className="sub">Give it a few seconds.</p>
            <div className="bar-track"><i style={{ width: '45%' }} /></div>
          </>
        )}

        {panel.error && !panel.loading && (
          <p className="error">{panel.error}</p>
        )}

        {/* ---- One topic: video, docs, sub-topics, tutor ---- */}
        {topic && !panel.loading && (
          <>
            {/* Done / Learning toggle at the top. Only shown when this
                topic is a real roadmap item (the status endpoint can
                save it); a researched-only topic has no toggle. */}
            {topic.canSetStatus && (
              <div className="tp-status" role="group" aria-label="Topic status">
                <button
                  type="button"
                  className={!isDone ? 'on-learning' : ''}
                  onClick={() => onStatusChange('Learning')}
                >📖 Learning</button>
                <button
                  type="button"
                  className={isDone ? 'on-done' : ''}
                  onClick={() => onStatusChange('Done')}
                >✓ Done</button>
              </div>
            )}

            <h2>{heading}</h2>
            <p className="sub">
              {panel.milestone?.title ? `Milestone ${panel.mi + 1} — ${panel.milestone.title}` : ''}
              {panel.day ? ` • Day ${panel.day}` : ''}
              {topic.date ? ` — ${topic.date}` : ''}
              {topic.minutes ? ` • ${topic.minutes} min` : ''}
            </p>
            {isSubtopic && (
              <p className="sub">Sub-topic of “{topic.topic || topic.title}” — it shares this topic’s video, resources and status.</p>
            )}
            {topic._localFallback && (
              <p className="sub">Showing the roadmap’s own info for this topic — the full video and resources arrive with the backend topic update.</p>
            )}
            {topic.description && <p className="tp-desc">{topic.description}</p>}

            {/* Hunar AI Brief Explanation + Tavily Deep-Study Resources */}
            <div className="tp-section" style={{ background: 'rgba(16, 185, 129, 0.07)', border: '1px solid rgba(16, 185, 129, 0.28)', borderRadius: 12, padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <h3 style={{ margin: 0, color: 'var(--emerald-light)' }}>✨ Hunar Study Brief</h3>
                {brief?.powered_by?.tavily && <span className="pill pill-g">Live Web</span>}
              </div>
              {briefLoading ? (
                <p className="sub" style={{ marginTop: 8 }}>Generating brief explanation &amp; fetching deep-study resources…</p>
              ) : brief ? (
                <>
                  <p style={{ marginTop: 8, fontSize: 13.5, lineHeight: 1.6, color: '#E2E8F0' }}>{brief.summary}</p>
                  {Array.isArray(brief.key_takeaways) && brief.key_takeaways.length > 0 && (
                    <ul className="subtopics" style={{ marginTop: 8 }}>
                      {brief.key_takeaways.map((kt, idx) => <li key={idx}>{kt}</li>)}
                    </ul>
                  )}
                  {brief.study_tip && (
                    <p style={{ marginTop: 10, fontSize: 13, color: '#A7F3D0' }}>
                      <b>💡 Self-study tip:</b> {brief.study_tip}
                    </p>
                  )}
                  {Array.isArray(brief.youtube_resources) && brief.youtube_resources.length > 0 && (
                    <div style={{ marginTop: 12 }}>
                      <p style={{ margin: '0 0 6px', fontSize: 13, fontWeight: 700 }}>▶ YouTube Tutorials</p>
                      <ul className="tp-docs" style={{ margin: 0 }}>
                        {brief.youtube_resources.map((yt, idx) => (
                          <li key={idx}>
                            <a href={yt.url} target="_blank" rel="noreferrer">{yt.title} ↗</a>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {Array.isArray(brief.study_resources) && brief.study_resources.length > 0 && (
                    <div style={{ marginTop: 12 }}>
                      <p style={{ margin: '0 0 6px', fontSize: 13, fontWeight: 700 }}>🔎 Deep-Study Resources (Tavily)</p>
                      <ul className="tp-docs" style={{ margin: 0 }}>
                        {brief.study_resources.map((sr, idx) => (
                          <li key={idx}>
                            <a href={sr.url} target="_blank" rel="noreferrer">{sr.title} ↗</a>
                            {sr.snippet && <div style={{ fontSize: 12, color: '#94A3B8', marginTop: 2 }}>{sr.snippet}</div>}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              ) : null}
            </div>

            {/* Playable video: embed ONLY a real YouTube URL. Otherwise
                show the title + channel and a YouTube search link. */}
            {video && (video.title || video.url) && (
              <div className="tp-video">
                {embedUrl ? (
                  <iframe
                    src={embedUrl}
                    title={video.title || topic.topic}
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                    allowFullScreen
                  />
                ) : (
                  <p className="empty">
                    {video.title ? <><b>{video.title}</b><br /></> : null}
                    {video.channel ? <>{video.channel}<br /></> : null}
                    <a href={video.search_url || `https://www.youtube.com/results?search_query=${encodeURIComponent(video.title || topic.topic || '')}`} target="_blank" rel="noreferrer">
                      Search YouTube for this video ↗
                    </a>
                  </p>
                )}
                {!embedUrl && video.title && (
                  <p className="sub">{video.title}{video.channel ? ` • ${video.channel}` : ''}</p>
                )}
                {embedUrl && (
                  <p className="sub">{video.title}{video.channel ? ` • ${video.channel}` : ''}</p>
                )}
              </div>
            )}

            {videoChoices.length > 0 && (
              <div className="tp-video-choices">
                <h4>Choose a video</h4>
                {videoChoices.map((choice) => {
                  const mins = Math.round((choice.duration_seconds || 0) / 60);
                  const breakdown = choice.score_breakdown || {};
                  return (
                    <div key={choice.video_id} className="tp-video-choice">
                      {choice.thumbnail_url && <img src={choice.thumbnail_url} alt="" loading="lazy" style={{ width: 96, borderRadius: 8 }} />}
                      <div>
                        <span className="pill pill-b">{choice.slot}</span>
                        {choice.language && <span className="pill pill-t">{choice.language}</span>}
                        <b>{choice.title || choice.video_id}</b>
                        <p className="sub">{choice.channel || 'Channel not stored'}{mins ? ` • ${mins} min` : ''}{choice.views ? ` • ${choice.views} views` : ''}{choice.year ? ` • ${choice.year}` : ''}</p>
                        <p className="sub">{choice.planned_minutes || mins} min total if you choose this{choice.chapter_timestamp ? ` • starts ${choice.chapter_timestamp}` : ''}</p>
                        {choice.verified_at && <p className="sub">Offline info as of {choice.verified_at}</p>}
                        <details>
                          <summary>Compare scores</summary>
                          {Object.entries(breakdown).map(([name, value]) => (
                            <div key={name}><span>{name}</span><progress max="1" value={Number(value) || 0} /></div>
                          ))}
                        </details>
                        <button type="button" onClick={() => chooseVideo(choice)} disabled={chosenVideoId === choice.video_id}>
                          {chosenVideoId === choice.video_id ? 'Chosen' : 'Choose'}
                        </button>
                        {choice.url && <a href={choice.url} target="_blank" rel="noreferrer">Open on YouTube ↗</a>}
                      </div>
                    </div>
                  );
                })}
                {videoNote && <p className="sub">{videoNote}</p>}
              </div>
            )}

            {/* Doc resources (title + link). */}
            {docs.length > 0 && (
              <div className="tp-section">
                <h3>📄 Resources</h3>
                <ul className="tp-docs">
                  {docs.map((d, i) => (
                    <li key={i}>
                      {d.url ? (
                        <a href={d.url} target="_blank" rel="noreferrer">{d.title || d.url} ↗</a>
                      ) : (
                        <span>{d.title || ''}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Sub-topics to cover, in order. Each one is clickable:
                it opens that sub-topic in this same panel (same
                video, resources and tutor, with the sub-topic as
                the heading). A sub-topic shares its topic's status,
                shown on the right. */}
            {subTopics.length > 0 && (
              <div className="tp-section">
                <h3>🧭 Sub-topics — cover them in this order</h3>
                <ol className="subtopics">
                  {subTopics.map((s, i) => {
                    const title = typeof s === 'string' ? s : (s.title || s.topic || '');
                    const st = typeof s === 'object' && s.status ? s.status : topic?.status;
                    const isCurrentSub = isSubtopic && i === panel.subtopicIndex;
                    return (
                      <li key={i}>
                        {onOpenSubtopic && !isCurrentSub ? (
                          <button type="button" className="link-btn" onClick={() => onOpenSubtopic(s, i)} title="Open this sub-topic">
                            {title}
                          </button>
                        ) : (
                          <span>{title}</span>
                        )}
                        {st ? <span className={`st ${st === 'Done' ? 'g' : 'b'}`} style={{ fontWeight: 700, marginLeft: 8 }}>{st === 'Done' ? '✓ Done' : 'Not done'}</span> : null}
                      </li>
                    );
                  })}
                </ol>
              </div>
            )}

            {topic.practice && (
              <div className="tp-section">
                <h3>✏️ Practice</h3>
                <p>{topic.practice}</p>
              </div>
            )}

            {/* The selected day's own work: practice session,
                interview questions and resources. Only shown when
                the panel was opened from a day (panel.day is set);
                each part falls back to a plain note when the day
                carries none (older roadmaps). */}
            {panel.day != null && (
              <div className="tp-section">
                <h3>📅 Day {panel.day} — practice &amp; interview</h3>
                <p><b>✏️ Practice session</b></p>
                {dayPractice ? (
                  <p>{dayPractice}</p>
                ) : (
                  <p className="empty">No practice session yet for this day.</p>
                )}
                <p><b>❓ Interview questions</b></p>
                {dayQuestions.length === 0 ? (
                  <p className="empty">No interview questions yet for this day.</p>
                ) : (
                  <ol className="subtopics">
                    {dayQuestions.map((q, i) => <li key={i}>{q}</li>)}
                  </ol>
                )}
                <p><b>📄 Resources</b></p>
                {dayResources.length === 0 ? (
                  <p className="empty">No resources listed for this day yet.</p>
                ) : (
                  <ul className="tp-docs">
                    {dayResources.map((r, i) => {
                      const rTitle = typeof r === 'string' ? r : (r.title || r.url || '');
                      const rUrl = r && typeof r === 'object' ? (r.url || '') : '';
                      return (
                        <li key={i}>
                          {rUrl ? (
                            <a href={rUrl} target="_blank" rel="noreferrer">{rTitle} ↗</a>
                          ) : (
                            <span>{rTitle}</span>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            )}

            {/* This topic's own interview questions — only when the
                panel was NOT opened from a day (the day section
                above already lists them, gathered over the day's
                topics, so showing both would repeat them). */}
            {panel.day == null && topicQuestions.length > 0 && (
              <div className="tp-section">
                <h3>❓ Interview questions</h3>
                <ol className="subtopics">
                  {topicQuestions.map((q, i) => <li key={i}>{q}</li>)}
                </ol>
              </div>
            )}

            {/* Adaptive 3-MCQ Quick Check (V2 Topic Lesson) */}
            {v2Lesson && Array.isArray(v2Lesson.mcqs) && v2Lesson.mcqs.length > 0 && (
              <div className="tp-section">
                <h3>📝 3-Question Check ({v2Lesson.level || 'Beginner'})</h3>
                {v2Lesson.common_mistake && (
                  <p className="sub"><b>Common mistake:</b> {v2Lesson.common_mistake}</p>
                )}
                <form onSubmit={submitMcqQuiz} className="space-y-3">
                  {v2Lesson.mcqs.map((q, qi) => (
                    <div key={q.id || qi} style={{ marginBottom: 10 }}>
                      <p style={{ fontWeight: 600, fontSize: 13 }}>{qi + 1}. {q.question}</p>
                      {(q.options || []).map((opt, oi) => (
                        <label key={oi} style={{ display: 'block', fontSize: 12, cursor: 'pointer', marginTop: 3 }}>
                          <input
                            type="radio"
                            name={`mcq-${qi}`}
                            checked={Number(mcqAnswers[qi] ?? -1) === oi}
                            onChange={() => setMcqAnswers((prev) => ({ ...prev, [qi]: oi }))}
                            style={{ marginRight: 6 }}
                          />
                          {opt}
                        </label>
                      ))}
                    </div>
                  ))}
                  <button type="submit" className="btn btn-sm" disabled={mcqBusy}>
                    {mcqBusy ? 'Scoring…' : 'Submit 3-MCQ Check'}
                  </button>
                </form>
                {mcqResult && (
                  <div style={{ marginTop: 10, padding: 10, borderRadius: 8, background: 'rgba(16,185,129,0.08)' }}>
                    <b>Score: {mcqResult.score}% ({mcqResult.correct}/3) — {mcqResult.mastery_status}</b>
                    {(mcqResult.results || []).map((r, ri) => (
                      <p key={ri} style={{ fontSize: 12, marginTop: 4 }}>
                        Q{ri + 1}: {r.is_correct ? '✓ Correct' : `✗ ${r.reexplain || r.explanation}`}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* AI Tutor for THIS topic, at the bottom of the panel. */}
            <div className="tp-section tp-tutor">
              <h3>🤖 AI Tutor — ask about this topic</h3>
              <div className="tutor-msgs">
                {tutorMsgs.length === 0 && (
                  <p className="empty">Stuck on “{heading}”? Ask here — Hunar answers in the context of this topic.</p>
                )}
                {tutorMsgs.map((m, i) => (
                  <div key={i} className={m.role === 'user' ? 'msg msg-u tutor-msg' : 'msg msg-a tutor-msg'}>
                    {m.text}
                  </div>
                ))}
                {tutorSending && <p className="empty">Hunar is typing…</p>}
              </div>
              {tutorError && <p className="error">{tutorError}</p>}
              <form onSubmit={sendTutor} className="tutor-form">
                <input
                  value={tutorText}
                  onChange={(e) => setTutorText(e.target.value)}
                  placeholder={`Ask about ${heading}…`}
                  aria-label="Ask the AI Tutor about this topic"
                />
                <button type="submit" className="btn btn-sm" disabled={tutorSending || !tutorText.trim()}>Ask</button>
              </form>
            </div>
          </>
        )}

        {/* ---- Milestone details: the researched topic list. Each
            topic is clickable and opens that single topic above. ---- */}
        {details && !panel.loading && (
          <>
            <h2>{details.milestone}</h2>
            <p className="sub">
              Study these topics one by one, in order. Tap one to open its video, resources and tutor.
              {details.source === 'cached' ? ' (Saved from your last look — instant.)'
                : details.source === 'offline' ? ' (From your roadmap itself — no provider answered.)'
                : ' (Researched for what job posts for this role actually ask for.)'}
            </p>
            {details.why_it_matters && (
              <div className="tp-section">
                <h3>🎯 WHY THIS MATTERS</h3>
                <p>{details.why_it_matters}</p>
              </div>
            )}
            <div className="tp-section">
              <h3>🧭 YOUR SELF-STUDY SEQUENCE — FOLLOW IT IN THIS ORDER</h3>
              <ol className="topic-list">
                {(details.sequence || details.topics || []).map((t, i) => (
                  <li key={t.topic || t.title || i} className="topic">
                    <div className="topic-num">{i + 1}</div>
                    <button type="button" className="topic-body topic-link" onClick={() => onOpenTopic(t)}>
                      <b>{t.topic || t.title}</b>
                      {t.description && <p>{t.description}</p>}
                      {(t.subtopics || []).length > 0 && (
                        <ol className="subtopics">
                          {(t.subtopics || []).map((s, si) => <li key={si}>{s}</li>)}
                        </ol>
                      )}
                      {(t.resources || []).length > 0 && (
                        <div className="topic-resources">
                          {(t.resources || []).map((r, ri) => (
                            <span key={ri}>{r.kind === 'video' ? '▶ ' : '📄 '}{r.title || r.url}</span>
                          ))}
                        </div>
                      )}
                    </button>
                  </li>
                ))}
              </ol>
            </div>
            {details.mistakes_to_avoid && (
              <div className="tp-section">
                <h3>⚠️ MISTAKES TO AVOID</h3>
                <p>{details.mistakes_to_avoid}</p>
              </div>
            )}
            {details.effective_way && (
              <div className="tp-section">
                <h3>✅ THE EFFECTIVE WAY TO COVER IT</h3>
                <p>{details.effective_way}</p>
              </div>
            )}
          </>
        )}
      </aside>
    </>
  );
}
