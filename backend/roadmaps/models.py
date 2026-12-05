"""Roadmap + Milestone models (CONTRACT §2, SRS §3.3.1).
What they do: Roadmap is one versioned learning plan per user;
Milestone groups its items (title, minutes, video, doc, practice).
Durations are in DAYS everywhere (SRS v1.1): Roadmap.total_days,
Milestone start/end dates. Roadmap.source is Generated (built by
Hunar) or Uploaded (built exactly from the user's file).
Receives: a User and a title/days. Returns: the plan and its steps.
"""
from datetime import timedelta
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

# 30-day static TTL for Tier 1 Canonical Core Roadmaps (Architecture §TTL).
CORE_ROADMAP_TTL_DAYS = 30


class Roadmap(models.Model):
    """One version of a user's learning plan. Old versions get Archived."""

    class Status(models.TextChoices):
        ACTIVE = "Active", "Active"
        ARCHIVED = "Archived", "Archived"

    # How the plan was built: "detailed" (the full deep plan),
    # "80_20" (the vital 20% of topics, focused and shorter) or
    # "custom" (the user's own stated requirements). Stored so a
    # replan rebuilds the roadmap in the SAME style it was made in.
    class Style(models.TextChoices):
        DETAILED = "detailed", "Detailed"
        EIGHTY_TWENTY = "80_20", "80/20 rule"
        CUSTOM = "custom", "Custom requirement"

    class Source(models.TextChoices):
        GENERATED = "Generated", "Generated"
        UPLOADED = "Uploaded", "Uploaded"

    # How the plan was built: "standard" (an industry-standard
    # template, built exactly as it is — 84 days, 60 minutes a day)
    # or "customised" (the same template as a base, shaped around
    # the user's skills, time and style). `standard_key` names the
    # template used ("frontend", "backend", ...), or "" when the
    # plan did not come from a standard template.
    class BuildMode(models.TextChoices):
        STANDARD = "standard", "Industry Standard"
        CUSTOMISED = "customised", "Customised"

    build_mode = models.CharField(max_length=10, choices=BuildMode.choices,
                                  default=BuildMode.CUSTOMISED)
    standard_key = models.CharField(max_length=30, blank=True, default="")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="roadmaps")
    title = models.CharField(max_length=200)
    # Exactly 3 lines about the roadmap, generated at build time
    # from the goal + retrieved roadmap.sh content (see
    # agents/roadmap_engine.build_description) and editable by hand
    # (PATCH /roadmaps/<id>/ {description}). Older roadmaps get
    # their 3 lines backfilled by migration 0006.
    description = models.TextField(blank=True, default="")
    # Total length of the plan in DAYS (SRS v1.1 §3.2.13: "All
    # durations are measured in days, never in weeks"). 84 days is
    # the old 12-week default, kept so existing plans keep their
    # length when the migration converts weeks * 7.
    total_days = models.IntegerField(default=84)
    version = models.IntegerField(default=1)
    status = models.CharField(max_length=10, choices=Status.choices,
                              default=Status.ACTIVE)
    is_primary = models.BooleanField(default=True)
    style = models.CharField(max_length=10, choices=Style.choices,
                             default=Style.DETAILED,
                             help_text="Detailed, 80/20 rule, or Custom.")
    # The user's own words for a "custom" roadmap (days, minutes a
    # day, focus topics) — kept so a replan honours them too.
    custom_style = models.TextField(blank=True, default="")
    # Where this version came from: built by Hunar (Generated) or
    # built exactly from a file the user uploaded (Uploaded).
    source = models.CharField(max_length=10, choices=Source.choices,
                              default=Source.GENERATED)
    # Recommendations the Roadmap Agent made about this roadmap
    # (uploads only): [{index, text, action, status}] where status
    # is pending / applied / rejected. The user sees {index, text};
    # `action` is what "apply" does, `status` records the answer.
    recommendations = models.JSONField(default=list, blank=True)
    change_reason = models.CharField(max_length=200, blank=True, default="")
    change_summary = models.TextField(blank=True, default="")
    sources = models.JSONField(default=list, blank=True)
    # Deep-reasoning outputs (v4 async research agent):
    # proven_path: aggregated patterns from >=5 real-person accounts.
    # reasoning_summary: short human-readable summary of key planning decisions.
    # confidence: "high" | "medium" | "low" based on evidence strength.
    # start_date: Tracker-only calendar anchor (NEVER rendered on Roadmap UI).
    proven_path = models.JSONField(default=dict, blank=True)
    reasoning_summary = models.TextField(blank=True, default="")
    confidence = models.CharField(max_length=16, blank=True, default="")
    start_date = models.DateField(null=True, blank=True)
    # Roadmap-level essentials from the Roadmap Agent's research:
    # {goal_video, courses, best_practices, mistakes_to_avoid,
    #  interview_prep, transcript_insights, brief}. {} on old rows.
    extras = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Last changed (any save bumps this). The Roadmap page and the
    # generate queue read it to show the freshest version first.
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def custom_requirements(self):
        """Old name for custom_style (kept so old callers still work)."""
        return self.custom_style

    @custom_requirements.setter
    def custom_requirements(self, value):
        self.custom_style = value or ""

    def __str__(self):
        """Return title + version, for admin lists."""
        return f"{self.title} v{self.version}"


