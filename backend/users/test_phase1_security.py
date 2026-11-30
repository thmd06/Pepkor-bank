"""Browser and service regressions for contact-based authentication."""
import re
import uuid
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pyotp
from cryptography.fernet import Fernet
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .contacts import normalize_contact
from .delivery import send_sms, sms_outbox
from .models import BrowserSession, ContactChallenge, LoginAttempt, RecoveryCode, SecurityEvent, SecurityThrottle, User
from .otp import consume_code, issue_code
from .security import RateLimited, client_ip, digest, reserve
from .services import create_user

FAST_PASSWORDS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS, SMS_BACKEND="memory")
class AccountSecurityTests(TestCase):
    password = "Fake!Sufficiently-Long-Password47"
    changed_password = "Replacement!Test-Phrase-91"
    phone = "+27821234567"

    def setUp(self):
        sms_outbox.clear()
        self.customer = create_user(email="customer@example.test", password=self.password,
                                    first_name="Sam", last_name="Example", phone_number=self.phone)

    def verify_customer(self, **fields):
        self.customer.email_verified_at = timezone.now()
        self.customer.phone_verified_at = timezone.now()
        for name, value in fields.items():
            setattr(self.customer, name, value)
        self.customer.save()

    def sign_in(self, client=None, identifier=None, **extra):
        with self.captureOnCommitCallbacks(execute=True):
            return (client or self.client).post(reverse("users:login"), {
                "identifier": identifier or self.customer.email, "password": self.password, **extra,
            })

    def code(self, channel="email"):
        body = mail.outbox[-1].body if channel == "email" else sms_outbox[-1][1]
        return re.search(r"\b[0-9]{6}\b", body).group()

    def post(self, name, data, client=None, **headers):
        with self.captureOnCommitCallbacks(execute=True):
            return (client or self.client).post(reverse(f"users:{name}"), data, **headers)

    def challenge(self, *, channel="email", purpose="onboard"):
        identity = self.customer.email if channel == "email" else self.phone
        return {"user": self.customer, "channel": channel, "destination": identity, "purpose": purpose,
                "scope": uuid.uuid4(), "address": "192.0.2.10"}

    def test_registration_requires_both_contacts_and_accepts_corrections(self):
        new = self.post("register", {"email": "new@yahoo.com", "phone_number": "0821234568",
                                     "first_name": "New", "last_name": "Person",
                                     "password1": self.password, "password2": self.password})
        self.assertRedirects(new, reverse("users:verify_contacts"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 302)
        self.post("verify_contacts", {"channel": "email", "action": "send", "value": "new@icloud.com"})
        self.assertEqual(mail.outbox[-1].to, ["new@icloud.com"])
        self.assertIn("text/html", mail.outbox[-1].alternatives[0].mimetype)
        code = self.code()
        self.assertNotEqual(ContactChallenge.objects.get(channel="email").code_digest, code)
        self.post("verify_contacts", {"channel": "email", "action": "verify", "code": code})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.post("verify_contacts", {"channel": "sms", "action": "send", "value": "0821234569"})
        self.assertEqual(sms_outbox[-1][0], "+27821234569")
        result = self.post("verify_contacts", {"channel": "sms", "action": "verify", "code": self.code("sms")})
        self.assertRedirects(result, reverse("dashboard:home"), fetch_redirect_response=False)
        user = User.objects.get(email="new@icloud.com")
        self.assertTrue(user.contacts_verified)
        self.assertEqual(user.two_step_method, "")
        self.assertTrue(user.bank_accounts.exists())

    def test_old_customer_can_verify_missing_phone_without_registering_again(self):
        self.customer.email_verified_at = timezone.now()
        self.customer.save(update_fields=["email_verified_at"])
        self.assertRedirects(self.sign_in(), reverse("users:verify_contacts"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.post("verify_contacts", {"channel": "sms", "action": "send", "value": "0821234567"})
        self.post("verify_contacts", {"channel": "sms", "action": "verify", "code": self.code("sms")})
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.contacts_verified)

    def test_signup_rejects_weak_password_before_revealing_email_availability(self):
        for email in (self.customer.email, "different@example.test"):
            response = self.post("register", {
                "email": email, "phone_number": "0821234567", "first_name": "New", "last_name": "Customer",
                "password1": "123", "password2": "123",
            })
            self.assertContains(response, "too short")
        self.assertEqual(User.objects.count(), 1)

    def test_email_and_phone_login_and_international_normalization(self):
        self.verify_customer()
        for identifier in ("CUSTOMER@example.test", "082 123 4567", "+27821234567"):
            self.assertRedirects(self.sign_in(Client(), identifier=identifier), reverse("dashboard:home"),
                                 fetch_redirect_response=False)
        self.assertEqual(normalize_contact("sms", "+44 20 8366 1177"), "+442083661177")
        self.assertEqual(len(sms_outbox), 0)

    def test_otp_expiry_scope_purpose_and_single_use_for_email_and_sms(self):
        for channel in ("email", "sms"):
            args = self.challenge(channel=channel)
            with self.captureOnCommitCallbacks(execute=True):
                issue_code(**args)
            code = self.code(channel)
            self.assertFalse(consume_code(**(args | {"purpose": "reset"}), code=code))
            self.assertFalse(consume_code(**(args | {"scope": uuid.uuid4()}), code=code))
            self.assertTrue(consume_code(**args, code=code))
            self.assertFalse(consume_code(**args, code=code))
        SecurityThrottle.objects.update(reset_at=timezone.now() - timedelta(seconds=1))
        args = self.challenge()
        with self.captureOnCommitCallbacks(execute=True):
            issue_code(**args)
        self.assertGreater(ContactChallenge.objects.get(channel="email").expires_at, timezone.now())
        ContactChallenge.objects.filter(channel="email").update(expires_at=timezone.now())
        self.assertFalse(consume_code(**args, code=self.code()))

    def test_email_and_sms_have_attempt_limits_and_a_resend_cooldown(self):
        for channel in ("email", "sms"):
            args = self.challenge(channel=channel)
            with patch("users.otp.secrets.randbelow", return_value=71):
                with self.captureOnCommitCallbacks(execute=True):
                    issue_code(**args)
                with self.assertRaises(RateLimited):
                    issue_code(**args)
            for index in range(5):
                self.assertFalse(consume_code(**(args | {"address": f"192.0.2.{index}"}), code="999999"))
            self.assertFalse(consume_code(**args, code="000071"))
            self.assertEqual(ContactChallenge.objects.get(channel=channel).attempts, 5)
            SecurityThrottle.objects.update(reset_at=timezone.now() - timedelta(seconds=1))
            with patch("users.otp.secrets.randbelow", return_value=72):
                issue_code(**args)
            self.assertFalse(consume_code(**args, code="000071"))
            self.assertTrue(consume_code(**args, code="000072"))
            SecurityThrottle.objects.update(reset_at=timezone.now() - timedelta(seconds=1))

    @override_settings(SMS_DAILY_LIMIT=1)
    def test_sms_has_a_shared_daily_provider_budget(self):
        args = self.challenge(channel="sms")
        issue_code(**args)
        with self.assertRaises(RateLimited):
            issue_code(**(args | {"destination": "+27821234568", "address": "203.0.113.1"}))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend", SMS_BACKEND="console")
    def test_development_backends_deliver_after_commit(self):
        output = StringIO()
        with redirect_stdout(output), patch("users.otp.secrets.randbelow", return_value=171):
            with self.captureOnCommitCallbacks(execute=True):
                issue_code(**self.challenge())
                issue_code(**self.challenge(channel="sms"))
                self.assertEqual(output.getvalue(), "")
        self.assertIn("Your security code is 000171", output.getvalue())
        self.assertIn("Code 000171", output.getvalue())

    @override_settings(SMS_BACKEND="twilio", SMS_ACCOUNT_ID="AC" + "a" * 32,
                       SMS_AUTH_USER="synthetic-username", SMS_AUTH_SECRET="synthetic-key",
                       SMS_SENDER="+27821234560")
    def test_twilio_adapter_uses_https_with_configured_sender(self):
        with patch("users.delivery.HTTPSConnection") as connect:
            client = connect.return_value
            client.getresponse.return_value.status = 201
            send_sms(self.phone, "Test confirmation")
        connect.assert_called_once_with("api.twilio.com", timeout=10)
        method, path, body, headers = client.request.call_args.args
        self.assertEqual(method, "POST")
        self.assertTrue(path.endswith("/Messages.json"))
        self.assertIn("To=%2B27821234567", body)
        self.assertTrue(headers["Authorization"].startswith("Basic "))
        client.close.assert_called_once()

    def test_email_and_sms_recovery_are_generic_and_revoke_sessions(self):
        self.verify_customer(two_step_method="email")
        signed_in = Client()
        signed_in.force_login(self.customer)
        path = reverse("users:recovery_confirm")
        known = self.post("password_recovery", {"identifier": "0821234567"})
        unknown_client = Client()
        unknown = self.post("password_recovery", {"identifier": "absent@example.test"}, client=unknown_client)
        self.assertEqual(known["Location"], unknown["Location"])
        self.assertContains(unknown_client.get(path), "If the contact is eligible")
        self.assertEqual(len(sms_outbox), 1)
        code = self.code("sms")
        weak = self.post("recovery_confirm", {"code": code, "password": "123", "confirm": "123"})
        self.assertContains(weak, "too short")
        data = {"code": code, "password": self.changed_password, "confirm": self.changed_password}
        self.assertRedirects(self.post("recovery_confirm", data), reverse("users:login"), fetch_redirect_response=False)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password(self.changed_password))
        self.assertEqual(self.customer.two_step_method, "email")
        self.assertEqual(signed_in.get(reverse("dashboard:home")).status_code, 302)
        self.assertFalse(BrowserSession.objects.filter(user=self.customer, revoked_at__isnull=True).exists())
        self.post("password_recovery", {"identifier": self.customer.email})
        code = self.code()
        recovery = self.post("recovery_confirm", {"code": code, "password": self.password, "confirm": self.password})
        self.assertEqual(recovery["Location"], reverse("users:login"))

    def test_database_rejects_case_insensitive_email_and_verified_phone_duplicates(self):
        self.verify_customer()
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(username="another", email="CUSTOMER@example.test")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(username="another", email="another@example.test",
                                     phone_number=self.phone, phone_verified_at=timezone.now())

    def test_optional_two_step_uses_only_preferred_method_and_blocks_protected_pages(self):
        for method in ("email", "sms"):
            self.verify_customer(two_step_method=method)
            browser = Client()
            self.assertRedirects(self.sign_in(browser), reverse("users:login_factor"), fetch_redirect_response=False)
            self.assertEqual(browser.get(reverse("dashboard:home")).status_code, 302)
            code = self.code(method)
            self.assertRedirects(self.post("login_factor", {"code": code}, client=browser),
                                 reverse("dashboard:home"), fetch_redirect_response=False)
            replay = self.post("login_factor", {"code": code}, client=Client())
            self.assertEqual(replay["Location"], reverse("users:login"))
        self.assertEqual(len(sms_outbox), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_legacy_authenticator_is_required_before_migrating_to_contact_otp(self):
        seed = pyotp.random_base32()
        key = Fernet.generate_key()
        self.verify_customer(totp_secret=Fernet(key).encrypt(f"{self.customer.pk}:{seed}".encode()).decode())
        with self.settings(TOTP_ENCRYPTION_KEY=key.decode()):
            response = self.sign_in()
            self.assertEqual(response["Location"], reverse("users:legacy_migration"))
            self.assertEqual(self.client.get(reverse("users:login_factor"))["Location"], reverse("users:login"))
            wrong = self.post("legacy_migration", {"code": "invalid"})
            self.assertContains(wrong, "migration proof is invalid")
            accepted = self.post("legacy_migration", {"code": pyotp.TOTP(seed).now()})
            self.assertEqual(accepted["Location"], reverse("users:legacy_method"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.post("legacy_method", {"action": "send", "channel": "sms"})
        self.assertTrue(User.objects.get(pk=self.customer.pk).totp_secret)
        self.assertEqual(self.post("legacy_method", {"code": self.code("sms")})["Location"], reverse("dashboard:home"))
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.totp_secret)
        self.assertEqual(self.customer.two_step_method, "sms")
        self.assertTrue(SecurityEvent.objects.filter(user=self.customer, event="legacy_mfa_migrated").exists())

    def test_previous_recovery_code_only_authorizes_migration(self):
        self.verify_customer(totp_secret="legacy-encrypted-credential")
        code = "01234123451234512345"
        RecoveryCode.objects.create(user=self.customer, digest=digest("recovery-code", f"{self.customer.pk}:{code}"))
        self.sign_in()
        accepted = self.post("legacy_migration", {"code": code})
        self.assertEqual(accepted["Location"], reverse("users:legacy_method"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.post("login_factor", {"code": code})["Location"], reverse("users:login"))
        self.assertIsNotNone(RecoveryCode.objects.get(user=self.customer).used_at)
        self.post("legacy_method", {"action": "send", "channel": "email"})
        self.assertEqual(self.post("legacy_method", {"code": self.code()})["Location"], reverse("dashboard:home"))
        self.assertFalse(RecoveryCode.objects.filter(user=self.customer).exists())

    def test_settings_reauthenticate_and_revoke_other_sessions(self):
        self.verify_customer()
        self.sign_in()
        second = Client()
        self.sign_in(second)
        wrong = self.post("two_step", {"password": "wrong", "value": "sms"})
        self.assertContains(wrong, "Check your password")
        self.assertEqual(self.post("two_step", {"password": self.password, "value": "sms"})["Location"],
                         reverse("users:security_confirm"))
        self.assertEqual(self.post("security_confirm", {"code": self.code()})["Location"],
                         reverse("users:security"))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.two_step_method, "sms")
        self.assertEqual(second.get(reverse("dashboard:home")).status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)
        self.post("two_step", {"password": self.password, "value": ""})
        self.post("security_confirm", {"code": self.code("sms")})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.two_step_method, "")

    def test_replacement_proves_old_and_new_contact_and_notifies_old_email(self):
        self.verify_customer()
        self.sign_in()
        self.post("change_email", {"password": self.password, "value": "replacement@outlook.com"})
        self.post("security_confirm", {"code": self.code()})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "customer@example.test")
        self.post("security_confirm", {"action": "send"})
        self.post("security_confirm", {"code": self.code()})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "replacement@outlook.com")
        self.assertEqual(mail.outbox[-1].to, ["customer@example.test"])

    def test_staff_use_same_login_and_require_otp_even_with_option_off(self):
        self.verify_customer(is_staff=True)
        page = self.client.get(reverse("admin:login"), {"next": reverse("admin:index")})
        self.assertRedirects(page, "/login/?next=%2Fadmin%2F", fetch_redirect_response=False)
        self.assertRedirects(self.sign_in(next="/admin/"), reverse("users:login_factor"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.post("login_factor", {"code": self.code()}), "/admin/", fetch_redirect_response=False)

    def test_pin_configuration_uses_password_and_verified_code(self):
        self.verify_customer()
        self.sign_in()
        self.post("transaction_pin", {"password": self.password, "value": "872639", "confirm": "872639"})
        self.assertFalse(User.objects.get(pk=self.customer.pk).transaction_pin_hash)
        self.post("security_confirm", {"code": self.code()})
        self.assertTrue(User.objects.get(pk=self.customer.pk).transaction_pin_hash)


    def test_devices_display_remote_termination_and_owner_check(self):
        self.verify_customer()
        desktop = Client()
        phone = Client(HTTP_USER_AGENT="Example phone", REMOTE_ADDR="192.0.2.45")
        self.sign_in(desktop)
        self.sign_in(phone)
        session = BrowserSession.objects.get(user=self.customer, user_agent="Example phone")
        self.assertNotEqual(session.key_digest, phone.session.session_key)
        self.assertEqual(session.ip_address, "192.0.2.45")
        self.assertContains(desktop.get(reverse("users:security")), "Example phone")
        url = reverse("users:revoke_session", args=[session.pk])
        self.assertEqual(desktop.get(url).status_code, 405)
        outsider = User.objects.create_user(username="outsider", email="other@example.test",
                                            email_verified_at=timezone.now(), phone_number="+27831231234",
                                            phone_verified_at=timezone.now())
        self.client.force_login(outsider)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(desktop.post(url).status_code, 302)
        self.assertEqual(phone.get(reverse("dashboard:home")).status_code, 302)
        self.assertEqual(desktop.get(reverse("dashboard:home")).status_code, 200)
        self.assertTrue(SecurityEvent.objects.filter(event="session_revoked", user=self.customer).exists())

    def test_audit_is_read_only_and_requires_staff_with_permission(self):
        self.verify_customer()
        self.sign_in()
        url = reverse("admin:users_securityevent_changelist")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.customer.is_staff = True
        self.customer.save(update_fields=["is_staff"])
        self.assertEqual(self.client.get(url).status_code, 403)
        auditors = Group.objects.create(name="Test auditors")
        auditors.permissions.add(Permission.objects.get(content_type__app_label="users",
                                                        codename="view_securityevent"))
        self.customer.groups.add(auditors)
        self.assertEqual(self.client.get(url).status_code, 200)
        row = SecurityEvent.objects.first()
        change = reverse("admin:users_securityevent_change", args=[row.pk])
        self.assertEqual(self.client.post(change, {"event": "tampered"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:users_securityevent_delete", args=[row.pk])).status_code, 403)

    @override_settings(STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    def test_profile_picture_download_is_private(self):
        self.verify_customer()
        self.customer.profile_picture.save("fixture.png", ContentFile(b"test picture"))
        url = self.customer.profile_picture.url
        self.assertEqual(self.client.get(url).status_code, 302)
        outsider = User.objects.create_user(username="different", email="outside@example.test",
                                            email_verified_at=timezone.now(), phone_number="+27831231234",
                                            phone_verified_at=timezone.now())
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 404)
        owner_client = Client()
        self.sign_in(owner_client)
        result = owner_client.get(url)
        self.assertEqual(result.status_code, 200)
        self.assertIn("attachment", result.headers["Content-Disposition"])
        self.assertEqual(b"".join(result.streaming_content), b"test picture")
        result.close()


@override_settings(PASSWORD_HASHERS=FAST_PASSWORDS)
class LoginThrottleTests(TestCase):
    def test_login_ip_budget_is_charged_before_authentication(self):
        request_ip = "198.51.100.10"
        for _ in range(25):
            reserve(("login-ip", request_ip, 25, 900))
        with patch("users.services.authenticate") as authenticate:
            response = self.client.post(reverse("users:login"), {
                "email": "unknown@example.test", "password": "anything",
            }, REMOTE_ADDR=request_ip, HTTP_X_FORWARDED_FOR="203.0.113.20")
        self.assertContains(response, "Too many attempts")
        authenticate.assert_not_called()

    def test_network_budget_covers_rotating_addresses(self):
        for _ in range(100):
            reserve(("login-network", "198.51.100.0/24", 100, 900))
        response = self.client.post(reverse("users:login"), {
            "email": "unknown@example.test", "password": "anything",
        }, REMOTE_ADDR="198.51.100.22")
        self.assertContains(response, "Too many attempts")
        self.assertFalse(LoginAttempt.objects.exists())

    def test_password_spraying_across_multiple_emails_is_throttled(self):
        for index in range(9):
            response = self.client.post(reverse("users:login"), {
                "email": f"test{index}@example.test", "password": "same-password",
            }, REMOTE_ADDR="192.0.2.10")
        self.assertContains(response, "Too many attempts")
        self.assertEqual(LoginAttempt.objects.count(), 8)

    @override_settings(TRUSTED_PROXY_NETWORKS=("10.0.0.0/24",))
    def test_trusted_proxy_walk_ignores_attacker_supplied_prefix(self):
        request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.2",
                                       HTTP_X_FORWARDED_FOR="192.0.2.99, 198.51.100.2, 10.0.0.1")
        self.assertEqual(client_ip(request), "198.51.100.2")
        broken = RequestFactory().get("/", REMOTE_ADDR="10.0.0.2", HTTP_X_FORWARDED_FOR="invalid")
        self.assertEqual(client_ip(broken), "10.0.0.2")
        direct = RequestFactory().get("/", REMOTE_ADDR="::ffff:198.51.100.42",
                                      HTTP_X_FORWARDED_FOR="192.0.2.99")
        self.assertEqual(client_ip(direct), "198.51.100.42")
