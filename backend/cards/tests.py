"""Card lifecycle, web authorization, ledger and concurrency regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as utc
from decimal import Decimal
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import IntegrityError, connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import BankAccount
from transactions.models import FinancialOperation, Transaction
from transactions.services import TransactionError, Types
from transactions.tests import FAST_PASSWORDS, PIN, customer

from . import authorization, services
from .models import Card, CardEvent, CardPayment, CardRefund

ST, FORM = Card.CardStatus, Card.FormFactor
CHANNEL, DECLINE = CardPayment.Channel, CardPayment.Decline
CAPTURED = CardPayment.Status.CAPTURED


class CardFixtures:
    balance = "1000.00"

    def setUp(self):
        self.user, self.account = customer("card-owner", self.balance)
        self.other, self.other_account = customer("other-card-holder", "500.00")

    def issue(self, form=FORM.VIRTUAL, **overrides):
        data = dict(user=self.user, account_id=self.account.pk, form_factor=form, nickname="Everyday",
                    delivery_zone=Card.DeliveryZone.HOME, key=uuid4(), pin=PIN, address=None)
        return services.issue_card(**(data | overrides))

    def staff(self, *permissions, label="card-staff"):
        user, _ = customer(label, "0.00")
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        user.user_permissions.add(*Permission.objects.filter(content_type__app_label="cards", codename__in=permissions))
        return user

    def physical(self):
        card = self.issue(FORM.PHYSICAL)
        actor = self.staff("advance_delivery")
        for _ in range(3):
            services.staff_action(actor=actor, card_id=card.pk, action="delivery")
        return self.state(card, "activate")

    def pay(self, card, **overrides):
        data = dict(actor=self.user, card_id=card.pk, key=uuid4(), merchant_reference=uuid4(),
                    merchant_code="market", amount=Decimal("20.00"), currency="ZAR", channel=CHANNEL.ONLINE,
                    international=False, pin=PIN, address=None)
        return authorization.authorize_payment(**(data | overrides))

    def state(self, card, action, **overrides):
        return services.change_state(**(dict(user=self.user, card_id=card.pk, action=action, address=None, pin=PIN)
                                         | overrides))

    def configure(self, card, action, **overrides):
        return services.configure_card(**(dict(user=self.user, card_id=card.pk, action=action, address=None,
                                               pin=PIN, data={}) | overrides))

    def set_limits(self, card, **overrides):
        data = {key: getattr(card, key) for key in services.LIMIT_FIELDS}
        return self.configure(card, "limits", data=data | overrides)

    def set_controls(self, card, **overrides):
        data = {key: getattr(card, key) for key in services.CONTROL_FIELDS}
        return self.configure(card, "controls", data=data | {"nickname": card.nickname} | overrides)

    def refund(self, actor, payment, **overrides):
        data = dict(actor=actor, payment_id=payment.pk, key=uuid4(), amount=Decimal("10.00"),
                    reason=CardRefund.Reason.RETURN, address=None)
        return authorization.refund_payment(**(data | overrides))

    def ledger_balance(self):
        self.account.refresh_from_db()
        return self.account.balance


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS, CARD_ENABLE_SIMULATOR=True)
class LifecycleTests(CardFixtures, TestCase):
    def test_virtual_creation_is_immediate_idempotent_and_uses_fictional_identifier(self):
        self.assertFalse(self.user.cards.exists())
        key = uuid4()
        card = self.issue(key=key)
        self.assertEqual(card.status, ST.ACTIVE)
        self.assertIsNotNone(card.activated_at)
        self.assertRegex(card.demo_identifier, r"^PB-DEMO-[0-9A-F]{32}$")
        self.assertNotIn(card.demo_identifier, card.masked_pan)
        self.assertEqual(self.issue(key=key).pk, card.pk)
        with self.assertRaisesMessage(TransactionError, "different card details"):
            self.issue(key=key, nickname="New intent")
        self.assertEqual(CardEvent.objects.filter(card=card, action="virtual_created").count(), 1)

    @override_settings(CARD_MAX_VIRTUAL=1, CARD_MAX_PHYSICAL=1)
    def test_limits_include_pending_and_frozen_cards_and_exclude_expired_cards(self):
        virtual = self.issue()
        self.state(virtual, "freeze")
        with self.assertRaisesMessage(TransactionError, "card limit"):
            self.issue()
        self.issue(FORM.PHYSICAL)
        with self.assertRaisesMessage(TransactionError, "card limit"):
            self.issue(FORM.PHYSICAL)
        Card.objects.filter(pk=virtual.pk).update(expiry_year=timezone.localdate().year-1)
        self.assertNotEqual(self.issue().pk, virtual.pk)

    def test_cross_user_account_invalid_pin_and_unverified_user_cannot_create(self):
        with self.assertRaisesMessage(TransactionError, "eligible"):
            self.issue(account_id=self.other_account.pk)
        with self.assertRaises(TransactionError):
            self.issue(pin="000000")
        self.user.phone_verified_at = None
        self.user.save(update_fields=["phone_verified_at"])
        with self.assertRaises(TransactionError):
            self.issue()
        self.assertFalse(Card.objects.exists())

    def test_delivery_sequence_role_permissions_and_activation(self):
        card = self.issue(FORM.PHYSICAL)
        self.assertEqual(card.status, ST.REQUESTED)
        with self.assertRaises(TransactionError):
            self.state(card, "activate")
        ordinary_staff = self.staff(label="ordinary-staff")
        with self.assertRaises(TransactionError):
            services.staff_action(actor=ordinary_staff, card_id=card.pk, action="delivery")
        privileged = self.staff("advance_delivery")
        for expected in (ST.PROCESSING, ST.DISPATCHED, ST.DELIVERED):
            result = services.staff_action(actor=privileged, card_id=card.pk, action="delivery")
            self.assertEqual(result.status, expected)
        with self.assertRaises(TransactionError):
            services.staff_action(actor=privileged, card_id=card.pk, action="delivery")
        self.assertEqual(self.state(card, "acknowledge").status, ST.INACTIVE)
        active = self.state(card, "activate")
        self.assertEqual(active.status, ST.ACTIVE)
        self.assertTrue(CardEvent.objects.filter(card=card, actor=privileged, state=ST.DELIVERED).exists())

    def test_freeze_and_unfreeze_are_card_scoped(self):
        card = self.issue()
        unrelated = self.issue()
        self.assertEqual(self.state(card, "freeze").status, ST.BLOCKED)
        with self.assertRaises(TransactionError):
            self.state(card, "unfreeze", pin="000000")
        self.assertEqual(self.state(card, "unfreeze").status, ST.ACTIVE)
        unrelated.refresh_from_db()
        self.assertEqual(unrelated.status, ST.ACTIVE)
        self.assertEqual(self.ledger_balance(), Decimal(self.balance))

    def test_cancellation_and_replacement_keep_history_and_use_safe_defaults(self):
        card = self.issue()
        first = self.pay(card)
        self.set_limits(card, daily_purchase_limit=Decimal("55"))
        self.set_controls(card, international_enabled=True)
        params = dict(user=self.user, card_id=card.pk, reason=Card.ReplacementReason.STOLEN,
                      key=uuid4(), pin=PIN, address=None)
        replacement = services.replace_card(**params)
        self.assertEqual(services.replace_card(**params).pk, replacement.pk)
        with self.assertRaises(TransactionError):
            services.replace_card(**(params | {"key": uuid4()}))
        card.refresh_from_db()
        self.assertEqual(card.status, ST.REPLACED)
        self.assertEqual(replacement.replacement_of_id, card.pk)
        self.assertEqual(replacement.account_id, card.account_id)
        self.assertNotEqual(replacement.demo_id, card.demo_id)
        self.assertFalse(replacement.international_enabled)
        self.assertEqual(replacement.daily_purchase_limit, Decimal("3000"))
        self.assertEqual(first.entry.related_card_id, card.pk)
        self.assertEqual(self.state(replacement, "cancel").status, ST.CANCELLED)
        with self.assertRaises(TransactionError):
            self.state(replacement, "activate")

    def test_expiry_command_is_safe_to_repeat_and_renewal_keeps_the_old_card(self):
        card = self.issue()
        Card.objects.filter(pk=card.pk).update(expiry_year=timezone.localdate().year-1)
        self.assertEqual(self.pay(card).decline_reason, DECLINE.EXPIRY)
        for expected in (1, 0):
            out = StringIO()
            call_command("process_expired_cards", stdout=out)
            self.assertIn(f"Expired {expected}", out.getvalue())
        new = services.replace_card(user=self.user, card_id=card.pk, reason=Card.ReplacementReason.EXPIRED,
                                    key=uuid4(), pin=PIN, address=None)
        self.assertFalse(new.has_expired())
        self.assertEqual(new.replacement_of_id, card.pk)
        self.assertEqual(CardEvent.objects.filter(card=card, action="expired").count(), 1)

    def test_expired_replacement_requires_renewal_reason(self):
        card = self.issue()
        with self.assertRaises(TransactionError):
            services.replace_card(user=self.user, card_id=card.pk, reason=Card.ReplacementReason.EXPIRED,
                                  key=uuid4(), pin=PIN, address=None)

    def test_account_closure_freezes_its_cards_and_blocks_reactivation(self):
        from accounts.products import close_account
        self.issue()
        card = self.issue()
        BankAccount.objects.filter(pk=self.account.pk).update(balance=0)
        close_account(user=self.user, pk=self.account.pk, pin=PIN, address=None)
        card.refresh_from_db()
        self.assertEqual(card.status, ST.BLOCKED)
        with self.assertRaises(TransactionError):
            self.state(card, "unfreeze")
        self.assertTrue(CardEvent.objects.filter(card=card, action="frozen_with_account").exists())


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS, CARD_ENABLE_SIMULATOR=True)
class AuthorizationTests(CardFixtures, TestCase):
    def test_capture_uses_the_liquid_account_and_audited_immutable_ledger(self):
        card = self.issue()
        payment = self.pay(card, amount=Decimal("31.75"))
        self.assertEqual(payment.status, CAPTURED)
        self.assertEqual(self.ledger_balance(), Decimal("968.25"))
        self.assertEqual(payment.entry.transaction_type, Types.CARD_PAYMENT)
        self.assertEqual(payment.entry.related_card_id, card.pk)
        self.assertEqual(payment.entry.balance_before, Decimal("1000"))
        self.assertEqual(FinancialOperation.objects.get(entry=payment.entry).actor_id, self.user.pk)

    def test_release_error_rolls_back_provisional_decision_and_ledger(self):
        card = self.issue()
        args = {"merchant_reference": uuid4(), "key": uuid4()}
        with patch("cards.authorization.record_event", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.pay(card, **args)
        self.assertEqual(self.ledger_balance(), Decimal(self.balance))
        self.assertFalse(CardPayment.objects.exists())
        self.assertFalse(FinancialOperation.objects.exists())
        self.assertEqual(self.pay(card, **args).status, CAPTURED)

    def test_payment_idempotency_and_merchant_reference_reuse(self):
        card = self.issue()
        key, reference = uuid4(), uuid4()
        first = self.pay(card, key=key, merchant_reference=reference)
        self.assertEqual(first.pk, self.pay(card, key=key, merchant_reference=reference).pk)
        with self.assertRaisesMessage(TransactionError, "different payment"):
            self.pay(card, key=key, merchant_reference=reference, amount=Decimal("21"))
        with self.assertRaisesMessage(TransactionError, "merchant reference"):
            self.pay(card, merchant_reference=reference)
        self.assertEqual(self.ledger_balance(), Decimal("980.00"))

    def test_declines_do_not_debit_and_are_replayed_identically(self):
        card = self.issue()
        for overrides, expected in [
            ({"amount": Decimal("1001")}, DECLINE.FUNDS),
            ({"amount": Decimal("-10")}, DECLINE.AMOUNT),
            ({"amount": Decimal("NaN")}, DECLINE.AMOUNT),
            ({"currency": "USD"}, DECLINE.CURRENCY),
            ({"international": True}, DECLINE.INTERNATIONAL),
            ({"channel": CHANNEL.POS}, DECLINE.CHANNEL),
        ]:
            with self.subTest(expected=expected):
                data = dict(key=uuid4(), merchant_reference=uuid4()) | overrides
                row = self.pay(card, **data)
                self.assertEqual(row.decline_reason, expected)
                self.assertIsNone(row.entry)
                self.assertEqual(self.pay(card, **data).pk, row.pk)
        self.assertEqual(self.ledger_balance(), Decimal(self.balance))
        self.assertFalse(FinancialOperation.objects.exists())

    def test_frozen_cancelled_undelivered_and_inactive_account_declines(self):
        card = self.issue()
        self.state(card, "freeze")
        self.assertEqual(self.pay(card).decline_reason, DECLINE.FROZEN)
        self.state(card, "cancel")
        self.assertEqual(self.pay(card).decline_reason, DECLINE.TERMINAL)
        physical = self.issue(FORM.PHYSICAL)
        self.assertEqual(self.pay(physical).decline_reason, DECLINE.INACTIVE)
        other_card = self.issue()
        BankAccount.objects.filter(pk=self.account.pk).update(status=BankAccount.AccountStatus.SUSPENDED)
        self.assertEqual(self.pay(other_card).decline_reason, DECLINE.ACCOUNT)

    def test_daily_monthly_and_international_limits_reset_or_enforce_independently(self):
        card = self.issue()
        card = self.set_limits(card, daily_purchase_limit=Decimal("50"), monthly_purchase_limit=Decimal("70"),
                               international_limit=Decimal("25"))
        self.set_controls(card, international_enabled=True)
        start = datetime(2026, 1, 30, 21, 59, tzinfo=utc.utc)
        with patch("cards.authorization.timezone.now", return_value=start):
            self.assertEqual(self.pay(card, international=True, amount=Decimal("25")).status, CAPTURED)
            self.assertEqual(self.pay(card, international=True).decline_reason, DECLINE.LIMIT)
            self.assertEqual(self.pay(card, amount=Decimal("26")).decline_reason, DECLINE.LIMIT)
        with patch("cards.authorization.timezone.now", return_value=start + timedelta(minutes=2)):
            self.assertEqual(self.pay(card, amount=Decimal("45")).status, CAPTURED)
            self.assertEqual(self.pay(card, amount=Decimal("1")).decline_reason, DECLINE.LIMIT)
        with patch("cards.authorization.timezone.now", return_value=start + timedelta(days=1, minutes=2)):
            self.assertEqual(self.pay(card, international=True).status, CAPTURED)

    def test_atm_and_pos_require_a_distinct_physical_pin_and_atm_limit(self):
        card = self.physical()
        card = self.set_controls(card, atm_enabled=True, contactless_enabled=True)
        card = self.set_limits(card, daily_atm_limit=Decimal("25"))
        card = self.configure(card, "pin", new_pin="2468")
        self.assertNotEqual(card.pin_hash, "2468")
        self.assertTrue(card.pin_keyed)
        atm = {"merchant_code": "atm", "channel": CHANNEL.ATM}
        self.assertEqual(self.pay(card, **atm).decline_reason, DECLINE.SECURITY)
        self.assertEqual(self.pay(card, **atm, card_pin="2468").status, CAPTURED)
        self.assertEqual(self.pay(card, **atm, card_pin="2468").decline_reason, DECLINE.LIMIT)
        self.assertEqual(self.pay(card, channel=CHANNEL.POS, card_pin="2468").status, CAPTURED)
        self.assertEqual(self.pay(card, channel=CHANNEL.CONTACTLESS).status, CAPTURED)

    def test_pin_lockout_and_authorized_reset_preserves_legacy_compatibility(self):
        card = self.physical()
        Card.objects.filter(pk=card.pk).update(pin_hash=make_password("1256"), pin_keyed=False)
        self.assertEqual(self.pay(card, channel=CHANNEL.POS, card_pin="1256").status, CAPTURED)
        self.assertTrue(Card.objects.get(pk=card.pk).pin_keyed)
        for _ in range(5):
            self.assertEqual(self.pay(card, channel=CHANNEL.POS, card_pin="1111").decline_reason, DECLINE.SECURITY)
        self.assertEqual(self.pay(card, channel=CHANNEL.POS, card_pin="1256").decline_reason, DECLINE.SECURITY)
        with self.assertRaises(TransactionError):
            self.configure(card, "pin", pin="000000", new_pin="9876")
        self.configure(card, "pin", new_pin="9876")
        self.assertEqual(self.pay(card, channel=CHANNEL.POS, card_pin="9876").status, CAPTURED)

    def test_refunds_are_role_scoped_partial_idempotent_and_gross_spend_is_unchanged(self):
        card = self.issue()
        payment = self.pay(card, amount=Decimal("80"))
        with self.assertRaises(TransactionError):
            self.refund(self.other, payment)
        staff = self.staff("refund_card_payment")
        key = uuid4()
        first = self.refund(staff, payment, key=key)
        self.assertEqual(first.pk, self.refund(staff, payment, key=key).pk)
        with self.assertRaises(TransactionError):
            self.refund(staff, payment, key=key, amount=Decimal("20"))
        with self.assertRaisesMessage(TransactionError, "exceeds"):
            self.refund(staff, payment, amount=Decimal("71"))
        second = self.refund(staff, payment, amount=Decimal("70"))
        self.assertEqual(second.entry.account_id, self.account.pk)
        self.assertEqual(first.entry.transaction_type, Types.CARD_REFUND)
        self.assertEqual(self.ledger_balance(), Decimal(self.balance))
        self.assertEqual(authorization.spending_used(card, timezone.now())["monthly_purchase_limit"], Decimal("80"))
        self.assertEqual(Transaction.objects.filter(account=self.account).count(), 3)

    def test_full_reversal_is_a_separate_credit_and_failed_refund_rolls_back(self):
        card = self.issue()
        payment = self.pay(card)
        staff = self.staff("refund_card_payment")
        request = {"amount": Decimal("20"), "reason": CardRefund.Reason.REVERSAL}
        with patch("cards.authorization.CardRefund.objects.create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.refund(staff, payment, **request)
        self.assertEqual(self.ledger_balance(), Decimal("980.00"))
        refund = self.refund(staff, payment, **request)
        self.assertNotEqual(refund.entry_id, payment.entry_id)
        self.assertEqual(self.ledger_balance(), Decimal(self.balance))


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS, CARD_ENABLE_SIMULATOR=True)
class CardBrowserTests(CardFixtures, TestCase):
    def test_card_pages_are_login_and_owner_scoped(self):
        card = self.issue()
        view = reverse("cards:detail", args=[card.pk])
        self.assertEqual(self.client.get(view).status_code, 302)
        self.client.force_login(self.other)
        for route in ("detail", "security", "limits", "controls", "simulate", "replace", "cancel"):
            self.assertEqual(self.client.get(reverse(f"cards:{route}", args=[card.pk])).status_code, 404)
        self.user.phone_verified_at = None
        self.user.save(update_fields=["phone_verified_at"])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(view).status_code, 302)

    def test_sensitive_reveal_requires_csrf_pin_and_a_fresh_request(self):
        card = self.issue()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        route = reverse("cards:security", args=[card.pk])
        self.assertNotContains(client.get(route), card.demo_identifier)
        self.assertEqual(client.post(route, {"pin": PIN}).status_code, 403)
        token = client.cookies["csrftoken"].value
        wrong = client.post(route, {"pin": "000000"}, HTTP_X_CSRFTOKEN=token)
        self.assertNotContains(wrong, card.demo_identifier)
        response = client.post(route, {"pin": PIN}, HTTP_X_CSRFTOKEN=token)
        self.assertContains(response, card.demo_identifier)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("default-src 'none'", response.headers["Content-Security-Policy"])
        self.assertNotContains(client.get(route), card.demo_identifier)
        self.assertNotContains(client.get(reverse("cards:list")), card.demo_identifier)
        self.assertNotContains(client.get(reverse("cards:detail", args=[card.pk])), card.demo_identifier)
        freeze = reverse("cards:block", args=[card.pk])
        self.assertEqual(client.get(freeze).status_code, 405)
        self.assertEqual(client.post(freeze).status_code, 403)

    def test_cards_forms_and_yes_no_controls_post_to_real_flow(self):
        self.client.force_login(self.user)
        url = reverse("cards:create")
        response = self.client.get(url)
        key = response.context["form"]["key"].value()
        result = self.client.post(url, {"key": key, "account": self.account.pk, "nickname": "Browser", "pin": PIN})
        self.assertEqual(result.status_code, 302)
        card = Card.objects.get()
        controls = reverse("cards:controls", args=[card.pk])
        self.assertContains(self.client.get(controls), 'role="switch"')
        self.assertEqual(self.client.post(controls, {"pin": PIN, "nickname": "Browser"}).status_code, 302)
        self.assertEqual(self.pay(card).decline_reason, DECLINE.CHANNEL)
        for name in ("limits", "cancel", "replace"):
            self.assertEqual(self.client.get(reverse(f"cards:{name}", args=[card.pk])).status_code, 200)

    def test_history_statements_dashboard_show_captured_and_refund_without_decline_ledger_entry(self):
        card = self.issue()
        debit = self.pay(card)
        self.pay(card, international=True)
        staff = self.staff("refund_card_payment")
        self.refund(staff, debit)
        self.client.force_login(self.user)
        response = self.client.get(reverse("cards:history"), {"status": "CAPTURED", "merchant": "Orchard",
                                                              "minimum": "10", "maximum": "30", "card": card.pk})
        self.assertContains(response, "1 refund")
        self.assertEqual(list(response.context["page"]), [debit])
        self.assertContains(self.client.get(reverse("cards:transaction", args=[debit.reference])), "Refunds")
        self.assertContains(self.client.get(reverse("dashboard:home")), "Purchases this month")
        self.assertContains(self.client.get(reverse("transactions:history")), "Card refund")
        date = timezone.localdate()
        pdf = self.client.get(reverse("transactions:statement"),
                              {"account": self.account.pk, "download": 1, "start": date, "end": date})
        self.assertTrue(b"".join(pdf.streaming_content).startswith(b"%PDF"))
        pdf.close()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("cards:transaction", args=[debit.reference])).status_code, 404)

    def test_history_is_paginated_and_ordered_for_equal_timestamps(self):
        card = self.issue()
        instant = timezone.now()
        with patch("cards.authorization.timezone.now", return_value=instant):
            ids = [self.pay(card, international=True).pk for _ in range(21)]
        self.client.force_login(self.user)
        response = self.client.get(reverse("cards:history"), {"channel": "ONLINE", "page": 2})
        self.assertEqual([row.pk for row in response.context["page"]], [ids[0]])
        self.assertContains(response, "Page 2 of 2")

    def test_reveal_has_an_additional_request_limit(self):
        card = self.issue()
        self.client.force_login(self.user)
        url = reverse("cards:security", args=[card.pk])
        for _ in range(6):
            self.assertContains(self.client.post(url, {"pin": PIN}), card.demo_identifier)
        result = self.client.post(url, {"pin": PIN})
        self.assertNotContains(result, card.demo_identifier)
        self.assertContains(result, "Too many attempts")

    def test_staff_views_mask_secrets_and_enforce_explicit_action_grants(self):
        card = self.issue(FORM.PHYSICAL)
        customer_card = self.issue()
        payment = self.pay(customer_card)
        staff = self.staff("view_card", "view_cardpayment")
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("cards:staff_refund", args=[payment.reference])).status_code, 403)
        listing = reverse("admin:cards_card_changelist")
        self.assertNotContains(self.client.get(listing), "Advance simulated delivery")
        detail = reverse("admin:cards_card_change", args=[card.pk])
        self.assertNotContains(self.client.get(detail), card.demo_identifier)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="cards", codename="advance_delivery"))
        self.assertContains(self.client.get(listing), "Advance simulated delivery")
        self.client.post(listing, {"action": "advance_delivery", "_selected_action": [card.pk], "index": 0})
        self.assertEqual(Card.objects.get(pk=card.pk).status, ST.PROCESSING)

    @override_settings(CARD_ENABLE_SIMULATOR=False)
    def test_simulator_is_unavailable_when_feature_setting_is_off(self):
        card = self.issue()
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("cards:simulate", args=[card.pk])).status_code, 404)
        with self.assertRaises(TransactionError):
            self.pay(card)


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS, CARD_ENABLE_SIMULATOR=True)
class ConcurrentCardTests(CardFixtures, TransactionTestCase):
    def race(self, *actions):
        barrier = Barrier(len(actions))

        def worker(action):
            try:
                barrier.wait(timeout=10)
                return action()
            except TransactionError as exc:
                return str(exc)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            futures = [pool.submit(worker, action) for action in actions]
            return [future.result(timeout=45) for future in futures]

    def test_two_purchases_cannot_overspend_account_balance(self):
        card = self.issue()
        results = self.race(*(lambda: self.pay(card, amount=Decimal("700")) for _ in range(2)))
        self.assertEqual({row.status for row in results}, {CAPTURED, CardPayment.Status.DECLINED})
        self.assertEqual(self.ledger_balance(), Decimal("300.00"))

    def test_two_purchases_cannot_exceed_card_daily_limit(self):
        card = self.set_limits(self.issue(), daily_purchase_limit=Decimal("60"))
        results = self.race(*(lambda: self.pay(card, amount=Decimal("50")) for _ in range(2)))
        self.assertEqual({row.decline_reason for row in results}, {"", DECLINE.LIMIT})
        self.assertEqual(self.ledger_balance(), Decimal("950.00"))

    def test_simultaneous_replay_creates_one_decision_and_one_debit(self):
        card = self.issue()
        data = {"key": uuid4(), "merchant_reference": uuid4()}
        first, second = self.race(*(lambda: self.pay(card, **data) for _ in range(2)))
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(FinancialOperation.objects.count(), 1)

    def test_freeze_and_capture_have_a_consistent_order(self):
        card = self.issue()
        result, frozen = self.race(lambda: self.pay(card), lambda: self.state(card, "freeze"))
        self.assertEqual(frozen.status, ST.BLOCKED)
        self.assertIn(result.decline_reason, ("", DECLINE.FROZEN))
        balance = Decimal("980.00") if result.entry_id else Decimal("1000.00")
        self.assertEqual(self.ledger_balance(), balance)

    def test_concurrent_refunds_cannot_exceed_the_captured_amount(self):
        card = self.issue()
        payment = self.pay(card)
        first = self.staff("refund_card_payment", label="first-refunder")
        second = self.staff("refund_card_payment", label="second-refunder")
        results = self.race(*(lambda staff=staff: self.refund(staff, payment, amount=Decimal("15"))
                              for staff in (first, second)))
        self.assertEqual(sum(isinstance(row, CardRefund) for row in results), 1)
        self.assertEqual(self.ledger_balance(), Decimal("995.00"))
