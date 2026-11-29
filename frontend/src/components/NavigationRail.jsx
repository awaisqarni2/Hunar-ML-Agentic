import React, { useRef, useEffect } from "react";
import ChatSessionsPopup from "./ChatSessionsPopup.jsx";

export default function NavigationRail({
  activeTab,
  onSwitchTab,
  userProfile,
  userPopoverOpen,
  onToggleUserPopover,
  onLogout,
  onLock,
  isAdmin,
  // Conversation-list popup (chat icon): the shell owns the open
  // state and the session data; the rail only anchors the popup to
  // the chat button and closes it on an outside click.
  chatSessionsOpen,
  onToggleChatSessions,
  chatSessions,
  chatSessionsLoading,
  chatSessionsError,
  activeSessionId,
  onSelectChatSession,
  onCreateNewChat,
  onRenameChatSession,
  onDeleteChatSession,
  onTogglePinChatSession,
  onRetryChatSessions,
  // Mobile drawer (small screens only): the shell owns the open
  // state; the rail renders the hamburger button + the drawer.
  mobileNavOpen,
  onToggleMobileNav,
}) {
  const popoverRef = useRef(null);
  const chatPopoverRef = useRef(null);
  // The drawer copy of the chat row + sessions list: a click inside
  // it must not count as "outside" for the popup either.
  const drawerChatRef = useRef(null);

  // Escape closes the mobile drawer (same as tapping outside it).
  useEffect(() => {
    if (!mobileNavOpen) return;
    function handleKeyDown(event) {
      if (event.key === "Escape") onToggleMobileNav(false);
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [mobileNavOpen, onToggleMobileNav]);

  // Close the mobile drawer AND the conversation list inside it
  // (so the list never stays open behind the closed drawer).
  function closeMobileNav() {
    onToggleChatSessions(false);
    onToggleMobileNav(false);
  }

  // A drawer row was tapped. Chat toggles the conversation list
  // inside the drawer (same as the chat icon on the desktop rail);
  // every other row switches tab and closes the drawer.
  function handleDrawerNav(item) {
    if (item.id === "chat") {
      onToggleChatSessions(!chatSessionsOpen);
      return;
    }
    closeMobileNav();
    onSwitchTab(item.id);
  }

  // Close user popover when clicking outside
  useEffect(() => {
    function handleClickOutside(event) {
      if (
        userPopoverOpen &&
        popoverRef.current &&
        !popoverRef.current.contains(event.target)
      ) {
        onToggleUserPopover(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [userPopoverOpen, onToggleUserPopover]);

  // Close the conversation list when clicking outside it. The ref
  // wraps ONLY the rail chat button + the popup, so a click on the
  // bottom input dock (#input-dock-container) or anywhere on the chat
  // panel (#view-chat / #chat-stream) is automatically "outside" and
  // hides the list. The button itself is inside the ref, so its own
  // click never re-triggers this handler. The drawer's chat row has
  // its own ref (drawerChatRef) and counts as "inside" too.
  useEffect(() => {
    function handleClickOutside(event) {
      const inRail =
        chatPopoverRef.current && chatPopoverRef.current.contains(event.target);
      const inDrawer =
        drawerChatRef.current && drawerChatRef.current.contains(event.target);
      if (chatSessionsOpen && !inRail && !inDrawer) {
        onToggleChatSessions(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [chatSessionsOpen, onToggleChatSessions]);

  const initial = (userProfile?.name || "H").charAt(0).toUpperCase();

  const navItems = [
    { id: "chat", label: "Chat & Co-Pilot", icon: "message-square-text" },
    { id: "today", label: "Today's Plan", icon: "check-square" },
    { id: "roadmap", label: "Roadmap", icon: "map-pin" },
    { id: "dashboard", label: "Dashboard", icon: "layout-grid" },
    { id: "settings", label: "Profile & Agent Settings", icon: "sliders" },
  ];

  // The admin entry opens the SEPARATE /admin page (Fix 4) — the
  // user shell never renders admin content inside a tab.
  if (isAdmin) {
    navItems.push({ id: "admin", label: "Admin Dashboard", icon: "shield" });
  }

  return (
    <>
      {/* Desktop rail: hidden below the md breakpoint (768px) — on
        small screens the hamburger + drawer below take its place.
        Everything from md: up is exactly as it was. */}
      <aside className="hidden md:flex md:w-20 md:h-screen bg-hunar-rail border-b md:border-b-0 md:border-r border-slate-800/60 md:flex-col items-center justify-between p-3 z-40 shrink-0">
        {/* Top Logo */}
        <div className="flex items-center justify-center pt-1 md:pt-3">
          <button
            onClick={() => onSwitchTab("home")}
            title="HUNAR. — Multi-Agent Career Coach"
            className="group relative p-2 rounded-2xl bg-gradient-to-b from-slate-800/80 to-slate-900/90 border border-slate-700/60 hover:border-emerald-500/50 transition-all duration-300 shadow-lg cursor-pointer"
          >
            <div className="w-8 h-8 flex items-center justify-center font-black tracking-tighter text-lg text-white">
              H<span className="text-emerald-400 text-xl leading-none">.</span>
            </div>
            <div className="absolute left-full ml-3 px-2.5 py-1 bg-slate-900 text-emerald-400 text-xs font-bold rounded-md shadow-xl opacity-0 group-hover:opacity-100 transition-opacity duration-200 pointer-events-none whitespace-nowrap z-50 border border-emerald-500/20">
              HUNAR. AI
            </div>
          </button>
        </div>

        {/* Middle Navigation Icons */}
        <nav className="flex md:flex-col items-center gap-1.5 md:gap-3 my-auto">
          {navItems.map((item) => {
            const isActive = activeTab === item.id;
            // The chat icon does NOT switch tabs: it opens the
            // conversation list. Picking a conversation there is what
            // switches to the chat tab. Every other icon switches tabs.
            if (item.id === "chat") {
              return (
                <div key={item.id} className="relative" ref={chatPopoverRef}>
                  <button
                    onClick={() => onToggleChatSessions(!chatSessionsOpen)}
                    id={`nav-${item.id}`}
                    className={`nav-btn group relative p-3 rounded-2xl transition-all duration-200 cursor-pointer ${
                      isActive
                        ? "active text-white bg-slate-800/60 shadow-inner"
                        : "text-slate-400 hover:text-white hover:bg-slate-800/60"
                    }`}
                  >
                    <i data-lucide={item.icon} className="w-5 h-5"></i>
                    {isActive && (
                      <div className="active-indicator absolute left-0 top-1/2 -translate-y-1/2 w-1 h-5 bg-emerald-400 rounded-r-full shadow-[0_0_10px_#10B981]"></div>
                    )}
                    <div className="absolute left-full ml-3 px-2.5 py-1 bg-slate-900 text-slate-200 text-xs font-medium rounded-md shadow-xl opacity-0 group-hover:opacity-100 transition-opacity duration-200 pointer-events-none whitespace-nowrap z-50 border border-slate-800">
                      {item.label}
                    </div>
                  </button>
                  {chatSessionsOpen && (
                    <ChatSessionsPopup
                      sessions={chatSessions || []}
                      loading={chatSessionsLoading}
                      error={chatSessionsError}
                      activeSessionId={activeSessionId}
                      onSelect={onSelectChatSession}
                      onNewChat={onCreateNewChat}
                      onRename={onRenameChatSession}
                      onDelete={onDeleteChatSession}
                      onTogglePin={onTogglePinChatSession}
                      onRetry={onRetryChatSessions}
                    />
                  )}
                </div>
              );
            }
            return (
              <button
                key={item.id}
                onClick={() => onSwitchTab(item.id)}
                id={`nav-${item.id}`}
                className={`nav-btn group relative p-3 rounded-2xl transition-all duration-200 cursor-pointer ${
                  isActive
                    ? "active text-white bg-slate-800/60 shadow-inner"
                    : "text-slate-400 hover:text-white hover:bg-slate-800/60"
                }`}
              >
                <i data-lucide={item.icon} className="w-5 h-5"></i>
                {isActive && (
                  <div className="active-indicator absolute left-0 top-1/2 -translate-y-1/2 w-1 h-5 bg-emerald-400 rounded-r-full shadow-[0_0_10px_#10B981]"></div>
                )}
                <div className="absolute left-full ml-3 px-2.5 py-1 bg-slate-900 text-slate-200 text-xs font-medium rounded-md shadow-xl opacity-0 group-hover:opacity-100 transition-opacity duration-200 pointer-events-none whitespace-nowrap z-50 border border-slate-800">
                  {item.label}
                </div>
              </button>
            );
          })}
        </nav>

        {/* User Avatar */}
        <div className="relative pb-1 md:pb-3" ref={popoverRef}>
          <button
            id="user-menu-btn"
            onClick={() => onToggleUserPopover(!userPopoverOpen)}
            className="group relative flex items-center justify-center p-0.5 rounded-full ring-2 ring-emerald-500/40 hover:ring-emerald-400 transition-all duration-200 focus:outline-none cursor-pointer"
          >
            <div
              id="rail-user-initial"
              className="w-10 h-10 rounded-full bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center font-bold text-slate-950 text-base shadow-md"
            >
              {initial}
            </div>
            <span className="absolute bottom-0 right-0 w-3 h-3 bg-emerald-400 border-2 border-hunar-rail rounded-full"></span>
          </button>

          {/* User Popover Menu */}
          {userPopoverOpen && (
            <div
              id="user-popover"
              className="absolute bottom-full left-0 md:left-full md:bottom-2 ml-2 mb-2 w-64 bg-slate-900/95 backdrop-blur-xl border border-slate-800 rounded-2xl shadow-2xl p-4 z-50 animate-in fade-in zoom-in-95 duration-150"
            >
              <div className="flex items-center gap-3 pb-3 border-b border-slate-800">
                <div
                  id="popover-user-initial"
                  className="w-10 h-10 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center font-bold text-emerald-400 text-lg"
                >
                  {initial}
                </div>
                <div className="overflow-hidden">
                  <h4
                    id="popover-user-name"
                    className="font-bold text-slate-100 text-sm truncate"
                  >
                    {userProfile?.name || "Hunar user"}
                  </h4>
                  <p
                    id="popover-user-role"
                    className="text-xs text-emerald-400 font-medium truncate"
                  >
                    {userProfile?.role || "No goal set yet"}
                  </p>
                  <p
                    id="popover-user-email"
                    className="text-[11px] text-slate-400 truncate"
                  >
                    {userProfile?.email || ""}
                  </p>
                </div>
              </div>
              <div className="py-2 space-y-1">
                <button
                  type="button"
                  onClick={() => {
                    onSwitchTab("settings");
                    onToggleUserPopover(false);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-slate-800/80 rounded-lg transition text-left cursor-pointer"
                >
                  <i data-lucide="user" className="w-4 h-4 text-slate-400"></i>{" "}
                  Edit Profile
                </button>
                <button
                  type="button"
                  onClick={() => {
                    // Career Goal opens the Dashboard now: the old
                    // Skills & Progress page lives there (Nov 2026).
                    onSwitchTab("dashboard");
                    onToggleUserPopover(false);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-slate-800/80 rounded-lg transition text-left cursor-pointer"
                >
                  <i data-lucide="award" className="w-4 h-4 text-slate-400"></i>{" "}
                  Career Goal: {userProfile?.role || "Not set yet"}
                </button>
                {/* Lock Hunar: the lock that used to sit in the removed
                  header — same behaviour (PIN screen until unlocked). */}
                <button
                  type="button"
                  onClick={() => {
                    onToggleUserPopover(false);
                    if (onLock) onLock();
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-slate-800/80 rounded-lg transition text-left cursor-pointer"
                >
                  <i data-lucide="lock" className="w-4 h-4 text-slate-400"></i>{" "}
                  Lock Hunar
                </button>
              </div>
              <div className="pt-2 border-t border-slate-800">
                <button
                  type="button"
                  onClick={onLogout}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-rose-400 hover:bg-rose-500/10 rounded-lg transition cursor-pointer"
                >
                  <i
                    data-lucide="log-out"
                    className="w-4 h-4 text-rose-400"
                  ></i>{" "}
                  Log out
                </button>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* --- Small screens ONLY (md:hidden): hamburger + left drawer --- */}
      {/* Hamburger button, fixed top-right. It stays on screen while
        the drawer is open, showing an X — tapping it again closes. */}
      <button
        type="button"
        id="mobile-nav-btn"
        aria-label={mobileNavOpen ? "Close menu" : "Open menu"}
        aria-expanded={mobileNavOpen}
        onClick={() => onToggleMobileNav(!mobileNavOpen)}
        className="md:hidden fixed top-3 right-3 z-[70] w-11 h-11 rounded-2xl bg-hunar-rail/95 border border-slate-700/70 text-slate-200 flex items-center justify-center shadow-xl cursor-pointer"
      >
        <i data-lucide={mobileNavOpen ? "x" : "menu"} className="w-5 h-5"></i>
      </button>

      {mobileNavOpen && (
        <>
          {/* Dimmed backdrop: tapping anywhere outside the drawer closes it. */}
          <div
            className="md:hidden fixed inset-0 bg-slate-950/60 z-[60]"
            onClick={closeMobileNav}
            aria-hidden="true"
          />
          {/* Left drawer: the same nav items as the desktop rail, but
            with their names next to the icons (names show ONLY here,
            on small screens — the desktop rail stays icon-only). */}
          <div
            id="mobile-nav-drawer"
            role="dialog"
            aria-label="Menu"
            className="md:hidden fixed left-0 top-0 h-full w-72 max-w-[85vw] bg-hunar-rail border-r border-slate-800 z-[65] flex flex-col shadow-2xl"
          >
            <button
              type="button"
              onClick={() => {
                closeMobileNav();
                onSwitchTab("home");
              }}
              aria-label="Go to Home"
              className="flex items-center gap-2.5 px-4 pt-4 pb-3 border-b border-slate-800/60 w-full cursor-pointer text-left"
            >
              <div className="w-9 h-9 rounded-xl bg-gradient-to-b from-slate-800/80 to-slate-900/90 border border-slate-700/60 flex items-center justify-center font-black tracking-tighter text-base text-white">
                H
                <span className="text-emerald-400 text-lg leading-none">.</span>
              </div>
              <div>
                <p className="text-sm font-black tracking-tight text-white leading-none">
                  HUNAR.
                </p>
                <p className="text-[11px] text-slate-400 mt-0.5">
                  Multi-Agent Career Coach
                </p>
              </div>
            </button>

            <nav className="flex-1 overflow-y-auto p-3 space-y-1">
              {navItems.map((item) => {
                const isActive = activeTab === item.id;
                // The chat row toggles the conversation list inside
                // the drawer (same as the chat icon on the desktop
                // rail); picking a conversation closes the drawer.
                if (item.id === "chat") {
                  return (
                    <div key={item.id} ref={drawerChatRef}>
                      <button
                        type="button"
                        onClick={() => handleDrawerNav(item)}
                        aria-expanded={chatSessionsOpen}
                        className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-semibold transition cursor-pointer ${
                          isActive
                            ? "bg-slate-800/80 text-white"
                            : "text-slate-300 hover:bg-slate-800/60 hover:text-white"
                        }`}
                      >
                        <i
                          data-lucide={item.icon}
                          className="w-5 h-5 shrink-0"
                        ></i>
                        <span className="flex-1 text-left">{item.label}</span>
                        <i
                          data-lucide={
                            chatSessionsOpen ? "chevron-up" : "chevron-down"
                          }
                          className="w-4 h-4 text-slate-400 shrink-0"
                        ></i>
                        {isActive && (
                          <span className="w-1.5 h-5 bg-emerald-400 rounded-full shadow-[0_0_10px_#10B981] shrink-0"></span>
                        )}
                      </button>
                      {chatSessionsOpen && (
                        <ChatSessionsPopup
                          sessions={chatSessions || []}
                          loading={chatSessionsLoading}
                          error={chatSessionsError}
                          activeSessionId={activeSessionId}
                          onSelect={(id) => {
                            closeMobileNav();
                            onSelectChatSession(id);
                          }}
                          onNewChat={() => {
                            closeMobileNav();
                            onCreateNewChat();
                          }}
                          onRename={onRenameChatSession}
                          onDelete={onDeleteChatSession}
                          onTogglePin={onTogglePinChatSession}
                          onRetry={onRetryChatSessions}
                          staticLayout
                        />
                      )}
                    </div>
                  );
                }
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleDrawerNav(item)}
                    className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-semibold transition cursor-pointer ${
                      isActive
                        ? "bg-slate-800/80 text-white"
                        : "text-slate-300 hover:bg-slate-800/60 hover:text-white"
                    }`}
                  >
                    <i data-lucide={item.icon} className="w-5 h-5 shrink-0"></i>
                    <span className="flex-1 text-left">{item.label}</span>
                    {isActive && (
                      <span className="w-1.5 h-5 bg-emerald-400 rounded-full shadow-[0_0_10px_#10B981] shrink-0"></span>
                    )}
                  </button>
                );
              })}
            </nav>

            {/* User footer: the same actions as the rail user popover
              (the avatar is hidden with the rail on small screens). */}
            <div className="p-3 border-t border-slate-800/60 space-y-1">
              <div className="flex items-center gap-3 px-2 py-2">
                <div className="w-9 h-9 rounded-full bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center font-bold text-slate-950 text-sm shrink-0">
                  {initial}
                </div>
                <div className="overflow-hidden">
                  <p className="font-bold text-slate-100 text-sm truncate">
                    {userProfile?.name || "Hunar user"}
                  </p>
                  <p className="text-[11px] text-emerald-400 font-medium truncate">
                    {userProfile?.role || "No goal set yet"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  closeMobileNav();
                  onSwitchTab("settings");
                }}
                className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-slate-800/80 rounded-lg transition text-left cursor-pointer"
              >
                <i data-lucide="user" className="w-4 h-4 text-slate-400"></i>{" "}
                Edit Profile
              </button>
              <button
                type="button"
                // Career Goal opens the Dashboard now: the old Skills &
                // Progress page lives there (Nov 2026).
                onClick={() => {
                  closeMobileNav();
                  onSwitchTab("dashboard");
                }}
                className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-slate-800/80 rounded-lg transition text-left cursor-pointer"
              >
                <i data-lucide="award" className="w-4 h-4 text-slate-400"></i>{" "}
                Career Goal: {userProfile?.role || "Not set yet"}
              </button>
              <button
                type="button"
                onClick={() => {
                  closeMobileNav();
                  if (onLock) onLock();
                }}
                className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-slate-800/80 rounded-lg transition text-left cursor-pointer"
              >
                <i data-lucide="lock" className="w-4 h-4 text-slate-400"></i>{" "}
                Lock Hunar
              </button>
              <button
                type="button"
                onClick={onLogout}
                className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-rose-400 hover:bg-rose-500/10 rounded-lg transition text-left cursor-pointer"
              >
                <i data-lucide="log-out" className="w-4 h-4 text-rose-400"></i>{" "}
                Log out
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );
}
