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
        GOAL = "GOAL", "Savings goal"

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
    display_name = models.CharField(max_length=100, blank=True)
    opening_key = models.UUIDField(unique=True, null=True, editable=False)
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
        constraints = [models.CheckConstraint(
            condition=models.Q(balance__gte=0), name="accounts_balance_nonnegative",
        )]

    def __str__(self):
        return f"{self.account_number} ({self.get_account_type_display()}) — {self.user}"

    @property
    def is_active(self):
        return self.status == self.AccountStatus.ACTIVE

    @property
    def name(self):
        return self.display_name or self.get_account_type_display()

    @property
    def available_balance(self):
        return self.balance if self.is_active and not self.is_restricted else Decimal("0.00")

    @property
    def is_restricted(self):
        return self.account_type in (self.AccountType.GOAL, self.AccountType.FIXED)


class SavingsGoal(models.Model):
    account = models.OneToOneField(BankAccount, on_delete=models.PROTECT, related_name="savings_goal")
    name = models.CharField(max_length=100)
    target = models.DecimalField(max_digits=15, decimal_places=2)
    target_date = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    released_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    opening_key = models.UUIDField(unique=True, editable=False)

    @property
    def progress_balance(self):
        return self.released_amount if self.closed_at else self.account.balance

    @property
    def progress_percent(self):
        return min(100, int(self.progress_balance * 100 / self.target))

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(target__gt=0), name="accounts_positive_goal")]


class FixedDeposit(models.Model):
    account = models.OneToOneField(BankAccount, on_delete=models.PROTECT, related_name="fixed_deposit")
    payout_account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name="fixed_payouts")
    principal = models.DecimalField(max_digits=15, decimal_places=2)
    term_months = models.PositiveSmallIntegerField()
    annual_rate = models.DecimalField(max_digits=7, decimal_places=4)
    opened_on = models.DateField()
    matures_on = models.DateField(db_index=True)
    matured_at = models.DateTimeField(null=True, blank=True)
    payout_entry = models.OneToOneField("transactions.Transaction", on_delete=models.PROTECT, null=True,
                                       related_name="fixed_deposit_payout")
    opening_key = models.UUIDField(unique=True, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(principal__gt=0), name="accounts_fixed_principal")]


class DailyAccrual(models.Model):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name="daily_accruals")
    date = models.DateField()
    balance = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    annual_rate = models.DecimalField(max_digits=7, decimal_places=4)
    amount = models.DecimalField(max_digits=24, decimal_places=10)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("account", "date"), name="accounts_unique_daily_accrual")]


class InterestPosting(models.Model):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name="interest_postings")
    period_end = models.DateField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    entry = models.OneToOneField("transactions.Transaction", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="interest_posting")
    posted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_end"]
        constraints = [models.UniqueConstraint(fields=("account", "period_end"),
                                               name="accounts_unique_interest_period")]
