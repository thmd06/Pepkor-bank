"""Authentication, contact verification and session management views."""
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import SuspiciousFileOperation, ValidationError
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from . import auth_flow
from .contacts import contact_value, find_contact, preferred_channel
from .forms import (
    CodeForm, ContactForm, IdentifierForm, LegacyProofForm, LoginForm, MigrationMethodForm,
    PasswordRecoveryForm, RegistrationForm, SecurityChangeForm,
)
from .models import User
from .security import RateLimited, SecurityError, audit, audit_throttled_login, client_ip, reserve
from .services import AccountLockedError, UserCreationError, authenticate_password, create_user


def _login_destination(request):
    target = request.POST.get("next") or request.GET.get("next")
    if target and target.startswith(("/", "http://", "https://")) and url_has_allowed_host_and_scheme(
        url=target, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return target
    return ""


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been signed out successfully.")
    return redirect("users:login")


@never_cache
def admin_login_view(request):
    target = _login_destination(request) or reverse("admin:index")
    return redirect(f"{reverse('users:login')}?{urlencode({'next': target})}")


@login_required
@never_cache
@require_http_methods(["GET", "HEAD"])
def profile_picture_view(request, filename):
    users = User.objects.all()
    if not request.user.is_staff or not request.user.has_perm("users.view_user"):
        users = users.filter(pk=request.user.pk)
    owner = users.filter(profile_picture=f"profile_pictures/{filename}").first()
    if not owner:
        raise Http404
    try:
        picture = owner.profile_picture.open("rb")
    except (FileNotFoundError, SuspiciousFileOperation):
        raise Http404 from None
    return FileResponse(picture, as_attachment=True, content_type="application/octet-stream")


@login_required
@never_cache
@require_http_methods(["GET"])
def security_view(request):
    now = timezone.now()
    return render(request, "users/security.html", {
        "sessions": request.user.browser_sessions.filter(
            revoked_at__isnull=True, expires_at__gt=now, security_version=request.user.security_version,
        ).order_by("-created_at"),
        "current_session": request.security_session,
    })


@login_required
@require_POST
def revoke_session_view(request, session_id):
    current = request.security_session
    with transaction.atomic():
        target = get_object_or_404(request.user.browser_sessions, pk=session_id)
        changed = request.user.browser_sessions.filter(
            pk=target.pk, revoked_at__isnull=True,
        ).update(revoked_at=timezone.now())
        if changed:
            audit("session_revoked", user=request.user, address=client_ip(request))
    if current.pk == target.pk:
        return logout_view(request)
    messages.success(request, "Session signed out.")
    return redirect("users:security")


def _use_post(request):
    return request.POST if request.method == "POST" else None


def _advance(request, context, user):
    if user.totp_secret and not context.get("legacy_proven"):
        return redirect("users:legacy_migration")
    if not user.contacts_verified:
        return redirect("users:verify_contacts")
    if user.totp_secret:
        return redirect("users:legacy_method")
    if user.two_step_method or user.is_staff:
        channel = preferred_channel(user)
        try:
            auth_flow.request_code(request, user, context, channel, contact_value(user, channel), "login")
        except RateLimited as exc:
            messages.info(request, str(exc))
        return redirect("users:login_factor")
    if auth_flow.complete_sign_in(request, context):
        return redirect(context["next"] or "dashboard:home")
    return redirect("users:login")


@sensitive_post_parameters()
@sensitive_variables("data")
@never_cache
@require_http_methods(["GET", "POST"])
def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = RegistrationForm(_use_post(request))
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            reserve(("signup-ip", client_ip(request), 10, 900))
            user = create_user(
                email=data["email"], password=data["password1"], first_name=data["first_name"],
                last_name=data["last_name"], phone_number=data["phone_number"],
            )
        except UserCreationError as exc:
            if str(exc) == "An account with this email address already exists.":
                request.session.cycle_key()
                request.session["sign_in"] = auth_flow.new_context(None) | {
                    "draft": {"email": data["email"], "sms": data["phone_number"]},
                }
                return redirect("users:verify_contacts")
            form.add_error(None, str(exc))
        except RateLimited as exc:
            form.add_error(None, str(exc))
        else:
            auth_flow.start_login(request, user)
            return redirect("users:verify_contacts")
    return render(request, "users/register.html", {"form": form})


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request):
    destination = _login_destination(request)
    if request.user.is_authenticated:
        return redirect(destination if request.user.is_staff and destination else "dashboard:home")
    posted = _use_post(request)
    if posted is not None and "identifier" not in posted and "email" in posted:
        posted = posted.copy()
        posted["identifier"] = posted["email"]
    form = LoginForm(posted)
    if request.method == "POST" and form.is_valid():
        request.session.pop("sign_in", None)
        channel, identifier = form.cleaned_data["identifier"]
        try:
            user = authenticate_password(request, identifier, form.cleaned_data["password"], channel=channel)
        except (AccountLockedError, RateLimited) as exc:
            audit_throttled_login(client_ip(request))
            messages.error(request, str(exc))
        else:
            if user:
                auth_flow.start_login(request, user, destination)
                return _advance(request, request.session["sign_in"], user)
            messages.error(request, "Invalid sign-in details. Please try again.")
    return render(request, "users/login.html", {"form": form, "next_url": destination})


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def legacy_migration_view(request):
    context = request.session.get("sign_in")
    user = auth_flow.pending_user(context)
    if not user or not user.totp_secret:
        return redirect("users:login")
    if context.get("legacy_proven"):
        return _advance(request, context, user)
    form = LegacyProofForm(_use_post(request))
    if request.method == "POST" and form.is_valid():
        try:
            if auth_flow.prove_legacy(request, context, form.cleaned_data["code"]):
                return _advance(request, context, user)
            form.add_error("code", "The migration proof is invalid or has expired.")
        except RateLimited as exc:
            form.add_error(None, str(exc))
    return _simple(request, "Move to contact verification", form, "Continue",
                   instructions="Confirm your previous authenticator once to move to email or SMS verification.")


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def legacy_method_view(request):
    context = request.session.get("sign_in")
    user = auth_flow.pending_user(context)
    if not user or not user.totp_secret or not context.get("legacy_proven") or not user.contacts_verified:
        return redirect("users:login")
    sending = request.method == "POST" and request.POST.get("action") == "send"
    method_form = MigrationMethodForm(request.POST if sending else None,
                                      initial={"channel": context.get("migration_channel", "email")})
    code_form = CodeForm(request.POST if request.method == "POST" and not sending else None)
    try:
        if sending and method_form.is_valid():
            channel = method_form.cleaned_data["channel"]
            auth_flow.request_code(request, user, context, channel, contact_value(user, channel), "migrate")
            context["migration_channel"] = channel
            request.session["sign_in"] = context
            return redirect("users:legacy_method")
        if request.method == "POST" and not sending and code_form.is_valid():
            if auth_flow.finish_legacy_migration(request, context, code_form.cleaned_data["code"]):
                return redirect(context["next"] or "dashboard:home")
            code_form.add_error("code", "This code is invalid or expired.")
    except RateLimited as exc:
        messages.error(request, str(exc))
    return render(request, "users/legacy_method.html", {"method_form": method_form, "code_form": code_form,
                  "sent": bool(context.get("migration_channel"))})


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def verify_contacts_view(request):
    context = request.session.get("sign_in")
    user = auth_flow.pending_user(context)
    draft = context.get("draft") if context and context["until"] > timezone.now().timestamp() else None
    if not user and not draft:
        return redirect("users:login")
    if user and (user.contacts_verified or (user.totp_secret and not context.get("legacy_proven"))):
        return _advance(request, context, user)

    selected = request.POST.get("channel")
    action = request.POST.get("action")
    sections = []
    for channel, title in (("email", "Email address"), ("sms", "Phone number")):
        verified = user and bool(contact_value(user, channel))
        target = context.get(f"target_{channel}")
        initial = target or (contact_value(user, channel, verified=False) if user else draft[channel])
        send_form = ContactForm(request.POST if selected == channel and action == "send" else None,
                                channel=channel, initial={"value": initial}, auto_id=f"id_{channel}_%s")
        code_form = CodeForm(request.POST if selected == channel and action == "verify" else None,
                             auto_id=f"id_{channel}_%s")
        if not verified and selected == channel:
            try:
                if action == "send" and send_form.is_valid():
                    destination = send_form.cleaned_data["value"]
                    auth_flow.request_code(request, user, context, channel, destination, "onboard")
                    context[f"target_{channel}"] = destination
                    request.session["sign_in"] = context
                    messages.info(request, "If the contact is eligible, a verification code will arrive shortly.")
                    return redirect("users:verify_contacts")
                if action == "verify" and code_form.is_valid():
                    if auth_flow.verify_onboarding(request, context, channel, code_form.cleaned_data["code"]):
                        user.refresh_from_db()
                        return _advance(request, context, user)
                    code_form.add_error("code", "This code is unavailable, invalid or expired.")
            except RateLimited as exc:
                (send_form if action == "send" else code_form).add_error(None, str(exc))
        sections.append({"channel": channel, "title": title, "verified": verified, "sent": bool(target),
                         "target": initial, "send_form": send_form, "code_form": code_form})
    return render(request, "users/verify_contacts.html", {"sections": sections})


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def login_factor_view(request):
    context = request.session.get("sign_in")
    user = auth_flow.pending_user(context)
    if not user or user.totp_secret or not user.contacts_verified or not (user.two_step_method or user.is_staff):
        return redirect("users:login")
    channel = preferred_channel(user)
    form = CodeForm(_use_post(request) if request.POST.get("action") != "send" else None)
    if request.method == "POST":
        try:
            if request.POST.get("action") == "send":
                auth_flow.request_code(request, user, context, channel, contact_value(user, channel), "login")
                messages.info(request, "If eligible, your code will arrive shortly.")
                return redirect("users:login_factor")
            if form.is_valid():
                if auth_flow.complete_sign_in(request, context, form.cleaned_data["code"]):
                    return redirect(context["next"] or "dashboard:home")
                form.add_error("code", "This code is invalid or expired.")
        except RateLimited as exc:
            messages.error(request, str(exc))
    return _simple(request, "Confirm sign-in", form, "Sign in", resend=True,
                   instructions=f"Enter the code sent to your verified {'email' if channel == 'email' else 'phone'}.")


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def password_recovery_view(request):
    form = IdentifierForm(_use_post(request))
    if request.method == "POST" and form.is_valid():
        channel, target = form.cleaned_data["identifier"]
        user = find_contact(channel, target)
        eligible = user if user and user.is_active and contact_value(user, channel) else None
        context = auth_flow.new_context(eligible) | {"channel": channel, "target": target}
        try:
            auth_flow.request_code(request, eligible, context, channel, target, "reset")
        except RateLimited:
            pass
        request.session["password_recovery"] = context
        messages.info(request, "If the contact is eligible, a recovery code will arrive shortly.")
        return redirect("users:recovery_confirm")
    return _simple(request, "Reset your password", form, "Send code")


