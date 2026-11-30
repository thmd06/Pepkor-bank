"""Authorization, ledger, rollback and concurrency regressions."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone as utc
from decimal import Decimal
from itertools import count
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import BankAccount
from accounts.services import create_account
from loans.models import Loan, LoanRepayment
from loans.services import LoanError, apply_for_loan, approve_and_disburse
from notifications.models import Notification
from users.factors import change_transaction_pin, verify_transaction_pin
from users.models import SecurityEvent, User
from users.security import SecurityError

from .models import FinancialOperation, Transaction
from .services import MAX_BALANCE, TransactionError, Types, execute

FAST_PASSWORDS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
PASSWORD = "Example!Banking-Only-Test"
PIN = "872639"
PHONE_FIXTURES = count(1000)


def verified_phone():
    return {"phone_number": f"+2782123{next(PHONE_FIXTURES):04}", "phone_verified_at": timezone.now()}


def customer(name, balance):
    user = User.objects.create_user(username=name, email=f"{name}@example.test", password=PASSWORD,
                                    email_verified_at=timezone.now(), **verified_phone())
    change_transaction_pin(user=user, password=PASSWORD, pin=PIN, factor="", address=None)
    user.refresh_from_db()
    account = create_account(user=user)
    BankAccount.objects.filter(pk=account.pk).update(balance=Decimal(balance))
    account.refresh_from_db()
    return user, account


def submit(actor, account, *, key=None, kind=Types.WITHDRAWAL, amount=Decimal("20"), **details):
    return execute(
        actor=actor, account_id=account.pk, key=key or uuid.uuid4(), kind=kind, amount=amount,
        pin=details.pop("pin", PIN), address="192.0.2.10", **details,
    )


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class TransactionSafetyTests(TestCase):
    def setUp(self):
        self.user, self.account = customer("sender", "100.00")
        self.receiver, self.recipient = customer("receiver", "5.00")

    def balance(self, account=None):
        account = account or self.account
        account.refresh_from_db()
        return account.balance

    def test_false_owner_and_unverified_user_cannot_post(self):
        with self.assertRaisesMessage(TransactionError, "source account is unavailable"):
            submit(self.receiver, self.account, kind=Types.DEPOSIT)
        self.user.email_verified_at = None
        with self.assertRaisesMessage(TransactionError, "verified email"):
            submit(self.user, self.account, kind=Types.DEPOSIT)
        self.assertEqual(self.balance(), Decimal("100.00"))
        self.assertFalse(FinancialOperation.objects.exists())

    def test_stale_source_or_recipient_status_is_checked_inside_service(self):
        BankAccount.objects.filter(pk=self.recipient.pk).update(status=BankAccount.AccountStatus.SUSPENDED)
        with self.assertRaisesMessage(TransactionError, "recipient account is unavailable"):
            submit(self.user, self.account, kind=Types.TRANSFER, recipient=self.recipient.account_number)
        BankAccount.objects.filter(pk=self.account.pk).update(status=BankAccount.AccountStatus.CLOSED)
        with self.assertRaisesMessage(TransactionError, "source account is unavailable"):
            submit(self.user, self.account, kind=Types.DEPOSIT)
        self.assertEqual(self.balance(), Decimal("100.00"))

    def test_transfer_only_posts_to_supported_currency_accounts(self):
        BankAccount.objects.filter(pk=self.recipient.pk).update(currency="USD")
        with self.assertRaisesMessage(TransactionError, "recipient account is unavailable"):
            submit(self.user, self.account, kind=Types.TRANSFER, recipient=self.recipient.account_number)
        self.assertEqual(self.balance(), Decimal("100.00"))
        self.assertEqual(self.balance(self.recipient), Decimal("5.00"))
        self.assertFalse(Transaction.objects.exists())

    def test_wrong_pin_persists_failures_and_throttles_correct_pin(self):
        for _ in range(5):
            with self.assertRaisesMessage(TransactionError, "PIN is incorrect"):
                submit(self.user, self.account, pin="113456")
        with self.assertRaisesMessage(TransactionError, "Too many attempts"):
            submit(self.user, self.account)
        self.assertEqual(SecurityEvent.objects.filter(event="transaction_pin_failed", user=self.user).count(), 5)
        self.assertEqual(self.balance(), Decimal("100.00"))

    def test_pin_change_invalidates_prior_authorization(self):
        change_transaction_pin(user=self.user, password=PASSWORD, pin="426819", factor="", address=None)
        with self.assertRaisesMessage(TransactionError, "account security changed"):
            submit(self.user, self.account)
        self.user.refresh_from_db()
        with self.assertRaises(SecurityError):
            verify_transaction_pin(user=self.user, pin=PIN, address=None)
        self.assertEqual(submit(self.user, self.account, pin="426819").balance_after, Decimal("80"))

    def test_no_pin_means_no_money_movement(self):
        self.user.transaction_pin_hash = ""
        self.user.save(update_fields=["transaction_pin_hash"])
        with self.assertRaisesMessage(TransactionError, "Set a transaction PIN"):
            submit(self.user, self.account)
        self.assertEqual(self.balance(), Decimal("100.00"))

    def test_invalid_and_unrepresentable_amounts_are_rejected(self):
        for amount in (Decimal("NaN"), Decimal("Infinity"), Decimal("0"), Decimal("-1"),
                       Decimal("1.001"), MAX_BALANCE + 1, 1.5):
            with self.subTest(amount=amount), self.assertRaises(TransactionError):
                submit(self.user, self.account, kind=Types.DEPOSIT, amount=amount)
        with self.assertRaisesMessage(TransactionError, "outside the supported range"):
            submit(self.user, self.account, kind=Types.DEPOSIT, amount=MAX_BALANCE)
        self.assertEqual(self.balance(), Decimal("100.00"))

    def test_insufficient_funds_and_self_transfer_do_not_change_balances(self):
        with self.assertRaisesMessage(TransactionError, "Insufficient funds"):
            submit(self.user, self.account, amount=Decimal("101.00"))
        with self.assertRaisesMessage(TransactionError, "same account"):
            submit(self.user, self.account, kind=Types.TRANSFER, recipient=self.account.account_number)
        self.assertEqual(self.balance(), Decimal("100.00"))
        self.assertFalse(Transaction.objects.exists())

    def test_transfer_records_both_legs_and_replays_without_side_effects(self):
        key = uuid.uuid4()
        options = {"key": key, "kind": Types.TRANSFER, "recipient": self.recipient.account_number}
        with self.captureOnCommitCallbacks(execute=True):
            original = submit(self.user, self.account, **options)
            retry = submit(self.user, self.account, amount=Decimal("20.00"), **options)
        self.assertEqual(original.pk, retry.pk)
        self.assertEqual(self.balance(), Decimal("80.00"))
        self.assertEqual(self.balance(self.recipient), Decimal("25.00"))
        operation = FinancialOperation.objects.get(actor=self.user, idempotency_key=key)
        self.assertEqual(operation.entry.balance_before, Decimal("100.00"))
        self.assertEqual(operation.entry.balance_after, Decimal("80.00"))
        self.assertEqual(operation.counter_entry.balance_before, Decimal("5.00"))
        self.assertEqual(operation.counter_entry.balance_after, Decimal("25.00"))
        self.assertEqual(operation.counter_entry.account_id, self.recipient.pk)
        self.assertEqual(Transaction.objects.count(), 2)
        self.assertEqual(Notification.objects.count(), 2)
        for fields in ({"amount": Decimal("21")}, {"description": "Changed"},
                       {"recipient": self.account.account_number}):
            with self.assertRaisesMessage(TransactionError, "different transaction details"):
                submit(self.user, self.account, **(options | fields))

    def test_two_users_can_use_the_same_key_for_their_own_transactions(self):
        key = uuid.uuid4()
        submit(self.user, self.account, key=key, kind=Types.DEPOSIT)
        submit(self.receiver, self.recipient, key=key, kind=Types.DEPOSIT)
        self.assertEqual(FinancialOperation.objects.filter(idempotency_key=key).count(), 2)

    def test_same_key_cannot_be_used_for_a_different_operation(self):
        key = uuid.uuid4()
        original = submit(self.user, self.account, key=key, kind=Types.DEPOSIT)
        with self.assertRaisesMessage(TransactionError, "different transaction details"):
            submit(self.user, self.account, key=key)
        self.assertEqual(self.balance(), original.balance_after)

    def test_late_failure_rolls_back_both_balances_entries_operation_and_callbacks(self):
        key = uuid.uuid4()
        options = {"key": key, "kind": Types.TRANSFER, "recipient": self.recipient.account_number}
        with self.captureOnCommitCallbacks(execute=True):
            with patch("transactions.services.FinancialOperation.objects.create", side_effect=IntegrityError):
                with self.assertRaises(IntegrityError):
                    submit(self.user, self.account, **options)
        self.assertEqual(self.balance(), Decimal("100.00"))
        self.assertEqual(self.balance(self.recipient), Decimal("5.00"))
        self.assertFalse(Transaction.objects.exists())
        self.assertFalse(Notification.objects.exists())
        self.assertFalse(FinancialOperation.objects.exists())
        self.assertIsNotNone(submit(self.user, self.account, **options).pk)

    def test_notification_failure_cannot_turn_committed_money_movement_into_a_retry(self):
        key = uuid.uuid4()
        with patch("notifications.services.notify_transaction", side_effect=RuntimeError("test fixture")):
            with self.assertLogs("django.test", level="ERROR"):
                with self.captureOnCommitCallbacks(execute=True):
                    entry = submit(self.user, self.account, key=key)
        self.assertEqual(self.balance(), Decimal("80.00"))
        self.assertEqual(submit(self.user, self.account, key=key).pk, entry.pk)
        self.assertEqual(FinancialOperation.objects.count(), 1)

    def test_daily_limit_resets_at_local_midnight_and_counts_withdrawals_and_transfers(self):
        BankAccount.objects.filter(pk=self.account.pk).update(daily_transfer_limit=Decimal("50.00"))
        with patch("transactions.services.timezone.now", return_value=datetime(2026, 1, 3, 21, 55, tzinfo=utc.utc)):
            submit(self.user, self.account, amount=Decimal("45"))
        now = datetime(2026, 1, 3, 22, 5, tzinfo=utc.utc)
        with patch("transactions.services.timezone.now", return_value=now):
            submit(self.user, self.account, amount=Decimal("30"), kind=Types.TRANSFER,
                   recipient=self.recipient.account_number)
            with self.assertRaisesMessage(TransactionError, "Daily transfer limit exceeded"):
                submit(self.user, self.account, amount=Decimal("21"))

    def test_database_guards_balance_amount_and_ledger_deletion(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            BankAccount.objects.filter(pk=self.account.pk).update(balance=Decimal("-0.01"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Transaction.objects.create(account=self.account, amount=0, balance_after=100,
                                       transaction_type=Types.DEPOSIT)
        entry = submit(self.user, self.account)
        with self.assertRaises(ProtectedError):
            entry.delete()
        with self.assertRaises(ProtectedError):
            self.account.delete()

    def test_account_number_collision_retries_insert_and_preserves_existing_account(self):
        with patch("accounts.services._generate_account_number",
                   side_effect=[self.account.account_number, "009999999999"]):
            new_account = create_account(user=self.user)
        self.assertEqual(new_account.account_number, "009999999999")
        self.assertEqual(self.balance(), Decimal("100.00"))
        self.assertNotEqual(new_account.pk, self.account.pk)


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class TransactionBrowserTests(TestCase):
    def setUp(self):
        self.user, self.account = customer("web", "100.00")
        self.other, self.recipient = customer("other", "10.00")
        self.client.force_login(self.user)

    def initial(self, client, name):
        response = client.get(reverse(f"transactions:{name}"))
        self.assertEqual(response.status_code, 200)
        return response.context["form"].initial["request_token"]

    def test_form_retry_uses_same_key_and_changed_amount_is_rejected(self):
        url = reverse("transactions:deposit")
        data = {"amount": "20.00", "pin": PIN, "request_token": self.initial(self.client, "deposit")}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        rejected = self.client.post(url, data | {"amount": "21.00"})
        self.assertContains(rejected, "different transaction details")
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("120"))
        self.assertEqual(Transaction.objects.count(), 1)

    def test_form_token_is_bound_to_actor_and_operation(self):
        other_client = Client()
        other_client.force_login(self.other)
        token = self.initial(other_client, "deposit")
        url = reverse("transactions:deposit")
        self.assertEqual(self.client.post(url, {"request_token": token, "pin": PIN, "amount": "20"}).status_code, 302)
        token = self.initial(self.client, "withdraw")
        self.assertEqual(self.client.post(url, {"request_token": token, "pin": PIN, "amount": "20"}).status_code, 302)
        self.assertFalse(Transaction.objects.exists())

    def test_form_requires_csrf_and_pin(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        data = {"request_token": self.initial(client, "withdraw"), "amount": "20"}
        url = reverse("transactions:withdraw")
        self.assertEqual(client.post(url, data | {"pin": PIN}).status_code, 403)
        csrf = client.cookies["csrftoken"].value
        self.assertContains(client.post(url, data, HTTP_X_CSRFTOKEN=csrf), "This field is required")
        self.assertFalse(Transaction.objects.exists())

    def test_history_and_dashboard_are_owner_scoped(self):
        submit(self.other, self.recipient, kind=Types.DEPOSIT, description="Private other entry")
        self.assertNotContains(self.client.get(reverse("transactions:history")), "Private other entry")
        dashboard = self.client.get(reverse("dashboard:home"))
        self.assertNotContains(dashboard, "Private other entry")
        self.assertIn("no-store", dashboard.headers["Cache-Control"])

    def test_financial_audit_requires_permission_and_cannot_be_edited(self):
        entry = submit(self.user, self.account)
        staff = User.objects.create_user(username="audit-staff", email="audit-staff@example.test",
                                         is_staff=True, email_verified_at=timezone.now(), **verified_phone())
        self.client.force_login(staff)
        url = reverse("admin:transactions_financialoperation_changelist")
        self.assertEqual(self.client.get(url).status_code, 403)
        staff.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="transactions", codename__in=["view_financialoperation", "change_transaction"],
        ))
        self.assertContains(self.client.get(url), str(entry.reference_number))
        change = reverse("admin:transactions_transaction_change", args=[entry.pk])
        self.assertEqual(self.client.post(change, {"amount": "9000.00"}).status_code, 403)
        entry.refresh_from_db()
        self.assertEqual(entry.amount, Decimal("20.00"))


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class ExistingLoanSafetyTests(TestCase):
    def setUp(self):
        self.owner, self.account = customer("borrower", "100.00")
        self.staff = User.objects.create_user(username="staff", email="staff@example.test",
                                              is_staff=True, email_verified_at=timezone.now(), **verified_phone())
        self.loan = apply_for_loan(user=self.owner, account=self.account, loan_type=Loan.LoanType.PERSONAL,
                                   principal_amount=Decimal("600"), term_months=6)

    def grant_approval(self):
        group = Group.objects.create(name="Loan approval")
        group.permissions.add(*Permission.objects.filter(content_type__app_label="loans",
                                                         codename__in=["disburse_loan", "view_loan"]))
        self.staff.groups.add(group)

    def test_loan_disbursement_requires_role_and_is_audited_once(self):
        for actor in (self.owner, self.staff):
            with self.assertRaisesMessage(LoanError, "Staff authorization"):
                approve_and_disburse(loan=self.loan, actor=actor)
        self.grant_approval()
        self.client.force_login(self.staff)
        url = reverse("admin:loans_loan_changelist")
        self.assertContains(self.client.get(url), "action_approve")
        response = self.client.post(url, {"action": "action_approve", "_selected_action": str(self.loan.pk)})
        self.assertEqual(response.status_code, 302)
        with self.assertRaises(LoanError):
            approve_and_disburse(loan=self.loan, actor=self.staff)
        self.loan.refresh_from_db()
        self.account.refresh_from_db()
        self.assertEqual(self.loan.status, Loan.LoanStatus.ACTIVE)
        self.assertEqual(self.account.balance, Decimal("700.00"))
        self.assertEqual(LoanRepayment.objects.filter(loan=self.loan).count(), 6)
        journal = FinancialOperation.objects.get(related_loan=self.loan)
        self.assertEqual(journal.actor_id, self.staff.pk)
        self.assertEqual(journal.entry.related_loan_id, self.loan.pk)

    def test_loan_schedule_failure_rolls_back_disbursement_and_status(self):
        self.grant_approval()
        with patch("loans.services._generate_repayment_schedule", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                approve_and_disburse(loan=self.loan, actor=self.staff)
        self.loan.refresh_from_db()
        self.account.refresh_from_db()
        self.assertEqual(self.loan.status, Loan.LoanStatus.APPLIED)
        self.assertEqual(self.account.balance, Decimal("100.00"))
        self.assertFalse(Transaction.objects.exists())
        self.assertFalse(FinancialOperation.objects.exists())


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class ConcurrentTransactionTests(TransactionTestCase):
    def setUp(self):
        self.sender, self.account = customer("race-sender", "100.00")
        self.receiver, self.other = customer("race-receiver", "100.00")

    def race(self, first, second):
        barrier = Barrier(2)

        def worker(call):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return call()
            except TransactionError as exc:
                return str(exc)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(worker, call) for call in (first, second)]
            return [future.result(timeout=45) for future in results]

    def test_concurrent_withdrawals_cannot_overspend(self):
        def withdraw():
            return submit(self.sender, self.account, amount=Decimal("80"))

        results = self.race(withdraw, withdraw)
        self.assertEqual(sum(isinstance(result, Transaction) for result in results), 1)
        self.assertTrue(any("Insufficient funds" in result for result in results if isinstance(result, str)))
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("20.00"))
        self.assertEqual(FinancialOperation.objects.count(), 1)

    def test_concurrent_same_key_is_posted_once(self):
        key = uuid.uuid4()

        def deposit():
            return submit(self.sender, self.account, key=key, kind=Types.DEPOSIT)

        first, second = self.race(deposit, deposit)
        self.assertIsInstance(first, Transaction, first)
        self.assertIsInstance(second, Transaction, second)
        self.assertEqual(first.pk, second.pk)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("120.00"))
        self.assertEqual(FinancialOperation.objects.count(), 1)

    def test_opposite_transfers_conserve_total_funds(self):
        forward, reverse_transfer = self.race(
            lambda: submit(self.sender, self.account, kind=Types.TRANSFER, amount=Decimal("15"),
                           recipient=self.other.account_number),
            lambda: submit(self.receiver, self.other, kind=Types.TRANSFER, amount=Decimal("27"),
                           recipient=self.account.account_number),
        )
        self.assertIsInstance(forward, Transaction, forward)
        self.assertIsInstance(reverse_transfer, Transaction, reverse_transfer)
        self.account.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("112.00"))
        self.assertEqual(self.other.balance, Decimal("88.00"))
        self.assertEqual(Transaction.objects.count(), 4)
