"""Permissions, mandate processing and concurrent scheduler regressions."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.db import connection, IntegrityError
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from transactions.models import FinancialOperation, Transaction
from transactions.services import TransactionError
from transactions.tests import FAST_PASSWORDS, PIN, customer

from .models import Beneficiary, PaymentExecution, PaymentMandate
from .services import (
    authorize_payment, execute_due_payment, manage_payment, pay_beneficiary, process_due_payments,
    remove_beneficiary, save_beneficiary,
)

FREQ = PaymentMandate.Frequency
STATUS = PaymentMandate.Status
ZA = ZoneInfo("Africa/Johannesburg")


class BankingFixtures:
    def setUp(self):
        self.user, self.source = customer("payment-owner", "500.00")
        self.recipient, self.target = customer("payment-recipient", "0.00")
        self.beneficiary = save_beneficiary(user=self.user, name="Rent Office",
                                           account_number=self.target.account_number, reference="Unit 42", favourite=True)

    def authorize(self, *, frequency=FREQ.ONCE, date=None, key=None, amount="30.00", **terms):
        return authorize_payment(
            user=self.user, beneficiary_id=self.beneficiary.pk, source_id=self.source.pk, pin=PIN,
            address=None, key=key or uuid.uuid4(), data={
                "amount": Decimal(amount), "reference": "Rental", "next_run_at": date or timezone.now()+timedelta(minutes=5),
                "frequency": frequency, **terms,
            },
        )


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class BankingServicesTests(BankingFixtures, TestCase):
    def test_beneficiary_duplicate_and_ownership_checks(self):
        with self.assertRaisesMessage(TransactionError, "already saved"):
            save_beneficiary(user=self.user, name="Duplicate", account_number=self.target.account_number)
        with self.assertRaises(TransactionError):
            save_beneficiary(user=self.recipient, pk=self.beneficiary.pk, name="Unauthorized")
        with self.assertRaises(TransactionError):
            remove_beneficiary(self.recipient, self.beneficiary.pk)
        updated = save_beneficiary(user=self.user, pk=self.beneficiary.pk, name="Rent 2027",
                                   reference="Unit 43", favourite=True)
        self.assertEqual(updated.account_id, self.target.pk)
        self.assertTrue(updated.favourite)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("banking:beneficiaries"), {"q": "Unit 43"}), "Rent 2027")

    def test_owner_only_beneficiary_and_payment_endpoints(self):
        mandate = self.authorize()
        self.client.force_login(self.recipient)
        for route, pk in [("beneficiary", self.beneficiary.pk), ("beneficiary_pay", self.beneficiary.pk),
                          ("payment", mandate.pk), ("payment_edit", mandate.pk)]:
            self.assertEqual(self.client.get(reverse(f"banking:{route}", args=[pk])).status_code, 404)
        result = self.client.post(reverse("banking:payment_action", args=[mandate.pk]), {"action": "cancel"})
        self.assertEqual(result.status_code, 404)
        self.assertEqual(PaymentMandate.objects.get(pk=mandate.pk).status, STATUS.PENDING)

    def test_immediate_payment_requires_pin_and_reuses_ledger_reference(self):
        key = uuid.uuid4()
        arguments = dict(user=self.user, beneficiary_id=self.beneficiary.pk, source_id=self.source.pk,
                         amount=Decimal("12.34"), reference="", key=key, address=None)
        with self.assertRaisesMessage(TransactionError, "PIN is incorrect"):
            pay_beneficiary(**arguments, pin="999999")
        first = pay_beneficiary(**arguments, pin=PIN)
        duplicate = pay_beneficiary(**arguments, pin=PIN)
        self.assertEqual(first.pk, duplicate.pk)
        self.assertEqual(first.description, "Unit 42")
        self.target.refresh_from_db()
        self.assertEqual(self.target.balance, Decimal("12.34"))

    def test_removal_cancels_mandates_and_keeps_historical_beneficiary(self):
        payment = self.authorize()
        remove_beneficiary(self.user, self.beneficiary.pk)
        self.assertEqual(PaymentMandate.objects.get(pk=payment.pk).status, STATUS.CANCELLED)
        self.assertIsNone(execute_due_payment(payment.pk, payment.next_run_at))
        self.assertEqual(Beneficiary.objects.count(), 1)
        restored = save_beneficiary(user=self.user, name="Restored", account_number=self.target.account_number)
        self.assertEqual(restored.pk, self.beneficiary.pk)

    def test_one_time_schedule_is_idempotent_at_creation_and_execution(self):
        key = uuid.uuid4()
        when = timezone.now() + timedelta(minutes=10)
        first = self.authorize(date=when, key=key)
        self.assertEqual(self.authorize(date=when, key=key).pk, first.pk)
        with self.assertRaisesMessage(TransactionError, "different payment"):
            self.authorize(date=when, key=key, amount="45.00")
        self.assertEqual(process_due_payments(now=when-timedelta(seconds=1)), (0, 0))
        self.assertEqual(process_due_payments(now=when), (1, 0))
        self.assertEqual(process_due_payments(now=when), (0, 0))
        first.refresh_from_db()
        execution = first.executions.get()
        self.assertEqual(first.status, STATUS.COMPLETED)
        self.assertEqual(execution.scheduled_for, when)
        self.assertTrue(execution.entry)
        self.assertEqual(FinancialOperation.objects.count(), 1)
        self.assertNotIn("pin", first.__dict__)

    def test_scheduled_command_records_insufficient_funds_without_ledger_changes(self):
        mandate = self.authorize(amount="501.00")
        output = StringIO()
        with patch("banking.services.timezone.now", return_value=mandate.next_run_at):
            call_command("process_due_payments", stdout=output)
        self.assertIn("Recorded 1 failures", output.getvalue())
        mandate.refresh_from_db()
        self.assertEqual(mandate.status, STATUS.FAILED)
        self.assertIn("Insufficient funds", mandate.executions.get().failure_reason)
        self.assertFalse(Transaction.objects.exists())
        self.source.refresh_from_db()
        self.assertEqual(self.source.balance, Decimal("500.00"))

    def test_recurring_schedule_keeps_month_end_anchor_and_honors_maximum(self):
        now = datetime(2027, 1, 30, 9, tzinfo=ZA)
        january = datetime(2027, 1, 31, 9, tzinfo=ZA)
        with patch("banking.services.timezone.now", return_value=now):
            mandate = self.authorize(date=january, frequency=FREQ.MONTHLY, max_executions=3)
        for current, expected in ((january, datetime(2027, 2, 28, 9, tzinfo=ZA)),
                                  (datetime(2027, 2, 28, 9, tzinfo=ZA), datetime(2027, 3, 31, 9, tzinfo=ZA))):
            execute_due_payment(mandate.pk, current)
            mandate.refresh_from_db()
            self.assertEqual(mandate.next_run_at, expected)
        execute_due_payment(mandate.pk, mandate.next_run_at)
        mandate.refresh_from_db()
        self.assertEqual(mandate.status, STATUS.COMPLETED)
        self.assertEqual(mandate.executions.count(), 3)

    def test_daily_weekly_and_custom_recurrence_respects_local_interval(self):
        for frequency, days in [(FREQ.DAILY, 1), (FREQ.WEEKLY, 7), (FREQ.CUSTOM, 12)]:
            with self.subTest(frequency=frequency):
                mandate = self.authorize(frequency=frequency, interval_days=days)
                original = mandate.next_run_at
                execute_due_payment(mandate.pk, original)
                mandate.refresh_from_db()
                self.assertEqual(mandate.next_run_at - original, timedelta(days=days))

    def test_pause_resume_and_material_change_require_fresh_pin(self):
        mandate = self.authorize(frequency=FREQ.WEEKLY)
        manage_payment(user=self.user, pk=mandate.pk, action="pause", address=None)
        self.assertIsNone(execute_due_payment(mandate.pk, mandate.next_run_at))
        with self.assertRaises(TransactionError):
            manage_payment(user=self.user, pk=mandate.pk, action="resume", pin="000000", address=None)
        args = dict(user=self.user, beneficiary_id=self.beneficiary.pk, source_id=self.source.pk, address=None,
                    key=uuid.uuid4(), mandate_id=mandate.pk, data={
                        "next_run_at": timezone.now()+timedelta(days=2), "frequency": FREQ.WEEKLY,
                        "amount": Decimal("21"), "reference": "New terms",
                    })
        with self.assertRaises(TransactionError):
            authorize_payment(**args, pin="000000")
        edited = authorize_payment(**args, pin=PIN)
        self.assertEqual(edited.amount, Decimal("21"))
        manage_payment(user=self.user, pk=mandate.pk, action="resume", pin=PIN, address=None)
        self.assertEqual(PaymentMandate.objects.get(pk=mandate.pk).status, STATUS.PENDING)

    def test_recurring_payment_records_inactive_target_failure_and_pauses(self):
        mandate = self.authorize(frequency=FREQ.DAILY)
        self.target.status = self.target.AccountStatus.SUSPENDED
        self.target.save(update_fields=["status"])
        failed = execute_due_payment(mandate.pk, mandate.next_run_at)
        self.assertIn("recipient account is unavailable", failed.failure_reason)
        self.assertEqual(PaymentMandate.objects.get(pk=mandate.pk).status, STATUS.PAUSED)
        self.assertFalse(Transaction.objects.exists())

    def test_mandate_period_deadline_prevents_late_attempt(self):
        planned = timezone.now() + timedelta(days=1)
        mandate = self.authorize(frequency=FREQ.DAILY, date=planned, ends_on=timezone.localtime(planned).date())
        self.assertIsNone(execute_due_payment(mandate.pk, planned + timedelta(days=1)))
        self.assertFalse(FinancialOperation.objects.exists())

    def test_recording_execution_failure_rolls_back_original_posting(self):
        mandate = self.authorize()
        with patch("banking.services.PaymentExecution.objects.create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                execute_due_payment(mandate.pk, mandate.next_run_at)
        self.source.refresh_from_db()
        self.target.refresh_from_db()
        self.assertEqual(self.source.balance, Decimal("500"))
        self.assertEqual(self.target.balance, Decimal("0"))
        self.assertFalse(FinancialOperation.objects.exists())
        self.assertIsNotNone(execute_due_payment(mandate.pk, mandate.next_run_at).entry)


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class ConcurrentSchedulerTests(BankingFixtures, TransactionTestCase):
    def test_two_workers_post_a_due_slot_only_once(self):
        mandate = self.authorize()
        barrier = Barrier(2)

        def worker():
            try:
                barrier.wait(timeout=10)
                return execute_due_payment(mandate.pk, mandate.next_run_at)
            finally:
                connection.close()

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            results = [future.result(timeout=40) for future in futures]
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(PaymentExecution.objects.count(), 1)
        self.assertEqual(FinancialOperation.objects.count(), 1)
