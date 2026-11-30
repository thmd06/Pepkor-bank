from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin, UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.db import transaction
from django.utils import timezone

from core.admin import ReadOnlyAdmin

from .models import LoginAttempt, SecurityEvent, User
from .security import audit, client_ip


admin.site.unregister(Group)


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin):
    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    # Columns shown in the user list
    list_display = (
        "email", "first_name", "last_name",
        "phone_number", "kyc_status", "is_active", "is_staff", "date_joined",
    )
    list_filter  = ("kyc_status", "is_active", "is_staff", "is_superuser")
    search_fields = ("email", "first_name", "last_name", "phone_number", "id_number")
    ordering     = ("-date_joined",)

    # Override the default fieldsets to include our custom fields
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Profile", {
            "fields": (
                "phone_number", "date_of_birth", "id_number",
                "profile_picture", "address",
            )
        }),
        ("KYC", {
            "fields": ("kyc_status", "kyc_verified_at")
        }),
    )

    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("Profile", {
            "fields": ("email", "first_name", "last_name", "phone_number")
        }),
    )

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change:
            current = User.objects.select_for_update().get(pk=obj.pk)
            for field in ("email_verified_at", "totp_secret", "totp_last_step",
                          "phone_verified_at", "two_step_method", "transaction_pin_hash",
                          "security_version", "password"):
                setattr(obj, field, getattr(current, field))
            if current.email != obj.email:
                obj.email_verified_at = None
            if current.phone_number != obj.phone_number:
                obj.phone_verified_at = None
            if {"email", "phone_number", "is_active", "is_staff", "is_superuser", "groups",
                "user_permissions"}.intersection(form.changed_data):
                obj.security_version += 1
                current.browser_sessions.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
                audit("admin_user_security_changed", user=current, actor=request.user, address=client_ip(request))
        super().save_model(request, obj, form, change)

    @transaction.atomic
    def user_change_password(self, request, id, form_url=""):
        response = super().user_change_password(request, id, form_url)
        if request.method == "POST" and response.status_code == 302:
            user = self.get_object(request, id)
            if user is not None and self.has_change_permission(request, user):
                user.browser_sessions.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
                audit("admin_password_changed", user=user, actor=request.user, address=client_ip(request))
        return response


@admin.register(LoginAttempt)
class LoginAttemptAdmin(ReadOnlyAdmin):
    """
    Read-only audit log. Staff can review login history and see who's
    currently locked out, but can never create or edit an attempt record —
    an editable audit trail isn't an audit trail.
    """
    list_display = ("email", "was_successful", "ip_address", "created_at")
    list_filter = ("was_successful",)
    search_fields = ("email", "ip_address")
    ordering = ("-created_at",)
    readonly_fields = ("email", "was_successful", "ip_address", "user_agent", "created_at")

@admin.register(SecurityEvent)
class SecurityEventAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "event", "user", "actor", "ip_address")
    list_filter = ("event",)
    list_select_related = ("user", "actor")
    search_fields = ("user__email", "actor__email", "ip_address")
