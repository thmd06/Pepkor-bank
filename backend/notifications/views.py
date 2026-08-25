"""
notifications/views.py
──────────────────────
Views for listing notifications and marking them as read.
All business logic is delegated to services.py.
"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Notification
from .services import mark_all_read, mark_as_read


@login_required
def notification_list_view(request):
    """Display all notifications for the logged-in user, newest first."""
    notifications = (
        Notification.objects
        .filter(user=request.user)
        .order_by("-created_at")
    )
    unread_count = notifications.filter(is_read=False).count()

    return render(request, "notifications/notification_list.html", {
        "notifications": notifications,
        "unread_count": unread_count,
    })


@login_required
@require_POST
def mark_read_view(request, notification_pk):
    """Mark a single notification as read, then redirect back to list."""
    notification = get_object_or_404(
        Notification, pk=notification_pk, user=request.user
    )
    mark_as_read(notification=notification)
    return redirect("notifications:list")


@login_required
@require_POST
def mark_all_read_view(request):
    """Mark all of the current user's notifications as read."""
    mark_all_read(user=request.user)
    return redirect("notifications:list")


@login_required
def unread_count_view(request):
    """
    JSON endpoint — returns unread notification count.
    Used by the navbar bell badge via fetch().
    """
    count = Notification.objects.filter(user=request.user, is_read=False).count()
    return JsonResponse({"unread_count": count})
