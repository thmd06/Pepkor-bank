"""Customer account, goal and fixed deposit lifecycle."""
import uuid

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from banking.models import PaymentMandate
from banking.services import LIVE, eligible_accounts
from loans.models import Loan
from transactions.services import (
    MAX_BALANCE, TransactionError, Types, _validated_amount, lock_holder, pin_proof, post_authorized,
    retry_on_sqlite_contention,
)
from users.security import audit

from .interest import configured_rate, has_unposted_interest, simple_interest
from .models import BankAccount, FixedDeposit, SavingsGoal
from .services import create_account

AT = BankAccount.AccountType


def product_key(kind, *parts):
    return uuid.uuid5(uuid.NAMESPACE_URL, "pepkorbank:" + ":".join(map(str, (kind, *parts))))


def _display_name(name, *, required=False):
    name = name.strip()
    if len(name) > 100 or (required and not name):
        raise TransactionError("Enter a name of up to 100 characters.")
    return name


@transaction.atomic
def open_account(*, user, kind, name, key, address=None):
    if kind not in {AT.CHEQUE, AT.SAVINGS}:
        raise TransactionError("Choose a Cheque or Savings account.")
    user = lock_holder(user)
    name = _display_name(name)
    opening_key = product_key("account", user.pk, key)
    existing = user.bank_accounts.filter(opening_key=opening_key).first()
    if existing:
        if existing.account_type != kind:
            raise TransactionError("This form already opened an account.")
        return existing
    account = create_account(user=user, account_type=kind, display_name=name, opening_key=opening_key)
    audit("bank_account_opened", user=user, address=address)
    return account


@transaction.atomic
def rename_account(*, user, pk, name):
    user = lock_holder(user)
    account = user.bank_accounts.select_for_update().filter(pk=pk).first()
    if not account or account.status == BankAccount.AccountStatus.CLOSED:
        raise TransactionError("This account cannot be renamed.")
    account.display_name = _display_name(name)
    account.save(update_fields=["display_name", "updated_at"])


def _mark_closed(account):
    account.status = BankAccount.AccountStatus.CLOSED
    account.closed_at = timezone.now()
    account.save(update_fields=["status", "closed_at", "updated_at"])
    if not account.is_restricted:
        from cards.services import freeze_for_account_closure
        freeze_for_account_closure(account)


def close_account(*, user, pk, pin, address):
    proof = pin_proof(user, pin, address)
    with transaction.atomic():
        user = lock_holder(user, proof)
        # Card operations take card locks before locking the funding account.
        list(user.cards.select_for_update().filter(account_id=pk).order_by("pk").values_list("pk", flat=True))
        account = user.bank_accounts.select_for_update().filter(pk=pk).first()
        if not account or account.is_restricted or account.status == BankAccount.AccountStatus.CLOSED:
            raise TransactionError("Use the relevant account or savings product closure page.")
        if account.balance != 0:
            raise TransactionError("This account still holds funds.")
        if PaymentMandate.objects.filter(
            Q(source=account) | Q(beneficiary__account=account), status__in=LIVE,
        ).exists() or FixedDeposit.objects.filter(payout_account=account, matured_at__isnull=True).exists():
            raise TransactionError("This account still has active payment or deposit obligations.")
        if Loan.objects.filter(account=account, status__in=("APPLIED", "UNDER_REVIEW", "APPROVED", "ACTIVE")).exists():
            raise TransactionError("This account is linked to an active loan or application.")
        if account.account_type == AT.SAVINGS and has_unposted_interest(account):
            raise TransactionError("This account has savings interest awaiting posting.")
        _mark_closed(account)
        audit("bank_account_closed", user=user, address=address)


@transaction.atomic
def save_goal(*, user, name, target, target_date=None, key=None, pk=None):
    user = lock_holder(user)
    name, target = _display_name(name, required=True), _validated_amount(target)
    if pk is None:
        if target_date and target_date < timezone.localdate():
            raise TransactionError("Choose a target date in the future.")
        opening_key = product_key("goal", user.pk, key)
        existing = SavingsGoal.objects.filter(account__user=user, opening_key=opening_key).first()
        if existing:
            if (existing.name, existing.target, existing.target_date) != (name, target, target_date):
                raise TransactionError("This form already created a different goal.")
            return existing
        account = create_account(user=user, account_type=AT.GOAL, display_name=name)
        return SavingsGoal.objects.create(account=account, name=name, target=target, target_date=target_date,
                                          opening_key=opening_key)
    goal = _goal(user, pk)
    if target_date and target_date != goal.target_date and target_date < timezone.localdate():
        raise TransactionError("Choose a target date in the future.")
    goal.name, goal.target, goal.target_date = name, target, target_date
    if goal.account.balance >= target and goal.completed_at is None:
        goal.completed_at = timezone.now()
    elif goal.account.balance < target:
        goal.completed_at = None
    goal.save(update_fields=["name", "target", "target_date", "completed_at"])
    goal.account.display_name = name
    goal.account.save(update_fields=["display_name", "updated_at"])
    return goal


