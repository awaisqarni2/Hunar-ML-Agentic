// PIN lock screen (new dark auth gateway, 22 Nov 2026): 6 separate digit boxes.
// Shown when a refresh token exists but there is no unlocked access
// token. POST /api/v1/pin/verify/ {pin} returns a new access token
// with unlocked=true. 5 wrong tries lock for 5 min.
//
// Keyboard first: the physical keyboard is the MAIN way to type the
// PIN — the on-screen keypad below is only an alternative.
//   * Type a digit -> it fills the focused box and moves to the next.
//   * Backspace -> deletes the box and moves back.
//   * Left / Right arrows -> move between boxes.
//   * Paste 6 digits -> fills all boxes at once.
//   * Enter (or the Unlock button) -> submits.
//   * Typing the 6th digit submits automatically.

import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, apiError } from '../api.js';
import { setTokens, clearTokens } from '../auth.js';

const PIN_LENGTH = 6; // 6-digit PIN, one box per digit.

export default function PinLock({ onUnlocked, redirectTo = '/', loginPath = '/login' }) {
  const navigate = useNavigate();
  // digits[i] is one character ("" when empty). One box per digit.
  const [digits, setDigits] = useState(Array(PIN_LENGTH).fill(''));
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // Refs to the 6 box inputs, so we can move focus between them.
  const boxRefs = useRef([]);
  const busyRef = useRef(false); // guard so auto-submit cannot fire twice.

  function focusBox(index) {
    // Keep the index inside 0..5, then focus that box.
    const i = Math.max(0, Math.min(PIN_LENGTH - 1, index));
    boxRefs.current[i]?.focus();
    boxRefs.current[i]?.select();
  }

  async function submitPin(pin) {
    // Send one PIN to the server. Called by Enter, the button, and
    // automatically when the 6th digit is typed.
    if (busyRef.current || pin.length !== PIN_LENGTH) return;
    busyRef.current = true; setBusy(true); setError('');
    try {
      const { data } = await api.post('/pin/verify/', { pin });
      setTokens({ access: data.access });
      // Tell the shell we unlocked (it reloads the profile + chat);
      // navigating to `redirectTo` sends users to '/' and admins to '/admin'.
      if (onUnlocked) onUnlocked(data.access);
      if (redirectTo) navigate(redirectTo, { replace: true });
    } catch (err) {
      setError(apiError(err));
      // Wrong PIN: clear the boxes and start again at the first one.
      setDigits(Array(PIN_LENGTH).fill(''));
      focusBox(0);
    } finally { busyRef.current = false; setBusy(false); }
  }

  function submit(e) {
    // The form's submit (Enter key, or the Unlock button).
    e.preventDefault();
    submitPin(digits.join(''));
  }

  function changeBox(index, value) {
    // A digit was typed in box `index`. Keep only the last digit
    // (typing over a filled box replaces it), move to the next box,
    // and auto-submit when all 6 boxes are full.
    const digit = value.replace(/\D/g, '').slice(-1);
    if (!digit) return; // not a digit: ignore it.
    const next = [...digits];
    next[index] = digit;
    setDigits(next);
    if (next.join('').length === PIN_LENGTH) {
      submitPin(next.join(''));
    } else {
      focusBox(index + 1);
    }
  }

  function keyDownBox(index, e) {
    // Backspace: clear this box; if it was already empty, go back
    // one box and clear that one too. Arrows: move between boxes.
    if (e.key === 'Backspace') {
      e.preventDefault();
      const next = [...digits];
      if (next[index]) {
        next[index] = ''; // this box had a digit: just clear it.
        setDigits(next);
      } else if (index > 0) {
        next[index - 1] = ''; // box was empty: go back and clear that one.
        setDigits(next);
        focusBox(index - 1);
      }
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault(); focusBox(index - 1);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault(); focusBox(index + 1);
    }
    // Enter is handled by the <form> submit; other keys are ignored.
  }

  function pastePin(e) {
    // Pasting "123456" fills all 6 boxes at once (and auto-submits).
    e.preventDefault();
    const pasted = (e.clipboardData?.getData('text') || '')
      .replace(/\D/g, '').slice(0, PIN_LENGTH);
    if (!pasted) return;
    const next = Array(PIN_LENGTH).fill('');
    pasted.split('').forEach((d, i) => { next[i] = d; });
    setDigits(next);
    if (next.join('').length === PIN_LENGTH) {
      submitPin(next.join(''));
    } else {
      focusBox(pasted.length);
    }
  }

  function pressKeypad(digit) {
    // On-screen keypad: same as typing — fill the first empty box.
    // This is only an alternative; the keyboard never needs it.
    const index = digits.findIndex((d) => !d);
    if (index === -1) return; // all boxes full already.
    changeBox(index, digit);
  }

  function pressKeypadBackspace() {
    // On-screen keypad backspace: clear the last filled box.
    const filled = digits.map((d, i) => (d ? i : -1)).filter((i) => i >= 0);
    if (!filled.length) return;
    const index = filled[filled.length - 1];
    const next = [...digits]; next[index] = '';
    setDigits(next); focusBox(index);
  }

  const pin = digits.join('');
  const complete = pin.length === PIN_LENGTH;

  return (
    <div className="auth-gateway">
      <div className="auth-gateway-glow" aria-hidden="true" />
      <div className="auth-grid">
        <div className="auth-brand">
          <div>
            <div className="auth-brand-badge">
              <span className="logo">H<span>.</span></span>
              <span>HUNAR AI</span>
            </div>
            <h1>Welcome back.<br />Enter your PIN to continue.</h1>
            <p>Your plan is locked on this device until you unlock it with your 6-digit PIN.</p>
          </div>
          <div className="auth-brand-foot">Trusted by students and career switchers • English &amp; Urdu</div>
        </div>
        <div className="auth-form-col">
          <h2>Locked</h2>
          <p>Enter your 6-digit PIN to unlock Hunar. You can type it on your keyboard — no need to tap the keypad.</p>
          {error && <div className="error">{error}</div>}
          <form onSubmit={submit}>
            {/* 6 boxes: one digit each. First box is focused on load,
                so the user can just start typing on the keyboard. */}
            <div className="pin-boxes" onPaste={pastePin}>
              {digits.map((digit, i) => (
                <input key={i} className="pin-box" type="password"
                  inputMode="numeric" autoComplete="one-time-code"
                  maxLength={1} value={digit} aria-label={`PIN digit ${i + 1}`}
                  autoFocus={i === 0}
                  ref={(el) => { boxRefs.current[i] = el; }}
                  onChange={(e) => changeBox(i, e.target.value)}
                  onKeyDown={(e) => keyDownBox(i, e)}
                  onFocus={(e) => e.target.select()} />
              ))}
            </div>
            <button className="btn auth-submit" disabled={busy || !complete} type="submit">Unlock</button>
          </form>
          {/* On-screen keypad: an alternative for touch users only. */}
          <div className="pin-keypad" aria-label="On-screen keypad">
            {['1', '2', '3', '4', '5', '6', '7', '8', '9', '', '0', '⌫'].map((key, i) => (
              key === '' ? <span key={i} /> : (
                <button key={key} type="button" className="pin-key"
                  onClick={() => (key === '⌫' ? pressKeypadBackspace() : pressKeypad(key))}>
                  {key}
                </button>
              )
            ))}
          </div>
          <div className="auth-link">
            <a href="#" onClick={(e) => { e.preventDefault(); clearTokens(); navigate(loginPath, { replace: true }); }}>Log in with password instead</a>
          </div>
          <p className="auth-note">5 wrong tries lock Hunar for 5 minutes.</p>
        </div>
      </div>
    </div>
  );
}
