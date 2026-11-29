// ChatWorkflowCard — clean, borderless live agent workflow indicators inside Chat:
//   1. HunarAgentLoader: Gemini-style 3-dot elastic wave loader.
//   2. LiveThinkingCard: visible ONLY while the agent is processing a query
//      (disappears cleanly as soon as the reply arrives, hiding elapsed time).
//   3. ChatRoadmapProgressCard: subscribes via SSE (with 2s polling fallback)
//      to /roadmaps/generate/<id>/stream/ right inside Chat, showing brief live
//      verbs, "Working X/Y", safe status detail, and elapsed time (`Xs` -> `1m 30sec`),
//      then hiding the timer once done and showing a `See Roadmap →` button.

import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { getAccess } from '../auth.js';

function formatElapsed(totalSeconds) {
  const sec = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}m ${s}sec`;
  }
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function sanitizeStatusText(text) {
  if (!text) return '';
  let cleaned = String(text)
    .replace(/\b(sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{8,}|gsk_[A-Za-z0-9_-]{8,}|tvly-[A-Za-z0-9_-]{8,})\b/gi, '[protected]')
    .replace(/\b(gpt-[\w.-]+|gemini-[\w.-]+|llama-[\w.-]+|claude-[\w.-]+|qwen[\w.-]*|openai|groq)\b/gi, 'assistant')
    .replace(/\s+/g, ' ')
    .trim();
  if (cleaned.length > 160) {
    cleaned = `${cleaned.slice(0, 157).trimEnd()}…`;
  }
  return cleaned;
}

function mapStageToVerb(label, pct = 0) {
  const txt = String(label || '').toLowerCase();
  if (/(search|web|youtube|video|market|job|fetch|find|discover|browse)/.test(txt)) {
    return 'Web Searching';
  }
  if (/(combin|synthes|transcript|rag|merge|source|proven|integrat|assembl)/.test(txt)) {
    return 'Combining sources';
  }
  if (/(check|critiq|audit|verif|validat|profil|analy|goal|clarif|review|inspect)/.test(txt)) {
    return 'Checking';
  }
  if (/(build|draft|modul|phase|topic|schedul|save|final|writ|sequenc|structur)/.test(txt)) {
    return 'Typing';
  }
  if (pct < 20) return 'Checking';
  if (pct < 55) return 'Web Searching';
  if (pct < 82) return 'Combining sources';
  return 'Typing';
}

export function HunarAgentLoader({ label = 'Agent working' }) {
  return (
    <span className="hunar-agent-loader" role="status" aria-label={label}>
      <span className="hunar-three-dots" aria-hidden="true">
        <span className="hunar-dot" />
        <span className="hunar-dot" />
        <span className="hunar-dot" />
      </span>
    </span>
  );
}

const THINKING_STAGES = [
  { verb: 'Checking', detail: 'Understanding your request and learning context' },
  { verb: 'Web Searching', detail: 'Looking up relevant docs and fresh references' },
  { verb: 'Combining sources', detail: 'Bringing together verified insights for your answer' },
  { verb: 'Checking', detail: 'Verifying clarity, accuracy, and next steps' },
  { verb: 'Typing', detail: 'Writing a clear, personalized response' },
];

export function LiveThinkingCard() {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const start = Date.now();
    const id = setInterval(() => {
      setElapsed(Math.max(0, Math.floor((Date.now() - start) / 1000)));
    }, 1000);
    return () => clearInterval(id);
  }, []);

  const stageIdx = elapsed < 2 ? 0 : elapsed < 6 ? 1 : elapsed < 11 ? 2 : elapsed < 16 ? 3 : 4;
  const stage = THINKING_STAGES[stageIdx];

  return (
    <div className="max-w-3xl w-full py-1 space-y-1.5">
      <div className="flex items-center flex-wrap gap-x-2.5 gap-y-1">
        <HunarAgentLoader label={`${stage.verb} — Working ${stageIdx + 1}/${THINKING_STAGES.length}`} />
        <span key={stage.verb} className="hunar-status-swap hunar-verb-shimmer text-sm font-semibold">
          {stage.verb}
        </span>
        <span className="text-[11px] font-medium text-slate-400 bg-slate-900/70 border border-slate-800/90 px-2 py-0.5 rounded-full">
          Working {stageIdx + 1}/{THINKING_STAGES.length}
        </span>
        <span className="text-xs font-mono tabular-nums text-slate-400">
          {formatElapsed(elapsed)}
        </span>
      </div>
      <p key={stage.detail} className="hunar-status-swap text-xs text-slate-400 pl-0.5">
        {stage.detail}
      </p>
    </div>
  );
}

export function ChatRoadmapProgressCard({
  generation: initialGen,
  onNavigate,
  onComplete,
}) {
  const [gen, setGen] = useState(initialGen);
  const [elapsed, setElapsed] = useState(0);
  const [showSteps, setShowSteps] = useState(false);
  const [showSources, setShowSources] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const completedFiredRef = useRef(initialGen?.status === 'done');
  const timerRef = useRef(null);
  const abortRef = useRef(null);

  const genId = gen?.id;
  const status = gen?.status || 'queued';
  const isRunning = status === 'queued' || status === 'processing';

  // Live timer while building — disappears automatically when finished/failed/cancelled
  useEffect(() => {
    if (!isRunning) return undefined;
    const anchor = Date.parse(gen?.started_at || gen?.created_at || '') || Date.now();
    const updateTick = () => {
      setElapsed(Math.max(0, Math.floor((Date.now() - anchor) / 1000)));
    };
    const initId = setTimeout(updateTick, 0);
    const id = setInterval(updateTick, 1000);
    return () => {
      clearTimeout(initId);
      clearInterval(id);
    };
  }, [isRunning, gen?.started_at, gen?.created_at]);

  // SSE subscription with 2s polling fallback
  useEffect(() => {
    if (!genId || !isRunning) return undefined;
    let alive = true;

    function stopTimers() {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
    }

    function applyPayload(payload) {
      if (!alive || !payload) return;
      setGen(payload);
      if (payload.status === 'done') {
        stopTimers();
        if (!completedFiredRef.current) {
          completedFiredRef.current = true;
          if (onComplete) onComplete(payload);
        }
      } else if (payload.status === 'failed' || payload.status === 'cancelled') {
        stopTimers();
      }
    }

    function startPolling() {
      if (!alive || timerRef.current) return;
      timerRef.current = setInterval(async () => {
        try {
          const { data } = await api.get(`/roadmaps/generate/${genId}/`);
          applyPayload(data);
        } catch {
          // keep polling briefly on transient network hiccup
        }
      }, 2000);
    }

    async function subscribeSse() {
      const token = getAccess();
      const base = (api.defaults.baseURL || '/api/v1').replace(/\/$/, '');
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const res = await fetch(`${base}/roadmaps/generate/${genId}/stream/`, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          signal: controller.signal,
        });
        if (!res.ok || !res.body) {
          startPolling();
          return;
        }
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        while (alive) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const frames = buf.split('\n\n');
          buf = frames.pop() || '';
          for (const frame of frames) {
            const dataLine = frame.split('\n').find((l) => l.startsWith('data:'));
            if (!dataLine) continue;
            try {
              const payload = JSON.parse(dataLine.slice(5).trim());
              applyPayload(payload);
              if (payload.status === 'done' || payload.status === 'failed' || payload.status === 'cancelled') {
                return;
              }
            } catch {
              // ignore malformed SSE chunk
            }
          }
        }
        if (alive) startPolling();
      } catch {
        if (alive && !controller.signal.aborted) startPolling();
      }
    }

    subscribeSse();
    return () => {
      alive = false;
      stopTimers();
    };
  }, [genId, isRunning, onComplete]);

  async function handleCancel() {
    if (!genId || cancelling) return;
    setCancelling(true);
    try {
      const { data } = await api.post(`/roadmaps/generate/${genId}/cancel/`);
      if (data) setGen(data);
    } catch {
      // ignore cancel error
    } finally {
      setCancelling(false);
    }
  }

  if (!gen) return null;

  const steps = Array.isArray(gen.steps) ? gen.steps : [];
  const pct = status === 'done' ? 100 : Math.min(99, Math.max(4, Number(gen.percent || 4)));

  if (status === 'done') {
    return (
      <div className="mt-2 border-l-2 border-emerald-500/60 pl-4 py-1 space-y-2.5">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2.5">
            <span className="w-6 h-6 rounded-full bg-emerald-500/20 text-emerald-300 flex items-center justify-center text-xs font-bold shrink-0">
              ✓
            </span>
            <div>
              <div className="text-sm font-bold text-white">
                Your {gen.goal || 'personalized'} roadmap is ready
              </div>
              <div className="text-xs text-slate-400">
                Deep research, proven paths, sequencing &amp; scheduling complete.
              </div>
            </div>
          </div>
          {onNavigate && (
            <button
              type="button"
              onClick={() => onNavigate('/roadmap')}
              className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer"
            >
              See Roadmap →
            </button>
          )}
        </div>

        {steps.length > 0 && (
          <div>
            <button
              type="button"
              onClick={() => setShowSteps((v) => !v)}
              className="text-xs font-semibold text-emerald-400 hover:underline cursor-pointer"
            >
              {showSteps ? '▾ Hide agent research steps' : `▸ Show agent research steps (${steps.length})`}
            </button>
            {showSteps && (
              <div className="mt-2 space-y-1.5 pl-1 border-l border-slate-800">
                {steps.map((s, idx) => (
                  <div key={idx} className="text-xs pl-2.5">
                    <span className="text-emerald-400 mr-1.5">✓</span>
                    <span className="text-slate-200 font-medium">{sanitizeStatusText(s.label)}</span>
                    {s.note && <span className="text-slate-400"> — {sanitizeStatusText(s.note)}</span>}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  if (status === 'failed' || status === 'cancelled') {
    const safeError = sanitizeStatusText(gen.error);
    return (
      <div className="mt-2 border-l-2 border-rose-500/60 pl-4 py-1 text-xs text-rose-200 space-y-1">
        <div className="font-bold">
          {status === 'cancelled' ? 'Roadmap build cancelled' : 'Could not finish roadmap build'}
        </div>
        {safeError && <div className="text-rose-300/90">{safeError}</div>}
      </div>
    );
  }

  const totalSteps = steps.length || 10;
  const doneCount = steps.filter((s) => s.status === 'done').length;
  const activeIndex = steps.findIndex((s) => s.status === 'active' || gen.current_step === s.label);
  const workingStep = steps.length > 0
    ? (activeIndex >= 0 ? activeIndex + 1 : Math.min(totalSteps, doneCount + 1))
    : Math.min(10, Math.max(1, Math.ceil(pct / 10)));
  const activeStep = steps[activeIndex] || steps[doneCount] || null;
  const briefVerb = mapStageToVerb(activeStep?.label || gen.current_step || '', pct);
  const safeDetail = sanitizeStatusText(
    activeStep?.note || activeStep?.label || gen.current_step || `Building ${gen.goal || 'personalized'} roadmap`,
  );

  return (
    <div className="mt-2 border-l-2 border-emerald-500/40 pl-4 py-1 space-y-2.5">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center flex-wrap gap-x-2.5 gap-y-1 min-w-0">
          <HunarAgentLoader label={`${briefVerb} — Working ${workingStep}/${totalSteps}`} />
          <span key={briefVerb} className="hunar-status-swap hunar-verb-shimmer text-sm font-semibold">
            {briefVerb}
          </span>
          <span className="text-[11px] font-medium text-slate-300 bg-slate-900/75 border border-slate-800 px-2 py-0.5 rounded-full">
            Working {workingStep}/{totalSteps}
          </span>
          <span className="text-xs font-mono tabular-nums text-slate-400">
            {formatElapsed(elapsed)}
          </span>
        </div>
        <button
          type="button"
          disabled={cancelling}
          onClick={handleCancel}
          className="text-[11px] font-semibold text-rose-300 hover:text-rose-200 px-2 py-0.5 rounded-lg bg-rose-500/10 border border-rose-500/30 cursor-pointer disabled:opacity-50"
        >
          {cancelling ? 'Cancelling…' : 'Cancel'}
        </button>
      </div>

      <p key={safeDetail} className="hunar-status-swap text-xs text-slate-300 leading-snug">
        {safeDetail}
      </p>

      {/* Ultra-sleek gradient progress track */}
      <div className="w-full h-1 rounded-full bg-slate-800/80 overflow-hidden">
        <div
          className="h-full rounded-full bg-gradient-to-r from-emerald-400 via-teal-300 to-sky-400 transition-all duration-300"
          style={{ width: `${pct}%` }}
        />
      </div>

      {/* Collapsible live steps & researched sources */}
      <div className="flex flex-wrap items-center gap-4 pt-0.5">
        {steps.length > 0 && (
          <button
            type="button"
            onClick={() => setShowSteps((v) => !v)}
            className="text-xs font-semibold text-slate-400 hover:text-emerald-300 cursor-pointer transition"
          >
            {showSteps ? '▾ Hide details' : `▸ Agent details (${workingStep}/${totalSteps})`}
          </button>
        )}
        {gen.notes && (gen.notes.sources_count || gen.notes.proven_path_preview) && (
          <button
            type="button"
            onClick={() => setShowSources((v) => !v)}
            className="text-xs font-semibold text-emerald-400 hover:underline cursor-pointer"
          >
            {showSources ? '▾ Hide sources' : `▸ Live sources (${gen.notes.sources_count || 0}${gen.notes.job_postings_count ? ` · ${gen.notes.job_postings_count} job signals` : ''})`}
          </button>
        )}
      </div>

      {showSteps && steps.length > 0 && (
        <div className="space-y-1.5 pt-1">
          {steps.map((s, idx) => {
            const st = s.status || 'pending';
            const isDone = st === 'done';
            const isActive = st === 'active' || gen.current_step === s.label;
            const labelTxt = sanitizeStatusText(s.label);
            const noteTxt = sanitizeStatusText(s.note);
            return (
              <div key={idx} className="flex items-start gap-2 text-xs">
                <span
                  className={
                    isDone
                      ? 'text-emerald-400 shrink-0 mt-0.5'
                      : isActive
                        ? 'text-teal-300 animate-pulse shrink-0 mt-0.5'
                        : 'text-slate-600 shrink-0 mt-0.5'
                  }
                >
                  {isDone ? '✓' : isActive ? '●' : '○'}
                </span>
                <div className="min-w-0">
                  <span className={isActive ? 'text-white font-semibold' : isDone ? 'text-slate-300' : 'text-slate-500'}>
                    {labelTxt}{isActive ? '…' : ''}
                  </span>
                  {noteTxt && (
                    <div className="text-[11px] text-slate-400 leading-snug">{noteTxt}</div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {showSources && gen.notes && (
        <div className="pt-1 space-y-1 text-xs text-slate-300">
          {Array.isArray(gen.notes.top_sources) && gen.notes.top_sources.slice(0, 4).map((src, i) => (
            <div key={i} className="truncate">
              <a href={src.url} target="_blank" rel="noreferrer" className="text-sky-300 hover:underline">
                {src.title || src.url} ↗
              </a>
            </div>
          ))}
          {Array.isArray(gen.notes.proven_path_preview?.must_have_projects) && gen.notes.proven_path_preview.must_have_projects.length > 0 && (
            <div className="text-[11px] text-slate-400 pt-1">
              Key projects found: {gen.notes.proven_path_preview.must_have_projects.join(' · ')}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
