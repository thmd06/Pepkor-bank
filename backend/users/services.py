"""
users/services.py
─────────────────
Business logic for user management.
Views call these functions and know nothing about HOW a user is created —
they only know success or failure. This keeps views thin and this layer
independently testable.
"""
import logging

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.services import AccountCreationError, create_account
from .contacts import find_contact
from .models import LoginAttempt
from .security import RateLimited, client_ip, digest, network_for, reserve

logger = logging.getLogger(__name__)

User = get_user_model()

# ── Lockout policy ──────────────────────────────────────────────────────────
# Kept as module-level constants rather than hardcoded magic numbers inline,
# so the policy is visible in one place and easy to tune later.
LOCKOUT_MAX_ATTEMPTS = 5
LOCKOUT_WINDOW_MINUTES = 15
LOCKOUT_DURATION_MINUTES = 15


class UserCreationError(Exception):
    """Raised when user creation fails for a known, user-facing reason."""
    pass


class AccountLockedError(Exception):
    """
    Raised when a login is attempted against an email that is currently
    locked out due to too many recent failed attempts.
    """
    def __init__(self, message: str, retry_after_seconds: int):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _unique_username(email: str) -> str:
    """
    Auto-generate a unique username from the email address.
    The username field is inherited from AbstractUser and must be unique,
    but we never show it to users — email is the login identifier.
    """
    base = email.split("@")[0][:30]
    username = base
    counter = 1
    while User.objects.filter(username=username).exists():
        username = f"{base}{counter}"
        counter += 1
    return username


@transaction.atomic
def create_user(
    *,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    phone_number: str = "",
) -> User:
    """
    Create a new PepkorBank user AND their default Cheque account.

    Both operations run inside a single @transaction.atomic block.
    If account creation fails after the user is saved, the entire
    transaction rolls back — no orphaned user records in the database.

    All arguments are keyword-only to prevent positional argument mistakes.

    Raises:
        UserCreationError: if the email is already registered, or if
                           user or account creation fails for any reason.
    """
    email = email.strip().lower()

    if User.objects.filter(email__iexact=email).exists():
        raise UserCreationError("An account with this email address already exists.")

    # Enforce settings.AUTH_PASSWORD_VALIDATORS (min length, common-password
    # check, numeric-only check, etc). Django's create_user() does NOT call
    # this automatically — it's always the caller's responsibility, and
    # nothing was calling it before this change.
    try:
        candidate = User(
            username=_unique_username(email), email=email,
            first_name=first_name.strip(), last_name=last_name.strip(),
        )
        validate_password(password, user=candidate)
    except DjangoValidationError as exc:
        raise UserCreationError(" ".join(exc.messages)) from exc

    # Step 1 — create the user
    try:
        user = User.objects.create_user(
            username=candidate.username,
            email=email,
            password=password,
            first_name=first_name.strip(),
            last_name=last_name.strip(),
            phone_number=phone_number.strip(),
        )
    except Exception as exc:
        logger.warning("User creation failed")
        raise UserCreationError("Account could not be created. Please try again.") from exc

    logger.info("New user created: id=%s", user.pk)

    # Step 2 — create their default Cheque account
    # Still inside the same @transaction.atomic — rolls back user too if this fails
    try:
        create_account(user=user)
    except AccountCreationError as exc:
        logger.error("Default account creation failed for user %s: %s", user.pk, exc)
        raise UserCreationError(str(exc)) from exc

    return user


# ── Login attempt tracking / lockout ────────────────────────────────────────

def record_login_attempt(
    *,
    email: str,
    was_successful: bool,
    ip_address: str = "",
    user_agent: str = "",
) -> LoginAttempt:
    """
    Record a single login attempt. Called for both successes and failures —
    this table doubles as the login-history audit trail.
    """
    return LoginAttempt.objects.create(
        email=email.strip().lower(),
        was_successful=was_successful,
        ip_address=ip_address or None,
        user_agent=user_agent[:255],
    )


def check_lockout(*, email: str) -> None:
    """
    Raise AccountLockedError if `email` has LOCKOUT_MAX_ATTEMPTS or more
    failed login attempts within the last LOCKOUT_WINDOW_MINUTES.

    Called BEFORE authenticate() in login_view, so a locked-out email is
    rejected without ever touching the password hasher — this is what
    actually stops the brute-force loop, rather than just logging it after
    the fact.

    Deliberately keyed by raw email, not by an existing User row, so an
    attacker can't use "no lockout occurs" as a signal that an email isn't
    registered.
    """
    email = email.strip().lower()
    window_start = timezone.now() - timezone.timedelta(minutes=LOCKOUT_WINDOW_MINUTES)

    recent_failures = LoginAttempt.objects.filter(
        email=email,
        was_successful=False,
        created_at__gte=window_start,
    ).order_by("-created_at")
    latest_success = LoginAttempt.objects.filter(
        email=email, was_successful=True, created_at__gte=window_start,
    ).order_by("-created_at").values_list("created_at", flat=True).first()
    if latest_success:
        recent_failures = recent_failures.filter(created_at__gt=latest_success)

    failures = list(recent_failures[:LOCKOUT_MAX_ATTEMPTS])
    count = len(failures)
    if count < LOCKOUT_MAX_ATTEMPTS:
        return

    # Locked out — compute how many seconds remain based on the most recent
    # failure, so the lockout window slides rather than being a fixed clock.
    most_recent_failure = failures[0]
    unlock_at = most_recent_failure.created_at + timezone.timedelta(
        minutes=LOCKOUT_DURATION_MINUTES
    )
    remaining = (unlock_at - timezone.now()).total_seconds()

    if remaining <= 0:
        # The lockout window has already elapsed since the last failure —
        # not locked out. (Falls through to return below.)
        return

    raise AccountLockedError(
        f"Too many failed login attempts. Please try again in "
        f"{int(remaining // 60) + 1} minute(s).",
        retry_after_seconds=int(remaining),
    )


@sensitive_variables("password")
def authenticate_password(request, identifier, password, channel="email"):
    address = client_ip(request)
    matched = find_contact(channel, identifier)
    email = (matched.email.lower() if matched else identifier if channel == "email"
             else f"{digest('phone-login', identifier)}@phone.invalid")
    with transaction.atomic():
        reserve(
            ("login-ip", address, 25, 900),
            ("login-network", network_for(address), 100, 900),
            ("login-email-admissions", email, 25, 900),
        )
        check_lockout(email=email)
        failed_addresses = LoginAttempt.objects.filter(
            ip_address=address, was_successful=False,
            created_at__gte=timezone.now() - timezone.timedelta(minutes=15),
        ).exclude(email=email).order_by().values("email").distinct()
        if failed_addresses.count() >= 8:
            raise RateLimited("Too many attempts. Please wait and try again.")
        # Reserve a failure slot before hashing so simultaneous requests share the limits.
        attempt = record_login_attempt(
            email=email, was_successful=False, ip_address=address,
            user_agent=request.META.get("HTTP_USER_AGENT", ""),
        )
    username = matched.email if matched else email
    user = authenticate(request, username=username, password=password)
    if user is not None and matched and user.pk == matched.pk:
        LoginAttempt.objects.filter(pk=attempt.pk).update(was_successful=True)
        return user
    return None
