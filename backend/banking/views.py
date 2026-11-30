"""Customer pages for beneficiaries and payment instructions."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from core.forms import AuthorizedForm
from transactions.services import TransactionError
from users.security import client_ip

from .forms import BeneficiaryForm, BeneficiaryPaymentForm, ScheduleForm
from .models import PaymentMandate
from .services import authorize_payment, manage_payment, pay_beneficiary, remove_beneficiary, save_beneficiary


def form_page(request, title, form, submit, *, note="", back="banking:beneficiaries"):
    return render(request, "banking/form.html", {
        "title": title, "form": form, "submit": submit, "note": note, "back": back,
    })


def _beneficiary(request, pk):
    return get_object_or_404(request.user.beneficiaries.select_related("account"), pk=pk, removed_at__isnull=True)


@login_required
def beneficiaries(request):
    rows = request.user.beneficiaries.filter(removed_at__isnull=True).select_related("account")
    query = request.GET.get("q", "").strip()[:100]
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(reference__icontains=query))
    return render(request, "banking/beneficiaries.html", {"beneficiaries": rows, "q": query})


@login_required
def beneficiary_detail(request, pk):
    return render(request, "banking/beneficiary.html", {"beneficiary": _beneficiary(request, pk)})


@login_required
@require_http_methods(["GET", "POST"])
def edit_beneficiary(request, pk=None):
    existing = _beneficiary(request, pk) if pk else None
    initial = {"name": existing.name, "reference": existing.reference, "favourite": existing.favourite} if existing else {}
    form = BeneficiaryForm(request.POST if request.method == "POST" else None, initial=initial, editing=bool(existing))
    if request.method == "POST" and form.is_valid():
        try:
            row = save_beneficiary(user=request.user, pk=pk, **form.cleaned_data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Beneficiary saved.")
            return redirect("banking:beneficiary", pk=row.pk)
    return form_page(request, "Edit beneficiary" if pk else "Add beneficiary", form, "Save beneficiary")


@login_required
@require_POST
def delete_beneficiary(request, pk):
    _beneficiary(request, pk)
    try:
        remove_beneficiary(request.user, pk)
    except TransactionError as exc:
        messages.error(request, str(exc))
        return redirect("banking:beneficiary", pk=pk)
    messages.success(request, "Beneficiary removed and pending instructions cancelled.")
    return redirect("banking:beneficiaries")


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def pay_view(request, pk):
    beneficiary = _beneficiary(request, pk)
    form = BeneficiaryPaymentForm(request.POST if request.method == "POST" else None,
                                  user=request.user, initial={"reference": beneficiary.reference})
    if request.method == "POST" and form.is_valid():
        try:
            data = form.cleaned_data.copy()
            entry = pay_beneficiary(user=request.user, beneficiary_id=pk, source_id=data.pop("source").pk,
                                    address=client_ip(request), **data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Payment posted. Reference {entry.reference_number}.")
            return redirect("transactions:history")
    return form_page(request, f"Pay {beneficiary.name}", form, "Send payment")


@login_required
def payments(request):
    mandates = request.user.payment_mandates.select_related("beneficiary", "source")
    status = request.GET.get("status")
    if status in PaymentMandate.Status.values:
        mandates = mandates.filter(status=status)
    return render(request, "banking/payments.html", {"payments": mandates, "statuses": PaymentMandate.Status.choices,
                                                     "selected_status": status})


@login_required
def payment_detail(request, pk):
    mandate = get_object_or_404(
        request.user.payment_mandates.select_related("beneficiary", "source"), pk=pk,
    )
    return render(request, "banking/payment.html", {
        "payment": mandate, "executions": mandate.executions.select_related("entry"),
        "pin_form": AuthorizedForm(),
    })


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def edit_payment(request, pk=None):
    mandate = get_object_or_404(request.user.payment_mandates, pk=pk) if pk else None
    initial = {"frequency": PaymentMandate.Frequency.ONCE, "beneficiary": request.GET.get("beneficiary")}
    if mandate:
        initial = {name: getattr(mandate, name) for name in ("beneficiary", "source", "amount", "reference",
                                                            "next_run_at", "frequency", "interval_days",
                                                            "ends_on", "max_executions")}
    form = ScheduleForm(request.POST if request.method == "POST" else None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        options = {"beneficiary_id": data.pop("beneficiary").pk, "source_id": data.pop("source").pk}
        try:
            row = authorize_payment(user=request.user, mandate_id=pk, pin=data.pop("pin"), key=data.pop("key"),
                                    address=client_ip(request), data=data, **options)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Payment instruction authorized.")
            return redirect("banking:payment", pk=row.pk)
    return form_page(request, "Edit recurring payment" if pk else "Schedule a payment", form,
                     "Authorize payment", back="banking:payments",
                     note="Future executions use this signed-in authorization. The transaction PIN is checked now.")


@sensitive_post_parameters()
@login_required
@require_POST
def payment_action(request, pk):
    get_object_or_404(request.user.payment_mandates, pk=pk)
    try:
        manage_payment(user=request.user, pk=pk, action=request.POST.get("action"),
                       address=client_ip(request), pin=request.POST.get("pin", ""))
    except TransactionError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Payment instruction updated.")
    return redirect("banking:payment", pk=pk)
