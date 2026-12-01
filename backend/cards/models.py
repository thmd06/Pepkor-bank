"""Simulated debit instruments, lifecycle records and payment decisions."""
from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

LIMIT_CEILING = Decimal("1000000.00")


class Card(models.Model):
    class CardType(models.TextChoices):
        DEBIT = "DEBIT", "Debit card"
        CREDIT = "CREDIT", "Legacy credit card"
        PREPAID = "PREPAID", "Legacy prepaid card"

    class CardNetwork(models.TextChoices):
        DEMO = "DEMO", "PepkorBank Simulation"
        VISA = "VISA", "Legacy network"
        MASTERCARD = "MASTERCARD", "Legacy network record"

    class FormFactor(models.TextChoices):
        VIRTUAL = "VIRTUAL", "Virtual debit"
        PHYSICAL = "PHYSICAL", "Physical debit"

    class CardStatus(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        PROCESSING = "PROCESSING", "Processing"
        DISPATCHED = "DISPATCHED", "Dispatched"
        DELIVERED = "DELIVERED", "Delivered"
        INACTIVE = "INACTIVE", "Pending activation"
        ACTIVE = "ACTIVE", "Active"
        BLOCKED = "BLOCKED", "Frozen"
        SUSPENDED = "SUSPENDED", "Suspended"
        EXPIRED = "EXPIRED", "Expired"
        CANCELLED = "CANCELLED", "Cancelled"
        REPLACED = "REPLACED", "Replaced"

    class DeliveryZone(models.TextChoices):
        DEPOT = "DEPOT", "Demo collection point"
        HOME = "HOME", "Demo residential delivery"
        OFFICE = "OFFICE", "Demo workplace delivery"

    class ReplacementReason(models.TextChoices):
        LOST = "lost", "Lost"
        STOLEN = "stolen", "Stolen"
        DAMAGED = "damaged", "Damaged"
        EXPIRED = "expired", "Expired / renewal"
        SECURITY = "security", "Security concern"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cards")
    account = models.ForeignKey("accounts.BankAccount", on_delete=models.PROTECT, related_name="cards")
    demo_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    card_type = models.CharField(max_length=10, choices=CardType.choices, default=CardType.DEBIT)
    card_network = models.CharField(max_length=12, choices=CardNetwork.choices, default=CardNetwork.DEMO)
    form_factor = models.CharField(max_length=8, choices=FormFactor.choices, default=FormFactor.PHYSICAL)
    status = models.CharField(max_length=10, choices=CardStatus.choices, default=CardStatus.INACTIVE)
    nickname = models.CharField(max_length=32, blank=True)
    delivery_zone = models.CharField(max_length=8, choices=DeliveryZone.choices, blank=True)
    request_key = models.UUIDField(null=True, editable=False)
    request_digest = models.CharField(max_length=64, blank=True, editable=False)
    replacement_of = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True,
                                           related_name="replacement")
    replacement_reason = models.CharField(max_length=10, choices=ReplacementReason.choices, blank=True)
    last_four_digits = models.CharField(max_length=4)
    expiry_month = models.PositiveSmallIntegerField()
    expiry_year = models.PositiveSmallIntegerField()
    pin_hash = models.CharField(max_length=128, blank=True, editable=False)
    pin_keyed = models.BooleanField(default=False, editable=False)
    # Historical fields remain available to the ORM for legacy record compatibility.
    credit_limit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    available_credit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    contactless_enabled = models.BooleanField(default=True)
    online_transactions_enabled = models.BooleanField(default=True)
    international_enabled = models.BooleanField(default=False)
    pos_enabled = models.BooleanField(default=True)
    atm_enabled = models.BooleanField(default=False)
    per_transaction_limit = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("1500.00"))
    daily_purchase_limit = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("3000.00"))
    monthly_purchase_limit = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("15000.00"))
    daily_atm_limit = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal("1500.00"))
    international_limit = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-issued_at", "-pk"]
        permissions = [
            ("advance_delivery", "Can advance simulated card delivery"),
            ("freeze_customer_card", "Can freeze a customer's simulated card"),
            ("refund_card_payment", "Can refund a simulated card payment"),
        ]
        indexes = [models.Index(fields=["user", "form_factor", "status"], name="cards_customer_state_idx")]
        constraints = [
            models.UniqueConstraint(fields=["user", "request_key"], name="cards_unique_request"),
            models.CheckConstraint(condition=Q(expiry_month__gte=1, expiry_month__lte=12, expiry_year__gte=1,
                                               expiry_year__lte=9999), name="cards_valid_expiry"),
            models.CheckConstraint(condition=Q(
                per_transaction_limit__range=(0, LIMIT_CEILING),
                daily_purchase_limit__range=(0, LIMIT_CEILING),
                monthly_purchase_limit__range=(0, LIMIT_CEILING),
                daily_atm_limit__range=(0, LIMIT_CEILING),
            ) & (Q(international_limit__isnull=True) | Q(international_limit__range=(0, LIMIT_CEILING))),
                name="cards_valid_limits"),
        ]

    def __str__(self):
        return f"{self.get_form_factor_display()} · card record {self.pk}"

    @property
    def masked_pan(self):
        return f"PB-DEMO •••• {self.last_four_digits}"

    @property
    def demo_identifier(self):
        return f"PB-DEMO-{self.demo_id.hex.upper()}"

    @property
    def label(self):
        return self.nickname or self.get_form_factor_display()

    def has_expired(self, today=None):
        today = today or timezone.localdate()
        return (self.expiry_year, self.expiry_month) < (today.year, today.month)

    @property
    def display_status(self):
        if self.status in LIVE_STATUSES and self.has_expired():
            return self.CardStatus.EXPIRED.label
        return self.get_status_display()

    @property
    def security_available(self):
        return not self.has_expired() and self.status in (
            self.CardStatus.ACTIVE, self.CardStatus.BLOCKED, self.CardStatus.DELIVERED, self.CardStatus.INACTIVE,
        )


