"""
loans/services.py — Business logic for loan management.
All functions that write to the database are atomic.
"""
import logging
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from dateutil.relativedelta import relativedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import BankAccount
from transactions.services import deposit
from .models import Loan, LoanRepayment

logger = logging.getLogger(__name__)


class LoanError(Exception):
    pass


# ── Amortisation calculator ───────────────────────────────────────────────────

def calculate_instalment(
    principal: Decimal,
    annual_rate: Decimal,
    term_months: int,
) -> Decimal:
    """
    Standard amortisation formula:
        M = P * [r(1+r)^n] / [(1+r)^n - 1]
    where r = monthly rate, n = term_months.
    Returns monthly instalment rounded to 2 decimal places.
    For 0% interest, returns principal / term_months.
    """
    if annual_rate == 0:
        return (principal / term_months).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    r = annual_rate / Decimal("100") / Decimal("12")
    n = term_months
    factor = (1 + r) ** n
    instalment = principal * (r * factor) / (factor - 1)
    return instalment.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_loan_summary(
    principal: Decimal,
    annual_rate: Decimal,
    term_months: int,
) -> dict:
    """Return a dict with instalment, total_repayable, total_interest."""
    instalment      = calculate_instalment(principal, annual_rate, term_months)
    total_repayable = (instalment * term_months).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_interest  = (total_repayable - principal).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "instalment":      instalment,
        "total_repayable": total_repayable,
        "total_interest":  total_interest,
    }


# ── Interest rates per loan type ──────────────────────────────────────────────

DEFAULT_RATES = {
    Loan.LoanType.PERSONAL:  Decimal("14.50"),
    Loan.LoanType.HOME:      Decimal("11.00"),
    Loan.LoanType.VEHICLE:   Decimal("12.50"),
    Loan.LoanType.BUSINESS:  Decimal("13.00"),
    Loan.LoanType.EDUCATION: Decimal("10.50"),
}


def get_default_rate(loan_type: str) -> Decimal:
    return DEFAULT_RATES.get(loan_type, Decimal("14.50"))


def _fire_loan_notification(loan: Loan):
    """Send a loan status notification. Silently skips on error."""
    try:
        from notifications.services import notify_loan_status
        notify_loan_status(user=loan.user, loan=loan)
    except Exception as exc:
        logger.warning("Loan notification failed for loan %s: %s", loan.pk, exc)


# ── Apply for a loan ──────────────────────────────────────────────────────────

@transaction.atomic
def apply_for_loan(
    *,
    user,
    account: BankAccount,
    loan_type: str,
    principal_amount: Decimal,
    term_months: int,
) -> Loan:
    """Create a new loan application with status APPLIED."""
    if principal_amount <= 0:
        raise LoanError("Loan amount must be greater than zero.")
    if term_months < 1 or term_months > 360:
        raise LoanError("Loan term must be between 1 and 360 months.")
    if not account.is_active:
        raise LoanError("Disbursement account must be active.")

    interest_rate = get_default_rate(loan_type)
    summary       = calculate_loan_summary(principal_amount, interest_rate, term_months)

    loan = Loan.objects.create(
        user=user,
        account=account,
        loan_type=loan_type,
        status=Loan.LoanStatus.APPLIED,
        principal_amount=principal_amount,
        interest_rate=interest_rate,
        term_months=term_months,
        monthly_instalment=summary["instalment"],
        total_repayable=summary["total_repayable"],
        outstanding_balance=summary["total_repayable"],
    )

    logger.info(
        "Loan applied: id=%s user=%s type=%s amount=%s",
        loan.pk, user.pk, loan_type, principal_amount,
    )
    _fire_loan_notification(loan)
    return loan


# ── Admin: approve and disburse ───────────────────────────────────────────────

@transaction.atomic
def approve_and_disburse(*, loan: Loan) -> Loan:
    """
    Approve a loan, disburse the principal to the linked account,
    and generate the full repayment schedule.
    Called from the Django admin action.
    """
    if loan.status not in (Loan.LoanStatus.APPLIED, Loan.LoanStatus.UNDER_REVIEW):
        raise LoanError(
            f"Loan cannot be approved — current status is {loan.get_status_display()}."
        )
    if not loan.account or not loan.account.is_active:
        raise LoanError("No active disbursement account linked to this loan.")

    now = timezone.now()

    # Disburse via the transaction engine
    deposit(
        account=loan.account,
        amount=loan.principal_amount,
        description=f"{loan.get_loan_type_display()} disbursement — Loan #{loan.pk}",
    )

    # Update loan status
    loan.status       = Loan.LoanStatus.ACTIVE
    loan.approved_at  = now
    loan.disbursed_at = now
    loan.due_date     = (now + relativedelta(months=loan.term_months)).date()
    loan.save(update_fields=["status", "approved_at", "disbursed_at", "due_date"])

    # Generate repayment schedule
    _generate_repayment_schedule(loan=loan, start_date=now.date())

    logger.info("Loan approved and disbursed: id=%s amount=%s", loan.pk, loan.principal_amount)
    _fire_loan_notification(loan)
    return loan


def _generate_repayment_schedule(*, loan: Loan, start_date: date) -> None:
    """Create LoanRepayment rows for every instalment."""
    repayments = []
    for i in range(1, loan.term_months + 1):
        due = start_date + relativedelta(months=i)
        repayments.append(LoanRepayment(
            loan=loan,
            instalment_number=i,
            due_date=due,
            amount_due=loan.monthly_instalment,
            status=LoanRepayment.RepaymentStatus.SCHEDULED,
        ))
    LoanRepayment.objects.bulk_create(repayments)
    logger.info("Repayment schedule created: loan=%s instalments=%s", loan.pk, loan.term_months)


# ── Admin: reject ─────────────────────────────────────────────────────────────

@transaction.atomic
def reject_loan(*, loan: Loan, reason: str = "") -> Loan:
    """Reject a loan application."""
    if loan.status not in (Loan.LoanStatus.APPLIED, Loan.LoanStatus.UNDER_REVIEW):
        raise LoanError(
            f"Loan cannot be rejected — current status is {loan.get_status_display()}."
        )
    loan.status = Loan.LoanStatus.REJECTED
    loan.notes  = reason
    loan.save(update_fields=["status", "notes"])
    logger.info("Loan rejected: id=%s reason=%s", loan.pk, reason)
    _fire_loan_notification(loan)
    return loan
