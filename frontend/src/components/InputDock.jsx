// Fixed bottom chat composer (chat tab only).
// Layout inspired by clean capsule chat docks matched to Hunar's dark-emerald palette:
//   - Bare "+" attach button (transparent default, smooth circular fade on hover)
//   - Clean center input (zero greenish focus outline/ring)
//   - Model & thinking-level selector popover ("Auto", fetched/cached models,
//     and "Thinking level": Lite / Medium / High) — auto-fetches if cache is empty
//   - Voice recording button (MediaRecorder -> POST /chat/transcribe/ with browser
//     SpeechRecognition fallback) that inserts transcribed text into the input at stop
//   - Circular emerald Send button shown when text is ready

import React, { useEffect, useRef, useState } from 'react';
import { api, apiError } from '../api.js';

const THINKING_OPTIONS = [
  { id: 'lite', label: 'Lite', hint: 'Fast & concise' },
  { id: 'medium', label: 'Medium', hint: 'Balanced speed & depth' },
  { id: 'high', label: 'High', hint: 'Deep step-by-step reasoning' },
];

function formatRecTime(seconds) {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

export default function InputDock({
  inputText,
  onInputChange,
  onSend,
  onTriggerFileUpload,
  availableModels = [],
  modelsLoading = false,
  selectedModel = 'auto',
  onSelectModel,
  thinkingLevel = 'medium',
  onSelectThinkingLevel,
  onFetchModels,
  showToast,
  sending = false,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [thinkingSubOpen, setThinkingSubOpen] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [recSeconds, setRecSeconds] = useState(0);

  const menuContainerRef = useRef(null);
  const inputRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recTimerRef = useRef(null);
  const speechRecRef = useRef(null);
  const liveTranscriptRef = useRef('');

  useEffect(() => {
    if (!menuOpen) return undefined;
    function handleOutside(e) {
      if (menuContainerRef.current && !menuContainerRef.current.contains(e.target)) {
        setMenuOpen(false);
        setThinkingSubOpen(false);
      }
    }
    function handleEsc(e) {
      if (e.key === 'Escape') {
        setMenuOpen(false);
        setThinkingSubOpen(false);
      }
    }
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, [menuOpen]);

  useEffect(() => () => {
    if (recTimerRef.current) clearInterval(recTimerRef.current);
    if (speechRecRef.current) {
      try { speechRecRef.current.stop(); } catch { /* ignore */ }
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
    }
  }, []);

  function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (inputText.trim() && !sending && !recording) {
        onSend();
      }
    }
  }

  function handleToggleModelMenu() {
    const next = !menuOpen;
    setMenuOpen(next);
    setThinkingSubOpen(false);
    if (next && (!availableModels || availableModels.length === 0) && !modelsLoading && onFetchModels) {
      onFetchModels({ silent: true });
    }
  }

  function stopTracks() {
    if (recTimerRef.current) {
      clearInterval(recTimerRef.current);
      recTimerRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  }

  function appendTranscriptToInput(transcript) {
    const clean = String(transcript || '').trim();
    if (!clean) return;
    const prev = String(inputText || '').trim();
    onInputChange(prev ? `${prev} ${clean}` : clean);
    setTimeout(() => inputRef.current?.focus(), 30);
  }

  async function finalizeRecordedBlob(blob, mimeType) {
    setTranscribing(true);
    try {
      const ext = (mimeType || '').includes('mp4') ? 'm4a' : (mimeType || '').includes('ogg') ? 'ogg' : 'webm';
      const form = new FormData();
      form.append('audio', blob, `voice-query.${ext}`);
      const { data } = await api.post('/chat/transcribe/', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      if (data?.text) {
        appendTranscriptToInput(data.text);
        return;
      }
      if (liveTranscriptRef.current.trim()) {
        appendTranscriptToInput(liveTranscriptRef.current);
        return;
      }
      showToast?.('Could not extract text from voice recording.');
    } catch (err) {
      if (liveTranscriptRef.current.trim()) {
        appendTranscriptToInput(liveTranscriptRef.current);
      } else {
        showToast?.(apiError(err) || 'Voice transcription unavailable.');
      }
    } finally {
      setTranscribing(false);
      liveTranscriptRef.current = '';
    }
  }

  async function handleToggleRecording() {
    if (transcribing) return;

    if (recording) {
      setRecording(false);
      if (speechRecRef.current) {
        try { speechRecRef.current.stop(); } catch { /* ignore */ }
        speechRecRef.current = null;
      }
      const mr = mediaRecorderRef.current;
      if (mr && mr.state !== 'inactive') {
        mr.stop();
      } else {
        stopTracks();
        if (liveTranscriptRef.current.trim()) {
          appendTranscriptToInput(liveTranscriptRef.current);
          liveTranscriptRef.current = '';
        }
      }
      return;
    }

    liveTranscriptRef.current = '';
    audioChunksRef.current = [];
    setRecSeconds(0);

    const SpeechRec = typeof window !== 'undefined'
      ? (window.SpeechRecognition || window.webkitSpeechRecognition)
      : null;

    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia && typeof window?.MediaRecorder !== 'undefined') {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        mediaStreamRef.current = stream;

        if (SpeechRec) {
          try {
            const sr = new SpeechRec();
            sr.continuous = true;
            sr.interimResults = true;
            sr.onresult = (evt) => {
              let full = '';
              for (let i = 0; i < evt.results.length; i += 1) {
                full += `${evt.results[i][0]?.transcript || ''} `;
              }
              liveTranscriptRef.current = full.trim();
            };
            sr.onerror = () => {};
            sr.start();
            speechRecRef.current = sr;
          } catch {
            // fallback strictly to backend transcription
          }
        }

        const preferredMime = window.MediaRecorder.isTypeSupported?.('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : (window.MediaRecorder.isTypeSupported?.('audio/webm') ? 'audio/webm' : '');
        const recorder = preferredMime
          ? new window.MediaRecorder(stream, { mimeType: preferredMime })
          : new window.MediaRecorder(stream);

        recorder.ondataavailable = (evt) => {
          if (evt.data && evt.data.size > 0) {
            audioChunksRef.current.push(evt.data);
          }
        };
        recorder.onstop = () => {
          const mime = recorder.mimeType || preferredMime || 'audio/webm';
          const blob = new Blob(audioChunksRef.current, { type: mime });
          audioChunksRef.current = [];
          stopTracks();
          if (blob.size > 0) {
            finalizeRecordedBlob(blob, mime);
          } else if (liveTranscriptRef.current.trim()) {
            appendTranscriptToInput(liveTranscriptRef.current);
            liveTranscriptRef.current = '';
          }
        };

        mediaRecorderRef.current = recorder;
        recorder.start(250);
        setRecording(true);
        recTimerRef.current = setInterval(() => {
          setRecSeconds((s) => s + 1);
        }, 1000);
        return;
      } catch {
        stopTracks();
        showToast?.('Microphone permission denied or unavailable.');
        return;
      }
    }

    if (SpeechRec) {
      try {
        const sr = new SpeechRec();
        sr.continuous = true;
        sr.interimResults = false;
        sr.onresult = (evt) => {
          let full = '';
          for (let i = 0; i < evt.results.length; i += 1) {
            full += `${evt.results[i][0]?.transcript || ''} `;
          }
          liveTranscriptRef.current = full.trim();
        };
        sr.onend = () => {
          setRecording(false);
          if (recTimerRef.current) {
            clearInterval(recTimerRef.current);
            recTimerRef.current = null;
          }
          if (liveTranscriptRef.current.trim()) {
            appendTranscriptToInput(liveTranscriptRef.current);
            liveTranscriptRef.current = '';
          }
        };
        sr.onerror = () => {
          setRecording(false);
          if (recTimerRef.current) {
            clearInterval(recTimerRef.current);
            recTimerRef.current = null;
          }
          showToast?.('Voice recognition could not start.');
        };
        speechRecRef.current = sr;
        sr.start();
        setRecording(true);
        recTimerRef.current = setInterval(() => setRecSeconds((s) => s + 1), 1000);
      } catch {
        showToast?.('Voice recording is not supported in this browser.');
      }
      return;
    }

    showToast?.('Voice recording is not supported in this browser.');
  }

  const activeModelObj = (availableModels || []).find((m) => m.id === selectedModel) || null;
  const activeModelLabel = selectedModel === 'auto' || !activeModelObj
    ? 'Auto'
    : (activeModelObj.short_name || activeModelObj.name);
  const activeThinkingObj = THINKING_OPTIONS.find((t) => t.id === thinkingLevel) || THINKING_OPTIONS[1];
  const hasText = Boolean(inputText && inputText.trim().length > 0);

  return (
    <div
      id="input-dock-container"
      className="fixed bottom-6 left-1/2 -translate-x-1/2 w-full max-w-2xl px-4 z-30 transition-all duration-300"
    >
      {/* Input Dock Capsule */}
      <div className="glass-dock relative rounded-full border border-slate-700/60 px-2.5 py-2 flex items-center gap-1.5 shadow-2xl">
        {/* Bare Plus Icon — transparent by default, circular surface fades in smoothly on hover */}
        <button
          id="plus-btn"
          type="button"
          onClick={() => onTriggerFileUpload()}
          title="Attach a file — PDF for your CV, .txt for a custom roadmap"
          aria-label="Attach file"
          className="hunar-dock-icon-btn w-9 h-9 rounded-full flex items-center justify-center shrink-0 text-slate-300 hover:text-white cursor-pointer"
        >
          <svg viewBox="0 0 24 24" className="w-5 h-5" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
            <path d="M12 5v14M5 12h14" />
          </svg>
        </button>

        {/* Center Text Field — no greenish focus ring or border */}
        <input
          ref={inputRef}
          id="chat-input"
          type="text"
          value={inputText}
          onChange={(e) => onInputChange(e.target.value)}
          placeholder={
            recording
              ? `Listening… (${formatRecTime(recSeconds)})`
              : transcribing
                ? 'Transcribing voice query…'
                : 'Ask Hunar anything...'
          }
          className="flex-1 min-w-0 bg-transparent px-2 text-sm text-slate-100 placeholder-slate-400 border-0 outline-none focus:outline-none focus:ring-0 focus:border-0"
          onKeyDown={handleKeyDown}
        />

        {/* Model & Thinking Level Selector */}
        <div ref={menuContainerRef} className="relative shrink-0">
          <button
            id="model-selector-btn"
            type="button"
            onClick={handleToggleModelMenu}
            title={`Model: ${activeModelObj?.name || 'Auto'} · Thinking: ${activeThinkingObj.label}`}
            className="h-8 px-3 rounded-full bg-transparent hover:bg-slate-800/80 text-xs font-semibold text-slate-200 hover:text-white flex items-center gap-1.5 transition-all duration-200 cursor-pointer"
          >
            <span>{activeModelLabel}</span>
            <svg
              viewBox="0 0 20 20"
              className={`w-3.5 h-3.5 text-slate-400 transition-transform duration-150 ${menuOpen ? 'rotate-180' : ''}`}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M5 7.5L10 12.5L15 7.5" />
            </svg>
          </button>

          {menuOpen && (
            <div className="hunar-model-popover absolute bottom-12 right-0 w-72 rounded-2xl border border-slate-700/75 bg-[#0A1220]/95 backdrop-blur-xl shadow-2xl p-1.5 z-50">
              {/* Auto option */}
              <button
                type="button"
                onClick={() => {
                  onSelectModel?.('auto');
                  setMenuOpen(false);
                }}
                className={`w-full text-left px-3 py-2 rounded-xl flex items-center justify-between gap-2 transition cursor-pointer ${
                  selectedModel === 'auto'
                    ? 'border border-emerald-500/45 bg-emerald-500/10 text-white'
                    : 'border border-transparent hover:bg-slate-800/70 text-slate-200'
                }`}
              >
                <div className="min-w-0">
                  <div className="text-xs font-bold text-white">Auto</div>
                  <div className="text-[11px] text-slate-400">Adapts to your needs</div>
                </div>
                {selectedModel === 'auto' && (
                  <span className="text-emerald-400 text-xs font-bold shrink-0">✓</span>
                )}
              </button>

              {/* Dynamic fetched/cached models */}
              <div className="mt-1 max-h-56 overflow-y-auto space-y-0.5">
                {modelsLoading && (!availableModels || availableModels.length === 0) && (
                  <div className="px-3 py-2 text-[11px] text-slate-400">
                    Fetching available models…
                  </div>
                )}
                {!modelsLoading && (!availableModels || availableModels.length === 0) && (
                  <div className="px-3 py-2 text-[11px] text-slate-400 flex items-center justify-between gap-2">
                    <span>No models cached yet.</span>
                    {onFetchModels && (
                      <button
                        type="button"
                        onClick={() => onFetchModels({ silent: false })}
                        className="text-emerald-400 font-semibold hover:underline cursor-pointer"
                      >
                        Fetch
                      </button>
                    )}
                  </div>
                )}
                {(availableModels || []).map((m) => {
                  const isActive = selectedModel === m.id;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => {
                        onSelectModel?.(m.id);
                        setMenuOpen(false);
                      }}
                      title={m.description}
                      className={`w-full text-left px-3 py-2 rounded-xl flex items-center justify-between gap-2 transition cursor-pointer ${
                        isActive
                          ? 'bg-emerald-500/10 border border-emerald-500/45 text-white'
                          : 'border border-transparent hover:bg-slate-800/70 text-slate-200'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="text-xs font-semibold text-white truncate">
                          {m.name}
                        </div>
                        <div className="text-[11px] text-slate-400 truncate">
                          {m.category ? `${m.category} · ` : ''}{m.description}
                        </div>
                      </div>
                      {isActive && (
                        <span className="text-emerald-400 text-xs font-bold shrink-0">✓</span>
                      )}
                    </button>
                  );
                })}
              </div>

              <div className="my-1.5 border-t border-slate-800" />

              {/* Thinking level row + nested/inline options */}
              <button
                type="button"
                onClick={() => setThinkingSubOpen((v) => !v)}
                className="w-full text-left px-3 py-2 rounded-xl hover:bg-slate-800/70 flex items-center justify-between gap-2 text-xs font-semibold text-slate-200 transition cursor-pointer"
              >
                <span>Thinking level</span>
                <span className="flex items-center gap-1.5 text-[11px] text-emerald-300 font-semibold">
                  <span>{activeThinkingObj.label}</span>
                  <span aria-hidden="true" className="text-slate-400">
                    {thinkingSubOpen ? '▾' : '▸'}
                  </span>
                </span>
              </button>

              {thinkingSubOpen && (
                <div className="mt-1 pl-2 pr-1 pb-1 space-y-0.5">
                  {THINKING_OPTIONS.map((opt) => {
                    const isLvl = thinkingLevel === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => {
                          onSelectThinkingLevel?.(opt.id);
                          setThinkingSubOpen(false);
                          setMenuOpen(false);
                        }}
                        className={`w-full text-left px-2.5 py-1.5 rounded-lg flex items-center justify-between gap-2 transition cursor-pointer ${
                          isLvl
                            ? 'bg-emerald-500/12 text-emerald-200'
                            : 'hover:bg-slate-800/70 text-slate-300'
                        }`}
                      >
                        <div>
                          <div className="text-xs font-semibold">{opt.label}</div>
                          <div className="text-[10.5px] text-slate-400">{opt.hint}</div>
                        </div>
                        {isLvl && <span className="text-emerald-400 text-xs font-bold">✓</span>}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Voice Recording Button (auto-transcribes into input field at end) */}
        <button
          id="voice-btn"
          type="button"
          disabled={transcribing}
          onClick={handleToggleRecording}
          title={
            recording
              ? `Stop recording (${formatRecTime(recSeconds)})`
              : transcribing
                ? 'Transcribing voice query…'
                : 'Record voice query'
          }
          aria-label={recording ? 'Stop voice recording' : 'Record voice query'}
          className={`hunar-dock-icon-btn w-9 h-9 rounded-full flex items-center justify-center shrink-0 cursor-pointer ${
            recording
              ? 'hunar-mic-recording text-rose-400 bg-rose-500/15'
              : transcribing
                ? 'text-emerald-300 animate-pulse'
                : 'text-slate-300 hover:text-white'
          }`}
        >
          {recording ? (
            <svg viewBox="0 0 24 24" className="w-4 h-4" fill="currentColor">
              <rect x="6.5" y="6.5" width="11" height="11" rx="2.2" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" className="w-4.5 h-4.5" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5 11a7 7 0 0 0 14 0" />
              <path d="M12 18v3M8.5 21h7" />
            </svg>
          )}
        </button>

        {/* Right Circular Send Button (appears when user has typed or voice-filled text) */}
        {hasText && (
          <button
            id="send-btn"
            type="button"
            disabled={sending || recording}
            onClick={onSend}
            title="Send Message"
            aria-label="Send message"
            className="w-9 h-9 rounded-full bg-gradient-to-r from-emerald-500 to-teal-400 hover:from-emerald-400 hover:to-teal-300 text-slate-950 flex items-center justify-center shrink-0 shadow-lg shadow-emerald-500/20 transition-all duration-200 focus:outline-none cursor-pointer disabled:opacity-50"
          >
            <svg viewBox="0 0 24 24" className="w-4.5 h-4.5" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 19V5M5 12l7-7 7 7" />
            </svg>
          </button>
        )}
      </div>
    </div>
  );
}
