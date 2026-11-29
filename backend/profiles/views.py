"""Profile, settings and CV-upload views (CONTRACT §3).
What they do: GET/PATCH the user's own profile and plan settings, and
accept a CV PDF (<=5MB) to extract skills heuristically.
Receives: the authenticated, unlocked user + JSON / a PDF upload.
Returns: profile/settings JSON, or the extracted skills from the CV.
"""
import re

from django.contrib.auth.hashers import make_password  # noqa: F401 (kept for clarity)
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from .models import PlanSettings, Profile
from .serializers import PlanSettingsSerializer, ProfileSerializer

# Simple keyword list for CV skill extraction — keep it small and plain.
KNOWN_SKILLS = [
    "python", "django", "javascript", "typescript", "react", "vue", "angular",
    "html", "css", "tailwind", "node", "sql", "postgres", "mysql", "mongodb",
    "git", "docker", "aws", "azure", "figma", "ui", "ux", "excel",
    "pandas", "numpy", "machine learning", "data analysis", "java", "c++",
    "flutter", "kotlin", "swift", "php", "laravel", "rest api", "graphql",
]


def _extract_pdf_text(uploaded_file):
    """Pull text out of a PDF upload. Returns (text, error_or_None).

    Tries PyMuPDF (fitz) first; if it is not installed, falls back to
    reading the raw bytes and decoding them, ignoring errors. A PDF
    with no readable text (e.g. a scan) returns an error string.
    """
    data = uploaded_file.read()
    text = ""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=data, filetype="pdf")
        parts = [page.get_text() for page in doc]
        text = "\n".join(parts)
    except ImportError:
        # No PyMuPDF: raw decode still finds text in simple PDFs.
        text = data.decode("utf-8", errors="ignore")
        # Strip non-printable runs so the keyword scan sees real words.
        text = re.sub(r"[^\x20-\x7e\n]+", " ", text)
    except Exception:
        text = data.decode("utf-8", errors="ignore")
    text = text.strip()
    if len(text) < 20:
        return "", ("No readable text found in this PDF. "
                    "It may be a scanned image — please upload a PDF with "
                    "selectable text.")
    return text, None


def _skills_from_text(text):
    """Find known skills in CV text (case-insensitive keyword match)."""
    lowered = text.lower()
    found = [skill for skill in KNOWN_SKILLS if skill in lowered]
    return found


class ProfileView(APIView):
    """GET/PATCH /profile/ — the logged-in user's own profile only."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return the user's profile, creating it if it is missing."""
        profile, _ = Profile.objects.get_or_create(user=request.user)
        return Response(ProfileSerializer(profile).data)

    def patch(self, request):
        """Update profile fields; record which fields were edited."""
        profile, _ = Profile.objects.get_or_create(user=request.user)
        serializer = ProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        edited = list(request.data.keys())
        profile.edited_fields = sorted(set(profile.edited_fields) | set(edited))
        profile.save(update_fields=["edited_fields"])
        return Response(ProfileSerializer(profile).data)


class PlanSettingsView(APIView):
    """GET/PATCH /settings/ — the user's own plan settings only."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return the user's plan settings, creating them if missing."""
        settings_obj, _ = PlanSettings.objects.get_or_create(user=request.user)
        return Response(PlanSettingsSerializer(settings_obj).data)

    def patch(self, request):
        """Update plan settings (minutes 60-1080, working days, tz, lang).

        Rules:
        - Daily study time accepts any custom value from 60 min (1 hr) to
          1080 min (18 hrs).
        - Once set, daily_minutes can be changed at most once every 7 days.
        - Changing daily_minutes immediately updates pending roadmap module
          day spans (Day X - Y) and re-assigns pending DailyTasks via the
          Progress-Tracking Agent.
        """
        from datetime import timedelta
        from django.utils import timezone

        settings_obj, _ = PlanSettings.objects.get_or_create(user=request.user)
        old_minutes = int(settings_obj.daily_minutes or 60)

        # Enforce 1-change-per-week cooldown ONLY when daily_minutes is actually changing
        minutes_changed = False
        if "daily_minutes" in request.data and request.data.get("daily_minutes") is not None:
            try:
                requested_mins = int(request.data.get("daily_minutes"))
            except (TypeError, ValueError):
                return Response(
                    {"detail": "daily_minutes must be a whole number between 60 and 1080."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if requested_mins != old_minutes:
                minutes_changed = True
                last_changed = getattr(settings_obj, "daily_minutes_updated_at", None)
                if last_changed is not None:
                    next_allowed = last_changed + timedelta(days=7)
                    now = timezone.now()
                    if now < next_allowed:
                        days_left = max(1, (next_allowed - now).days + (1 if (next_allowed - now).seconds > 0 else 0))
                        return Response(
                            {
                                "detail": (
                                    "You can change your daily study time once per week (every 7 days). "
                                    f"Next change available on {next_allowed.date().isoformat()} (in {days_left} day(s))."
                                ),
                                "next_daily_minutes_change_at": next_allowed.date().isoformat(),
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )

        serializer = PlanSettingsSerializer(settings_obj, data=request.data,
                                            partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if "daily_minutes" in request.data:
            update_fields = ["daily_minutes_explicit"]
            settings_obj.daily_minutes_explicit = True
            if minutes_changed:
                settings_obj.daily_minutes_updated_at = timezone.now()
                update_fields.append("daily_minutes_updated_at")
            settings_obj.save(update_fields=update_fields)
            if minutes_changed:
                try:
                    from tasks.forecast import (
                        recompute_roadmap_day_spans,
                        replan_remaining_tasks,
                    )

                    recompute_roadmap_day_spans(request.user)
                    replan_remaining_tasks(
                        request.user, new_daily_minutes=settings_obj.daily_minutes
                    )
                except Exception:
                    pass
        return Response(PlanSettingsSerializer(settings_obj).data)


class CvUploadView(APIView):
    """POST /profile/cv/ — upload a CV PDF (<=5MB), extract skills.

    Scanned PDFs (no text) get a clear 400 error. Found skills are
    merged into the user's profile.skills list.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        """Validate the file, extract text + skills, save them on profile."""
        uploaded = request.FILES.get("cv") or request.FILES.get("file")
        if uploaded is None:
            return Response({"detail": "No file uploaded. Send it as 'cv'."},
                            status=status.HTTP_400_BAD_REQUEST)
        if uploaded.size > 5 * 1024 * 1024:
            return Response({"detail": "CV must be 5MB or smaller."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not uploaded.name.lower().endswith(".pdf"):
            return Response({"detail": "Only PDF files are accepted."},
                            status=status.HTTP_400_BAD_REQUEST)
        text, error = _extract_pdf_text(uploaded)
        if error:
            return Response({"detail": error},
                            status=status.HTTP_400_BAD_REQUEST)
        skills = _skills_from_text(text)
        profile, _ = Profile.objects.get_or_create(user=request.user)
        profile.skills = sorted(set(profile.skills) | set(skills))
        profile.save(update_fields=["skills"])
        return Response({"skills": skills, "profile_skills": profile.skills,
                         "text_chars": len(text)})
