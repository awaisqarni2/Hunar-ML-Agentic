// Hunar workspace shell (dark design: #070C14 / emerald #10B981,
// slim icon rail, Tailwind + Lucide via CDN in index.html).
// This file OWNS the auth flow and the chat sessions:
//
// - Auth states: 'login' (AuthGateway) -> 'ready' (the workspace),
//   or 'pin-lock' (a refresh token exists but no unlocked access
//   token — the PIN screen only, no API calls until unlocked).
//   Register collects the 6-digit PIN in the form itself (never a
//   goal); the backend requires pin + pin2 at register.
// - The workspace renders ONLY when unlocked, so a locked session can
//   never fire profile/admin requests in a loop (Fix 1).
// - Chat is the user's sessions (GET /chat/sessions/): the rail
//   chat icon opens the conversation list, picking one loads its
//   messages (GET /chat/sessions/<id>/), and sending posts the
//   active session's id to POST /chat/. With no session picked, the
//   default session is used, exactly as the old flat history was.
// - Roadmap builds are synchronous now: POST /roadmaps/ (and the chat
//   roadmap flow) returns the finished roadmap directly. There is NO
//   job polling anywhere in this file.
// - The admin dashboard is a SEPARATE page (/admin, Fix 4): this
//   shell never renders admin content. The rail's admin entry just
//   navigates there.