class RoadmapGeneration(models.Model):
    """One queued roadmap build (the async generate queue row).

    Why a real model row: building a roadmap can take a while
    (research + LLM), so the frontend asks for a build and then
    polls this row instead of waiting on one long request. The
    row records the goal, the current step (a short label such as
    "Researching"), the step list ([{label, status}] where status
    is pending / active / done), and — when the build finishes —
    the Roadmap it built (or the plain error message when it
    failed). The service updates `current_step` and `steps` as it
    goes, so a client that times out can keep polling and still
    see the progress. One row per request: asking again makes a
    new row, never reuses an old one.
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE,
                             related_name="roadmap_generations")
    goal = models.CharField(max_length=200)
    status = models.CharField(max_length=12, choices=Status.choices,
                              default=Status.QUEUED)
    # The step the build is on right now ("Searching the web", ...),
    # "" when it has not started yet.
    current_step = models.CharField(max_length=80, blank=True, default="")
    # The build's steps in order: [{label, status, note}] with status
    # pending / active / done / failed.
    steps = models.JSONField(default=list, blank=True)
    # Live progress percentage (0..100) and human-readable stage notes / preview.
    percent = models.IntegerField(default=0)
    notes = models.JSONField(default=dict, blank=True)
    reasoning_summary = models.TextField(blank=True, default="")
    cancelled = models.BooleanField(default=False)
    # Request parameters stored so the background worker & management command
    # can execute or resume any queued row idempotently.
    params = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # The finished Roadmap, once the build is done (null until
    # then; SET_NULL so deleting a roadmap never deletes its
    # queue history).
    roadmap = models.ForeignKey(
        Roadmap, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="generations")
    # The plain failure message when status is failed ("" otherwise).
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        """Return the user + goal + status, for admin lists."""
        return f"{self.user.username} — {self.goal} ({self.status})"


class StandardRoadmap(models.Model):
    """One reusable roadmap template the admin manages (SRS §3.2.9).

    Why a real model row: until now the standard templates lived
    only as hardcoded dicts in agents/roadmap_engine.py (TEMPLATES)
    and as vendored roadmap.sh files in backend/knowledge/ — an
    admin could not add, edit, deactivate or delete one, and an
    uploaded roadmap could never become a standard other users
    could pick. This row IS the template: `milestones` holds the
    whole plan in curated-template shape
    {title, description, items: [{title, description, minutes,
    video_title, video_channel, video_url, doc_title, doc_url,
    practice, subtopics: [...]}]}.
    `key` is the slug users pick as standard_key ("frontend", ...).
    `source` says where the row came from: "vendored" (seeded from
    the curated templates + vendored snapshots, see migration 0007)
    or "uploaded" (an admin uploaded a file). `is_active=False`
    hides the template everywhere (it leaves the one registry).
    Existing user roadmaps are never touched by an edit or a
    delete here: a built Roadmap holds a COPY of the template's
    content, and only the key string (Roadmap.standard_key) —
    so changing this row never rewrites anyone's plan.
    A vendored row can only be deactivated, never deleted (the
    vendored files are the fallback); only uploaded rows delete.
    """

    class Source(models.TextChoices):
        VENDORED = "vendored", "Vendored"
        UPLOADED = "uploaded", "Uploaded"
        # Built by the Roadmap agent itself, from the Admin
        # Dashboard's "build with agent" action (Task 5): the agent
        # researched the goal (snapshots + live roadmap.sh + job
        # listings) and stored the plan as a template. Like an
        # uploaded row it can be edited, deactivated and deleted —
        # it can always be rebuilt by the agent.
        AGENT = "agent", "Agent-built"

    key = models.SlugField(max_length=60, unique=True)
    title = models.CharField(max_length=200)
    # Words that match this template to a goal ("frontend",
    # "front-end", "web developer") — the same idea as the
    # curated templates' keywords, and the vendored retriever's
    # goal phrases. Stored as a plain list of strings.
    keywords = models.JSONField(default=list, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices,
                              default=Source.VENDORED)
    is_active = models.BooleanField(default=True)
    # The whole plan, in curated-template shape (see the class
    # docstring). Items carry a video_url ONLY when the admin
    # supplied a verified link — never an invented one.
    milestones = models.JSONField(default=list, blank=True)
    sources = models.JSONField(default=dict, blank=True)
    # Who uploaded this template (admin uploads only) and the
    # file it came from. Both stay empty for vendored rows.
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="uploaded_roadmaps")
    original_filename = models.CharField(max_length=200, blank=True,
                                         default="")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        """Return key + title, for admin lists."""
        return f"{self.key} — {self.title}"


class Milestone(models.Model):
    """One dated block inside a Roadmap, holding a list of items (JSON).

    Each item: {title, description, minutes, video_title, video_channel,
    doc_title, doc_url, practice}. `mistakes_to_avoid` and
    `effective_way` are the per-milestone study guidance shown on the
    Roadmap page and in the Details view. `details` caches the
    detailed study guide the Details endpoint researched — a dict
    {why_it_matters, sequence: [{topic, description, subtopics: [...],
    resources: [...]}], mistakes_to_avoid, effective_way} — so a
    second click is instant and does not call the LLM again.
    """

    roadmap = models.ForeignKey(Roadmap, on_delete=models.CASCADE,
                                related_name="milestones")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    order = models.IntegerField(default=0)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    items = models.JSONField(default=list, blank=True)
    mistakes_to_avoid = models.TextField(blank=True, default="")
    effective_way = models.TextField(blank=True, default="")
    details = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        """Return the milestone title, for admin lists."""
        return self.title


class PendingRoadmapRequest(models.Model):
    """One unanswered "replace your roadmap?" question per user.

    Why a real model row: a pending question is NOT work that has
    started, so it is stored on its own, not on the roadmap being
    built. A OneToOne row survives a page refresh (it lives in the
    database), exactly one pending question can exist per user, and
    the frontend can restore it with GET /roadmaps/pending/. It is
    deleted as soon as the user answers the replace question in
    chat ("Yes, replace it" builds the new roadmap and archives the
    old one; "No, keep my roadmap" builds nothing). ONE roadmap per
    user (24 Nov 2026): there is no "keep both" any more.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL,
                                on_delete=models.CASCADE,
                                related_name="pending_roadmap_request")
    goal = models.CharField(max_length=200)
    # The OTHER goals the user named in the same message, in order
    # ("AI Engineer and Data Analyst" -> goal "AI Engineer",
    # other_goals ["Data Analyst"]). Hunar builds ONE roadmap per
    # user — for the main goal only — and notes the others in the
    # reply, so the user knows they were heard and can ask to
    # switch later (which replaces this roadmap). Never built
    # automatically: several roadmaps at once would break the one
    # roadmap rule.
    other_goals = models.JSONField(default=list, blank=True)
    # Total length in DAYS (SRS v1.1 §3.3.1: "Duration Days").
    # 84 days is the old 12-week default.
    duration_days = models.IntegerField(default=84)
    daily_minutes = models.IntegerField(default=60)
    # Which plan style the user picked: "detailed", "80_20" or
    # "custom" ("" = not picked yet). `custom_style_description`
    # holds the user's own words for a custom plan. New interview
    # builds always record "custom" — the interview never asks a
    # style question any more (24 Nov 2026); the field stays for
    # backwards compatibility (old roadmaps keep their style, and
    # the API still accepts one). `awaiting` is the chat setup
    # stage this request is waiting on: "skills" (ask what the
    # user already knows), "minutes" (ask how many minutes a day),
    # "daysmins" (a goal with no template and no provider asked for
    # days + minutes a day), or "" (setup done — the request is now
    # waiting on the replace-confirmation answer). `other_goals`
    # holds the other goals named in the same message (noted in the
    # reply, never built — one roadmap only).
    style = models.CharField(max_length=10, blank=True, default="")
    custom_style_description = models.TextField(blank=True, default="")
    awaiting = models.CharField(max_length=10, blank=True, default="")
    # Which way the user picked at the FIRST setup question:
    # "standard" (Industry Standard — build the template as-is) or
    # "customised" (build it around their skills, time and style).
    # "" means the mode question has not been answered yet. The
    # template key for a standard build ("frontend", ...).
    build_mode = models.CharField(max_length=10, blank=True, default="")
    standard_key = models.CharField(max_length=30, blank=True, default="")
    # The user's answer to the up-front "you already have a roadmap"
    # question: "replace" (archive the old one), "track" (keep it and
    # add this one as a separate parallel roadmap), or "" (no roadmap
    # existed / not asked yet).
    decision = models.CharField(max_length=10, blank=True, default="")
    # The Roadmap Brief the Chat Agent composes for the Roadmap Agent:
    # what kind of roadmap, customisations, and the user's profile
    # facts (time, skills, level, about). Filled right before a build.
    brief = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def custom_requirements(self):
        """Old name for custom_style_description (kept for old callers)."""
        return self.custom_style_description

    @custom_requirements.setter
    def custom_requirements(self, value):
        self.custom_style_description = value or ""

    @property
    def weeks(self):
        """Old weeks view of duration_days (whole weeks, for old callers)."""
        return max(1, self.duration_days // 7)

    @weeks.setter
    def weeks(self, value):
        self.duration_days = max(7, int(value or 12) * 7)

    def __str__(self):
        """Return the user + goal, for admin lists."""
        return (f"{self.user.username} — pending {self.goal} "
                f"({self.duration_days}d)")


# ---------------------------------------------------------------------------
# Two-Tier Roadmap Engine models (Architecture, Schema & Production Prompts)
# Tier 1: CoreRoadmap (core_roadmaps) — shared canonical baseline, 30-day TTL
# Tier 2: UserPersonalizedRoadmap (user_roadmaps) — delta-adapted user plan
# Progress: RoadmapProgressLog (roadmap_progress_logs) — node state machine
# ---------------------------------------------------------------------------

class CoreRoadmap(models.Model):
    """Tier 1 Canonical Core Roadmap cached globally with 30-day TTL."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role_slug = models.SlugField(max_length=100, unique=True, db_index=True)
    role_title = models.CharField(max_length=150)
    roadmap_data = models.JSONField(default=dict)
    search_sources = models.JSONField(default=list, blank=True)
    version = models.IntegerField(default=1)
    last_updated = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "core_roadmaps"
        ordering = ["-last_updated"]
        indexes = [
            models.Index(fields=["role_slug"], name="idx_core_roadmaps_slug"),
            models.Index(fields=["last_updated"], name="idx_core_roadmaps_staleness"),
        ]

    @property
    def is_stale(self):
        """True when last_updated is older than the 30-day TTL."""
        cutoff = timezone.now() - timedelta(days=CORE_ROADMAP_TTL_DAYS)
        return self.last_updated < cutoff

    @property
    def age_days(self):
        """Whole days elapsed since last_updated."""
        delta = timezone.now() - self.last_updated
        return max(0, delta.days)

    def __str__(self):
        return f"{self.role_title} ({self.role_slug}) v{self.version}"


class UserPersonalizedRoadmap(models.Model):
    """Tier 2 User-Personalized Roadmap (delta transformation over Tier 1)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="personalized_roadmaps",
    )
    core_roadmap = models.ForeignKey(
        CoreRoadmap,
        on_delete=models.PROTECT,
        related_name="user_roadmaps",
    )
    # Optional link to the legacy/UI Roadmap row so both views stay in sync.
    linked_roadmap = models.ForeignKey(
        Roadmap,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="personalized_links",
    )
    personalized_data = models.JSONField(default=dict)
    progress_percentage = models.DecimalField(
        max_digits=5, decimal_places=2, default=0.00
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_roadmaps"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user"], name="idx_user_roadmaps_user"),
            models.Index(fields=["core_roadmap"], name="idx_user_roadmaps_core"),
        ]

    def __str__(self):
        return f"{self.user.username} — {self.core_roadmap.role_title} ({self.status})"


