import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower


class User(AbstractUser):
    """
    Custom user model for PepkorBank.
    Email is the primary login identifier instead of username.
    """

    class KYCStatus(models.TextChoices):
        PENDING   = "PENDING",   "Pending"
        SUBMITTED = "SUBMITTED", "Submitted"
        VERIFIED  = "VERIFIED",  "Verified"
        REJECTED  = "REJECTED",  "Rejected"

    # Make email the login field
    email = models.EmailField(unique=True)
    email_verified_at = models.DateTimeField(null=True, blank=True, editable=False)
    phone_verified_at = models.DateTimeField(null=True, blank=True, editable=False)
    two_step_method = models.CharField(max_length=5, choices=[
        ("", "Off"), ("email", "Email"), ("sms", "SMS"),
    ], blank=True, editable=False)
    totp_secret = models.TextField(blank=True, editable=False)
    totp_last_step = models.BigIntegerField(default=-1, editable=False)
    transaction_pin_hash = models.CharField(max_length=255, blank=True, editable=False)
    security_version = models.PositiveIntegerField(default=0, editable=False)
    USERNAME_FIELD  = "email"
    REQUIRED_FIELDS = ["username", "first_name", "last_name"]

    # Extended profile fields
    phone_number = models.CharField(max_length=20, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    id_number = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        help_text="National ID / Passport number"
    )
    profile_picture = models.ImageField(
        upload_to="profile_pictures/",
        null=True,
        blank=True
    )
    address = models.TextField(blank=True)

    # KYC
    kyc_status = models.CharField(
        max_length=10,
        choices=KYCStatus.choices,
        default=KYCStatus.PENDING
    )
    kyc_verified_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "User"
        verbose_name_plural = "Users"
        ordering = ["-date_joined"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="users_unique_email_ci"),
            models.UniqueConstraint(
                fields=["phone_number"], condition=models.Q(phone_verified_at__isnull=False),
                name="users_unique_verified_phone",
            ),
        ]

    def __str__(self):
        return f"{self.get_full_name()} <{self.email}>"

    @property
    def is_kyc_verified(self):
        return self.kyc_status == self.KYCStatus.VERIFIED

    @property
    def contacts_verified(self):
        return bool(self.email_verified_at and self.phone_verified_at)


class LoginAttempt(models.Model):
    """
    A record of a single login attempt against a given email address.

    Keyed by the raw email string rather than a FK to User, on purpose —
    this lets lockout logic engage even for emails that aren't registered,
    which prevents an attacker from using "does this email get locked out"
    as a free account-enumeration oracle. Also doubles as the login-history
    audit trail (Phase 1's "Login History" item) without a second table.
    """

    email = models.EmailField(db_index=True)
    was_successful = models.BooleanField(default=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Login Attempt"
        verbose_name_plural = "Login Attempts"
        ordering = ["-created_at"]

    def __str__(self):
        outcome = "success" if self.was_successful else "failed"
        return f"{self.email} — {outcome} — {self.created_at:%Y-%m-%d %H:%M}"


class SecurityThrottle(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    reset_at = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)


class EmailChallenge(models.Model):
    """Phase 1.1 challenges retained for migration history."""
    class Purpose(models.TextChoices):
        VERIFY = "verify", "Verify email"
        RESET = "reset", "Reset password"

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    purpose = models.CharField(max_length=6, choices=Purpose.choices)
    nonce = models.UUIDField(default=uuid.uuid4, editable=False)
    code_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    sent_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("user", "purpose"), name="users_one_email_challenge_per_purpose",
        )]


class RecoveryCode(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("user", "digest"), name="users_unique_recovery_digest",
        )]


class BrowserSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="browser_sessions")
    key_digest = models.CharField(max_length=64, unique=True, editable=False)
    security_version = models.PositiveIntegerField()
    ip_address = models.GenericIPAddressField(null=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True)


class SecurityEvent(models.Model):
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="security_events")
    actor = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="security_actions")
    event = models.CharField(max_length=48, db_index=True)
    ip_address = models.GenericIPAddressField(null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class ContactChallenge(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    purpose = models.CharField(max_length=16)
    channel = models.CharField(max_length=5)
    scope = models.UUIDField()
    nonce = models.UUIDField(default=uuid.uuid4, editable=False)
    code_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("user", "purpose", "channel"),
                                               name="users_one_contact_challenge")]
