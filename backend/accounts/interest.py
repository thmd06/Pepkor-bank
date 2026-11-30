"""Actual/365 interest and idempotent ledger posting."""
import calendar
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from transactions.models import Transaction
from transactions.services import CENT, TransactionError, Types, lock_holder, post_authorized, retry_on_sqlite_contention
from users.models import User

from .models import BankAccount, DailyAccrual, InterestPosting

ZERO = Decimal("0.00")
ACCRUAL_PRECISION = Decimal("0.0000000001")


def configured_rate(value):
    if not isinstance(value, Decimal) or not value.is_finite() or not 0 <= value <= 100:
        raise TransactionError("The configured product rate is unavailable.")
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def currency(amount):
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def simple_interest(principal, annual_rate, days):
    return currency(principal * annual_rate * Decimal(days) / Decimal("36500"))


def compound_interest(principal, annual_rate, periods, per_year):
    with localcontext() as context:
        context.prec = 36
        factor = (Decimal(1) + annual_rate / Decimal(100 * per_year)) ** periods
        return currency(principal * (factor - 1))


def daily_accrual(balance, annual_rate):
    return (balance * annual_rate / Decimal("36500")).quantize(ACCRUAL_PRECISION, rounding=ROUND_HALF_UP)


def ledger_balance_before(account, cutoff):
    entries = account.transactions.filter(status=Transaction.TransactionStatus.COMPLETED)
    previous = entries.filter(created_at__lt=cutoff).order_by("-created_at", "-pk").first()
    if previous:
        return previous.balance_after
    subsequent = entries.filter(created_at__gte=cutoff).order_by("created_at", "pk").first()
    if subsequent and subsequent.balance_before is not None:
        return subsequent.balance_before
    if account.opened_at >= cutoff or account.opening_key is not None:
        return ZERO
    return None


def _local_midnight(day):
    return datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())


def has_unposted_interest(account):
    last_post = account.interest_postings.values_list("period_end", flat=True).first()
    start = last_post + timedelta(days=1) if last_post else timezone.localtime(account.opened_at).date()
    accruals = account.daily_accruals.filter(date__gte=start)
    if accruals.filter(amount__gt=0).exists():
        return True
    if not configured_rate(settings.SAVINGS_ANNUAL_RATE):
        return False
    latest = accruals.order_by("-date").values_list("date", flat=True).first()
    day = latest + timedelta(days=1) if latest else start
    today = timezone.localdate()
    while day < today:
        balance = ledger_balance_before(account, _local_midnight(day + timedelta(days=1)))
        if balance is not None and balance > 0:
            return True
        day += timedelta(days=1)
    return False


def _post_period(user, account, final_day):
    if InterestPosting.objects.filter(account=account, period_end=final_day).exists():
        return
    accruals = DailyAccrual.objects.filter(account=account, date__range=(final_day.replace(day=1), final_day))
    total = currency(sum(accruals.values_list("amount", flat=True), ZERO))
    entry = None
    if total > 0:
        entry = post_authorized(
            actor=user, key=uuid.uuid5(uuid.NAMESPACE_URL, f"pepkorbank:savings:{account.pk}:{final_day}"),
            source=account, kind=Types.INTEREST, amount=total, description=f"Savings interest for {final_day:%B %Y}",
        )
    InterestPosting.objects.create(account=account, period_end=final_day, amount=total, entry=entry)


@retry_on_sqlite_contention
@transaction.atomic
def process_savings_interest(account_id, through, *, max_days=366):
    if through >= timezone.localdate() or max_days < 1:
        raise TransactionError("Interest can only be processed through a completed local day.")
    owner_id = BankAccount.objects.filter(pk=account_id).values_list("user_id", flat=True).first()
    if not owner_id:
        return 0
    user = lock_holder(User.objects.get(pk=owner_id))
    account = BankAccount.objects.select_for_update().filter(
        pk=account_id, status=BankAccount.AccountStatus.ACTIVE, account_type=BankAccount.AccountType.SAVINGS,
    ).first()
    if not account:
        return 0
    latest = account.daily_accruals.order_by("-date").values_list("date", flat=True).first()
    day = latest + timedelta(days=1) if latest else timezone.localtime(account.opened_at).date()
    rate = configured_rate(settings.SAVINGS_ANNUAL_RATE)
    processed = 0
    while day <= through and processed < max_days:
        balance = ledger_balance_before(account, _local_midnight(day + timedelta(days=1)))
        accrued = daily_accrual(balance, rate) if balance is not None else ZERO
        DailyAccrual.objects.create(account=account, date=day, balance=balance,
                                    annual_rate=rate, amount=accrued)
        if day.day == calendar.monthrange(day.year, day.month)[1]:
            _post_period(user, account, day)
        day += timedelta(days=1)
        processed += 1
    return processed
