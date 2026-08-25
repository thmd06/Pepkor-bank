import uuid
from decimal import Decimal

from django.db import models


class Transaction(models.Model):

    class TransactionType(models.TextChoices):
        DEPOSIT    = "DEPOSIT",    "Deposit"
        WITHDRAWAL = "WITHDRAWAL", "Withdrawal"
        TRANSFER   = "TRANSFER",   "Transfer"
        PAYMENT    = "PAYMENT",    "Payment"
        FEE        = "FEE",        "Fee"
        REVERSAL   = "REVERSAL",   "Reversal"

    class TransactionStatus(models.TextChoices):
        PENDING   = "PENDING",   "Pending"
        COMPLETED = "COMPLETED", "Completed"
        FAILED    = "FAILED",    "Failed"
        REVERSED  = "REVERSED",  "Reversed"

    account = models.ForeignKey(
        "accounts.BankAccount",
        on_delete=models.CASCADE,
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

    def __str__(self):
        return f"{self.get_transaction_type_display()} — {self.amount} ({self.reference_number})"
