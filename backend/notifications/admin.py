from django.contrib import admin
from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("user", "notification_type", "title", "channel", "is_read", "created_at")
    list_filter = ("notification_type", "channel", "is_read")
    search_fields = ("user__email", "title", "message")
    readonly_fields = ("created_at", "sent_at", "read_at")