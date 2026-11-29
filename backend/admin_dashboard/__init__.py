"""Custom Admin Dashboard app (SRS §3.2.9, §3.2.10).

What it does: the real backend for the custom admin dashboard —
Users, Analytics, Agent Logs and System Settings under /api/v1/admin/.
The LLM Providers tab keeps its own endpoints (llm_providers app);
the Django admin stays as a technical fallback only.
Receives: admin requests (logged in, PIN-unlocked, staff).
Returns: JSON for the dashboard pages. Never returns chat text,
passwords, PINs or API keys.
"""
