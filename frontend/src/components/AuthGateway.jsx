import React, { useState } from 'react';

export default function AuthGateway({ onAuthenticate, showToast }) {
  const [mode, setMode] = useState('login'); // 'login' | 'register'
  const [loginEmail, setLoginEmail] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [showLoginPassword, setShowLoginPassword] = useState(false);

  const [regName, setRegName] = useState('');
  const [regEmail, setRegEmail] = useState('');
  const [regPassword, setRegPassword] = useState('');
  const [showRegPassword, setShowRegPassword] = useState(false);
  // 6-digit PIN, collected here in the register form itself (the
  // backend requires pin + pin2 at register). Digits only.
  const [regPin, setRegPin] = useState('');
  const [regPin2, setRegPin2] = useState('');
  const [showRegPin, setShowRegPin] = useState(false);

  // Keep a PIN field digits-only and at most 6 digits.
  function onlyPinDigits(value) {
    return value.replace(/\D/g, '').slice(0, 6);
  }

  function handleLogin(e) {
    e.preventDefault();
    if (!loginEmail || !loginPassword) {
      showToast('Please enter both username and password.');
      return;
    }
    // Login needs only the username (or email) + password. The name
    // and goal come from the real profile after login, never from here.
    onAuthenticate({
      name: '',
      email: loginEmail,
      password: loginPassword,
      isLogin: true
    });
  }

  function handleRegister(e) {
    e.preventDefault();
    if (!regName || !regEmail || !regPassword) {
      showToast('Please fill out all registration fields.');
      return;
    }
    if (regPin.length !== 6) {
      showToast('Please set a 6-digit PIN.');
      return;
    }
    if (regPin !== regPin2) {
      showToast('The two PINs do not match.');
      return;
    }
    // Registration asks for name + email + password + 6-digit PIN —
    // never a goal. The goal is set later in chat or in Settings.
    onAuthenticate({
      name: regName,
      email: regEmail,
      password: regPassword,
      pin: regPin,
      pin2: regPin2,
      isLogin: false
    });
  }

  return (
    <div id="auth-screen" className="fixed inset-0 z-50 bg-hunar-bg auth-glow flex items-center justify-center p-4 overflow-y-auto transition-all duration-500">
      {/* Decorative Background Grid */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#1e293b_1px,transparent_1px),linear-gradient(to_bottom,#1e293b_1px,transparent_1px)] bg-[size:4rem_4rem] [mask-image:radial-gradient(ellipse_60%_50%_at_50%_0%,#000_70%,transparent_100%)] opacity-20 pointer-events-none"></div>

      <div className="relative w-full max-w-4xl grid grid-cols-1 lg:grid-cols-12 rounded-3xl bg-slate-900/85 backdrop-blur-2xl border border-slate-800/90 shadow-2xl overflow-hidden my-auto">
        {/* Left Branding & Multi-Agent Preview Column */}
        <div className="lg:col-span-5 bg-gradient-to-br from-slate-950 via-hunar-rail to-slate-900 p-8 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-slate-800/80 relative overflow-hidden">
          <div className="absolute -bottom-16 -left-16 w-48 h-48 bg-emerald-500/10 rounded-full blur-3xl pointer-events-none"></div>

          <div>
            <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-2xl bg-slate-900 border border-slate-800 shadow-md mb-6">
              <span className="font-black tracking-tighter text-lg text-white">
                H<span className="text-emerald-400 text-xl leading-none">.</span>
              </span>
              <span className="text-xs font-bold tracking-wider uppercase text-slate-300">HUNAR AI</span>
            </div>

            <h1 className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight leading-tight">
              Your Multi-Agent <span className="text-transparent bg-clip-text bg-gradient-to-r from-emerald-400 to-teal-300">Career Co-Pilot</span>
            </h1>
            <p className="text-xs sm:text-sm text-slate-400 mt-3 leading-relaxed">
              Orchestrate personal roadmaps, daily tasks, and real-time progress — built around your goal.
            </p>
          </div>

          {/* Mini Agent Status Cards */}
          <div className="space-y-2.5 my-8 hidden sm:block">
            <div className="p-3 rounded-2xl bg-slate-900/90 border border-slate-800/80 flex items-center gap-3">
              <div className="w-8 h-8 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400 text-sm">🎯</div>
              <div>
                <div className="text-xs font-bold text-slate-200">Career Strategist Agent</div>
                <div className="text-[11px] text-slate-500">Personal curriculum builder</div>
              </div>
            </div>
            <div className="p-3 rounded-2xl bg-slate-900/90 border border-slate-800/80 flex items-center gap-3">
              <div className="w-8 h-8 rounded-xl bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400 text-sm">🧠</div>
              <div>
                <div className="text-xs font-bold text-slate-200">Technical Mentor Agent</div>
                <div className="text-[11px] text-slate-500">Code reviews and study guidance</div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Interactive Login / Register Form Column */}
        <div className="lg:col-span-7 p-6 sm:p-10 flex flex-col justify-center">
          {/* Auth Mode Toggle Pills */}
          <div className="grid grid-cols-2 p-1 rounded-2xl bg-slate-950 border border-slate-800 mb-6">
            <button
              type="button"
              onClick={() => setMode('login')}
              className={`py-2 rounded-xl text-xs font-bold transition-all duration-200 ${
                mode === 'login' ? 'bg-slate-800 text-white shadow' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => setMode('register')}
              className={`py-2 rounded-xl text-xs font-bold transition-all duration-200 ${
                mode === 'register' ? 'bg-slate-800 text-white shadow' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Create Account
            </button>
          </div>

          {/* LOGIN FORM */}
          {mode === 'login' && (
            <form onSubmit={handleLogin} className="space-y-4">
              <div>
                <h2 className="text-xl font-bold text-white">Welcome back</h2>
                <p className="text-xs text-slate-400 mt-0.5">Sign in to continue your learning plan.</p>
              </div>

              <div className="space-y-3 pt-1">
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">Email Address / Username</label>
                  <div className="relative">
                    <i data-lucide="mail" className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2"></i>
                    <input
                      type="text"
                      required
                      value={loginEmail}
                      onChange={(e) => setLoginEmail(e.target.value)}
                      placeholder="you@domain.com or ayesha"
                      className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500 transition"
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="block text-xs font-semibold text-slate-300">Password</label>
                    <button
                      type="button"
                      onClick={() => showToast('Password reset is not available in the app yet — ask an admin for help.')}
                      className="text-[11px] text-emerald-400 hover:underline"
                    >
                      Forgot password?
                    </button>
                  </div>
                  <div className="relative">
                    <i data-lucide="lock" className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2"></i>
                    <input
                      type={showLoginPassword ? 'text' : 'password'}
                      required
                      value={loginPassword}
                      onChange={(e) => setLoginPassword(e.target.value)}
                      placeholder="••••••••"
                      className="w-full pl-10 pr-10 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500 transition"
                    />
                    <button
                      type="button"
                      onClick={() => setShowLoginPassword(!showLoginPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
                    >
                      <i data-lucide={showLoginPassword ? 'eye-off' : 'eye'} className="w-4 h-4"></i>
                    </button>
                  </div>
                </div>
              </div>

              <button
                type="submit"
                className="w-full py-3 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-400 hover:from-emerald-400 hover:to-teal-300 text-slate-950 font-bold text-xs shadow-lg shadow-emerald-500/20 transition flex items-center justify-center gap-2 mt-2 cursor-pointer"
              >
                <span>Launch Workspace</span>
                <i data-lucide="arrow-right" className="w-4 h-4"></i>
              </button>
            </form>
          )}

          {/* REGISTER FORM */}
          {mode === 'register' && (
            <form onSubmit={handleRegister} className="space-y-3.5">
              <div>
                <h2 className="text-xl font-bold text-white">Initialize your AI Coach</h2>
                <p className="text-xs text-slate-400 mt-0.5">Create an account and set your 6-digit PIN below.</p>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">Full Name</label>
                <div className="relative">
                  <i data-lucide="user" className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2"></i>
                  <input
                    type="text"
                    required
                    value={regName}
                    onChange={(e) => setRegName(e.target.value)}
                    placeholder="Your full name"
                    className="w-full pl-9 pr-3 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">Email Address</label>
                <div className="relative">
                  <i data-lucide="mail" className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2"></i>
                  <input
                    type="email"
                    required
                    value={regEmail}
                    onChange={(e) => setRegEmail(e.target.value)}
                    placeholder="you@domain.com"
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">Create Password</label>
                <div className="relative">
                  <i data-lucide="lock" className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2"></i>
                  <input
                    type={showRegPassword ? 'text' : 'password'}
                    required
                    minLength={6}
                    value={regPassword}
                    onChange={(e) => setRegPassword(e.target.value)}
                    placeholder="Min. 6 characters"
                    className="w-full pl-10 pr-10 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowRegPassword(!showRegPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
                  >
                    <i data-lucide={showRegPassword ? 'eye-off' : 'eye'} className="w-4 h-4"></i>
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1">Set 6-digit PIN</label>
                  <div className="relative">
                    <i data-lucide="lock" className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2"></i>
                    <input
                      type={showRegPin ? 'text' : 'password'}
                      required
                      inputMode="numeric"
                      autoComplete="new-password"
                      value={regPin}
                      onChange={(e) => setRegPin(onlyPinDigits(e.target.value))}
                      placeholder="6 digits"
                      className="w-full pl-10 pr-10 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                    />
                    <button
                      type="button"
                      onClick={() => setShowRegPin(!showRegPin)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
                    >
                      <i data-lucide={showRegPin ? 'eye-off' : 'eye'} className="w-4 h-4"></i>
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1">Confirm PIN</label>
                  <div className="relative">
                    <i data-lucide="lock" className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2"></i>
                    <input
                      type={showRegPin ? 'text' : 'password'}
                      required
                      inputMode="numeric"
                      autoComplete="new-password"
                      value={regPin2}
                      onChange={(e) => setRegPin2(onlyPinDigits(e.target.value))}
                      placeholder="Repeat the PIN"
                      className="w-full pl-10 pr-3 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                </div>
              </div>

              <button
                type="submit"
                className="w-full py-3 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-400 hover:from-emerald-400 hover:to-teal-300 text-slate-950 font-bold text-xs shadow-lg shadow-emerald-500/20 transition flex items-center justify-center gap-2 mt-1 cursor-pointer"
              >
                <span>Create Account</span>
                <i data-lucide="sparkles" className="w-4 h-4"></i>
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