LIVE_STATUSES = (
    Card.CardStatus.REQUESTED, Card.CardStatus.PROCESSING, Card.CardStatus.DISPATCHED,
    Card.CardStatus.DELIVERED, Card.CardStatus.INACTIVE, Card.CardStatus.ACTIVE,
    Card.CardStatus.BLOCKED, Card.CardStatus.SUSPENDED,
)


class CardEvent(models.Model):
    card = models.ForeignKey(Card, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    state = models.CharField(max_length=10, choices=Card.CardStatus.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def label(self):
        return self.action.replace("_", " ").capitalize()


class CardPayment(models.Model):
    class Channel(models.TextChoices):
        ONLINE = "ONLINE", "Online"
        POS = "POS", "Physical point of sale"
        ATM = "ATM", "ATM withdrawal"
        CONTACTLESS = "CONTACTLESS", "Contactless"

    class Category(models.TextChoices):
        GROCERIES = "groceries", "Groceries"
        RESTAURANTS = "restaurants", "Restaurants"
        TRANSPORT = "transport", "Transport"
        FUEL = "fuel", "Fuel"
        SHOPPING = "shopping", "Shopping"
        ENTERTAINMENT = "entertainment", "Entertainment"
        UTILITIES = "utilities", "Utilities"
        HEALTHCARE = "healthcare", "Healthcare"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        CAPTURED = "CAPTURED", "Captured"
        DECLINED = "DECLINED", "Declined"

    class Decline(models.TextChoices):
        FUNDS = "funds", "Insufficient funds"
        FROZEN = "frozen", "Card frozen"
        TERMINAL = "terminal", "Card cancelled or replaced"
        EXPIRY = "expiry", "Card expired"
        INACTIVE = "inactive", "Card inactive"
        LIMIT = "limit", "Spending limit exceeded"
        CHANNEL = "channel", "Payment channel disabled"
        INTERNATIONAL = "international", "International payments disabled"
        AMOUNT = "amount", "Invalid amount"
        CURRENCY = "currency", "Currency unavailable"
        ACCOUNT = "account", "Account unavailable"
        SECURITY = "security", "Authorization failed"

    card = models.ForeignKey(Card, on_delete=models.PROTECT, related_name="payments")
    reference = models.UUIDField(default=uuid4, unique=True, editable=False)
    merchant_reference = models.UUIDField(editable=False)
    request_key = models.UUIDField(editable=False)
    request_digest = models.CharField(max_length=64, editable=False)
    merchant = models.CharField(max_length=64)
    category = models.CharField(max_length=16, choices=Category.choices)
    amount = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    currency = models.CharField(max_length=3)
    channel = models.CharField(max_length=12, choices=Channel.choices)
    international = models.BooleanField()
    status = models.CharField(max_length=8, choices=Status.choices)
    decline_reason = models.CharField(max_length=16, choices=Decline.choices, blank=True)
    entry = models.OneToOneField("transactions.Transaction", on_delete=models.PROTECT, null=True,
                                 related_name="card_payment")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(fields=["card", "status", "-created_at"], name="cards_spend_window_idx"),
            models.Index(fields=["card", "-created_at", "-id"], name="cards_payment_history_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["card", "request_key"], name="cards_unique_payment_request"),
            models.UniqueConstraint(fields=["merchant", "merchant_reference"], name="cards_unique_merchant_ref"),
            models.CheckConstraint(condition=Q(status="CAPTURED", entry__isnull=False, amount__gt=0,
                                               decline_reason="") |
                                   (Q(status="DECLINED", entry__isnull=True) & ~Q(decline_reason="")),
                                   name="cards_valid_payment_result"),
        ]


class CardRefund(models.Model):
    class Reason(models.TextChoices):
        RETURN = "return", "Returned purchase"
        ERROR = "error", "Merchant error"
        REVERSAL = "reversal", "Full reversal"
        OTHER = "other", "Other simulated refund"

    payment = models.ForeignKey(CardPayment, on_delete=models.PROTECT, related_name="refunds")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_key = models.UUIDField(editable=False)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    reason = models.CharField(max_length=12, choices=Reason.choices)
    entry = models.OneToOneField("transactions.Transaction", on_delete=models.PROTECT, related_name="card_refund")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["payment", "request_key"], name="cards_unique_refund_request"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="cards_positive_refund"),
        ]
