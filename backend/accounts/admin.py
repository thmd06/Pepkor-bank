from django.contrib import admin

from .models import BankAccount


@admin.register(BankAccount)
class BankAccountAdmin(admin.ModelAdmin):
    list_display  = (
        "account_number", "user", "account_type",
        "status", "balance", "currency", "opened_at",
    )
    list_filter   = ("account_type", "status", "currency")
    search_fields = ("account_number", "user__email", "user__first_name", "user__last_name")
    ordering      = ("-opened_at",)
    readonly_fields = ("user", "account_number", "account_type", "status", "balance", "currency",
                       "opened_at", "closed_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    fieldsets = (
        ("Account Info", {
            "fields": ("user", "account_number", "account_type", "status", "branch")
        }),
        ("Financials", {
            "fields": ("balance", "currency", "daily_transfer_limit")
        }),
        ("Timestamps", {
            "fields": ("opened_at", "closed_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )
