from django.urls import path
from . import views

app_name = "notifications"

urlpatterns = [
    path("notifications/",                              views.notification_list_view, name="list"),
    path("notifications/<int:notification_pk>/read/",   views.mark_read_view,         name="mark_read"),
    path("notifications/mark-all-read/",                views.mark_all_read_view,     name="mark_all_read"),
    path("notifications/unread-count/",                 views.unread_count_view,      name="unread_count"),
]
