"""URL routes for tasks + check-ins (CONTRACT §3)."""
from django.urls import path

from .views import (
    CarryOverActionView,
    CarryOverListView,
    CheckInPendingView,
    CheckInResolveView,
    TaskCompleteView,
    TaskDetailView,
    TaskListView,
    TaskNextDayView,
    TaskWeekView,
    TrackerForecastView,
    TrackerReplanView,
    TrackerTaskCompleteView,
    TrackerTodayView,
)

urlpatterns = [
    path("tasks/", TaskListView.as_view(), name="task_list"),
    path("tasks/week/", TaskWeekView.as_view(), name="task_week"),
    path("tasks/next-day/", TaskNextDayView.as_view(), name="task_next_day"),
    path("tasks/carryover/", CarryOverListView.as_view(), name="task_carryover"),
    path("tasks/<int:task_id>/carryover/", CarryOverActionView.as_view(),
         name="task_carryover_action"),
    path("tasks/<int:task_id>/", TaskDetailView.as_view(), name="task_detail"),
    path("tasks/<int:task_id>/complete/", TaskCompleteView.as_view(),
         name="task_complete"),
    path("tracker/today/", TrackerTodayView.as_view(),
         name="tracker_today"),
    path("tracker/forecast/", TrackerForecastView.as_view(),
         name="tracker_forecast"),
    path("tracker/tasks/<int:task_id>/complete/",
         TrackerTaskCompleteView.as_view(), name="tracker_task_complete"),
    path("tracker/replan/", TrackerReplanView.as_view(),
         name="tracker_replan"),
    path("checkin/pending/", CheckInPendingView.as_view(), name="checkin_pending"),
    path("checkin/<int:checkin_id>/resolve/", CheckInResolveView.as_view(),
         name="checkin_resolve"),
]
