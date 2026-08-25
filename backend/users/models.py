import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models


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

    def __str__(self):
        return f"{self.get_full_name()} <{self.email}>"

    @property
    def is_kyc_verified(self):
        return self.kyc_status == self.KYCStatus.VERIFIED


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
