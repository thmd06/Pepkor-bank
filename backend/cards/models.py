from django.conf import settings
from django.db import models


class Card(models.Model):
    """
    A debit or credit card linked to a bank account.
    The full PAN is never stored — only the last 4 digits.
    """

    class CardType(models.TextChoices):
        DEBIT  = "DEBIT",  "Debit Card"
        CREDIT = "CREDIT", "Credit Card"
        PREPAID = "PREPAID", "Prepaid Card"

    class CardNetwork(models.TextChoices):
        VISA       = "VISA",       "Visa"
        MASTERCARD = "MASTERCARD", "Mastercard"

    class CardStatus(models.TextChoices):
        INACTIVE  = "INACTIVE",  "Inactive"       # issued but not yet activated
        ACTIVE    = "ACTIVE",    "Active"
        BLOCKED   = "BLOCKED",   "Blocked"        # user-initiated freeze
        SUSPENDED = "SUSPENDED", "Suspended"      # bank-initiated
        EXPIRED   = "EXPIRED",   "Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cards"
    )
    account = models.ForeignKey(
        "accounts.BankAccount",
        on_delete=models.CASCADE,
        related_name="cards"
    )
    card_type    = models.CharField(max_length=10, choices=CardType.choices)
    card_network = models.CharField(
        max_length=12,
        choices=CardNetwork.choices,
        default=CardNetwork.VISA
    )
    status = models.CharField(
        max_length=10,
        choices=CardStatus.choices,
        default=CardStatus.INACTIVE
    )

    # Only the last 4 digits are stored — never the full PAN
    last_four_digits = models.CharField(max_length=4)
    expiry_month     = models.PositiveSmallIntegerField()  # 1–12
    expiry_year      = models.PositiveSmallIntegerField()  # e.g. 2028

    # Hashed PIN — use Django's make_password / check_password
    pin_hash = models.CharField(max_length=128, blank=True)

    # Credit-only fields
    credit_limit     = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    available_credit = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    # Contactless / online transaction switches
    contactless_enabled        = models.BooleanField(default=True)
    online_transactions_enabled = models.BooleanField(default=True)
    international_enabled      = models.BooleanField(default=False)

    issued_at      = models.DateTimeField(auto_now_add=True)
    activated_at   = models.DateTimeField(null=True, blank=True)
    last_used_at   = models.DateTimeField(null=True, blank=True)
    updated_at     = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Card"
        verbose_name_plural = "Cards"
        ordering = ["-issued_at"]

    def __str__(self):
        return (
            f"{self.get_card_network_display()} {self.get_card_type_display()} "
            f"****{self.last_four_digits} — {self.user}"
        )

    @property
    def masked_pan(self):
        return f"**** **** **** {self.last_four_digits}"
