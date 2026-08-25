"""
notifications/services.py
─────────────────────────
Business logic for creating and managing notifications.
Views and other services call send_notification() — nothing else
writes to the Notification table directly.
"""
import logging

from django.utils import timezone

from .models import Notification

logger = logging.getLogger(__name__)


def send_notification(
    *,
    user,
    notification_type: str,
    title: str,
    message: str,
    channel: str = Notification.DeliveryChannel.IN_APP,
    related_object_type: str = "",
    related_object_id: str = "",
) -> Notification:
    """
    Create and store a notification for the given user.
    All arguments are keyword-only to avoid positional mistakes.
    Returns the created Notification instance.
    """
    notification = Notification.objects.create(
        user=user,
        notification_type=notification_type,
        channel=channel,
        title=title,
        message=message,
        related_object_type=related_object_type,
        related_object_id=str(related_object_id),
        sent_at=timezone.now(),
    )
    logger.info(
        "Notification sent: user=%s type=%s channel=%s id=%s",
        user.pk, notification_type, channel, notification.pk,
    )
    return notification


def mark_as_read(*, notification: Notification) -> Notification:
    """Mark a single notification as read."""
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at"])
    return notification


def mark_all_read(*, user) -> int:
    """
    Mark all unread notifications for a user as read.
    Returns the count of notifications updated.
    """
    now = timezone.now()
    count = Notification.objects.filter(user=user, is_read=False).update(
        is_read=True,
        read_at=now,
    )
    logger.info("Marked %s notifications as read for user=%s", count, user.pk)
    return count


# ── Convenience helpers ────────────────────────────────────────────────────────

def notify_transaction(*, user, amount, transaction_type: str, balance_after, reference) -> Notification:
    """Fire a transaction alert notification."""
    return send_notification(
        user=user,
        notification_type=Notification.NotificationType.TRANSACTION,
        title=f"{transaction_type.capitalize()} Alert",
        message=(
            f"A {transaction_type.lower()} of R {amount:,.2f} was processed on your account. "
            f"New balance: R {balance_after:,.2f}. Ref: {reference}"
        ),
        related_object_type="transaction",
        related_object_id=str(reference),
    )


def notify_loan_status(*, user, loan) -> Notification:
    """Fire a loan status update notification."""
    return send_notification(
        user=user,
        notification_type=Notification.NotificationType.LOAN,
        title=f"Loan #{loan.pk} — {loan.get_status_display()}",
        message=(
            f"Your {loan.get_loan_type_display()} application "
            f"(R {loan.principal_amount:,.2f}) status has been updated to: "
            f"{loan.get_status_display()}."
        ),
        related_object_type="loan",
        related_object_id=str(loan.pk),
    )
