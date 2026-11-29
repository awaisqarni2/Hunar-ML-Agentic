// Profile & Settings view: real data only.
// GET/PATCH /api/v1/profile/ (name, goal, level, skills, education)
// GET/PATCH /api/v1/settings/ (daily_minutes, working_days,
// timezone, language) and POST /api/v1/pin/change/.
// Defaults (SRS v1.1 §3.2.7): 60 minutes a day,
// timezone Asia/Karachi. No fallback names, roles or emails.
// NOTE (Nov 2026): the scheduled daily report is gone — reports are
// requested on demand from the Dashboard — so there is no report-time
// setting on this page any more.

import React, { useEffect, useState } from 'react';
import { api, apiError } from '../api.js';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const TIMEZONES = ['Asia/Karachi', 'Asia/Dubai', 'Europe/London', 'America/New_York'];

export default function SettingsView({
  userProfile,
  onSaveProfile,
  showToast
}) {
  const [profile, setProfile] = useState(null);
  const [error, setError] = useState('');
  const [okMsg, setOkMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  // Editable copies of the settings. Defaults (SRS v1.1 §3.2.7):
  // 60 minutes a day, Asia/Karachi.
  const [minutes, setMinutes] = useState(60);
  const [canChangeMinutes, setCanChangeMinutes] = useState(true);
  const [nextChangeDate, setNextChangeDate] = useState(null);
  const [workingDays, setWorkingDays] = useState(['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']);
  const [timezone, setTimezone] = useState('Asia/Karachi');
  const [language, setLanguage] = useState('en');
  // Editable profile fields.
  const [fullName, setFullName] = useState('');
  const [goal, setGoal] = useState('');
  const [level, setLevel] = useState('Beginner');
  const [editingProfile, setEditingProfile] = useState(false);
  // Change PIN: old PIN + new PIN twice (POST /pin/change/).
  const [oldPin, setOldPin] = useState('');
  const [newPin, setNewPin] = useState('');
  const [newPin2, setNewPin2] = useState('');
  const [pinMsg, setPinMsg] = useState('');

  // Fill the form from the real profile + settings. The shell's
  // userProfile (already loaded) fills the name/goal at once; the
  // API load confirms them and fills the settings.
  useEffect(() => {
    setFullName(userProfile?.name || '');
    setGoal(userProfile?.role || '');
    Promise.all([api.get('/profile/'), api.get('/settings/')])
      .then(([p, s]) => {
        setProfile(p.data);
        setFullName(p.data.full_name || p.data.name || userProfile?.name || '');
        setGoal(p.data.goal || userProfile?.role || '');
        setLevel(p.data.level || 'Beginner');
        setMinutes(s.data.daily_minutes ?? 60);
        setCanChangeMinutes(s.data.can_change_daily_minutes !== false);
        setNextChangeDate(s.data.next_daily_minutes_change_at || null);
        setWorkingDays(s.data.working_days || ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']);
        setTimezone(s.data.timezone || 'Asia/Karachi');
        setLanguage(s.data.language || 'en');
      })
      .catch((e) => setError(apiError(e)))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function saveSettings(e) {
    e.preventDefault();
    const clamped = Math.max(60, Math.min(1080, Number(minutes) || 60));
    setMinutes(clamped);
    setBusy(true); setError(''); setOkMsg('');
    try {
      const payload = { working_days: workingDays, timezone, language };
      if (canChangeMinutes) {
        payload.daily_minutes = clamped;
      }
      const { data } = await api.patch('/settings/', payload);
      if (data) {
        setCanChangeMinutes(data.can_change_daily_minutes !== false);
        setNextChangeDate(data.next_daily_minutes_change_at || null);
      }
      setOkMsg(
        canChangeMinutes
          ? 'Settings saved. Your pending roadmap module days and daily tasks have been recalculated.'
          : 'Settings saved (daily study time stays locked until the weekly cooldown ends).'
      );
    } catch (err) { setError(apiError(err)); } finally { setBusy(false); }
  }

  async function saveProfile(e) {
    e.preventDefault();
    setBusy(true); setError(''); setOkMsg('');
    try {
      const { data } = await api.patch('/profile/', { full_name: fullName, goal, level });
      setProfile(data); setEditingProfile(false);
      if (onSaveProfile) {
        onSaveProfile({
          ...userProfile,
          name: data.full_name || data.name || fullName,
          role: data.goal || goal,
        });
      }
      setOkMsg('Profile saved. Hand-edited fields are never overwritten by the AI.');
    } catch (err) { setError(apiError(err)); } finally { setBusy(false); }
  }

  async function changePin() {
    if (oldPin.length !== 6 || newPin.length !== 6 || newPin2.length !== 6) {
      setPinMsg('All three PIN fields need 6 digits.');
      return;
    }
    if (newPin !== newPin2) { setPinMsg('The two new PINs do not match.'); return; }
    setPinMsg('');
    try {
      await api.post('/pin/change/', { old_pin: oldPin, new_pin: newPin, new_pin2: newPin2 });
      setPinMsg('PIN changed.');
      setOldPin(''); setNewPin(''); setNewPin2('');
    } catch (err) { setPinMsg(apiError(err)); }
  }

  function toggleDay(d) {
    setWorkingDays((days) => days.includes(d) ? days.filter((x) => x !== d) : [...days, d]);
  }

  if (loading) return (
    <section className="tab-view flex-1 max-w-4xl w-full mx-auto px-4 md:px-8 py-8">
      <p className="text-sm text-slate-400">Loading your settings…</p>
    </section>
  );

  const skills = profile?.skills || [];
  const education = profile?.education;
  const eduText = typeof education === 'string' ? education
    : Array.isArray(education) ? education.map((e) => (typeof e === 'string' ? e : e.degree || e.title || '')).join(', ')
    : education?.degree || education?.title || '';

  return (
    <section
      id="view-settings"
      className="tab-view flex-1 max-w-4xl w-full mx-auto px-4 md:px-8 py-8 space-y-6"
    >
      <div>
        <h2 className="text-2xl font-bold text-white">Preferences &amp; Agent Configuration</h2>
        <p className="text-sm text-slate-400 mt-1">Manage profile, multi-agent behavioral weights, and AI preferences</p>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">{error}</div>}
      {okMsg && <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs">{okMsg}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Profile card */}
        <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6 space-y-4">
          <h3 className="text-base font-bold text-white border-b border-slate-800 pb-3">Your Profile</h3>
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center font-bold text-emerald-400 text-lg">
              {(fullName || 'H').charAt(0).toUpperCase()}
            </div>
            <div className="overflow-hidden">
              <b className="text-slate-100 text-sm block truncate">{fullName || 'Hunar user'}</b>
              <span className="text-xs text-slate-400 block truncate">{userProfile?.email || ''}</span>
            </div>
          </div>
          {editingProfile ? (
            <form onSubmit={saveProfile} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Full name</label>
                <input
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Career goal</label>
                <input
                  value={goal}
                  onChange={(e) => setGoal(e.target.value)}
                  placeholder="e.g. Frontend Developer"
                  className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Level</label>
                <select
                  value={level}
                  onChange={(e) => setLevel(e.target.value)}
                  className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
                >
                  <option>Beginner</option><option>Intermediate</option><option>Advanced</option>
                </select>
              </div>
              <button className="px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition cursor-pointer" disabled={busy} type="submit">Save profile</button>
            </form>
          ) : (
            <>
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Career goal</label>
                <div className="text-sm"><b className="text-slate-100">{goal || 'Not set yet'}</b></div>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Level</label>
                <div className="text-sm text-slate-200">{level} — {Math.round(minutes / 60 * 10) / 10} hours a day</div>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Skills</label>
                <div className="flex flex-wrap gap-2">
                  {skills.length === 0 && <span className="text-slate-500 text-sm">No skills listed yet — upload your CV in Chat.</span>}
                  {skills.map((s, i) => (
                    <span key={i} className="px-2.5 py-1 rounded-lg bg-slate-800 text-slate-200 text-xs font-medium border border-slate-700">
                      {typeof s === 'string' ? s : s.name || ''}
                    </span>
                  ))}
                </div>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-400 mb-1">Education</label>
                <div className="text-sm text-slate-200">{eduText || 'Not set yet'}</div>
              </div>
              <button
                type="button"
                onClick={() => setEditingProfile(true)}
                className="px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition cursor-pointer"
              >
                Edit Profile
              </button>
            </>
          )}
          <p className="text-xs text-slate-500">🔒 <b className="text-slate-300">Hand-edited fields are never overwritten by the AI.</b> If you change something here, Hunar will ask before changing it again.</p>
        </div>

        {/* Plan settings card */}
        <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6 space-y-4">
          <h3 className="text-base font-bold text-white border-b border-slate-800 pb-3">Plan Settings</h3>
          <form onSubmit={saveSettings} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-400 mb-1">
                Daily study time (60 min – 18 hrs / 1080 min)
              </label>
              <div className="flex items-center gap-3 flex-wrap">
                <input
                  type="number"
                  min={60}
                  max={1080}
                  step={5}
                  disabled={!canChangeMinutes}
                  value={minutes}
                  onChange={(e) => setMinutes(e.target.value)}
                  className="w-28 px-3 py-2 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm font-bold focus:outline-none focus:border-emerald-500 disabled:opacity-50"
                />
                <input
                  type="range"
                  min={60}
                  max={1080}
                  step={15}
                  disabled={!canChangeMinutes}
                  value={Math.max(60, Math.min(1080, Number(minutes) || 60))}
                  onChange={(e) => setMinutes(Number(e.target.value))}
                  className="flex-1 min-w-[140px] accent-emerald-500 disabled:opacity-50"
                />
                <span className="text-sm font-bold text-emerald-400 whitespace-nowrap">
                  {Number(minutes) || 60} min ({Math.floor((Number(minutes) || 60) / 60)}h {(Number(minutes) || 60) % 60}m / day)
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5 mt-2">
                {[60, 120, 180, 240, 360, 480, 720, 1080].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    disabled={!canChangeMinutes}
                    onClick={() => setMinutes(preset)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition cursor-pointer disabled:opacity-40 ${
                      Number(minutes) === preset
                        ? 'bg-emerald-500/20 border-emerald-500/50 text-emerald-300'
                        : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {preset / 60}h
                  </button>
                ))}
              </div>
              {!canChangeMinutes && nextChangeDate ? (
                <p className="text-xs text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-xl px-3 py-2 mt-2">
                  ⏳ You can change your daily study time once per week. Next change available on <b>{nextChangeDate}</b>.
                </p>
              ) : (
                <p className="text-xs text-slate-500 mt-1.5">
                  You can set any custom study time (60 min – 18 hrs) once per week. Changing it updates your pending roadmap module days and daily tasks automatically.
                </p>
              )}
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-400 mb-1">Working days</label>
              <div className="flex flex-wrap gap-2">
                {DAYS.map((d) => (
                  <button
                    key={d} type="button"
                    onClick={() => toggleDay(d)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition cursor-pointer ${workingDays.includes(d) ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300' : 'bg-slate-950 border-slate-800 text-slate-400'}`}
                  >
                    {d}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-400 mb-1">Timezone</label>
              <select
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
              >
                {TIMEZONES.map((tz) => <option key={tz} value={tz}>{tz}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-400 mb-1">Language</label>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="w-full px-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
              >
                <option value="en">English</option>
                <option value="ur">اردو — Urdu</option>
              </select>
            </div>
            <div className="flex justify-between items-center pt-2">
              <p className="text-xs text-slate-500">Changing daily minutes will re-assign your future tasks.</p>
              <button className="px-6 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition cursor-pointer" disabled={busy} type="submit">Save Settings</button>
            </div>
          </form>

          {/* Change PIN */}
          <div className="border-t border-slate-800 pt-4">
            <label className="block text-xs font-semibold text-slate-400 mb-2">Change PIN</label>
            <div className="grid grid-cols-3 gap-2">
              <input
                type="password" inputMode="numeric" maxLength={6} placeholder="Old PIN"
                value={oldPin} onChange={(e) => setOldPin(e.target.value.replace(/\D/g, '').slice(0, 6))}
                className="w-full px-3 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
              />
              <input
                type="password" inputMode="numeric" maxLength={6} placeholder="New PIN"
                value={newPin} onChange={(e) => setNewPin(e.target.value.replace(/\D/g, '').slice(0, 6))}
                className="w-full px-3 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
              />
              <input
                type="password" inputMode="numeric" maxLength={6} placeholder="New PIN again"
                value={newPin2} onChange={(e) => setNewPin2(e.target.value.replace(/\D/g, '').slice(0, 6))}
                className="w-full px-3 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-emerald-500"
              />
            </div>
            <div className="flex items-center gap-3 mt-2">
              <button type="button" onClick={changePin} className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 transition cursor-pointer">Change PIN</button>
              {pinMsg && <p className="text-xs text-emerald-300">{pinMsg}</p>}
            </div>
          </div>
          <p className="text-xs text-slate-500">💬 <b className="text-slate-300">You can also change these by asking in chat.</b></p>
        </div>
      </div>
    </section>
  );
}