import React, { useState, useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import AuthGateway from './AuthGateway.jsx';
import PinLock from '../pages/PinLock.jsx';
import NavigationRail from './NavigationRail.jsx';
import InputDock from './InputDock.jsx';
import AssistantWidget from './AssistantWidget.jsx';
import ChatView from '../pages/ChatView.jsx';
import TodayView from '../pages/TodayView.jsx';
import RoadmapView from '../pages/RoadmapView.jsx';
import DashboardView from '../pages/DashboardView.jsx';
import HomeView from '../pages/HomeView.jsx';
import SettingsView from '../pages/SettingsView.jsx';
import {
  api, apiError, asList,
  adminCheckCached, setAdminCheck, clearAdminCheck,
} from '../api.js';
import { isUnlocked, setTokens, clearTokens, lockSession, getRefresh } from '../auth.js';
import {
  loadCachedModels,
  loadSelectedModel,
  loadThinkingLevel,
  saveCachedModels,
  saveSelectedModel,
  saveThinkingLevel,
} from '../modelsCache.js';

// The two exact answers the backend expects for a roadmap confirmation.
const KEEP_BOTH = 'Keep old';
const REPLACE_OLD = 'Replace old roadmap';
const MAX_FILE_BYTES = 5 * 1024 * 1024; // 5 MB, same limit as the backend

// One empty chat: the real history loads from GET /chat/messages/.
// There is no mock conversation and no localStorage copy of chats.
function emptyChat() {
  return {
    id: 'main',
    title: 'Chat with Hunar',
    badge: 'Career Session',
    timestamp: '',
    editing: false,
    messages: [],
  };
}

export default function HunarCareerCoach() {
  const location = useLocation();
  const navigate = useNavigate();

  // Auth state: 'login' | 'pin-lock' | 'ready'.
  // On load: unlocked token -> ready; refresh token only -> PIN
  // screen; nothing -> login. Nothing here trusts a localStorage
  // "authenticated" flag — only a real unlocked token counts.
  const [authStep, setAuthStep] = useState(() => {
    if (isUnlocked()) return 'ready';
    if (getRefresh()) return 'pin-lock';
    return 'login';
  });
  const isAuthenticated = authStep === 'ready';

  // User profile: real data from GET /profile/, or blank. There are
  // no fallback names, roles or emails anywhere in this file.
  const [userProfile, setUserProfile] = useState({ name: '', role: '', email: '' });
  const [isAdmin, setIsAdmin] = useState(false);

  // Active tab: derive from location.pathname or default to 'chat'.
  // '/admin' is NOT here — it is a separate page, not a shell tab.
  const pathToTab = {
    '/': 'chat',
    '/home': 'home',
    '/today': 'today',
    '/roadmap': 'roadmap',
    '/dashboard': 'dashboard',
    '/settings': 'settings',
  };

  const [activeTab, setActiveTab] = useState(() => {
    return pathToTab[location.pathname] || 'chat';
  });

  useEffect(() => {
    const tab = pathToTab[location.pathname];
    if (tab && tab !== activeTab) {
      setActiveTab(tab);
    }
  }, [location.pathname]); // eslint-disable-line react-hooks/exhaustive-deps

  // The active chat: exactly one conversation is shown at a time.
  // Its id is a session id from GET /chat/sessions/, or 'main' for
  // the default session (the old flat history, no ?session=).
  const [chats, setChats] = useState(() => [emptyChat()]);
  const [currentChatId, setCurrentChatId] = useState('main');

  // Conversation list for the rail popup: the sessions themselves,
  // whether the list is loading, and a plain error message when the
  // sessions API fails (never invented conversations). The list is
  // re-fetched from the API every time the popup opens.
  const [chatSessions, setChatSessions] = useState([]);
  const [chatSessionsLoading, setChatSessionsLoading] = useState(false);
  const [chatSessionsError, setChatSessionsError] = useState('');
  const [chatSessionsOpen, setChatSessionsOpen] = useState(false);
  const [userPopoverOpen, setUserPopoverOpen] = useState(false);
  // Mobile drawer (small screens only): the hamburger opens it, the
  // backdrop / a nav tap / Escape / the hamburger again closes it.
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [inputText, setInputText] = useState('');
  const [sending, setSending] = useState(false);
  const [availableModels, setAvailableModels] = useState(() => loadCachedModels());
  const [modelsLoading, setModelsLoading] = useState(false);
  const [selectedModel, setSelectedModel] = useState(() => loadSelectedModel());
  const [thinkingLevel, setThinkingLevel] = useState(() => loadThinkingLevel());
  // A roadmap question that survived a refresh (GET /roadmaps/pending/).
  const [pendingConfirmation, setPendingConfirmation] = useState(null);
  const [pendingOptions, setPendingOptions] = useState(null);
  // Active async roadmap generation tracked directly in Chat
  const [activeGeneration, setActiveGeneration] = useState(null);
  const [pendingNote, setPendingNote] = useState('');
  // Bumped after EVERY successful chat reply. Chat edit commands
  // ("rename that topic", "mark today's tasks done") change roadmaps
  // and tasks on the server, but the chat reply itself carries no
  // roadmap for an edit (the backend returns roadmap: null there),
  // so the Roadmap and Today tabs re-fetch on this counter instead
  // of waiting for a field that never arrives. No polling.
  const [dataVersion, setDataVersion] = useState(0);

  // Toast
  const [toast, setToast] = useState({ show: false, message: '' });
  const fileInputRef = useRef(null);
  // Guards so StrictMode double-mounts and re-renders never fire the
  // same load twice (Fix 1: every load runs once per sign-in).
  const profileLoadedRef = useRef(false);
  const historyLoadedRef = useRef(false);
  const activeGenIdRef = useRef(null);

  // Background watcher: if a roadmap build is queued/processing while the user
  // is on another tab, announce completion with a toast and refresh chat + data.
  useEffect(() => {
    if (authStep !== 'ready') return undefined;
    let alive = true;
    let timer = null;
    async function checkBgGen() {
      try {
        const { data } = await api.get('/roadmaps/generate/latest/');
        if (!alive || !data) return;
        if (data.status === 'queued' || data.status === 'processing') {
          activeGenIdRef.current = data.id;
          if (!timer) timer = setInterval(checkBgGen, 4000);
        } else if (data.status === 'done' && activeGenIdRef.current === data.id) {
          activeGenIdRef.current = null;
          if (timer) { clearInterval(timer); timer = null; }
          showToast(`Your ${data.goal || ''} roadmap is ready!`);
          setDataVersion((v) => v + 1);
          historyLoadedRef.current = false;
          loadHistory();
        } else if (timer) {
          clearInterval(timer);
          timer = null;
        }
      } catch {
        // 404 = no generation yet
      }
    }
    checkBgGen();
    return () => {
      alive = false;
      if (timer) clearInterval(timer);
    };
  }, [authStep, dataVersion]); // eslint-disable-line react-hooks/exhaustive-deps

  // Re-run lucide icons whenever tabs, chat or auth state change.
  useEffect(() => {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      window.lucide.createIcons();
    }
  }, [activeTab, chats, currentChatId, chatSessionsOpen, userPopoverOpen, mobileNavOpen, isAuthenticated, authStep]);

  // When the workspace becomes ready (fresh login, unlock, or a page
  // reload with an unlocked token), load the real profile + history.
  useEffect(() => {
    if (authStep === 'ready') {
      loadProfile();
      loadHistory();
    }
  }, [authStep]); // eslint-disable-line react-hooks/exhaustive-deps

  function showToast(message) {
    setToast({ show: true, message });
    setTimeout(() => {
      setToast({ show: false, message: '' });
    }, 3500);
  }

  const toastEl = (
    <div
      id="toast"
      className={`fixed top-5 right-5 bg-slate-900 border border-emerald-500/40 text-slate-100 text-xs px-4 py-3 rounded-2xl shadow-2xl flex items-center gap-2 transition-all duration-300 z-50 ${
        toast.show ? 'translate-x-0 opacity-100' : 'translate-x-full opacity-0 pointer-events-none'
      }`}
    >
      <i data-lucide="check-circle" className="w-4 h-4 text-emerald-400"></i>
      <span id="toast-msg">{toast.message}</span>
    </div>
  );

  // Load the real profile. Runs once per sign-in (guarded): a failed
  // load clears the guard so the next sign-in / unlock retries it.
  // The admin check runs only AFTER a successful profile load, and
  // only once per browser session (cached outcome, Fix 1).
  async function loadProfile() {
    if (profileLoadedRef.current) return;
    profileLoadedRef.current = true;
    try {
      const res = await api.get('/profile/');
      if (res.data) {
        setUserProfile((prev) => ({
          name: res.data.full_name || res.data.name || '',
          role: res.data.goal || '',
          email: prev.email || '',
        }));
      }
      checkAdmin();
    } catch {
      profileLoadedRef.current = false; // let the next sign-in retry
    }
  }

  // Admin check, gated + cached (Fix 1): only after a successful
  // profile load, at most once per session. A 403 is recorded as
  // "not admin" and never re-requested while this tab is open.
  async function checkAdmin() {
    const cached = adminCheckCached();
    if (cached === 'yes') { setIsAdmin(true); return; }
    if (cached === 'no') { setIsAdmin(false); return; }
    try {
      await api.get('/admin/llm-settings/');
      setAdminCheck(true);
      setIsAdmin(true);
    } catch (err) {
      if (err.response?.status === 403) {
        setAdminCheck(false);
        setIsAdmin(false);
      }
      // Any other failure leaves it uncached, so it can retry later.
    }
  }

  // One API message ({role, text, created_at}) becomes one shell
  // message ({sender, text, time, ...}). Shared by the default
  // history load and by loading one session — same shape either way.
  // No name/badge fields: replies show with no label above them.
  function mapApiMessages(apiMessages) {
    return asList(apiMessages).map((m) => ({
      sender: m.role === 'user' ? 'user' : 'ai',
      text: m.text || '',
      sources: Array.isArray(m.sources) ? m.sources : [],
      time: m.created_at
        ? new Date(m.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        : '',
      confirmation: null,
      options: null,
      // History messages carry no follow-up suggestions: only a
      // fresh reply shows them (ChatView renders them under the
      // latest assistant bubble only).
      suggestions: null,
    }));
  }

  // Load the real chat history (oldest first) + restore a roadmap
  // question that survived a refresh. Runs once per sign-in (guarded).
  async function loadHistory() {
    if (historyLoadedRef.current) return;
    historyLoadedRef.current = true;
    try {
      const res = await api.get('/chat/messages/');
      setChats([{ ...emptyChat(), messages: mapApiMessages(res.data) }]);
      setCurrentChatId('main');
    } catch {
      historyLoadedRef.current = false; // let the next sign-in retry
    }
    // A roadmap question waiting after a refresh (keep-both/replace,
    // or a setup question) is shown again so it is not lost.
    try {
      const { data } = await api.get('/roadmaps/pending/');
      restorePending(data?.pending || null);
    } catch {
      // No pending endpoint / no pending request: the chat still works.
    }
    try {
      const { data } = await api.get('/roadmaps/generate/latest/');
      if (data && (data.status === 'queued' || data.status === 'processing')) {
        setActiveGeneration(data);
      }
    } catch {
      // No active background generation
    }
  }

  // Fetch the conversation list for the rail popup (pinned first,
  // then most recently updated — the API already sorts it that way).
  // On failure the popup shows a plain error, never fake sessions.
  async function fetchChatSessions() {
    setChatSessionsLoading(true);
    setChatSessionsError('');
    try {
      const res = await api.get('/chat/sessions/');
      setChatSessions(asList(res.data));
    } catch (err) {
      setChatSessionsError(apiError(err));
    } finally {
      setChatSessionsLoading(false);
    }
  }

  // Open the rail popup (fresh list from the API each time) or close it.
  function handleToggleChatSessions(open) {
    if (open) fetchChatSessions();
    setChatSessionsOpen(open);
  }

  // Load one session's messages into the active chat. sessionId null
  // means the default session (GET /chat/messages/, no ?session= —
  // the old flat-history behaviour). A real id loads the session
  // detail (session + messages); if that fails, the plain messages
  // endpoint for that session is tried before giving up.
  async function loadSessionMessages(sessionId) {
    const chatId = sessionId || 'main';
    try {
      let data;
      if (sessionId) {
        try {
          ({ data } = await api.get(`/chat/sessions/${sessionId}/`));
        } catch {
          ({ data } = await api.get('/chat/messages/', { params: { session: sessionId } }));
          data = { title: '', messages: data };
        }
      } else {
        const res = await api.get('/chat/messages/');
        data = { title: '', messages: res.data };
      }
      setChats([{
        ...emptyChat(),
        id: chatId,
        title: data.title || 'Chat with Hunar',
        messages: mapApiMessages(data.messages),
      }]);
      setCurrentChatId(chatId);
    } catch {
      // The session could not be loaded (deleted elsewhere, or the
      // server is down): stay on the chat that is already open and
      // say so, instead of showing an empty fake conversation.
      showToast('Could not open that conversation. Please try again.');
    }
  }

  // Turn a pending roadmap request into the question + buttons the
  // user was last asked (same mapping as the chat reply itself).
  function restorePending(pending) {
    if (!pending) return;
    if (pending.awaiting === 'confirm_brief') {
      setPendingNote(`Ready to build your personalized ${pending.goal || ''} roadmap (${pending.daily_minutes || 60} min/day). Tell me any changes, or tap Confirm & Build to start.`);
      setPendingOptions(['Confirm & Build']);
    } else if (pending.options && pending.options.length > 0) {
      setPendingNote(pending.question || `Industry Standard or Customised roadmap for "${pending.goal}"?`);
      setPendingOptions(pending.options);
    } else if (pending.awaiting === 'skills') {
      setPendingNote('What are your current skills? (e.g. HTML, Python, or "none yet")');
    } else if (pending.awaiting === 'custom') {
      // An old row can still wait on "custom" (the backend finishes
      // the setup on any reply to it); the style question itself is
      // gone, so this only ever asks for custom requirements.
      setPendingNote('Tell me your custom requirements — how many days, minutes a day, and focus areas, and I will follow them.');
    } else {
      const days = pending.days ?? pending.duration_days ?? (pending.weeks ? pending.weeks * 7 : null);
      setPendingConfirmation({
        goal: pending.goal,
        days,
        question: `You already have a roadmap — replace it with "${pending.goal}"${days ? ` (${days} days)` : ''}, or keep the one you have?`,
      });
    }
  }

  // Enter the workspace after a login / unlock / PIN setup.
  function enterWorkspace(welcomeName) {
    profileLoadedRef.current = false;
    historyLoadedRef.current = false;
    setAuthStep('ready');
    loadProfile();
    loadHistory();
    if (welcomeName) showToast(`Welcome back, ${welcomeName}!`);
  }

  // Handle Authentication from AuthGateway.
  async function handleAuthenticate({ name, email, password, pin, pin2, isLogin }) {
    try {
      if (isLogin) {
        const res = await api.post('/auth/login/', { username: email, password });
        if (!res.data?.access) throw new Error('no token');
        setTokens({ access: res.data.access, refresh: res.data.refresh });
        setUserProfile((prev) => ({ ...prev, email }));
        // Login returns an unlocked token; if the token we got is
        // locked for any reason, the PIN screen is the way in.
        if (isUnlocked()) enterWorkspace();
        else setAuthStep('pin-lock');
        return;
      }
      // Register: name + email + password + 6-digit PIN (pin/pin2),
      // collected in the form itself. No goal — the goal comes later
      // in chat or in Settings. The PIN is already set by this call,
      // so there is no separate PIN-setup step afterwards.
      const res = await api.post('/auth/register/', { name, username: email, email, password, pin, pin2 });
      let access = res.data?.access;
      let refresh = res.data?.refresh;
      if (!access) {
        // Register returns no tokens: sign in with the new account.
        const login = await api.post('/auth/login/', { username: email, password });
        access = login.data?.access;
        refresh = login.data?.refresh;
      }
      if (!access) throw new Error('no token');
      setTokens({ access, refresh });
      setUserProfile((prev) => ({ ...prev, name: name || '', email }));
      // The PIN was set at registration, so go straight in when the
      // token is unlocked; otherwise unlock with the new PIN.
      if (isUnlocked()) {
        enterWorkspace();
        showToast('Account created — welcome to Hunar!');
      } else {
        setAuthStep('pin-lock');
      }
    } catch (err) {
      showToast(apiError(err));
    }
  }

  // PIN unlock finished (PinLock already verified + stored the token).
  function handleUnlocked() {
    enterWorkspace();
    showToast('Welcome back!');
  }

  // Lock the profile at once (Fix 3, lock row in the rail user menu):
  // drop the access token, keep the refresh token, show the PIN screen.
  function handleLock() {
    lockSession();
    setUserPopoverOpen(false);
    setChatSessionsOpen(false);
    setMobileNavOpen(false);
    setAuthStep('pin-lock');
    showToast('Locked — enter your PIN to continue.');
  }

  function handleLogout() {
    clearTokens();
    clearAdminCheck();
    profileLoadedRef.current = false;
    historyLoadedRef.current = false;
    setUserProfile({ name: '', role: '', email: '' });
    setChats([emptyChat()]);
    setCurrentChatId('main');
    setChatSessions([]);
    setChatSessionsError('');
    setChatSessionsOpen(false);
    setMobileNavOpen(false);
    setIsAdmin(false);
    setPendingConfirmation(null);
    setPendingOptions(null);
    setPendingNote('');
    setUserPopoverOpen(false);
    setAuthStep('login');
    showToast('Signed out of workspace');
  }

  // Handle Tab Switch. '/admin' leaves the shell for the separate
  // admin page (Fix 4); every other tab stays inside the shell.
  function handleSwitchTab(tabId) {
    if (tabId === 'admin') {
      navigate('/admin');
      return;
    }
    // Leaving for another tab hides the conversation list and the
    // mobile drawer.
    setChatSessionsOpen(false);
    setMobileNavOpen(false);
    setActiveTab(tabId);
    const tabToPath = {
      chat: '/',
      home: '/home',
      today: '/today',
      roadmap: '/roadmap',
      dashboard: '/dashboard',
      settings: '/settings',
    };
    if (tabToPath[tabId]) {
      navigate(tabToPath[tabId]);
    }
  }

  // Active chat session (there is exactly one: the real history).
  const activeChat = chats.find((c) => c.id === currentChatId) || chats[0];

  // Chat list actions (rail popup). These used to be stubs — Hunar
  // kept one continuous chat and there was nothing to create or
  // delete. The sessions API now exists, so each one is real:
  // - Select: load that session's messages, open the chat tab.
  // - New: create a session on the server, open it empty.
  // - Rename / pin: PATCH the session, then refresh the list.
  // - Delete: DELETE the session, then refresh the list. Deleting
  //   the open session falls back to the default session.
  function handleSelectChat(sessionId) {
    setChatSessionsOpen(false);
    loadSessionMessages(sessionId || null);
    handleSwitchTab('chat');
  }

  async function handleCreateNewChat() {
    try {
      const { data } = await api.post('/chat/sessions/', {});
      setChatSessionsOpen(false);
      fetchChatSessions();
      setChats([{ ...emptyChat(), id: data.id, title: data.title || 'New chat', messages: [] }]);
      setCurrentChatId(data.id);
      handleSwitchTab('chat');
    } catch (err) {
      showToast(apiError(err));
    }
  }

  async function handleSaveRenameChat(sessionId, newTitle) {
    if (!newTitle || !newTitle.trim()) return;
    try {
      await api.patch(`/chat/sessions/${sessionId}/`, { title: newTitle.trim() });
      fetchChatSessions();
    } catch (err) {
      showToast(apiError(err));
    }
  }

  async function handleDeleteChat(sessionId) {
    try {
      await api.delete(`/chat/sessions/${sessionId}/`);
      fetchChatSessions();
      // The open conversation is gone: fall back to the default
      // session instead of leaving an empty deleted chat on screen.
      if (sessionId === currentChatId) {
        loadSessionMessages(null);
      }
      showToast('Conversation deleted.');
    } catch (err) {
      showToast(apiError(err));
    }
  }

  async function handleTogglePinChat(session) {
    try {
      await api.patch(`/chat/sessions/${session.id}/`, { is_pinned: !session.is_pinned });
      fetchChatSessions();
    } catch (err) {
      showToast(apiError(err));
    }
  }

  // Append one message to the real chat.
  function appendMessage(msg) {
    setChats((prev) =>
      prev.map((c) => (c.id === activeChat.id ? { ...c, messages: [...c.messages, msg] } : c))
    );
  }

  function handleSelectModel(modelId) {
    const val = modelId || 'auto';
    setSelectedModel(val);
    saveSelectedModel(val);
  }

  function handleSelectThinkingLevel(level) {
    const val = level === 'lite' || level === 'high' ? level : 'medium';
    setThinkingLevel(val);
    saveThinkingLevel(val);
  }

  async function fetchAvailableModels({ silent = false } = {}) {
    if (modelsLoading) return [];
    setModelsLoading(true);
    try {
      const { data } = await api.get('/chat/models/');
      const models = Array.isArray(data?.models) ? data.models : [];
      setAvailableModels(models);
      saveCachedModels(models);
      if (!silent) {
        showToast(
          models.length > 0
            ? `Fetched ${models.length} available AI model${models.length === 1 ? '' : 's'}.`
            : 'No configured AI models are currently active.',
        );
      }
      return models;
    } catch (err) {
      if (!silent) showToast(apiError(err));
      return [];
    } finally {
      setModelsLoading(false);
    }
  }

  // Fill the composer with text WITHOUT sending it (used by
  // "Customise this" on the Roadmap page).
  function prefillChat(text) {
    setInputText(text);
    handleSwitchTab('chat');
  }

  // Sending Messages: POST /chat/, keep the reply exactly as the
  // server sent it. Hunar never shows which model answered.
  async function handleSendMessage(customText) {
    const messageText = customText !== undefined ? customText : inputText;
    if (!messageText || !messageText.trim() || sending) return;

    const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const text = messageText.trim();
    setInputText('');

    // Answering a roadmap confirmation clears it everywhere it is shown.
    const isConfirmationAnswer = (
      text === KEEP_BOTH
      || text === REPLACE_OLD
      || text === 'Add as separate roadmap'
    );
    if (isConfirmationAnswer) {
      setPendingConfirmation(null);
      setChats((prev) => prev.map((c) => ({
        ...c,
        messages: c.messages.map((m) => (m.confirmation ? { ...m, confirmation: null } : m)),
      })));
    }
    // Any reply to an open question consumes it: the buttons and the
    // restored note go away once the user has answered.
    setPendingOptions(null);
    setPendingNote('');
    setChats((prev) => prev.map((c) => ({
      ...c,
      messages: c.messages.map((m) => (m.options ? { ...m, options: null } : m)),
    })));

    appendMessage({ sender: 'user', text, time: timeStr });
    setSending(true);
    try {
      // The active session rides along: a real session id keeps the
      // reply in that conversation; the default session ('main')
      // sends no session_id, so the backend uses the default session
      // exactly as the old flat history did.
      const body = {
        text,
        model: selectedModel && selectedModel !== 'auto' ? selectedModel : 'auto',
        thinking_level: thinkingLevel || 'medium',
      };
      if (currentChatId && currentChatId !== 'main') {
        body.session_id = currentChatId;
      }
      const res = await api.post('/chat/', body);
      const data = res.data || {};
      // The reply landed: roadmaps/tasks may have changed on the
      // server (a chat edit command), so the Roadmap and Today tabs
      // re-fetch their data when they are next shown / already open.
      setDataVersion((v) => v + 1);
      if (data.generation) {
        setActiveGeneration(data.generation);
      }
      if (data.reply) {
        appendMessage({
          sender: 'ai',
          text: data.reply,
          sources: Array.isArray(data.sources) ? data.sources : [],
          status: data.llm_error ? 'ai-unavailable' : (data.offline ? 'offline' : null),
          // A confirmation question / quick-reply options ride on the
          // reply; Hunar never shows which model answered.
          confirmation: data.confirmation || null,
          options: data.options || null,
          actions: data.actions || null,
          generation: data.generation || null,
          // 2-3 follow-up suggestions ride on the reply too; ChatView
          // shows them under this bubble only, until the user sends
          // a new message (then they hide until the next reply).
          suggestions: data.suggestions || null,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        });
      } else if (data.roadmap && typeof data.roadmap === 'object') {
        // Synchronous roadmap build: the finished roadmap came back
        // directly (no job, no polling). Point at the Roadmap tab.
        appendMessage({
          sender: 'ai',
          text: `Your roadmap is ready${data.roadmap.title ? ` — "${data.roadmap.title}"` : ''}. Open the Roadmap tab to see it.`,
          confirmation: null, options: null, suggestions: null,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        });
      } else if (data.job_id) {
        // Transitional fallback (old backend): a build was queued.
        // No polling — the Roadmap tab loads it when it is ready.
        appendMessage({
          sender: 'ai',
          text: 'Your roadmap is being built — open the Roadmap tab to see it when it is ready.',
          confirmation: null, options: null, suggestions: null,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        });
      } else {
        appendMessage({
          sender: 'ai',
          text: 'Hunar did not answer that one — please try again.',
          confirmation: null, options: null, suggestions: null,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        });
      }
    } catch {
      // The backend genuinely failed: ONE plain message, no fake
      // demo reply. This is the only offline fallback in the app.
      // Status 'offline' marks it grey under the bubble.
      appendMessage({
        sender: 'ai',
        text: 'I could not reach the server. Check that the backend is running, then try again.',
        status: 'offline',
        confirmation: null,
        options: null,
        suggestions: null,
        time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      });
    } finally {
      setSending(false);
    }
  }

  function handleSendQuickPrompt(promptText) {
    handleSwitchTab('chat');
    handleSendMessage(promptText);
  }

  // File Upload trigger: the + button opens the picker directly.
  function handleTriggerFileUpload() {
    if (fileInputRef.current) {
      fileInputRef.current.click();
    }
  }

  // A file was picked: a .txt file is a custom roadmap (built exactly
  // as written), a PDF is the CV. Anything else is refused plainly.
  async function handleFileSelected(event) {
    const file = event.target.files?.[0];
    event.target.value = ''; // let the user pick the same file again later
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) {
      showToast('That file is over 5 MB. Please pick a smaller one.');
      return;
    }
    const isTxt = file.type === 'text/plain' || /\.txt$/i.test(file.name || '');
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
    try {
      if (isTxt) {
        const form = new FormData();
        form.append('file', file);
        const { data } = await api.post('/roadmaps/upload/', form, {
          headers: { 'Content-Type': 'multipart/form-data' },
        });
        showToast('Roadmap built from your file — see the Roadmap tab.');
        appendMessage({
          sender: 'ai',
          text: `Your roadmap was built exactly as written in "${file.name}".${(data.recommendations || []).length ? ' Hunar has suggestions on the Roadmap tab — accept only the ones you want.' : ''}`,
          confirmation: null, options: null,
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        });
      } else if (isPdf) {
        const form = new FormData();
        form.append('cv', file);
        form.append('file', file);
        await api.post('/profile/cv/', form, { headers: { 'Content-Type': 'multipart/form-data' } });
        showToast('CV uploaded — your profile was updated from it.');
        profileLoadedRef.current = false;
        loadProfile();
      } else {
        showToast('Pick a PDF for your CV, or a .txt file for a custom roadmap.');
      }
    } catch (err) {
      showToast(apiError(err));
    }
  }

  // --- Auth screens (full-screen, INSTEAD of the workspace) ---
  // Nothing behind them mounts, so no API call can fire while the
  // user is logged out or locked.
  if (authStep === 'pin-lock') {
    return (
      <>
        <PinLock onUnlocked={handleUnlocked} />
        {toastEl}
      </>
    );
  }
  if (authStep === 'login') {
    return (
      <>
        <AuthGateway onAuthenticate={handleAuthenticate} showToast={showToast} />
        {toastEl}
      </>
    );
  }

  return (
    <div className="bg-hunar-bg text-slate-100 font-sans h-screen overflow-hidden flex flex-col md:flex-row antialiased selection:bg-emerald-500/30 selection:text-emerald-200">
      {/* 1. SLIM ICON-RAIL LEFT SIDEBAR */}
      <NavigationRail
        activeTab={activeTab}
        onSwitchTab={handleSwitchTab}
        userProfile={userProfile}
        userPopoverOpen={userPopoverOpen}
        onToggleUserPopover={setUserPopoverOpen}
        onLogout={handleLogout}
        onLock={handleLock}
        isAdmin={isAdmin}
        chatSessionsOpen={chatSessionsOpen}
        onToggleChatSessions={handleToggleChatSessions}
        chatSessions={chatSessions}
        chatSessionsLoading={chatSessionsLoading}
        chatSessionsError={chatSessionsError}
        activeSessionId={currentChatId}
        onSelectChatSession={handleSelectChat}
        onCreateNewChat={handleCreateNewChat}
        onRenameChatSession={handleSaveRenameChat}
        onDeleteChatSession={handleDeleteChat}
        onTogglePinChatSession={handleTogglePinChat}
        onRetryChatSessions={fetchChatSessions}
        mobileNavOpen={mobileNavOpen}
        onToggleMobileNav={setMobileNavOpen}
      />

      {/* 2. RIGHT MAIN WORKSPACE */}
      <main className="flex-1 flex flex-col h-full min-h-0 overflow-hidden relative bg-gradient-to-b from-hunar-bg to-[#0B121F]">
        {/* Dynamic Content Container */}
        <div id="content-container" className="flex-1 min-h-0 overflow-y-auto relative flex flex-col">
          {activeTab === 'chat' && (
            <ChatView
              activeChat={activeChat}
              onSendQuickPrompt={handleSendQuickPrompt}
              onNavigate={(route) => {
                const routeToTab = {
                  '/roadmap': 'roadmap',
                  '/today': 'today',
                  '/dashboard': 'dashboard',
                  '/settings': 'settings',
                  '/home': 'home',
                };
                if (routeToTab[route]) handleSwitchTab(routeToTab[route]);
                else navigate(route);
              }}
              sending={sending}
              pendingConfirmation={pendingConfirmation}
              pendingOptions={pendingOptions}
              pendingNote={pendingNote}
              activeGeneration={activeGeneration}
              onGenerationDone={() => {
                setDataVersion((v) => v + 1);
                setActiveGeneration(null);
              }}
            />
          )}

          {activeTab === 'today' && (
            <TodayView
              onSwitchTab={handleSwitchTab}
              onSendQuickPrompt={handleSendQuickPrompt}
              userProfile={userProfile}
              showToast={showToast}
              refreshKey={dataVersion}
            />
          )}

          {activeTab === 'roadmap' && (
            <RoadmapView
              onSwitchTab={handleSwitchTab}
              onSendQuickPrompt={handleSendQuickPrompt}
              onPrefillChat={prefillChat}
              userProfile={userProfile}
              showToast={showToast}
              refreshKey={dataVersion}
            />
          )}

          {activeTab === 'home' && (
            <HomeView
              onSwitchTab={handleSwitchTab}
              userProfile={userProfile}
            />
          )}

          {activeTab === 'dashboard' && (
            <DashboardView
              onSwitchTab={handleSwitchTab}
              onSendQuickPrompt={handleSendQuickPrompt}
              userProfile={userProfile}
              availableModels={availableModels}
              modelsLoading={modelsLoading}
              selectedModel={selectedModel}
              onSelectModel={handleSelectModel}
              thinkingLevel={thinkingLevel}
              onSelectThinkingLevel={handleSelectThinkingLevel}
              onFetchModels={() => fetchAvailableModels({ silent: false })}
            />
          )}

          {activeTab === 'settings' && (
            <SettingsView
              userProfile={userProfile}
              onSaveProfile={(updated) => {
                setUserProfile(updated);
              }}
              showToast={showToast}
            />
          )}
        </div>

        {/* 3. FIXED BOTTOM CENTERED INPUT DOCK (Only shown on Chat page) */}
        {activeTab === 'chat' ? (
          <InputDock
            inputText={inputText}
            onInputChange={setInputText}
            onSend={() => handleSendMessage()}
            onTriggerFileUpload={handleTriggerFileUpload}
            availableModels={availableModels}
            modelsLoading={modelsLoading}
            selectedModel={selectedModel}
            onSelectModel={handleSelectModel}
            thinkingLevel={thinkingLevel}
            onSelectThinkingLevel={handleSelectThinkingLevel}
            onFetchModels={fetchAvailableModels}
            showToast={showToast}
            sending={sending}
          />
        ) : (
          /* FLOATING CHAT ASSISTANT (Shown on all other pages) */
          <AssistantWidget
            activeTab={activeTab}
            activeChat={activeChat}
            onSendMessage={handleSendMessage}
            onSendQuickPrompt={handleSendQuickPrompt}
            onSwitchTab={handleSwitchTab}
            userProfile={userProfile}
          />
        )}
      </main>

      {/* Global Toast Notification */}
      {toastEl}

      {/* Hidden File Input for Attachments */}
      <input
        type="file"
        ref={fileInputRef}
        id="hidden-file-input"
        className="hidden"
        onChange={handleFileSelected}
      />
    </div>
  );
}