@sensitive_post_parameters()
@sensitive_variables("data")
@never_cache
@require_http_methods(["GET", "POST"])
def reset_confirm_view(request):
    context = request.session.get("password_recovery")
    if not context:
        return redirect("users:password_recovery")
    form = PasswordRecoveryForm(_use_post(request) if request.POST.get("action") != "send" else None)
    if request.method == "POST":
        try:
            if request.POST.get("action") == "send":
                user = auth_flow.pending_user(context)
                if user and contact_value(user, context["channel"]).lower() != context["target"].lower():
                    user = None
                auth_flow.request_code(request, user, context, context["channel"], context["target"], "reset")
                return redirect("users:recovery_confirm")
            if form.is_valid():
                data = form.cleaned_data
                if auth_flow.reset_password(request, context, data["code"], data["password"]):
                    logout(request)
                    messages.success(request, "Password updated. Sign in with your new password.")
                    return redirect("users:login")
                form.add_error("code", "This code is invalid or expired.")
        except RateLimited:
            messages.info(request, "Please wait before trying again.")
        except ValidationError as exc:
            form.add_error("password", exc)
    return _simple(request, "Enter your recovery code", form, "Reset password", resend=True)


@sensitive_post_parameters()
@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def security_change_view(request, action):
    titles = {"method": "Sign-in verification", "email": "Change email",
              "sms": "Change phone number", "pin": "Transaction PIN"}
    form = SecurityChangeForm(_use_post(request), action=action, staff=request.user.is_staff,
                              initial={"value": (preferred_channel(request.user) if request.user.is_staff
                                                 else request.user.two_step_method) if action == "method" else ""})
    if request.method == "POST" and form.is_valid():
        try:
            auth_flow.start_security_change(request, action, form.cleaned_data)
        except SecurityError as exc:
            form.add_error(None, str(exc))
        else:
            return redirect("users:security_confirm")
    return _simple(request, titles[action], form, "Continue", security_page=True)


