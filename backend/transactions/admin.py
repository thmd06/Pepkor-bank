from django.contrib import admin

from .models import Transaction


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display  = (
        "reference_number", "account", "transaction_type",
        "status", "amount", "balance_after", "created_at",
    )
    list_filter   = ("transaction_type", "status")
    search_fields = (
        "reference_number", "account__account_number",
        "recipient_account__account_number", "description",
    )
    ordering      = ("-created_at",)
    readonly_fields = ("reference_number", "created_at", "updated_at")

    fieldsets = (
        ("Transaction", {
            "fields": (
                "reference_number", "account", "recipient_account",
                "transaction_type", "status", "amount", "description",
            )
        }),
        ("Balance Snapshot", {
            "fields": ("balance_after",)
        }),
        ("Related Objects", {
            "fields": ("related_loan", "related_card"),
            "classes": ("collapse",),
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )
