// Chat view: the one real conversation (GET /chat/messages/).
// Messages come from the server as {role, text, created_at}; a reply
// may carry a confirmation question (Keep old / Replace old roadmap)
// or quick-reply options (e.g. the roadmap mode question) — those
// are shown as buttons under that message and send the exact text.
// A reply may also carry suggestions (2-3 short follow-ups from the
// backend): those are shown as small buttons UNDER the latest
// assistant reply only — never above the composer (no hint text, no
// chips above the input; "+" still opens the file picker directly).
// They hide by themselves: once the user sends a new message, the
// user's message is the last one, so no assistant reply is latest
// and no buttons show until the next reply arrives.
// Hunar never shows which model answered. No mock conversations,
// no demo cards: an empty chat is a real empty state.

import React, { useEffect, useRef, useState } from 'react';
import { mergeMessageSources } from '../markdown.js';
import ChatMessageRenderer from '../components/ChatMessageRenderer.jsx';
import { ChatRoadmapProgressCard, LiveThinkingCard } from '../components/ChatWorkflowCard.jsx';

// The exact answers the backend expects for a roadmap confirmation.
const KEEP_BOTH = 'Keep old';
const REPLACE_OLD = 'Replace old roadmap';
const ADD_SEPARATE = 'Add as separate roadmap';

function AssistantCopyButton({ text }) {
  const [copied, setCopied] = useState(false);

  function handleCopy() {
    if (!text) return;
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="hunar-msg-action-btn"
      title="Copy response"
      aria-label="Copy response"
    >
      {copied ? '✓ Copied' : '⧉ Copy'}
    </button>
  );
}

// Friendly label for an option button — but the EXACT backend text
// is always sent, so the backend always recognises it.
function optionLabel(opt) {
  if (/confirm\s*&\s*build/i.test(opt)) return '✓ Confirm & Build';
  if (/industry standard/i.test(opt)) return 'Industry Standard';
  if (/customis|customiz/i.test(opt)) return 'Customised';
  if (/80\/20/i.test(opt)) return 'Important 80/20';
  if (/custom/i.test(opt)) return 'Custom';
  if (/detail/i.test(opt)) return 'Detailed';
  return opt;
}

