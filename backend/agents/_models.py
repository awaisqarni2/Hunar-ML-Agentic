"""Lazy Django model lookup for the agents/services code.

What it does: finds a model class by (app label, model name) only when
a function actually needs the database, so importing agents, tools or
services never requires Django settings to be configured yet.
Receives: an app label + model name, or a user object.
Returns: the model class, or a get-or-created Profile/PlanSettings row.
"""
# NOTE: keep every import inside the functions below. Importing Django
# models at module level would force settings to be configured just to
# import this package (and would break plain unit tests of the pure
# helpers in roadmap_engine / tracker / supervisor).

# Real app labels in this project (CONTRACT §2): accounts, profiles,
# roadmaps, tasks, reports, chat, admin_dashboard.
_MODEL_CACHE = {}


def get_model(app_label, model_name):
    """Return a model class, or None if that app/model is not installed.

    Looks the model up in the Django app registry at call time, so this
    works no matter which order apps were loaded in.
    """
    key = (app_label, model_name.lower())
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    try:
        from django.apps import apps

        model = apps.get_model(app_label, model_name)
    except Exception:
        model = None
    _MODEL_CACHE[key] = model
    return model


def find_model(model_name):
    """Return a model class by name alone, scanning every installed app.

    Fallback for get_model(): used when an app label changes. Returns
    the first match, or None when no installed app has that model.
    """
    try:
        from django.apps import apps

        wanted = model_name.lower()
        for app_config in apps.get_app_configs():
            model = app_config.models.get(wanted)
            if model is not None:
                return model
    except Exception:
        return None
    return None


def model(app_label, model_name):
    """Return the model class, trying its app label first, then any app."""
    found = get_model(app_label, model_name)
    return found if found is not None else find_model(model_name)


def get_user_model():
    """Return the project's User model (accounts.User)."""
    from django.contrib.auth import get_user_model as _get

    return _get()


def get_profile(user):
    """Return the user's Profile row, creating it with defaults if needed."""
    Profile = model("profiles", "Profile")
    profile, _ = Profile.objects.get_or_create(user=user)
    return profile


def get_settings(user):
    """Return the user's PlanSettings row, creating it if needed."""
    PlanSettings = model("profiles", "PlanSettings")
    settings_row, _ = PlanSettings.objects.get_or_create(user=user)
    return settings_row


def active_roadmap(user):
    """Return the user's primary Active Roadmap, or None when there is none."""
    Roadmap = model("roadmaps", "Roadmap")
    return (
        Roadmap.objects.filter(user=user, status="Active")
        .order_by("-is_primary", "-version")
        .first()
    )


def active_roadmaps(user):
    """Return all Active Roadmaps for this user (primary first, newest first)."""
    Roadmap = model("roadmaps", "Roadmap")
    return list(
        Roadmap.objects.filter(user=user, status="Active")
        .order_by("-is_primary", "-version")
    )


def log_agent(user, agent, event_type, detail=""):
    """Write one AgentLog row. Never raises, never logs chat text.

    Receives: a user (or None), agent name, event type, short detail
    such as an intent name. Returns: the log row, or None on any error.
    The caller must never pass chat text, passwords or PINs as `detail`.
    """
    try:
        AgentLog = model("chat", "AgentLog")
        if AgentLog is None:
            return None
        return AgentLog.objects.create(
            user=user, agent=agent, event_type=event_type, detail=detail or ""
        )
    except Exception:
        # Logging must never break the chat reply itself.
        return None