class RoadmapProgressLog(models.Model):
    """Per-node progress & state machine event log for a Tier 2 roadmap."""

    class NodeStatus(models.TextChoices):
        LOCKED = "locked", "Locked"
        UNLOCKED = "unlocked", "Unlocked"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        SKIPPED = "skipped", "Skipped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_roadmap = models.ForeignKey(
        UserPersonalizedRoadmap,
        on_delete=models.CASCADE,
        related_name="progress_logs",
    )
    node_id = models.CharField(max_length=100)
    status = models.CharField(
        max_length=16,
        choices=NodeStatus.choices,
        default=NodeStatus.LOCKED,
    )
    score = models.IntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "roadmap_progress_logs"
        ordering = ["node_id"]
        indexes = [
            models.Index(fields=["user_roadmap"], name="idx_progress_logs_roadmap"),
            models.Index(fields=["user_roadmap", "node_id"], name="idx_progress_logs_node"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(score__isnull=True) | (Q(score__gte=0) & Q(score__lte=100)),
                name="chk_score_range",
            ),
            models.UniqueConstraint(
                fields=["user_roadmap", "node_id"],
                name="uniq_progress_log_roadmap_node",
            ),
        ]

    def __str__(self):
        return f"{self.user_roadmap_id}:{self.node_id} ({self.status})"


