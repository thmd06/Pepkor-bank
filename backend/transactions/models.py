import uuid
from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class Transaction(models.Model):

    class TransactionType(models.TextChoices):
        DEPOSIT    = "DEPOSIT",    "Deposit"
        WITHDRAWAL = "WITHDRAWAL", "Withdrawal"
        TRANSFER   = "TRANSFER",   "Transfer"
        PAYMENT    = "PAYMENT",    "Payment"
        FEE        = "FEE",        "Fee"
        REVERSAL   = "REVERSAL",   "Reversal"
        INTEREST = "INTEREST", "Interest"
        CARD_PAYMENT = "CARD_PAYMENT", "Card payment"
        CARD_REFUND = "CARD_REFUND", "Card refund"

    class TransactionStatus(models.TextChoices):
        PENDING   = "PENDING",   "Pending"
        COMPLETED = "COMPLETED", "Completed"
        FAILED    = "FAILED",    "Failed"
        REVERSED  = "REVERSED",  "Reversed"

    account = models.ForeignKey(
        "accounts.BankAccount",
        on_delete=models.PROTECT,
        related_name="transactions"
    )
    recipient_account = models.ForeignKey(
        "accounts.BankAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incoming_transactions"
    )
    reference_number = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True
    )
    transaction_type = models.CharField(
        max_length=15,
        choices=TransactionType.choices
    )
    status = models.CharField(
        max_length=10,
        choices=TransactionStatus.choices,
        default=TransactionStatus.PENDING
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    description = models.TextField(blank=True)
    balance_before = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    balance_after = models.DecimalField(max_digits=15, decimal_places=2)
    related_loan = models.ForeignKey(
        "loans.Loan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions"
    )
    related_card = models.ForeignKey(
        "cards.Card",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Transaction"
        verbose_name_plural = "Transactions"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["account", "-created_at", "-id"], name="transactions_account_date_idx")]
        constraints = [models.CheckConstraint(
            condition=models.Q(amount__gt=0), name="transactions_amount_positive",
        )]

    def __str__(self):
        return f"{self.get_transaction_type_display()} — {self.amount} ({self.reference_number})"

    @property
    def direction(self):
        if self.transaction_type in (self.TransactionType.DEPOSIT, self.TransactionType.INTEREST,
                                     self.TransactionType.CARD_REFUND):
            return "Credit"
        if self.transaction_type in (self.TransactionType.WITHDRAWAL, self.TransactionType.TRANSFER,
                                     self.TransactionType.PAYMENT, self.TransactionType.FEE,
                                     self.TransactionType.CARD_PAYMENT):
            return "Debit"
        if self.balance_before is not None and self.balance_before != self.balance_after:
            return "Credit" if self.balance_after > self.balance_before else "Debit"
        return "Unknown"

    @property
    def can_download_receipt(self):
        return (self.recipient_account_id is not None and self.status == self.TransactionStatus.COMPLETED
                and self.transaction_type in (self.TransactionType.TRANSFER, self.TransactionType.PAYMENT))


class FinancialOperation(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    request_digest = models.CharField(max_length=64, editable=False)
    entry = models.OneToOneField(Transaction, on_delete=models.PROTECT, related_name="financial_operation")
    counter_entry = models.OneToOneField(
        Transaction, on_delete=models.PROTECT, related_name="counter_operation", null=True, blank=True,
    )
    related_loan = models.OneToOneField(
        "loans.Loan", on_delete=models.PROTECT, null=True, blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(
            fields=("actor", "idempotency_key"), name="transactions_unique_actor_request",
        )]

    def __str__(self):
        return str(self.entry.reference_number)



class Category(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transaction_categories")
    name = models.CharField(max_length=55)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint("user", Lower("name"), name="transactions_unique_category_name")]

    def __str__(self):
        return self.name


class TransactionLabel(models.Model):
    entry = models.OneToOneField(Transaction, on_delete=models.PROTECT, related_name="label")
    built_in = models.CharField(max_length=25, blank=True)
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True)
