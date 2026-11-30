"""Purpose-bound contact codes with database-backed attempt and delivery budgets."""
from datetime import datetime, time, timedelta
import re
import secrets
import uuid
from functools import partial

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from .delivery import deliver_code
from .models import ContactChallenge
from .security import audit, digest, reserve


def _contact_digest(user_id, channel, purpose, scope, destination, nonce, code):
    return digest("contact-code", f"{user_id}:{channel}:{purpose}:{scope}:{destination}:{nonce}:{code}")


def _charge_send(user, channel, destination, address, outbound):
    limits = [
        ("contact-issue-ip", address, settings.OTP_SEND_IP, 900),
        ("contact-issue-target", f"{channel}:{destination}", settings.OTP_SEND_CONTACT, 900),
        ("contact-cooldown", f"{channel}:{destination}", 1, settings.OTP_RESEND_SECONDS),
    ]
    if user:
        limits.append(("contact-issue-account", user.pk, settings.OTP_SEND_ACCOUNT, 900))
    if channel == "sms" and outbound:
        local = timezone.localtime()
        next_day = datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=local.tzinfo)
        seconds = max(1, int((next_day - local).total_seconds()) + 1)
        day = local.date().isoformat()
        limits += [
            ("sms-daily-total", day, settings.SMS_DAILY_LIMIT, seconds),
            ("sms-daily-phone", f"{day}:{destination}", settings.SMS_DAILY_PHONE, seconds),
        ]
        if user:
            limits.append(("sms-daily-account", f"{day}:{user.pk}", settings.SMS_DAILY_ACCOUNT, seconds))
    reserve(*limits)


@sensitive_variables("code")
def issue_code(*, user, channel, destination, purpose, scope, address, eligible=True):
    # Unknown and ineligible addresses consume abuse budgets but never result in delivery.
    _charge_send(user, channel, destination, address, bool(user and eligible))
    if not user or not eligible:
        return
    with transaction.atomic():
        nonce = uuid.uuid4()
        code = f"{secrets.randbelow(1_000_000):06d}"
        ContactChallenge.objects.update_or_create(user=user, purpose=purpose, channel=channel, defaults={
            "scope": scope, "nonce": nonce,
            "code_digest": _contact_digest(user.pk, channel, purpose, scope, destination, nonce, code),
            "expires_at": timezone.now() + timedelta(seconds=settings.OTP_EXPIRY_SECONDS),
            "consumed_at": None, "attempts": 0,
        })
        audit(f"otp_{purpose}_{channel}_issued", user=user, address=address)
        transaction.on_commit(partial(deliver_code, channel, destination, code, purpose))


@sensitive_variables("code")
def consume_code(*, user, channel, destination, purpose, scope, code, address):
    limits = [("contact-check-ip", address, settings.OTP_VERIFY_IP, 900)]
    if user:
        limits.append(("contact-check-account", user.pk, settings.OTP_VERIFY_ACCOUNT, 900))
    reserve(*limits)
    if not user or not re.fullmatch(r"[0-9]{6}", code):
        return False
    with transaction.atomic():
        challenge = ContactChallenge.objects.select_for_update().filter(
            user=user, purpose=purpose, channel=channel, scope=scope,
            consumed_at__isnull=True, expires_at__gt=timezone.now(), attempts__lt=settings.OTP_ATTEMPTS,
        ).first()
        if not challenge:
            return False
        challenge.attempts += 1
        accepted = constant_time_compare(
            challenge.code_digest, _contact_digest(user.pk, channel, purpose, scope, destination,
                                                  challenge.nonce, code),
        )
        if accepted:
            challenge.consumed_at = timezone.now()
            challenge.code_digest = ""
        challenge.save(update_fields=["attempts", "consumed_at", "code_digest"])
        audit(f"otp_{purpose}_{channel}_{'accepted' if accepted else 'failed'}", user=user, address=address)
        return accepted