export default function ChatView({
  activeChat,
  onSendQuickPrompt,
  onNavigate,
  sending,
  pendingConfirmation,
  pendingNote,
  pendingOptions,
  activeGeneration,
  onGenerationDone,
}) {
  const messagesEndRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [activeChat?.messages, sending, pendingConfirmation, pendingOptions, pendingNote]);

  const messages = activeChat?.messages || [];

  const confirmButtons = (
    <div className="flex flex-wrap gap-2 pt-1">
      <button
        type="button"
        disabled={sending}
        onClick={() => onSendQuickPrompt(REPLACE_OLD)}
        className="px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer"
      >
        OK, build (replace)
      </button>
      <button
        type="button"
        disabled={sending}
        onClick={() => onSendQuickPrompt(KEEP_BOTH)}
        className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-800 text-xs font-semibold text-slate-200 transition cursor-pointer"
      >
        No (keep old)
      </button>
      <button
        type="button"
        disabled={sending}
        onClick={() => onSendQuickPrompt(ADD_SEPARATE)}
        className="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition cursor-pointer"
      >
        {ADD_SEPARATE}
      </button>
    </div>
  );

  if (messages.length === 0 && !pendingConfirmation && !pendingNote) {
    return (
      <section
        id="view-chat"
        className="tab-view flex-1 flex flex-col justify-between max-w-4xl w-full mx-auto px-4 md:px-6 pt-6 pb-36"
      >
        <div id="chat-stream" className="space-y-6">
          <div className="py-12 flex flex-col items-center text-center space-y-4 max-w-lg mx-auto animate-in fade-in duration-300">
            <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-700 flex items-center justify-center text-slate-950 font-black text-2xl shadow-xl shadow-emerald-500/20">
              H
            </div>
            <div>
              <h3 className="text-xl font-bold text-white">New HUNAR AI Session</h3>
              <p className="text-xs text-slate-400 mt-1">
                Ask any question or pick a starter prompt below to trigger your multi-agent co-pilot:
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full pt-4">
              {['What should I do today?', 'Show me my roadmap', 'Check my progress', 'What is my plan for today?'].map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => onSendQuickPrompt(q)}
                  className="p-3 rounded-2xl bg-slate-900/90 hover:bg-slate-800 border border-slate-800 hover:border-emerald-500/40 text-left transition text-xs font-medium text-slate-300 hover:text-white flex items-center justify-between cursor-pointer"
                >
                  <span>{q}</span>
                  <i data-lucide="arrow-right" className="w-3.5 h-3.5 text-emerald-400"></i>
                </button>
              ))}
            </div>
          </div>
        </div>
        <div ref={messagesEndRef} />
      </section>
    );
  }

  return (
    <section
      id="view-chat"
      className="tab-view flex-1 flex flex-col justify-between max-w-4xl w-full mx-auto px-4 md:px-6 pt-6 pb-36"
    >
      <div id="chat-stream" className="space-y-6">
        <div className="flex items-center justify-center my-2">
          <div className="h-px bg-slate-800 flex-1"></div>
          <span className="px-4 py-1 rounded-full bg-slate-900/90 border border-slate-800 text-[11px] font-semibold text-slate-400 tracking-wider uppercase">
            {activeChat?.badge || 'Chat with Hunar'}
          </span>
          <div className="h-px bg-slate-800 flex-1"></div>
        </div>

        {messages.map((msg, index) => {
          if (msg.sender === 'user') {
            return (
              <div key={index} className="flex flex-col items-end gap-1 group">
                <div className="bg-gradient-to-r from-slate-900 to-hunar-userBubble border border-slate-800 text-slate-100 rounded-2xl rounded-tr-xs px-5 py-3 max-w-xl shadow-md">
                  <p className="text-sm whitespace-pre-wrap">{msg.text}</p>
                </div>
              </div>
            );
          }

          const sources = mergeMessageSources(msg.text, msg.sources);

          return (
            <div key={index} className="flex flex-col items-start gap-2.5 max-w-3xl w-full group">
              <div className="w-full space-y-3 text-slate-100">
                {/* Assistant replies render directly on the canvas with rich
                    editorial markdown, #1D2227 code blocks, tables & links. */}
                <ChatMessageRenderer text={msg.text} />

                {/* Clickable Resource Reference Links */}
                {sources.length > 0 && (
                  <div className="hunar-sources-wrap">
                    <div className="hunar-sources-label">Sources</div>
                    <div className="hunar-sources-list">
                      {sources.map((src) => (
                        <a
                          key={src.url}
                          href={src.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="hunar-source-chip"
                          title={src.url}
                        >
                          <span className="hunar-source-domain">{src.domain}</span>
                          <span className="hunar-source-title">{src.title}</span>
                          <span aria-hidden="true" className="hunar-source-arrow">↗</span>
                        </a>
                      ))}
                    </div>
                  </div>
                )}

                {/* Subtle editorial toolbar (Copy + timestamp) */}
                {msg.text && (
                  <div className="hunar-msg-toolbar">
                    <AssistantCopyButton text={msg.text} />
                    {msg.time && <span className="text-[11px] text-slate-500">{msg.time}</span>}
                  </div>
                )}

                {/* A confirmation question with its two quick-reply answers. */}
                {msg.confirmation && (
                  <div className="pt-1 space-y-2">
                    <p className="text-xs text-slate-300">
                      {msg.confirmation.question || `Replace the old roadmap with "${msg.confirmation.goal}", or keep the one you have?`}
                    </p>
                    {confirmButtons}
                  </div>
                )}

                {/* A reply with quick-reply options (e.g. the roadmap
                    mode question) shows them as buttons that send
                    the exact text. They sit in the message itself —
                    never above the composer. */}
                {msg.options && msg.options.length > 0 && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {msg.options.map((opt) => (
                      <button
                        key={opt}
                        type="button"
                        disabled={sending}
                        onClick={() => onSendQuickPrompt(opt)}
                        className="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition cursor-pointer"
                      >
                        {optionLabel(opt)}
                      </button>
                    ))}
                  </div>
                )}

                {/* Navigation action buttons (e.g. View Roadmap, View Today's Tasks) */}
                {msg.actions && msg.actions.length > 0 && onNavigate && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {msg.actions.map((act) => (
                      <button
                        key={`${act.route}-${act.label}`}
                        type="button"
                        onClick={() => onNavigate(act.route)}
                        className="px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-bold transition cursor-pointer"
                      >
                        {act.label}
                      </button>
                    ))}
                  </div>
                )}
                {/* In-chat live roadmap creation workflow (SSE + See Roadmap button when finished) */}
                {msg.generation && (
                  <ChatRoadmapProgressCard
                    generation={msg.generation}
                    onNavigate={onNavigate}
                    onComplete={onGenerationDone}
                  />
                )}
              </div>
              {/* Follow-up suggestions: small buttons UNDER this reply,
                  and only when this is the latest message in the chat.
                  The moment the user sends a new message, that user
                  message is the latest one, so these buttons hide —
                  and the next reply brings its own fresh set. Each
                  button sends its exact text as the user's next
                  message. History messages carry no suggestions, so
                  only a fresh reply ever shows them. */}
              {index === messages.length - 1 && msg.suggestions && msg.suggestions.length > 0 && (
                <div className="pt-1">
                  <p className="text-[10px] font-semibold tracking-wide uppercase text-slate-500 pb-1.5">Suggested</p>
                  <div className="flex flex-wrap gap-2">
                    {msg.suggestions.map((sug) => (
                      <button
                        key={sug}
                        type="button"
                        disabled={sending}
                        onClick={() => onSendQuickPrompt(sug)}
                        className="px-3 py-1.5 rounded-full bg-slate-900 hover:bg-slate-800 border border-slate-700 hover:border-emerald-500/40 text-slate-300 hover:text-white text-xs font-medium transition cursor-pointer"
                      >
                        {sug}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {index === messages.length - 1 && msg.choices && msg.choices.length > 0 && (
                <div className="pt-1">
                  <p className="text-[10px] font-semibold tracking-wide uppercase text-emerald-400 pb-1.5">Choose one to confirm</p>
                  <div className="flex flex-wrap gap-2">
                    {msg.choices.map((ch) => (
                      <button
                        key={ch}
                        type="button"
                        disabled={sending}
                        onClick={() => onSendQuickPrompt(ch)}
                        className="px-3 py-1.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/40 text-emerald-200 text-xs font-semibold transition cursor-pointer"
                      >
                        {ch}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {msg.status === 'ai-unavailable' && (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-300 w-fit">AI unavailable</span>
              )}
              {(msg.status === 'offline' || msg.offline) && (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-500/15 border border-slate-500/30 text-slate-300 w-fit">
                  Offline{msg.as_of ? `: stored data as of ${msg.as_of}` : ''}
                </span>
              )}
              {msg.online === true && !msg.offline && (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 w-fit">Online</span>
              )}
            </div>
          );
        })}

        {/* Standalone active roadmap build (e.g. restored after page refresh while building) */}
        {activeGeneration && !messages.some((m) => m.generation?.id === activeGeneration.id) && (
          <div className="max-w-3xl w-full">
            <ChatRoadmapProgressCard
              generation={activeGeneration}
              onNavigate={onNavigate}
              onComplete={onGenerationDone}
            />
          </div>
        )}

        {/* While waiting for a reply: transparent live agent reasoning & timer (hides when response arrives). */}
        {sending && <LiveThinkingCard />}

        {/* A confirmation found on load (e.g. after a refresh) is not lost. */}
        {pendingConfirmation && (
          <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-2 max-w-2xl">
            <p className="text-sm text-slate-200">{pendingConfirmation.question}</p>
            {confirmButtons}
          </div>
        )}

        {/* A roadmap setup question found on load (skills/style/custom):
            the note tells the user what is being asked, and the style
            options come back as buttons, just like a fresh reply. */}
        {pendingNote && (
          <div className="p-4 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-2 max-w-2xl">
            <p className="text-sm text-slate-200">{pendingNote}</p>
            {pendingOptions && pendingOptions.length > 0 && (
              <div className="flex flex-wrap gap-2 pt-1">
                {pendingOptions.map((opt) => (
                  <button
                    key={opt}
                    type="button"
                    disabled={sending}
                    onClick={() => onSendQuickPrompt(opt)}
                    className="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition cursor-pointer"
                  >
                    {optionLabel(opt)}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>
    </section>
  );
}
