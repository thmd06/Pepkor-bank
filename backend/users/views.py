"""
users/views.py
──────────────
Authentication views: register, login, logout.
Each view is intentionally thin:
  - Form validates input
  - Service executes business logic
  - View decides redirect or re-render
"""
import logging

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import LoginForm, RegistrationForm
from .services import (
    AccountLockedError,
    UserCreationError,
    check_lockout,
    create_user,
    record_login_attempt,
)

logger = logging.getLogger(__name__)


def _client_ip(request) -> str:
    """
    Best-effort client IP extraction for the login-history audit trail.
    Checks X-Forwarded-For first since this will sit behind Nginx per
    Phase 9, falling back to REMOTE_ADDR for local/dev requests.

    NOTE: until a reverse proxy is actually in front of this app and
    configured to set/strip this header, X-Forwarded-For is client-supplied
    and spoofable — treat ip_address as informational only. It is not used
    in the lockout decision (that's keyed on email), only recorded for
    the audit trail.
    """
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def register_view(request):
    """
    GET  — render the registration form.
    POST — validate, create user, log them in, redirect to dashboard.
    """
    if request.user.is_authenticated:
        return redirect("dashboard:home")

    form = RegistrationForm(request.POST or None)

    if request.method == "POST":
        if form.is_valid():
            try:
                user = create_user(
                    email=form.cleaned_data["email"],
                    password=form.cleaned_data["password1"],
                    first_name=form.cleaned_data["first_name"],
                    last_name=form.cleaned_data["last_name"],
                    phone_number=form.cleaned_data.get("phone_number", ""),
                )
                login(request, user)
                messages.success(
                    request,
                    f"Welcome to PepkorBank, {user.first_name}! "
                    f"Your account has been created."
                )
                return redirect("dashboard:home")

            except UserCreationError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, "Please correct the errors below.")

    return render(request, "users/register.html", {"form": form})


def login_view(request):
    """
    GET  — render the login form.
    POST — check lockout, authenticate, record the attempt, and redirect
           or re-render with error.
    """
    if request.user.is_authenticated:
        return redirect("dashboard:home")

    form = LoginForm(request.POST or None)

    if request.method == "POST":
        if form.is_valid():
            email    = form.cleaned_data["email"]
            password = form.cleaned_data["password"]
            ip       = _client_ip(request)
            ua       = request.META.get("HTTP_USER_AGENT", "")

            # Check lockout BEFORE calling authenticate() — a locked-out
            # email is rejected without ever touching the password hasher,
            # which is what actually stops the brute-force loop rather
            # than just recording it after the fact.
            try:
                check_lockout(email=email)
            except AccountLockedError as exc:
                messages.error(request, str(exc))
                return render(request, "users/login.html", {"form": form})

            user = authenticate(request, username=email, password=password)

            if user is not None:
                if user.is_active:
                    record_login_attempt(
                        email=email, was_successful=True,
                        ip_address=ip, user_agent=ua,
                    )
                    login(request, user)
                    messages.success(request, f"Welcome back, {user.first_name}!")
                    # NOTE (pre-existing, not introduced by this change):
                    # next_url below is not validated as same-site before
                    # being passed to redirect() — flagged in the codebase
                    # audit as an open-redirect gap. Left as-is here since
                    # it's outside this feature's scope (rate limiting /
                    # lockout); tracked as the next Phase 1 item.
                    next_url = (
                        request.POST.get("next")
                        or request.GET.get("next")
                        or "dashboard:home"
                    )
                    return redirect(next_url)
                else:
                    record_login_attempt(
                        email=email, was_successful=False,
                        ip_address=ip, user_agent=ua,
                    )
                    messages.error(
                        request,
                        "Your account has been deactivated. Please contact support."
                    )
            else:
                record_login_attempt(
                    email=email, was_successful=False,
                    ip_address=ip, user_agent=ua,
                )
                messages.error(
                    request,
                    "Invalid email or password. Please try again."
                )
        else:
            messages.error(request, "Please correct the errors below.")

    return render(request, "users/login.html", {"form": form})


def logout_view(request):
    """
    POST only — logs the user out and redirects to login.
    GET requests to /logout/ are ignored (CSRF best practice).
    """
    if request.method == "POST":
        logout(request)
        messages.info(request, "You have been signed out successfully.")
    return redirect("users:login")
