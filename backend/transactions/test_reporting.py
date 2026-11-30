"""Reporting filters, owner permissions and legacy PDF balances."""
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from banking.services import pay_beneficiary, save_beneficiary

from .documents import receipt, statement
from .history import set_label
from .models import Category, Transaction, TransactionLabel
from .services import Types
from .tests import FAST_PASSWORDS, PIN, customer, submit


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class ReportingTests(TestCase):
    def setUp(self):
        self.owner, self.account = customer("report-owner", "500.00")
        self.other, self.recipient = customer("report-recipient", "0.00")
        self.beneficiary = save_beneficiary(user=self.owner, name="Local Market",
                                           account_number=self.recipient.account_number)
        self.entry = pay_beneficiary(user=self.owner, beneficiary_id=self.beneficiary.pk,
                                     source_id=self.account.pk, amount=Decimal("31.31"),
                                     reference="Report reference", key=uuid.uuid4(), pin=PIN, address=None)
        self.client.force_login(self.owner)

    def test_search_reference_beneficiary_and_transaction_filters(self):
        submit(self.owner, self.account, kind=Types.DEPOSIT, amount=Decimal("12"), description="Other transaction")
        url = reverse("transactions:history")
        for query in (str(self.entry.reference_number), "Local Market", "Report reference"):
            response = self.client.get(url, {"query": query})
            self.assertContains(response, "Report reference")
            self.assertNotContains(response, "Other transaction")
        response = self.client.get(url, {"kind": "PAYMENT", "status": "COMPLETED", "min_amount": "20",
                                         "max_amount": "40", "account": self.account.pk,
                                         "start": timezone.localdate().isoformat(),
                                         "end": timezone.localdate().isoformat()})
        self.assertEqual(list(response.context["page"]), [self.entry])
        self.assertContains(response, "Debit")
        self.assertEqual(len(self.client.get(url, {"account": self.recipient.pk}).context["page"]), 0)

    def test_history_is_paginated_and_stably_sorted(self):
        for index in range(1, 23):
            submit(self.owner, self.account, kind=Types.DEPOSIT, amount=Decimal(index))
        response = self.client.get(reverse("transactions:history"), {"sort": "low", "page": 2})
        self.assertEqual(response.context["page"].number, 2)
        self.assertEqual([item.amount for item in response.context["page"]],
                         [Decimal("21"), Decimal("22"), Decimal("31.31")])
        self.assertContains(response, "sort=low&amp;page=1")

    def test_categories_are_owner_scoped_and_leave_ledger_intact(self):
        url = reverse("transactions:category", args=[self.entry.reference_number])
        self.assertEqual(self.client.post(url, {"selection": "Groceries"}).status_code, 302)
        self.assertEqual(TransactionLabel.objects.get(entry=self.entry).built_in, "Groceries")
        self.assertEqual(self.client.post(url, {"new_name": "Weekend Market"}).status_code, 302)
        custom = Category.objects.get(user=self.owner)
        self.assertEqual(TransactionLabel.objects.get(entry=self.entry).category, custom)
        with self.assertRaises(ValueError):
            set_label(self.other, self.entry, "Shopping", "")
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.amount, Decimal("31.31"))
        self.assertEqual(self.entry.description, "Report reference")
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, {"selection": "Transport"}).status_code, 404)

    def test_signed_in_owner_can_download_statement_and_receipt(self):
        day = timezone.localdate()
        for fields in ({"month": day.strftime("%Y-%m")}, {"start": day, "end": day}):
            response = self.client.get(reverse("transactions:statement"),
                                       {"account": self.account.pk, "download": 1, **fields})
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
            response.close()
        response = self.client.get(reverse("transactions:receipt", args=[self.entry.reference_number]))
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response.close()

    def test_receipt_and_statement_data_are_private(self):
        date = timezone.localdate()
        self.client.force_login(self.other)
        response = self.client.get(reverse("transactions:receipt", args=[self.entry.reference_number]))
        self.assertEqual(response.status_code, 404)
        response = self.client.get(reverse("transactions:statement"),
                                   {"download": 1, "account": self.account.pk, "start": date, "end": date})
        self.assertNotIn("application/pdf", response["Content-Type"])

    def test_legacy_missing_opening_snapshot_is_not_invented(self):
        legacy_user, account = customer("legacy-report", "50.00")
        Tx = Transaction.TransactionStatus
        entry = Transaction.objects.create(account=account, transaction_type=Types.DEPOSIT, amount=Decimal("10"),
                                           status=Tx.COMPLETED, balance_before=None, balance_after=Decimal("50"))
        opened = timezone.now() - timedelta(days=2)
        type(account).objects.filter(pk=account.pk).update(opened_at=opened)
        account.refresh_from_db()
        day = timezone.localtime(entry.created_at).date()
        with patch("transactions.documents._render") as render:
            statement(account, day, day)
        details = dict(render.call_args.args[1])
        self.assertEqual(details["Opening balance"], "Unavailable")
        self.assertEqual(details["Closing balance"], "R 50.00")
        self.assertEqual(render.call_args.args[2][0][-1], "R 50.00")
        self.assertEqual(account.user_id, legacy_user.pk)

    def test_receipt_masks_accounts_but_keeps_amount_and_reference(self):
        with patch("transactions.documents._render") as render:
            receipt(self.entry)
        details = dict(render.call_args.args[1])
        self.assertNotIn(self.account.account_number, details["Sender"])
        self.assertNotIn(self.recipient.account_number, details["Recipient"])
        self.assertTrue(details["Sender"].endswith(self.account.account_number[-4:]))
        self.assertEqual(details["Amount"], "R 31.31")
        self.assertEqual(details["Transaction reference"], self.entry.reference_number)