def _goal(user, pk):
    goal = SavingsGoal.objects.select_for_update().filter(pk=pk, account__user=user,
                                                          closed_at__isnull=True).first()
    if not goal:
        raise TransactionError("This savings goal is unavailable.")
    return goal


def _owned_funding_account(user, pk):
    account = eligible_accounts(user).filter(pk=pk).first()
    if not account:
        raise TransactionError("Choose one of your active accounts.")
    return account


def contribute_or_close_goal(*, user, goal_id, account_id, action, key, pin, address, amount=None):
    proof = pin_proof(user, pin, address)
    with transaction.atomic():
        user = lock_holder(user, proof)
        if action == "close" and SavingsGoal.objects.filter(pk=goal_id, account__user=user,
                                                           closed_at__isnull=False).exists():
            return None
        goal = _goal(user, goal_id)
        own = _owned_funding_account(user, account_id)
        if action == "contribute":
            entry = post_authorized(actor=user, key=key, source=own, target=goal.account, kind=Types.TRANSFER,
                                    amount=amount, description="Savings goal contribution", product="goal_add")
            goal.account.refresh_from_db()
            if goal.account.balance >= goal.target and goal.completed_at is None:
                goal.completed_at = timezone.now()
                goal.save(update_fields=["completed_at"])
            return entry
        if action != "close":
            raise TransactionError("Invalid goal operation.")
        goal.released_amount = goal.account.balance
        if goal.released_amount:
            post_authorized(actor=user, key=product_key("goal-close", goal.pk), source=goal.account, target=own,
                            kind=Types.TRANSFER, amount=goal.released_amount,
                            description="Savings goal released", product="goal_close")
        _mark_closed(goal.account)
        goal.closed_at = timezone.now()
        goal.save(update_fields=["closed_at", "released_amount"])
        audit("savings_goal_closed", user=user, address=address)


def expected_maturity(deposit):
    return deposit.principal + simple_interest(deposit.principal, deposit.annual_rate,
                                               (deposit.matures_on - deposit.opened_on).days)


def open_fixed_deposit(*, user, source_id, amount, months, key, pin, address):
    proof = pin_proof(user, pin, address)
    amount = _validated_amount(amount)
    if months not in {3, 6, 12, 24, 36}:
        raise TransactionError("Choose a fixed deposit term of 3, 6, 12, 24 or 36 months.")
    with transaction.atomic():
        user = lock_holder(user, proof)
        opening_key = product_key("fixed-open", user.pk, key)
        existing = FixedDeposit.objects.filter(account__user=user, opening_key=opening_key).first()
        if existing:
            if (existing.principal, existing.term_months, existing.payout_account_id) != (amount, months, source_id):
                raise TransactionError("This form already opened a different fixed deposit.")
            return existing
        source = _owned_funding_account(user, source_id)
        opened = timezone.localdate()
        account = create_account(user=user, account_type=AT.FIXED)
        deposit = FixedDeposit(
            account=account, payout_account=source, principal=amount, term_months=months,
            annual_rate=configured_rate(settings.FIXED_ANNUAL_RATE), opened_on=opened,
            matures_on=opened + relativedelta(months=months), opening_key=opening_key,
        )
        if expected_maturity(deposit) > MAX_BALANCE:
            raise TransactionError("The maturity value exceeds the account balance limit.")
        post_authorized(actor=user, key=opening_key, source=source, target=account, kind=Types.TRANSFER,
                        amount=amount, description="Fixed deposit opened", product="fixed_open")
        deposit.save()
        return deposit


@retry_on_sqlite_contention
@transaction.atomic
def mature_fixed_deposit(pk, today):
    owner_id = FixedDeposit.objects.filter(pk=pk).values_list("account__user_id", flat=True).first()
    if not owner_id:
        return False
    from users.models import User
    user = lock_holder(User.objects.get(pk=owner_id))
    deposit = FixedDeposit.objects.select_for_update().filter(
        pk=pk, matured_at__isnull=True, matures_on__lte=today,
    ).first()
    if not deposit:
        return False
    maturity = expected_maturity(deposit)
    interest = maturity - deposit.principal
    if interest > 0:
        post_authorized(actor=user, key=product_key("fixed-interest", pk), source=deposit.account,
                        kind=Types.INTEREST, amount=interest, description="Fixed deposit interest",
                        product="fixed_interest")
    deposit.payout_entry = post_authorized(
        actor=user, key=product_key("fixed-payout", pk), source=deposit.account,
        target=deposit.payout_account, kind=Types.TRANSFER, amount=maturity,
        description="Fixed deposit maturity", product="fixed_payout",
    )
    _mark_closed(deposit.account)
    deposit.matured_at = timezone.now()
    deposit.save(update_fields=["payout_entry", "matured_at"])
    return True
