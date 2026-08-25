from django.conf import settings
from django.db import models


class Notification(models.Model):

    class NotificationType(models.TextChoices):
        TRANSACTION  = "TRANSACTION",  "Transaction Alert"
        LOGIN        = "LOGIN",        "Login Alert"
        CARD         = "CARD",         "Card Activity"
        LOAN         = "LOAN",         "Loan Update"
        ACCOUNT      = "ACCOUNT",      "Account Update"
        SECURITY     = "SECURITY",     "Security Alert"
        PROMOTIONAL  = "PROMOTIONAL",  "Promotional"
        SYSTEM       = "SYSTEM",       "System Message"

    class DeliveryChannel(models.TextChoices):
        IN_APP = "IN_APP", "In-App"
        EMAIL  = "EMAIL",  "Email"
        SMS    = "SMS",    "SMS"
        PUSH   = "PUSH",   "Push Notification"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications"
    )
    notification_type = models.CharField(
        max_length=15,
        choices=NotificationType.choices
    )
    channel = models.CharField(
        max_length=10,
        choices=DeliveryChannel.choices,
        default=DeliveryChannel.IN_APP
    )
    title   = models.CharField(max_length=150)
    message = models.TextField()

    related_object_type = models.CharField(max_length=50, blank=True)
    related_object_id   = models.CharField(max_length=50, blank=True)

    is_read    = models.BooleanField(default=False)
    read_at    = models.DateTimeField(null=True, blank=True)
    sent_at    = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Notification"
        verbose_name_plural = "Notifications"
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.get_notification_type_display()}] {self.title} → {self.user}"