class TopicLessonCache(models.Model):
    """Per-user cached Supervisor AI Tutor lesson for a roadmap module topic.

    Populated on first topic click (live Tavily research + video match + LLM teaching).
    Subsequent clicks restore the saved lesson directly from the DB without calling
    Tavily or the LLM again unless `force_refresh` is explicitly requested.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="topic_lessons",
    )
    topic_key = models.CharField(max_length=255)
    milestone_key = models.CharField(max_length=255, blank=True, default="")
    topic = models.CharField(max_length=255)
    milestone = models.CharField(max_length=255, blank=True, default="")
    goal = models.CharField(max_length=255, blank=True, default="")
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["user", "topic_key"], name="idx_topic_lesson_user_topic"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "topic_key", "milestone_key"],
                name="uniq_topic_lesson_user_topic_ms",
            ),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.topic} ({self.milestone or 'general'})"


class UserVideoChoice(models.Model):
    """One learner's chosen video for one module/topic target."""

    class TargetType(models.TextChoices):
        MODULE = "module", "Module"
        TOPIC = "topic", "Topic"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="video_choices")
    roadmap = models.ForeignKey(Roadmap, on_delete=models.CASCADE,
                                related_name="video_choices")
    target_type = models.CharField(max_length=10, choices=TargetType.choices)
    target_id = models.CharField(max_length=80)
    video_id = models.CharField(max_length=80)
    chosen_at = models.DateTimeField(auto_now=True)
    changed_count = models.IntegerField(default=0)

    class Meta:
        unique_together = ("user", "roadmap", "target_type", "target_id")

    def __str__(self):
        return f"{self.user.username} {self.target_type}:{self.target_id} -> {self.video_id}"


