"""URL routes for reports + progress (CONTRACT §3)."""
from django.urls import path

from .views import (
    ProgressView,
    ReportDetailView,
    ReportGenerateView,
    ReportListView,
    ReportQueueDetailView,
    ReportQueueListView,
    ReportRequestView,
)

urlpatterns = [
    path("reports/", ReportListView.as_view(), name="report_list"),
    path("reports/generate/", ReportGenerateView.as_view(), name="report_generate"),
    # Queue routes BEFORE reports/<date>/ — "request" and "queue"
    # would otherwise match the <str:report_date> pattern.
    path("reports/request/", ReportRequestView.as_view(), name="report_request"),
    path("reports/queue/", ReportQueueListView.as_view(), name="report_queue"),
    path("reports/queue/<int:request_id>/", ReportQueueDetailView.as_view(),
         name="report_queue_detail"),
    path("reports/<str:report_date>/", ReportDetailView.as_view(), name="report_detail"),
    path("progress/", ProgressView.as_view(), name="progress"),
]
