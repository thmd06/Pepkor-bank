from django.db import models


class Branch(models.Model):
    """A physical PepkorBank branch."""

    name       = models.CharField(max_length=100)
    code       = models.CharField(max_length=10, unique=True)
    address    = models.TextField()
    city       = models.CharField(max_length=100)
    province   = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=10)
    phone      = models.CharField(max_length=20, blank=True)
    email      = models.EmailField(blank=True)

    # Geographic coordinates for map display
    latitude   = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude  = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )

    is_active  = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Branch"
        verbose_name_plural = "Branches"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class ATM(models.Model):
    """An ATM, optionally linked to a branch."""

    class ATMStatus(models.TextChoices):
        ONLINE      = "ONLINE",      "Online"
        OFFLINE     = "OFFLINE",     "Offline"
        MAINTENANCE = "MAINTENANCE", "Under Maintenance"
        OUT_OF_CASH = "OUT_OF_CASH", "Out of Cash"

    branch    = models.ForeignKey(
        Branch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="atms"
    )
    location_description = models.CharField(max_length=200)
    address    = models.TextField()
    latitude   = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude  = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    status     = models.CharField(
        max_length=15,
        choices=ATMStatus.choices,
        default=ATMStatus.ONLINE
    )
    last_serviced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "ATM"
        verbose_name_plural = "ATMs"

    def __str__(self):
        return f"ATM — {self.location_description}"



class Beneficiary(models.Model):
    user = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="beneficiaries")
    account = models.ForeignKey("accounts.BankAccount", on_delete=models.PROTECT, related_name="saved_by")
    name = models.CharField(max_length=100)
    reference = models.CharField(max_length=100, blank=True)
    favourite = models.BooleanField(default=False)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-favourite", "name", "pk"]
        constraints = [models.UniqueConstraint(fields=("user", "account"), name="banking_unique_beneficiary")]

    def __str__(self):
        return self.name


class PaymentMandate(models.Model):
    class Frequency(models.TextChoices):
        ONCE = "once", "One time"
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"
        CUSTOM = "custom", "Custom day interval"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAUSED = "paused", "Paused"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    user = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="payment_mandates")
    source = models.ForeignKey("accounts.BankAccount", on_delete=models.PROTECT, related_name="payment_mandates")
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="mandates")
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    reference = models.CharField(max_length=100)
    frequency = models.CharField(choices=Frequency.choices, max_length=8)
    interval_days = models.PositiveSmallIntegerField(null=True, blank=True)
    next_run_at = models.DateTimeField()
    anchor_day = models.PositiveSmallIntegerField()
    ends_on = models.DateField(null=True, blank=True)
    max_executions = models.PositiveIntegerField(null=True, blank=True)
    execution_count = models.PositiveIntegerField(default=0)
    status = models.CharField(choices=Status.choices, max_length=10, default=Status.PENDING)
    request_key = models.UUIDField()
    request_digest = models.CharField(max_length=64)
    authorized_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["next_run_at", "pk"]
        indexes = [models.Index(fields=["status", "next_run_at"], name="banking_due_mandate_idx")]
        constraints = [
            models.UniqueConstraint(fields=("user", "request_key"), name="banking_unique_mandate_request"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="banking_mandate_positive"),
        ]


class PaymentExecution(models.Model):
    mandate = models.ForeignKey(PaymentMandate, on_delete=models.PROTECT, related_name="executions")
    scheduled_for = models.DateTimeField()
    executed_at = models.DateTimeField(auto_now_add=True)
    entry = models.OneToOneField("transactions.Transaction", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="scheduled_execution")
    failure_reason = models.CharField(max_length=220, blank=True)

    class Meta:
        ordering = ["-scheduled_for", "-pk"]
        constraints = [models.UniqueConstraint(fields=("mandate", "scheduled_for"),
                                               name="banking_one_execution_per_slot")]
