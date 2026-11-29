"""Encrypt API keys at rest (LLM Provider Manager).

What it does: encrypts a provider API key before it is saved, and
decrypts it only when the server needs to call that provider.
Receives: a plain key string. Returns: an encrypted string / plain key.
Security notes (read before changing this):
  * The encryption key is derived from Django's SECRET_KEY — so a
    database backup alone does not leak the API keys, but anyone with
    both the database AND settings.py can decrypt them. That is the
    honest limit of encrypting on the same server that uses the keys.
  * Keys are NEVER returned in full by any API or the admin list view
    — only a masked form like "gsk_...8f2a". Only the server-side
    call code ever decrypts a key, and it never logs it.
  * If `cryptography` is not installed, we fall back to Django's
    signing (tamper-proof, but NOT encrypted) and say so in README.
"""
import base64
import hashlib
import logging

# Warnings here go to Django's logs (never a key — see below).
logger = logging.getLogger(__name__)

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover - only when cryptography is missing
    Fernet = None
    InvalidToken = Exception


def _fernet():
    """Build the Fernet cipher from Django's SECRET_KEY, or None."""
    if Fernet is None:
        return None
    from django.conf import settings

    # Fernet needs a 32-byte url-safe base64 key; SHA-256 gives us that.
    raw = hashlib.sha256(str(settings.SECRET_KEY).encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt_key(plain_key):
    """Encrypt a plain API key for storage. Empty stays empty."""
    if not plain_key:
        return ""
    cipher = _fernet()
    if cipher is None:
        # Fallback: signed (tamper-proof) but not encrypted.
        from django.core import signing

        return "signed:" + signing.dumps(plain_key)
    return "fernet:" + cipher.encrypt(plain_key.encode("utf-8")).decode("utf-8")


def decrypt_key(stored):
    """Decrypt a stored key back to plain text. Empty stays empty."""
    if not stored:
        return ""
    if stored.startswith("fernet:"):
        cipher = _fernet()
        if cipher is None:
            return ""
        try:
            return cipher.decrypt(stored[len("fernet:"):].encode("utf-8")).decode("utf-8")
        except InvalidToken:
            # The stored value will not decrypt — most likely the
            # SECRET_KEY changed since the key was saved. Say so in
            # the logs (never the key itself) instead of failing
            # silently: silently returning "" made a saved-but-
            # unreadable key look exactly like "no key saved".
            logger.warning(
                "A stored API key could not be decrypted "
                "(InvalidToken) — it was probably saved under a "
                "different SECRET_KEY and must be re-entered.")
            return ""
    if stored.startswith("signed:"):
        from django.core import signing

        try:
            return signing.loads(stored[len("signed:"):])
        except Exception:
            return ""
    # Very old rows (plain text, from before encryption existed).
    return stored


def looks_like_masked_key(value):
    """True when a value looks like a MASKED display key, not a real key.

    The admin page only ever SHOWS a key masked — "gsk_...8f2a"
    (first 4 chars + "..." + last 4) or "****" for a short key —
    so a value shaped like that can never be a real key the admin
    typed. It means a masked value was sent back (or stored) by
    mistake, and treating it as a real key would destroy the saved
    one. Used by the serializer (never store it) and by the Test
    flow (tell the admin to re-enter the full key once).
    """
    if not value:
        return False
    value = str(value).strip()
    return value == "****" or "..." in value


def mask_key(plain_key):
    """Mask a key for display: first 4 chars + '...' + last 4 chars.

    Example: "gsk_abc123...8f2a" -> actually "gsk_...8f2a".
    Returns "" for an empty key, "****" when the key is too short.
    """
    if not plain_key:
        return ""
    key = plain_key.strip()
    if len(key) <= 8:
        return "****"
    return key[:4] + "..." + key[-4:]
