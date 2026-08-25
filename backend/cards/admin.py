from django.contrib import admin

from .models import Card


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    list_display  = (
        "masked_pan", "user", "card_type", "card_network",
        "status", "expiry_month", "expiry_year", "issued_at",
    )
    list_filter   = ("card_type", "card_network", "status")
    search_fields = ("last_four_digits", "user__email", "user__first_name", "user__last_name")
    ordering      = ("-issued_at",)
    readonly_fields = ("issued_at", "activated_at", "last_used_at", "updated_at")

    # Never expose the PIN hash in the form
    exclude = ("pin_hash",)

    fieldsets = (
        ("Card Info", {
            "fields": (
                "user", "account", "card_type", "card_network",
                "last_four_digits", "expiry_month", "expiry_year", "status",
            )
        }),
        ("Credit Settings", {
            "fields": ("credit_limit", "available_credit"),
            "classes": ("collapse",),
        }),
        ("Transaction Controls", {
            "fields": (
                "contactless_enabled",
                "online_transactions_enabled",
                "international_enabled",
            )
        }),
        ("Timestamps", {
            "fields": ("issued_at", "activated_at", "last_used_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )
