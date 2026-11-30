"""
users/tests.py
───────────────
Tests for authentication, password policy enforcement, and login
lockout/rate-limiting.

This is the first real test coverage in the project — everything here
was previously the empty Django stub. Focused on the security-critical
paths added/changed in this feature:

  - AUTH_PASSWORD_VALIDATORS is actually enforced at registration
    (confirmed bypassed end-to-end before this change).
  - Login lockout: triggers after LOCKOUT_MAX_ATTEMPTS failures within
    LOCKOUT_WINDOW_MINUTES, blocks even a correct password once locked,
    is scoped per-email (doesn't lock out other users), and doesn't
    trigger prematurely.
"""
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from .models import LoginAttempt
from .services import (
    LOCKOUT_MAX_ATTEMPTS,
    LOCKOUT_WINDOW_MINUTES,
    AccountLockedError,
    UserCreationError,
    check_lockout,
    create_user,
    record_login_attempt,
)


class PasswordValidationTests(TestCase):
    """
    settings.AUTH_PASSWORD_VALIDATORS was configured but never invoked
    anywhere — proven in the codebase audit by successfully creating a
    user with password='123'. These tests lock in the fix.
    """

    def test_weak_short_numeric_password_is_rejected(self):
        with self.assertRaises(UserCreationError):
            create_user(
                email="weakpw@example.com",
                password="123",
                first_name="Test",
                last_name="User",
            )
        self.assertFalse(
            self._user_model().objects.filter(email="weakpw@example.com").exists(),
            "No user row should be created when password validation fails.",
        )

    def test_common_password_is_rejected(self):
        with self.assertRaises(UserCreationError):
            create_user(
                email="commonpw@example.com",
                password="password",
                first_name="Test",
                last_name="User",
            )

    def test_strong_password_is_accepted(self):
        user = create_user(
            email="strongpw@example.com",
            password="Tr0ub4dor&3xample!",
            first_name="Test",
            last_name="User",
        )
        self.assertIsNotNone(user.pk)

    @staticmethod
    def _user_model():
        from django.contrib.auth import get_user_model
        return get_user_model()


class LockoutServiceTests(TestCase):
    """Direct tests against the service layer (no HTTP involved)."""

    def setUp(self):
        self.email = "lockouttarget@example.com"

    def test_no_lockout_below_threshold(self):
        for _ in range(LOCKOUT_MAX_ATTEMPTS - 1):
            record_login_attempt(email=self.email, was_successful=False)
        # Should not raise.
        check_lockout(email=self.email)

    def test_lockout_triggers_at_threshold(self):
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            record_login_attempt(email=self.email, was_successful=False)
        with self.assertRaises(AccountLockedError):
            check_lockout(email=self.email)

    def test_lockout_is_scoped_per_email_not_global(self):
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            record_login_attempt(email=self.email, was_successful=False)
        # A different email with zero failures must not be affected.
        check_lockout(email="someone-else@example.com")  # should not raise

    def test_old_failures_outside_window_do_not_count(self):
        old_time = timezone.now() - timezone.timedelta(
            minutes=LOCKOUT_WINDOW_MINUTES + 5
        )
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            attempt = record_login_attempt(email=self.email, was_successful=False)
            LoginAttempt.objects.filter(pk=attempt.pk).update(created_at=old_time)
        # All failures are outside the window — should not raise.
        check_lockout(email=self.email)

    def test_successful_attempts_do_not_count_toward_lockout(self):
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            record_login_attempt(email=self.email, was_successful=True)
        check_lockout(email=self.email)  # should not raise

    def test_lockout_engages_for_unregistered_email(self):
        """
        Lockout is keyed by raw email, not by an existing User row —
        this closes the enumeration gap where "no lockout" would
        otherwise reveal that an email isn't registered.
        """
        unregistered = "never-signed-up@example.com"
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            record_login_attempt(email=unregistered, was_successful=False)
        with self.assertRaises(AccountLockedError):
            check_lockout(email=unregistered)


