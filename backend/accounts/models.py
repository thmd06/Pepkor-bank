import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class BankAccount(models.Model):
    """
    A bank account belonging to a user.
    A user can hold multiple accounts (e.g. cheque + savings).
    """

    class AccountType(models.TextChoices):
        CHEQUE   = "CHEQUE",   "Cheque"
        SAVINGS  = "SAVINGS",  "Savings"
        BUSINESS = "BUSINESS", "Business"
        FIXED    = "FIXED",    "Fixed Deposit"

    class AccountStatus(models.TextChoices):
        ACTIVE    = "ACTIVE",    "Active"
        DORMANT   = "DORMANT",   "Dormant"
        SUSPENDED = "SUSPENDED", "Suspended"
        CLOSED    = "CLOSED",    "Closed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bank_accounts"
    )
    account_number = models.CharField(max_length=12, unique=True)
    account_type = models.CharField(
        max_length=10,
        choices=AccountType.choices,
        default=AccountType.CHEQUE
    )
    status = models.CharField(
        max_length=10,
        choices=AccountStatus.choices,
        default=AccountStatus.ACTIVE
    )
    balance = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal("0.00")
    )
    currency = models.CharField(max_length=3, default="ZAR")
    branch = models.ForeignKey(
        "banking.Branch",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accounts"
    )

    # Limits
    daily_transfer_limit = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("10000.00")
    )

    opened_at  = models.DateTimeField(auto_now_add=True)
    closed_at  = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Bank Account"
        verbose_name_plural = "Bank Accounts"
        ordering = ["-opened_at"]

    def __str__(self):
        return f"{self.account_number} ({self.get_account_type_display()}) — {self.user}"

    @property
    def is_active(self):
        return self.status == self.AccountStatus.ACTIVE