class TopicActivityProgress(models.Model):
    """Per-activity progress record separating curriculum structure from learner effort."""

    class ActivityType(models.TextChoices):
        READ = "read", "Read"
        PRACTICE = "practice", "Practice"
        QUIZ = "quiz", "Quiz"
        PROJECT = "project", "Project"

    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not Started"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        NEEDS_REVIEW = "needs_review", "Needs Review"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="activity_progress",
    )
    roadmap = models.ForeignKey(
        Roadmap,
        on_delete=models.CASCADE,
        related_name="activity_progress",
    )
    milestone_index = models.IntegerField(default=0)
    topic_key = models.CharField(max_length=160)
    topic_title = models.CharField(max_length=200)
    module_title = models.CharField(max_length=200, blank=True, default="")
    activity_type = models.CharField(max_length=20, choices=ActivityType.choices)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NOT_STARTED,
    )
    is_required = models.BooleanField(default=True)
    effort_weight = models.FloatField(default=1.0)
    time_spent_minutes = models.IntegerField(default=0)
    score = models.IntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["milestone_index", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "roadmap", "topic_key", "activity_type"],
                name="uniq_topic_activity_progress",
            ),
        ]

    def __str__(self):
        return f"{self.user.username}:{self.topic_title} [{self.activity_type}] ({self.status})"


