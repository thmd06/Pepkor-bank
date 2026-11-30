from django.contrib import admin

from core.admin import ReadOnlyAdmin

from .models import FinancialOperation, Transaction


@admin.register(Transaction)
class TransactionAdmin(ReadOnlyAdmin):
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
            "fields": ("balance_before", "balance_after")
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


@admin.register(FinancialOperation)
class FinancialOperationAdmin(ReadOnlyAdmin):
    list_display = ("entry", "counter_entry", "actor", "related_loan", "created_at")
    list_select_related = ("entry", "counter_entry", "actor", "related_loan")
    search_fields = ("entry__reference_number", "counter_entry__reference_number")
    exclude = ("request_digest", "idempotency_key")