@sensitive_post_parameters()
@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def security_confirm_view(request):
    context = request.session.get("security_change")
    if not context or not auth_flow.pending_user(context) or context["session"] != str(request.security_session.pk):
        return redirect("users:security")
    stage = context["stage"]
    form = CodeForm(_use_post(request) if request.POST.get("action") != "send" else None)
    if request.method == "POST":
        try:
            if request.POST.get("action") == "send":
                new_contact = stage == "new"
                channel = context["action"] if new_contact else context["channel"]
                target = context["value"] if new_contact else contact_value(request.user, channel)
                auth_flow.request_code(request, request.user, context, channel, target,
                                       "replace" if new_contact else "security")
                messages.info(request, "If eligible, your code will arrive shortly.")
                return redirect("users:security_confirm")
            if form.is_valid():
                result = auth_flow.confirm_security_change(request, context, form.cleaned_data["code"])
                if result is None:
                    return redirect("users:security_confirm")
                if result:
                    request.session.pop("security_change", None)
                    messages.success(request, "Security settings saved.")
                    return redirect("users:security")
                form.add_error("code", "This code is unavailable, invalid or expired.")
        except SecurityError as exc:
            messages.error(request, str(exc))
    return _simple(request, "Confirm security change", form, "Confirm", security_page=True, resend=True,
                   instructions="Send a code to your new contact and enter it below." if stage == "new"
                   else "Enter the code sent to your current verified contact.")


def _simple(request, title, form, submit, **context):
    return render(request, "users/security_form.html", {"title": title, "form": form, "submit": submit, **context})
