import React, { useState, useRef, useEffect } from 'react';
import { renderMarkdown } from '../markdown.js';

export default function AssistantWidget({
  activeTab,
  activeChat,
  onSendMessage,
  onSendQuickPrompt,
  onSwitchTab,
  userProfile
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [inputText, setInputText] = useState('');
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (isOpen) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
      setTimeout(() => inputRef.current?.focus(), 100);
    }
  }, [isOpen, activeChat?.messages]);

  useEffect(() => {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      window.lucide.createIcons();
    }
  });

  const tabLabels = {
    today: "Today's Plan",
    roadmap: '84-Day Roadmap',
    dashboard: 'Multi-Agent Dashboard',
    progress: 'Skill Analytics',
    settings: 'Coach Settings',
    admin: 'Admin Dashboard'
  };

  const currentTabLabel = tabLabels[activeTab] || 'Workspace';

  // Context-aware starter suggestions for the current tab.
  // Plain, real prompts only — no mock tasks or roles.
  const tabSuggestions = {
    roadmap: [
      'Help me plan my roadmap',
      'Explain the next topic in simple words',
      'Change my daily study minutes',
      'What should I focus on this week?'
    ],
    today: [
      'What should I do today?',
      'Help me with my first task',
      'Move an unfinished task to tomorrow',
      'Give me a quick question on today’s topic'
    ],
    dashboard: [
      'How am I doing this week?',
      'What should I prioritise?',
      'Show me my latest report'
    ],
    progress: [
      'What skills need more practice?',
      'Why is my progress low?',
      'Explain my streak'
    ],
    settings: [
      'Change my daily study time to 90 min',
      'Update my career goal',
      'Change my daily minutes to 90'
    ]
  };

  const suggestions = tabSuggestions[activeTab] || [
    'What should I do next?',
    'Review my current progress'
  ];

  function handleSend() {
    if (!inputText.trim()) return;
    onSendMessage(inputText.trim());
    setInputText('');
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  }

  return (
    <>
      {/* FLOATING ACTION LAUNCHER BUTTON (Bottom-Right) */}
      {!isOpen && (
        <div className="fixed bottom-6 right-6 z-40 animate-in fade-in zoom-in duration-200">
          <button
            type="button"
            onClick={() => setIsOpen(true)}
            className="group relative flex items-center gap-2 px-3 py-2 rounded-full bg-gradient-to-r from-emerald-500 via-teal-500 to-emerald-400 hover:from-emerald-400 hover:to-teal-300 text-slate-950 font-bold text-[11px] shadow-lg shadow-emerald-500/20 hover:shadow-emerald-500/40 hover:scale-[1.03] transition-all duration-300 ring-1 ring-emerald-400/30 cursor-pointer"
            title="Open AI Supervisor Assistant"
          >
            {/* Pulsing indicator dot */}
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-slate-950 opacity-40"></span>
              <span className="relative inline-flex rounded-full h-2 w-2 bg-slate-950"></span>
            </span>

            <i data-lucide="sparkles" className="w-3.5 h-3.5"></i>
            <span className="hidden sm:inline font-bold tracking-tight">AI Assistant</span>

            {/* Context Pill Badge */}
            <span className="hidden md:inline-flex items-center px-1.5 py-0.5 rounded-full text-[9px] font-semibold bg-slate-950/20 text-slate-900 border border-slate-950/10">
              {currentTabLabel}
            </span>
          </button>
        </div>
      )}

      {/* FLOATING POPUP ASSISTANT WINDOW (Bottom-Right)
          Small screens: stretch between the side margins instead of
          a fixed 384px — w-96 + right-6 overflows a 390px phone.
          From sm: up it is the same 420px bottom-right window. */}
      {isOpen && (
        <div className="fixed bottom-4 left-4 right-4 sm:bottom-6 sm:right-6 sm:left-auto sm:w-[420px] z-50 h-[550px] max-h-[85vh] flex flex-col rounded-3xl bg-slate-900/95 backdrop-blur-2xl border border-slate-800 shadow-2xl overflow-hidden animate-in fade-in slide-in-from-bottom-5 duration-200">
          {/* Header */}
          <div className="p-4 border-b border-slate-800/80 bg-slate-950/80 flex items-center justify-between shrink-0">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-emerald-500 to-teal-400 flex items-center justify-center font-black text-slate-950 text-sm shadow-md">
                H
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h4 className="text-xs font-bold text-white tracking-tight">Supervisor Agent</h4>
                  <span className="inline-flex items-center px-1.5 py-0.2 rounded-full text-[9px] font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 gap-1">
                    <span className="w-1 h-1 rounded-full bg-emerald-400 animate-pulse"></span>
                    Online
                  </span>
                </div>
                <p className="text-[11px] text-slate-400">
                  Context: <span className="text-emerald-300 font-medium">{currentTabLabel}</span>
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  onSwitchTab('chat');
                  setIsOpen(false);
                }}
                className="p-1.5 rounded-xl hover:bg-slate-800 text-slate-400 hover:text-slate-200 transition cursor-pointer"
                title="Expand to Full Chat Page"
              >
                <i data-lucide="maximize-2" className="w-4 h-4"></i>
              </button>
              <button
                type="button"
                onClick={() => setIsOpen(false)}
                className="p-1.5 rounded-xl hover:bg-slate-800 text-slate-400 hover:text-slate-200 transition cursor-pointer"
                title="Close Assistant"
              >
                <i data-lucide="x" className="w-4 h-4"></i>
              </button>
            </div>
          </div>

          {/* Context Banner */}
          <div className="px-4 py-2 bg-emerald-500/5 border-b border-emerald-500/10 flex items-center justify-between text-[11px] text-slate-300">
            <span className="flex items-center gap-1.5">
              <i data-lucide="sparkles" className="w-3.5 h-3.5 text-emerald-400 shrink-0"></i>
              <span>Ask me to adjust, explain, or control this page.</span>
            </span>
          </div>

          {/* Messages Stream */}
          <div className="flex-1 p-4 overflow-y-auto space-y-3.5 text-xs">
            {(!activeChat?.messages || activeChat.messages.length === 0) ? (
              <div className="py-6 text-center space-y-2">
                <div className="w-10 h-10 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 flex items-center justify-center mx-auto">
                  <i data-lucide="bot" className="w-5 h-5"></i>
                </div>
                <h5 className="font-bold text-white text-xs">Supervisor Agent Ready</h5>
                <p className="text-[11px] text-slate-400 max-w-xs mx-auto">
                  I can update your {currentTabLabel.toLowerCase()}, answer technical questions, or adjust your sprint plan.
                </p>
              </div>
            ) : (
              activeChat.messages.map((msg, idx) => {
                const isUser = msg.sender === 'user';
                return (
                  <div
                    key={idx}
                    className={`flex flex-col ${isUser ? 'items-end' : 'items-start'} gap-1`}
                  >
                    {/* No name line above a reply: the text speaks for itself.
                        A tiny status pill shows only when the AI could not
                        answer (amber "AI unavailable", grey "Offline"). */}
                    <div
                      className={`p-3 rounded-2xl max-w-[85%] leading-relaxed ${
                        isUser
                          ? 'bg-hunar-userBubble text-slate-100 border border-slate-800 rounded-tr-xs'
                          : 'bg-hunar-aiBubble text-slate-200 border border-slate-800/80 rounded-tl-xs'
                      }`}
                    >
                      {isUser ? (
                        <p className="whitespace-pre-wrap">{msg.text}</p>
                      ) : (
                        <div
                          className="space-y-1.5"
                          dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.text) }}
                        />
                      )}
                    </div>
                    {!isUser && msg.status === 'ai-unavailable' && (
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-300 w-fit">AI unavailable</span>
                    )}
                    {!isUser && msg.status === 'offline' && (
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-500/10 border border-slate-500/30 text-slate-300 w-fit">Offline</span>
                    )}
                  </div>
                );
              })
            )}

            {/* Quick Context Chips */}
            <div className="pt-2">
              <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider mb-1.5">
                Suggested Actions:
              </p>
              <div className="flex flex-wrap gap-1.5">
                {suggestions.map((sug, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => {
                      onSendMessage(sug);
                    }}
                    className="px-2.5 py-1 rounded-lg bg-slate-950/80 hover:bg-slate-800 border border-slate-800 hover:border-emerald-500/40 text-[11px] text-slate-300 hover:text-emerald-300 transition text-left cursor-pointer"
                  >
                    {sug} →
                  </button>
                ))}
              </div>
            </div>

            <div ref={messagesEndRef} />
          </div>

          {/* Footer Input Bar */}
          <div className="p-3 border-t border-slate-800/80 bg-slate-950/90 shrink-0">
            <div className="flex items-center gap-2 bg-slate-900 border border-slate-800 focus-within:border-emerald-500/60 rounded-2xl p-1.5 transition">
              <input
                ref={inputRef}
                type="text"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={`Ask supervisor about ${currentTabLabel.toLowerCase()}...`}
                className="flex-1 bg-transparent px-3 py-1 text-xs text-slate-100 placeholder-slate-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleSend}
                className="w-8 h-8 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-400 hover:from-emerald-400 hover:to-teal-300 text-slate-950 flex items-center justify-center shrink-0 shadow-md transition cursor-pointer"
                title="Send Message"
              >
                <i data-lucide="arrow-up" className="w-4 h-4 font-bold"></i>
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
