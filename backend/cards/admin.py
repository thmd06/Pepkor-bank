from django.contrib import admin, messages

from core.admin import ReadOnlyAdmin
from transactions.services import TransactionError
from users.security import client_ip

from .models import Card, CardEvent, CardPayment, CardRefund
from .security import staff_allowed
from .services import staff_action


@admin.register(Card)
class CardAdmin(ReadOnlyAdmin):
    list_display = ("id", "masked_pan", "form_factor", "status", "expiry_month", "expiry_year", "issued_at")
    list_filter = ("form_factor", "status", "delivery_zone")
    search_fields = ("=id", "=last_four_digits")
    list_select_related = ("account", "user")
    exclude = ("demo_id", "pin_hash", "pin_keyed", "request_key", "request_digest",
               "credit_limit", "available_credit", "card_network")
    actions = ["advance_delivery", "suspend_card"]

    def has_delivery_permission(self, request):
        return staff_allowed(request.user, "advance_delivery")

    def has_card_security_permission(self, request):
        return staff_allowed(request.user, "freeze_customer_card")

    def _run(self, request, queryset, action):
        updated = rejected = 0
        for pk in queryset.values_list("pk", flat=True).iterator():
            try:
                staff_action(actor=request.user, card_id=pk, action=action, address=client_ip(request))
                updated += 1
            except TransactionError:
                rejected += 1
        self.message_user(request, f"{updated} updated. {rejected} ineligible or unavailable.",
                          level=messages.WARNING if rejected else messages.SUCCESS)

    @admin.action(description="Advance simulated delivery by one step", permissions=["delivery"])
    def advance_delivery(self, request, queryset):
        self._run(request, queryset, "delivery")

    @admin.action(description="Suspend selected cards", permissions=["card_security"])
    def suspend_card(self, request, queryset):
        self._run(request, queryset, "freeze")


@admin.register(CardEvent)
class CardEventAdmin(ReadOnlyAdmin):
    list_display = ("card", "action", "state", "actor", "created_at")
    list_filter = ("action", "state")
    list_select_related = ("card", "actor")


@admin.register(CardPayment)
class CardPaymentAdmin(ReadOnlyAdmin):
    list_display = ("reference", "merchant", "channel", "amount", "currency", "status", "decline_reason", "created_at")
    list_filter = ("channel", "status", "decline_reason", "category", "international")
    search_fields = ("=reference", "=merchant_reference", "merchant", "=card__id")
    exclude = ("request_key", "request_digest")
    change_form_template = "admin/cards/cardpayment/change_form.html"

    def change_view(self, request, object_id, form_url="", extra_context=None):
        return super().change_view(request, object_id, form_url, {
            **(extra_context or {}), "can_refund": staff_allowed(request.user, "refund_card_payment"),
        })


@admin.register(CardRefund)
class CardRefundAdmin(ReadOnlyAdmin):
    list_display = ("payment", "amount", "reason", "actor", "created_at")
    list_filter = ("reason",)
    list_select_related = ("payment", "actor")
    exclude = ("request_key",)
