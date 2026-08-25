"""
cards/views.py — Thin views. All logic delegated to services.py.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from .forms import SetPinForm
from .models import Card
from .services import (
    CardError,
    activate_card,
    block_card,
    set_pin,
    toggle_contactless,
    toggle_international,
    toggle_online,
    unblock_card,
)


def _get_user_card(request, card_pk):
    """Return a card that belongs to the logged-in user or 404."""
    return get_object_or_404(Card, pk=card_pk, user=request.user)


# ── Card list ─────────────────────────────────────────────────────────────────

@login_required
def card_list_view(request):
    cards = Card.objects.filter(user=request.user).select_related("account")
    return render(request, "cards/card_list.html", {"cards": cards})


# ── Card detail ───────────────────────────────────────────────────────────────

@login_required
def card_detail_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    return render(request, "cards/card_detail.html", {"card": card})


# ── Activate ──────────────────────────────────────────────────────────────────

@login_required
def activate_card_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    if request.method == "POST":
        try:
            activate_card(card=card)
            messages.success(request, f"Card ****{card.last_four_digits} has been activated.")
        except CardError as e:
            messages.error(request, str(e))
    return redirect("cards:detail", card_pk=card.pk)


# ── Block / Unblock ───────────────────────────────────────────────────────────

@login_required
def block_card_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    if request.method == "POST":
        try:
            block_card(card=card)
            messages.success(request, f"Card ****{card.last_four_digits} has been blocked.")
        except CardError as e:
            messages.error(request, str(e))
    return redirect("cards:detail", card_pk=card.pk)


@login_required
def unblock_card_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    if request.method == "POST":
        try:
            unblock_card(card=card)
            messages.success(request, f"Card ****{card.last_four_digits} has been unblocked.")
        except CardError as e:
            messages.error(request, str(e))
    return redirect("cards:detail", card_pk=card.pk)


# ── Toggles ───────────────────────────────────────────────────────────────────

@login_required
def toggle_contactless_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    if request.method == "POST":
        try:
            toggle_contactless(card=card)
            state = "enabled" if card.contactless_enabled else "disabled"
            messages.success(request, f"Contactless payments {state}.")
        except CardError as e:
            messages.error(request, str(e))
    return redirect("cards:detail", card_pk=card.pk)


@login_required
def toggle_online_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    if request.method == "POST":
        try:
            toggle_online(card=card)
            state = "enabled" if card.online_transactions_enabled else "disabled"
            messages.success(request, f"Online transactions {state}.")
        except CardError as e:
            messages.error(request, str(e))
    return redirect("cards:detail", card_pk=card.pk)


@login_required
def toggle_international_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    if request.method == "POST":
        try:
            toggle_international(card=card)
            state = "enabled" if card.international_enabled else "disabled"
            messages.success(request, f"International transactions {state}.")
        except CardError as e:
            messages.error(request, str(e))
    return redirect("cards:detail", card_pk=card.pk)


# ── PIN ───────────────────────────────────────────────────────────────────────

@login_required
def set_pin_view(request, card_pk):
    card = _get_user_card(request, card_pk)
    form = SetPinForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            set_pin(card=card, new_pin=form.cleaned_data["new_pin"])
            messages.success(request, "PIN set successfully.")
            return redirect("cards:detail", card_pk=card.pk)
        except CardError as e:
            messages.error(request, str(e))

    return render(request, "cards/set_pin.html", {"form": form, "card": card})