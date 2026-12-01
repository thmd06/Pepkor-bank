"""Ownership-scoped views for simulated cards."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from transactions.history import local_boundaries
from transactions.services import TransactionError
from users.security import client_ip

from . import authorization, services
from .forms import ControlsForm, HistoryForm, IssueForm, LimitsForm, RefundForm, ReplaceForm, SetPinForm, SimulatorForm, StepUpForm
from .models import Card, CardPayment
from .security import staff_allowed

ST = Card.CardStatus
FORM = Card.FormFactor


def _owned_cards(user):
    return Card.objects.filter(user=user, account__user=user).select_related("account", "user")


def _get_card(request, card_pk):
    return get_object_or_404(_owned_cards(request.user), pk=card_pk)


def _posted(request):
    return request.POST if request.method == "POST" else None


def _form(request, title, form, submit, *, card=None, note="", **extra):
    return render(request, "cards/form.html", {
        "title": title, "form": form, "submit": submit, "card": card, "note": note, **extra,
    })


@login_required
def card_list_view(request):
    return render(request, "cards/card_list.html", {"cards": _owned_cards(request.user)})


@login_required
@never_cache
def card_detail_view(request, card_pk):
    card = _get_card(request, card_pk)
    return render(request, "cards/card_detail.html", {
        "card": card, "usage": authorization.spending_overview(card, timezone.now()),
        "events": card.events.all()[:12], "controls": [(label, getattr(card, field)) for field, label
                                                        in services.CONTROL_FIELDS.items()],
        "simulator": settings.CARD_ENABLE_SIMULATOR and card.status == ST.ACTIVE and not card.has_expired(),
    })


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def issue_view(request, form_factor):
    physical = form_factor == FORM.PHYSICAL
    form = IssueForm(_posted(request), user=request.user, physical=physical)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            card = services.issue_card(
                user=request.user, form_factor=form_factor, account_id=data["account"].pk,
                nickname=data["nickname"], delivery_zone=data.get("delivery_zone", ""),
                pin=data["pin"], key=data["key"], address=client_ip(request),
            )
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Simulated physical card requested." if physical else "Virtual card created.")
            return redirect("cards:tracking" if physical else "cards:detail", card_pk=card.pk)
    title = "Request a physical card" if physical else "Create a virtual card"
    note = ("Choose a fictional delivery option. Staff advance the simulated delivery in Django admin."
            if physical else "Your virtual card is ready to use in the simulator after authorization.")
    return _form(request, title, form, "Request card" if physical else "Create card", note=note)


@login_required
def tracking_view(request, card_pk):
    card = _get_card(request, card_pk)
    if card.form_factor != FORM.PHYSICAL:
        raise Http404
    return render(request, "cards/tracking.html", {"card": card, "events": card.events.all()[:20]})


@login_required
@require_POST
def quick_state_view(request, card_pk, action):
    card = _get_card(request, card_pk)
    try:
        services.change_state(user=request.user, card_id=card.pk, action=action, address=client_ip(request))
    except TransactionError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Card frozen." if action == "freeze" else "Delivery confirmed.")
    return redirect("cards:detail", card_pk=card_pk)


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def state_view(request, card_pk, action):
    card = _get_card(request, card_pk)
    title = {"activate": "Activate card", "unfreeze": "Unfreeze card", "cancel": "Cancel card permanently"}[action]
    form = StepUpForm(_posted(request))
    if request.method == "POST" and form.is_valid():
        try:
            services.change_state(user=request.user, card_id=card.pk, action=action,
                                  pin=form.cleaned_data["pin"], address=client_ip(request))
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Card status updated.")
            return redirect("cards:detail", card_pk=card.pk)
    note = "Cancellation is permanent. Previous payments and refunds remain in your history." if action == "cancel" else ""
    return _form(request, title, form, "Confirm " + action, card=card, note=note, destructive=action == "cancel")


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def replace_view(request, card_pk):
    card = _get_card(request, card_pk)
    renewal = card.has_expired() or card.status == ST.EXPIRED
    form = ReplaceForm(_posted(request), expired=renewal,
                       initial={"reason": Card.ReplacementReason.EXPIRED} if renewal else None)
    if request.method == "POST" and form.is_valid():
        try:
            replacement = services.replace_card(user=request.user, card_id=card.pk, address=client_ip(request),
                                                **form.cleaned_data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Replacement card created.")
            return redirect("cards:tracking" if replacement.form_factor == FORM.PHYSICAL else "cards:detail",
                            card_pk=replacement.pk)
    return _form(request, "Renew expired card" if renewal else "Replace card", form,
                 "Confirm renewal" if renewal else "Confirm replacement", card=card, destructive=True,
                 note="The original card is permanently retired. The replacement uses standard limits and controls.")


@sensitive_post_parameters()
@sensitive_variables("identifier")
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def security_view(request, card_pk):
    card = _get_card(request, card_pk)
    form = StepUpForm(_posted(request))
    if request.method == "POST" and form.is_valid():
        try:
            identifier = services.reveal_identifier(user=request.user, card_id=card.pk,
                                                     pin=form.cleaned_data["pin"], address=client_ip(request))
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            response = render(request, "cards/reveal.html", {"card": card, "identifier": identifier})
            response["Referrer-Policy"] = "no-referrer"
            response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
            return response
    return _form(request, "Card security", form, "Reveal demo identifier", card=card,
                 note="Confirm your transaction PIN to display the fictional identifier once.")


@sensitive_post_parameters()
@sensitive_variables("data")
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def configure_view(request, card_pk, action):
    card = _get_card(request, card_pk)
    if action == "limits":
        form = LimitsForm(_posted(request), initial={k: getattr(card, k) for k in services.LIMIT_FIELDS})
        title, note = "Spending limits", "Daily and monthly limits reset at midnight in South Africa."
    elif action == "controls":
        fields = {k: getattr(card, k) for k in services.CONTROL_FIELDS}
        form = ControlsForm(_posted(request), initial=fields | {"nickname": card.nickname},
                            virtual=card.form_factor == FORM.VIRTUAL)
        title, note = "Payment controls", "Choose the channels this card may use."
    else:
        if card.form_factor != FORM.PHYSICAL:
            raise Http404
        form = SetPinForm(_posted(request))
        title, note = "Set or reset physical card PIN", "Confirm your six-digit transaction PIN to set a new four-digit card PIN."
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.configure_card(user=request.user, card_id=card.pk, action=action, data=data,
                                    pin=data["pin"], new_pin=data.get("new_pin", ""), address=client_ip(request))
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Card settings saved.")
            return redirect("cards:detail", card_pk=card.pk)
    return _form(request, title, form, "Save settings", card=card, note=note)


@sensitive_post_parameters()
@sensitive_variables("data")
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def simulator_view(request, card_pk):
    if not settings.CARD_ENABLE_SIMULATOR:
        raise Http404
    card = _get_card(request, card_pk)
    form = SimulatorForm(_posted(request), virtual=card.form_factor == FORM.VIRTUAL,
                         initial={"currency": "ZAR", "channel": CardPayment.Channel.ONLINE})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            result = authorization.authorize_payment(actor=request.user, card_id=card.pk,
                                                     address=client_ip(request), **data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            return redirect("cards:transaction", reference=result.reference)
    return _form(request, "Simulated merchant payment", form, "Submit simulation", card=card,
                 note="This local simulator affects the linked demo balance. Select a fictional merchant.")


@login_required
@never_cache
def history_view(request):
    rows = CardPayment.objects.filter(card__user=request.user, card__account__user=request.user).select_related(
        "card", "entry",
    ).annotate(refund_count=Count("refunds")).order_by("-created_at", "-pk")
    form = HistoryForm(request.GET or None, user=request.user)
    if form.is_valid():
        data = form.cleaned_data
        start, end = local_boundaries(data["start"], data["end"])
        filters = {"created_at__gte": start, "created_at__lt": end, "merchant__icontains": data["merchant"],
                   "card": data["card"], "status": data["status"], "category": data["category"],
                   "channel": data["channel"], "amount__gte": data["minimum"], "amount__lte": data["maximum"]}
        rows = rows.filter(**{k: v for k, v in filters.items() if v not in (None, "")})
    elif form.is_bound:
        rows = rows.none()
    page = Paginator(rows, 20).get_page(request.GET.get("page"))
    parameters = request.GET.copy()
    parameters.pop("page", None)
    return render(request, "cards/history.html", {"page": page, "form": form, "parameters": parameters.urlencode()})


@login_required
@never_cache
def transaction_view(request, reference):
    row = get_object_or_404(CardPayment.objects.select_related("card", "entry").prefetch_related("refunds__entry"),
                            card__user=request.user, card__account__user=request.user, reference=reference)
    refunded = sum(refund.amount for refund in row.refunds.all())
    return render(request, "cards/transaction.html", {"payment": row, "refunded": refunded})


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def staff_refund_view(request, reference):
    if not staff_allowed(request.user, "refund_card_payment"):
        raise PermissionDenied
    payment = get_object_or_404(CardPayment.objects.select_related("card"),
                                reference=reference, status=CardPayment.Status.CAPTURED)
    form = RefundForm(_posted(request))
    if request.method == "POST" and form.is_valid():
        try:
            authorization.refund_payment(actor=request.user, payment_id=payment.pk,
                                         address=client_ip(request), **form.cleaned_data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Simulated refund posted.")
            return redirect("admin:cards_cardpayment_change", object_id=payment.pk)
    return _form(request, "Refund simulated card payment", form, "Post refund", admin_payment=payment,
                 note=f"Captured amount R{payment.amount:,.2f}. The refund goes to the original linked account.")
