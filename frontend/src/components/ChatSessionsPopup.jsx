// Conversation-list popup, anchored to the chat icon in the rail.
// Same dark design language as the user popover (slate-900 panel,
// emerald accent). This component only RENDERS the list — the shell
// owns the data (GET /chat/sessions/) and every API call. Nothing
// here invents a conversation: when the list failed to load, the
// popup says so plainly instead of showing fake sessions.
// Rename editing lives here (which row is being edited + the draft
// title); the shell only runs the PATCH when the user saves.

import React, { useState, useEffect } from 'react';

// Short preview time: today shows the clock time, older messages
// show the date. A missing timestamp shows nothing at all.
function previewTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  if (sameDay) {
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

export default function ChatSessionsPopup({
  sessions,
  loading,
  error,
  activeSessionId,
  onSelect,
  onNewChat,
  onRename,
  onDelete,
  onTogglePin,
  onRetry,
  // staticLayout: render in the normal flow (full width) instead of
  // floating next to the rail chat button. The mobile drawer uses
  // this — the list sits under the Chat row inside the drawer.
  // Default false keeps the desktop rail behaviour exactly as is.
  staticLayout = false,
}) {
  // Which session is being renamed right now, and the draft title.
  // Only one row edits at a time; opening another row cancels this one.
  const [editingId, setEditingId] = useState(null);
  const [editTitle, setEditTitle] = useState('');

  // Lucide icons inside this popup (pin, pencil, trash, check, x)
  // are plain <i data-lucide> tags, so re-run the icon pass whenever
  // the list or the editing row changes.
  useEffect(() => {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      window.lucide.createIcons();
    }
  }, [sessions, editingId, loading, error]);

  function startRename(session) {
    setEditingId(session.id);
    setEditTitle(session.title || '');
  }

  function saveRename(session) {
    const title = editTitle.trim();
    setEditingId(null);
    // An empty title saves nothing — the old title stays.
    if (title && title !== session.title) {
      onRename(session.id, title);
    }
  }

  function cancelRename() {
    setEditingId(null);
  }

  return (
    <div
      id="chat-sessions-popup"
      className={
        staticLayout
          ? 'relative w-full mt-2 bg-slate-900/95 backdrop-blur-xl border border-slate-800 rounded-2xl shadow-2xl p-3 z-50'
          : 'absolute top-full left-0 mt-2 md:top-0 md:left-full md:mt-0 md:ml-3 w-72 max-w-[80vw] bg-slate-900/95 backdrop-blur-xl border border-slate-800 rounded-2xl shadow-2xl p-3 z-50 animate-in fade-in zoom-in-95 duration-150'
      }
    >
      {/* New chat: creates a session on the server and opens it empty. */}
      <button
        type="button"
        onClick={onNewChat}
        className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-sm font-bold transition cursor-pointer"
      >
        <i data-lucide="plus" className="w-4 h-4"></i> New chat
      </button>

      {/* The list itself: loading, error, empty, or the sessions. */}
      <div className="mt-2 max-h-80 overflow-y-auto space-y-1">
        {loading && (
          <p className="px-3 py-4 text-xs text-slate-400 text-center">Loading conversations…</p>
        )}

        {!loading && error && (
          <div className="px-3 py-4 text-center space-y-2">
            <p className="text-xs text-slate-400">Could not load conversations.</p>
            <button
              type="button"
              onClick={onRetry}
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 transition cursor-pointer"
            >
              Try again
            </button>
          </div>
        )}

        {!loading && !error && sessions.length === 0 && (
          <p className="px-3 py-4 text-xs text-slate-400 text-center">No conversations yet.</p>
        )}

        {!loading && !error &&
          sessions.map((session) => {
            const isActive = session.id === activeSessionId;
            const isEditing = editingId === session.id;
            const preview = session.last_message_text || '';
            return (
              <div
                key={session.id}
                onClick={() => {
                  // Clicking a row opens that conversation — unless
                  // the user is renaming it, where clicks stay here.
                  if (!isEditing) onSelect(session.id);
                }}
                className={`group flex items-start gap-2 px-3 py-2.5 rounded-xl cursor-pointer transition ${
                  isActive
                    ? 'bg-emerald-500/10 border border-emerald-500/30'
                    : 'hover:bg-slate-800/80 border border-transparent'
                }`}
              >
                {/* Pin marker: a pinned chat shows a filled pin. */}
                {session.is_pinned && (
                  <i data-lucide="pin" className="w-3.5 h-3.5 mt-0.5 shrink-0 text-emerald-400"></i>
                )}
                <div className="flex-1 min-w-0">
                  {isEditing ? (
                    // Inline rename editor: Enter or the check saves,
                    // Escape or the X cancels. Clicks inside the
                    // editor must not select the conversation.
                    <div
                      className="flex items-center gap-1"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <input
                        type="text"
                        autoFocus
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') saveRename(session);
                          if (e.key === 'Escape') cancelRename();
                        }}
                        className="flex-1 min-w-0 bg-slate-800 border border-emerald-500/50 rounded-lg px-2 py-1 text-xs text-slate-100 focus:outline-none"
                      />
                      <button
                        type="button"
                        title="Save new name"
                        onClick={() => saveRename(session)}
                        className="p-1 rounded-md text-emerald-400 hover:bg-emerald-500/10 transition cursor-pointer"
                      >
                        <i data-lucide="check" className="w-4 h-4"></i>
                      </button>
                      <button
                        type="button"
                        title="Cancel rename"
                        onClick={cancelRename}
                        className="p-1 rounded-md text-slate-400 hover:bg-slate-800 transition cursor-pointer"
                      >
                        <i data-lucide="x" className="w-4 h-4"></i>
                      </button>
                    </div>
                  ) : (
                    <>
                      <p className="text-sm font-semibold text-slate-100 truncate">
                        {session.title || 'New chat'}
                      </p>
                      <p className="text-[11px] text-slate-400 truncate">
                        {preview || `${session.message_count || 0} messages`}
                      </p>
                      {session.last_message_at && (
                        <p className="text-[10px] text-slate-500">
                          {previewTime(session.last_message_at)}
                        </p>
                      )}
                    </>
                  )}
                </div>

                {/* Row actions: rename, pin/unpin, delete. Each stops
                    the click so it never also selects the row. */}
                {!isEditing && (
                  <div className="flex items-center gap-0.5 shrink-0 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition">
                    <button
                      type="button"
                      title="Rename"
                      onClick={(e) => {
                        e.stopPropagation();
                        startRename(session);
                      }}
                      className="p-1.5 rounded-md text-slate-400 hover:text-white hover:bg-slate-700/80 transition cursor-pointer"
                    >
                      <i data-lucide="pencil" className="w-3.5 h-3.5"></i>
                    </button>
                    <button
                      type="button"
                      title={session.is_pinned ? 'Unpin' : 'Pin'}
                      onClick={(e) => {
                        e.stopPropagation();
                        onTogglePin(session);
                      }}
                      className={`p-1.5 rounded-md transition cursor-pointer ${
                        session.is_pinned
                          ? 'text-emerald-400 hover:bg-emerald-500/10'
                          : 'text-slate-400 hover:text-white hover:bg-slate-700/80'
                      }`}
                    >
                      <i data-lucide="pin" className="w-3.5 h-3.5"></i>
                    </button>
                    <button
                      type="button"
                      title="Delete"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDelete(session.id);
                      }}
                      className="p-1.5 rounded-md text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition cursor-pointer"
                    >
                      <i data-lucide="trash-2" className="w-3.5 h-3.5"></i>
                    </button>
                  </div>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
}
