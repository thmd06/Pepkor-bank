from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import LoginAttempt, User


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


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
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

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