class LoginViewLockoutIntegrationTests(TestCase):
    """
    Full HTTP-level tests through login_view, confirming the view wiring
    (not just the service functions in isolation) behaves correctly.
    """

    def setUp(self):
        self.client = Client()
        self.password = "C0rrectHorseBattery!"
        self.user = create_user(
            email="realuser@example.com",
            password=self.password,
            first_name="Real",
            last_name="User",
        )
        self.user.email_verified_at = timezone.now()
        self.user.phone_verified_at = timezone.now()
        self.user.phone_number = "+27821231234"
        self.user.save(update_fields=["email_verified_at", "phone_verified_at", "phone_number"])

    def _attempt_login(self, password):
        return self.client.post(
            reverse("users:login"),
            {"email": "realuser@example.com", "password": password},
        )

    def test_wrong_password_is_recorded_as_failed_attempt(self):
        self._attempt_login("wrong-password")
        self.assertTrue(
            LoginAttempt.objects.filter(
                email="realuser@example.com", was_successful=False
            ).exists()
        )

    def test_correct_password_is_recorded_as_successful_attempt(self):
        self._attempt_login(self.password)
        self.assertTrue(
            LoginAttempt.objects.filter(
                email="realuser@example.com", was_successful=True
            ).exists()
        )

    def test_account_locks_out_after_max_failed_attempts(self):
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            self._attempt_login("wrong-password")

        # Even the CORRECT password must now be rejected — this is what
        # actually stops a brute-force loop, not just the wrong-password
        # case.
        response = self._attempt_login(self.password)
        self.assertContains(response, "Too many failed login attempts")

        # And the user must genuinely not be authenticated.
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_locked_out_user_does_not_reach_password_hasher(self):
        """
        check_lockout() must run before authenticate(). Verified indirectly:
        once locked out, no NEW LoginAttempt row is created by a further
        attempt (the view returns early from check_lockout before ever
        calling record_login_attempt again).
        """
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            self._attempt_login("wrong-password")

        count_before = LoginAttempt.objects.filter(
            email="realuser@example.com"
        ).count()
        self._attempt_login(self.password)
        count_after = LoginAttempt.objects.filter(
            email="realuser@example.com"
        ).count()

        self.assertEqual(
            count_before, count_after,
            "A login attempt made while locked out should not add a new "
            "LoginAttempt row — the view returns before reaching "
            "authenticate()/record_login_attempt() again.",
        )

    def test_other_users_are_not_affected_by_this_users_lockout(self):
        other = create_user(
            email="otheruser@example.com",
            password="An0therStr0ngPassword!",
            first_name="Other",
            last_name="User",
        )
        other.email_verified_at = timezone.now()
        other.phone_verified_at = timezone.now()
        other.phone_number = "+27821231235"
        other.save(update_fields=["email_verified_at", "phone_verified_at", "phone_number"])
        for _ in range(LOCKOUT_MAX_ATTEMPTS):
            self._attempt_login("wrong-password")

        response = self.client.post(
            reverse("users:login"),
            {"email": "otheruser@example.com", "password": "An0therStr0ngPassword!"},
        )
        # Other user should be able to log in normally — 302 redirect to
        # dashboard, not the lockout error re-rendered on the login page.
        self.assertRedirects(response, reverse("dashboard:home"), fetch_redirect_response=False)


class SecurityHardeningTests(TestCase):
    def setUp(self):
        self.password = "  C0rrectHorseBattery!  "
        self.user = create_user(email="secure@example.com", password=self.password,
                                first_name="Secure", last_name="Customer")
        self.user.email_verified_at = timezone.now()
        self.user.phone_verified_at = timezone.now()
        self.user.phone_number = "+27821231234"
        self.user.save(update_fields=["email_verified_at", "phone_verified_at", "phone_number"])

    def test_external_redirect_rejected(self):
        for target in ("https://example.org/", "//example.org/", "/\\example.org/"):
            self.client.logout()
            response = self.client.post(reverse("users:login"), {
                "email": self.user.email, "password": self.password, "next": target})
            self.assertRedirects(response, reverse("dashboard:home"), fetch_redirect_response=False)

    def test_local_redirect_and_password_whitespace(self):
        response = self.client.post(reverse("users:login"), {
            "email": self.user.email, "password": self.password, "next": "/dashboard/?tab=accounts"})
        self.assertRedirects(response, "/dashboard/?tab=accounts", fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)

    def test_forwarded_ip_ignored(self):
        self.client.post(reverse("users:login"), {
            "email": self.user.email, "password": "wrong-password"},
            REMOTE_ADDR="192.0.2.10", HTTP_X_FORWARDED_FOR="invalid")
        self.assertEqual(LoginAttempt.objects.get(email=self.user.email).ip_address, "192.0.2.10")

    def test_invalid_peer_ip_is_not_stored(self):
        self.client.post(reverse("users:login"), {
            "email": self.user.email, "password": "wrong-password"}, REMOTE_ADDR="invalid")
        self.assertIsNone(LoginAttempt.objects.get(email=self.user.email).ip_address)

    def test_password_similarity_validation(self):
        with self.settings(AUTH_PASSWORD_VALIDATORS=[{
            "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"}]):
            with self.assertRaises(UserCreationError):
                create_user(email="similar@example.com", password="VeryDistinctCustomerName",
                            first_name="VeryDistinctCustomerName", last_name="Test")

    def test_audit_admin_disallows_deletion(self):
        from django.contrib.admin import AdminSite
        from django.test import RequestFactory
        from .admin import LoginAttemptAdmin
        request = RequestFactory().get("/admin/")
        request.user = self.user
        self.user.is_superuser = True
        self.user.is_staff = True
        self.assertFalse(LoginAttemptAdmin(LoginAttempt, AdminSite()).has_delete_permission(request))

    def test_registration_preserves_password_whitespace(self):
        from .forms import RegistrationForm
        form = RegistrationForm({"first_name": "Test", "last_name": "Person",
            "email": "new@example.com", "phone_number": "0821231234", "password1": self.password, "password2": self.password})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["password1"], self.password)
