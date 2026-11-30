"""Savings, account obligations, interest and maturity regressions."""
import uuid
from datetime import datetime, timedelta, timezone as utc
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from banking.models import PaymentMandate
from banking.services import authorize_payment, manage_payment, save_beneficiary
from loans.models import Loan
from loans.services import apply_for_loan
from transactions.models import FinancialOperation, Transaction
from transactions.services import TransactionError, Types
from transactions.tests import FAST_PASSWORDS, PIN, customer, submit

from .interest import compound_interest, daily_accrual, process_savings_interest, simple_interest
from .models import BankAccount, DailyAccrual, InterestPosting
from .products import (
    close_account, contribute_or_close_goal, expected_maturity, mature_fixed_deposit, open_account,
    open_fixed_deposit, rename_account, save_goal,
)

AT = BankAccount.AccountType


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class AccountsAndProductsTests(TestCase):
    def setUp(self):
        self.user, self.source = customer("account-owner", "1000.00")
        self.other, self.other_account = customer("account-other", "0.00")

    def open(self, kind=AT.SAVINGS, key=None):
        return open_account(user=self.user, kind=kind, name="Future account", key=key or uuid.uuid4())

    def test_accounts_open_rename_transfer_and_require_owner(self):
        key = uuid.uuid4()
        savings = self.open(key=key)
        self.assertEqual(self.open(key=key).pk, savings.pk)
        with self.assertRaises(TransactionError):
            self.open(kind=AT.CHEQUE, key=key)
        with self.assertRaises(TransactionError):
            rename_account(user=self.other, pk=savings.pk, name="Unauthorized")
        rename_account(user=self.user, pk=savings.pk, name="My savings")
        submit(self.user, self.source, kind=Types.TRANSFER, recipient=savings.account_number, amount=Decimal("90.50"))
        submit(self.user, savings, kind=Types.TRANSFER, recipient=self.source.account_number, amount=Decimal("40.25"))
        savings.refresh_from_db()
        self.assertEqual(savings.name, "My savings")
        self.assertEqual(savings.available_balance, Decimal("50.25"))
        self.client.force_login(self.other)
        for route in ("detail", "rename", "close"):
            self.assertEqual(self.client.get(reverse(f"accounts:{route}", args=[savings.pk])).status_code, 404)

    def test_closure_checks_balance_active_loan_and_payment_obligations(self):
        with self.assertRaisesMessage(TransactionError, "still holds funds"):
            close_account(user=self.user, pk=self.source.pk, pin=PIN, address=None)
        zero = self.open()
        beneficiary = save_beneficiary(user=self.other, name="Account", account_number=zero.account_number)
        mandate = authorize_payment(user=self.other, source_id=self.other_account.pk,
                                    beneficiary_id=beneficiary.pk, pin=PIN, key=uuid.uuid4(), address=None,
                                    data={"amount": Decimal("12"), "frequency": PaymentMandate.Frequency.ONCE,
                                          "next_run_at": timezone.now()+timedelta(hours=1), "reference": ""})
        with self.assertRaisesMessage(TransactionError, "active payment"):
            close_account(user=self.user, pk=zero.pk, pin=PIN, address=None)
        manage_payment(user=self.other, pk=mandate.pk, action="cancel", address=None)
        loan = apply_for_loan(user=self.user, account=zero, loan_type=Loan.LoanType.PERSONAL,
                              principal_amount=Decimal("100"), term_months=6)
        with self.assertRaisesMessage(TransactionError, "active loan"):
            close_account(user=self.user, pk=zero.pk, pin=PIN, address=None)
        loan.status = Loan.LoanStatus.REJECTED
        loan.save(update_fields=["status"])
        close_account(user=self.user, pk=zero.pk, pin=PIN, address=None)
        zero.refresh_from_db()
        self.assertEqual(zero.status, BankAccount.AccountStatus.CLOSED)
        self.assertIsNotNone(zero.closed_at)

    def test_goal_funds_are_separate_cannot_be_double_counted_and_release_atomically(self):
        first = save_goal(user=self.user, name="Trip", target=Decimal("80"), key=uuid.uuid4())
        second = save_goal(user=self.user, name="School", target=Decimal("120"), key=uuid.uuid4())
        key = uuid.uuid4()
        details = {"user": self.user, "goal_id": first.pk, "account_id": self.source.pk, "pin": PIN, "address": None}
        for _ in range(2):
            contribute_or_close_goal(**details, action="contribute", amount=Decimal("90"), key=key)
        first.refresh_from_db()
        self.source.refresh_from_db()
        self.assertEqual(self.source.balance, Decimal("910"))
        self.assertEqual(first.progress_balance, Decimal("90"))
        self.assertEqual(first.progress_percent, 100)
        self.assertEqual(second.progress_balance, Decimal("0"))
        self.assertEqual(first.account.available_balance, Decimal("0"))
        self.assertIsNotNone(first.completed_at)
        with self.assertRaises(TransactionError):
            submit(self.user, first.account, kind=Types.TRANSFER, recipient=self.source.account_number)
        with self.assertRaises(TransactionError):
            contribute_or_close_goal(**(details | {"user": self.other}), action="close", key=uuid.uuid4())
        contribute_or_close_goal(**details, action="close", key=uuid.uuid4())
        first.refresh_from_db()
        self.source.refresh_from_db()
        self.assertEqual(first.progress_balance, Decimal("90"))
        self.assertEqual(first.account.balance, Decimal("0"))
        self.assertEqual(self.source.balance, Decimal("1000"))
        self.assertIsNotNone(first.closed_at)
        self.assertEqual(FinancialOperation.objects.count(), 2)

    def test_goal_does_not_open_twice_when_a_form_is_retried(self):
        key = uuid.uuid4()
        first = save_goal(user=self.user, name="Trip", target=Decimal("50"), key=key)
        duplicate = save_goal(user=self.user, name="Trip", target=Decimal("50.00"), key=key)
        self.assertEqual(first.pk, duplicate.pk)
        renamed = save_goal(user=self.user, pk=first.pk, name="Paris", target=Decimal("75"))
        self.assertEqual(renamed.account.name, "Paris")

    @override_settings(FIXED_ANNUAL_RATE=Decimal("10.00"))
    def test_fixed_deposit_is_locked_and_pays_out_principal_plus_rounded_interest_once(self):
        key = uuid.uuid4()
        options = dict(user=self.user, source_id=self.source.pk, amount=Decimal("1000.00"),
                       months=3, key=key, pin=PIN, address=None)
        fixed = open_fixed_deposit(**options)
        self.assertEqual(open_fixed_deposit(**options).pk, fixed.pk)
        self.assertFalse(mature_fixed_deposit(fixed.pk, fixed.matures_on - timedelta(days=1)))
        with self.assertRaises(TransactionError):
            submit(self.user, fixed.account, kind=Types.WITHDRAWAL)
        with self.assertRaisesMessage(TransactionError, "active payment or deposit"):
            close_account(user=self.user, pk=self.source.pk, pin=PIN, address=None)
        expected = Decimal("1000") + simple_interest(Decimal("1000"), Decimal("10"),
                                                       (fixed.matures_on-fixed.opened_on).days)
        output = StringIO()
        with patch("accounts.products.timezone.localdate", return_value=fixed.matures_on):
            call_command("process_matured_deposits", stdout=output)
            self.assertFalse(mature_fixed_deposit(fixed.pk, fixed.matures_on))
        self.assertIn("Matured 1", output.getvalue())
        fixed.refresh_from_db()
        self.source.refresh_from_db()
        self.assertEqual(self.source.balance, expected)
        self.assertEqual(expected_maturity(fixed), expected)
        self.assertEqual(fixed.account.status, BankAccount.AccountStatus.CLOSED)
        self.assertEqual(FinancialOperation.objects.count(), 3)

    def test_maturity_late_failure_rolls_back_interest_and_payout(self):
        fixed = open_fixed_deposit(user=self.user, source_id=self.source.pk, amount=Decimal("400"),
                                   months=3, key=uuid.uuid4(), pin=PIN, address=None)
        with patch("accounts.products._mark_closed", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                mature_fixed_deposit(fixed.pk, fixed.matures_on)
        fixed.refresh_from_db()
        self.source.refresh_from_db()
        self.assertIsNone(fixed.matured_at)
        self.assertEqual(self.source.balance, Decimal("600"))
        self.assertEqual(Transaction.objects.count(), 2)

    def test_money_form_pages_and_dashboard_render(self):
        goal = save_goal(user=self.user, name="Visible goal", target=Decimal("25"), key=uuid.uuid4())
        self.client.force_login(self.user)
        paths = [reverse("accounts:open"), reverse("accounts:goal", args=[goal.pk]),
                 reverse("accounts:goal_contribute", args=[goal.pk]), reverse("accounts:fixed_open"),
                 reverse("accounts:list")]
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertContains(self.client.get(reverse("dashboard:home")), "Visible goal")


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS, SAVINGS_ANNUAL_RATE=Decimal("10"))
class InterestTests(TestCase):
    def test_actual365_daily_and_compounded_interest_use_decimal_rounding(self):
        self.assertEqual(simple_interest(Decimal("1000"), Decimal("5"), 365), Decimal("50.00"))
        self.assertEqual(simple_interest(Decimal("365"), Decimal("0.5"), 1), Decimal("0.01"))
        self.assertEqual(compound_interest(Decimal("1000"), Decimal("12"), 12, 12), Decimal("126.83"))
        self.assertEqual(daily_accrual(Decimal("365"), Decimal("10")), Decimal("0.1000000000"))

    def test_daily_accrual_and_monthly_posting_are_idempotent(self):
        user, _ = customer("interest-owner", "0.00")
        start = datetime(2027, 1, 30, 10, tzinfo=utc.utc)
        with patch("accounts.interest.timezone.now", return_value=start):
            savings = open_account(user=user, kind=AT.SAVINGS, name="Interest", key=uuid.uuid4())
            submit(user, savings, kind=Types.DEPOSIT, amount=Decimal("365"))
        now = datetime(2027, 2, 1, 10, tzinfo=utc.utc)
        end = now.date() - timedelta(days=1)
        output = StringIO()
        with patch("accounts.interest.timezone.now", return_value=now):
            call_command("process_interest", stdout=output)
            self.assertEqual(process_savings_interest(savings.pk, end), 0)
        self.assertIn("Accrued 2", output.getvalue())
        self.assertEqual(DailyAccrual.objects.count(), 2)
        self.assertEqual(InterestPosting.objects.get().amount, Decimal("0.20"))
        self.assertEqual(Transaction.objects.filter(transaction_type=Types.INTEREST).count(), 1)
        savings.refresh_from_db()
        self.assertEqual(savings.balance, Decimal("365.20"))

    def test_closure_blocks_when_savings_interest_is_earned_but_unposted(self):
        user, _ = customer("unposted-interest", "0.00")
        start = datetime(2027, 1, 10, 10, tzinfo=utc.utc)
        with patch("accounts.interest.timezone.now", return_value=start):
            savings = open_account(user=user, kind=AT.SAVINGS, name="Savings", key=uuid.uuid4())
            submit(user, savings, kind=Types.DEPOSIT, amount=Decimal("365"))
        with patch("accounts.interest.timezone.now", return_value=start + timedelta(days=1)):
            submit(user, savings, amount=Decimal("365"))
            with self.assertRaisesMessage(TransactionError, "interest awaiting posting"):
                close_account(user=user, pk=savings.pk, pin=PIN, address=None)
