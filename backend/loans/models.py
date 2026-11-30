from decimal import Decimal

from django.conf import settings
from django.db import models


class Loan(models.Model):
    """
    A loan application and its lifecycle from request to repayment.
    """

    class LoanType(models.TextChoices):
        PERSONAL  = "PERSONAL",  "Personal Loan"
        HOME      = "HOME",      "Home Loan"
        VEHICLE   = "VEHICLE",   "Vehicle Finance"
        BUSINESS  = "BUSINESS",  "Business Loan"
        EDUCATION = "EDUCATION", "Education Loan"

    class LoanStatus(models.TextChoices):
        APPLIED   = "APPLIED",   "Applied"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        APPROVED  = "APPROVED",  "Approved"
        REJECTED  = "REJECTED",  "Rejected"
        ACTIVE    = "ACTIVE",    "Active"        # disbursed and being repaid
        SETTLED   = "SETTLED",   "Settled"       # fully repaid
        DEFAULTED = "DEFAULTED", "Defaulted"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="loans"
    )
    account = models.ForeignKey(
        "accounts.BankAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loans",
        help_text="Account to which the loan amount will be disbursed"
    )
    loan_type = models.CharField(max_length=15, choices=LoanType.choices)
    status = models.CharField(
        max_length=15,
        choices=LoanStatus.choices,
        default=LoanStatus.APPLIED
    )

    # Financial terms
    principal_amount = models.DecimalField(max_digits=15, decimal_places=2)
    interest_rate    = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        help_text="Annual interest rate as a percentage, e.g. 12.50"
    )
    term_months      = models.PositiveIntegerField(help_text="Loan duration in months")
    monthly_instalment = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True
    )
    total_repayable  = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True
    )
    outstanding_balance = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=Decimal("0.00")
    )

    # Dates
    applied_at   = models.DateTimeField(auto_now_add=True)
    approved_at  = models.DateTimeField(null=True, blank=True)
    disbursed_at = models.DateTimeField(null=True, blank=True)
    due_date     = models.DateField(null=True, blank=True)
    settled_at   = models.DateTimeField(null=True, blank=True)

    # Optional notes (e.g. rejection reason)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "Loan"
        verbose_name_plural = "Loans"
        ordering = ["-applied_at"]
        permissions = [("disburse_loan", "Can approve and disburse simulated loans")]

    def __str__(self):
        return f"{self.get_loan_type_display()} — {self.principal_amount} ({self.status})"


class LoanRepayment(models.Model):
    """
    A single scheduled repayment instalment on a loan.
    Created when the loan is approved/disbursed.
    """

    class RepaymentStatus(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        PAID      = "PAID",      "Paid"
        OVERDUE   = "OVERDUE",   "Overdue"
        PARTIAL   = "PARTIAL",   "Partially Paid"

    loan = models.ForeignKey(
        Loan,
        on_delete=models.CASCADE,
        related_name="repayments"
    )
    instalment_number = models.PositiveIntegerField()
    due_date = models.DateField()
    amount_due  = models.DecimalField(max_digits=12, decimal_places=2)
    amount_paid = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    status = models.CharField(
        max_length=10,
        choices=RepaymentStatus.choices,
        default=RepaymentStatus.SCHEDULED
    )
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Loan Repayment"
        verbose_name_plural = "Loan Repayments"
        ordering = ["due_date"]
        unique_together = [["loan", "instalment_number"]]

    def __str__(self):
        return f"Loan {self.loan_id} — Instalment {self.instalment_number} ({self.status})"