class AssessmentAttempt(models.Model):
    """Diagnostic quiz or practice evaluation attempt used to estimate mastery."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assessment_attempts",
    )
    roadmap = models.ForeignKey(
        Roadmap,
        on_delete=models.CASCADE,
        related_name="assessment_attempts",
    )
    topic_key = models.CharField(max_length=160)
    topic_title = models.CharField(max_length=200)
    module_title = models.CharField(max_length=200, blank=True, default="")
    score = models.IntegerField(default=0)
    passed = models.BooleanField(default=False)
    total_questions = models.IntegerField(default=0)
    correct_answers = models.IntegerField(default=0)
    answers = models.JSONField(default=list, blank=True)
    missed_concepts = models.JSONField(default=list, blank=True)
    feedback = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username}:{self.topic_title} ({self.score}%)"


class SkillMastery(models.Model):
    """Separate proficiency estimate per skill/module (distinct from completion %)."""

    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not Started"
        LEARNING = "learning", "Learning"
        NEEDS_REVIEW = "needs_review", "Needs Review"
        MASTERED = "mastered", "Mastered"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="skill_masteries",
    )
    roadmap = models.ForeignKey(
        Roadmap,
        on_delete=models.CASCADE,
        related_name="skill_masteries",
    )
    skill_key = models.CharField(max_length=160)
    skill_name = models.CharField(max_length=200)
    completion_score = models.FloatField(default=0.0)
    mastery_score = models.FloatField(default=0.0)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NOT_STARTED,
    )
    attempts_count = models.IntegerField(default=0)
    weak_concepts = models.JSONField(default=list, blank=True)
    last_assessed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["skill_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "roadmap", "skill_key"],
                name="uniq_skill_mastery_roadmap",
            ),
        ]

    def __str__(self):
        return f"{self.user.username}:{self.skill_name} mastery={self.mastery_score}%"
