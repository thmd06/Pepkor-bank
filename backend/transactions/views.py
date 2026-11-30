"""Views for transaction entry and account history."""
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from accounts.models import BankAccount
from users.security import client_ip

from .documents import receipt, statement
from .forms import CategoryForm, DepositForm, HistoryForm, StatementForm, TransferForm
from .history import customer_history, set_label
from .models import Transaction
from .services import TransactionError, execute

Types = Transaction.TransactionType
TOKEN_SALT = "transactions.customer-request"
TEMPLATES = {Types.DEPOSIT: "deposit", Types.WITHDRAWAL: "withdraw", Types.TRANSFER: "transfer"}


@sensitive_post_parameters()
@sensitive_variables("data", "token")
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def transaction_view(request, kind):
    accounts = request.user.bank_accounts.all()
    form_type = TransferForm if kind == Types.TRANSFER else DepositForm
    if request.method == "POST":
        token = request.POST.get("request_token", "")
        try:
            if len(token) > 500:
                raise signing.BadSignature
            actor_id, account_id, token_kind, key = signing.loads(token, salt=TOKEN_SALT, max_age=86400)
            if actor_id != request.user.pk or token_kind != kind:
                raise signing.BadSignature
        except signing.BadSignature:
            messages.error(request, "This transaction form has expired or is invalid. Start a new one.")
            return redirect(request.path)
        account = get_object_or_404(accounts, pk=account_id)
        form = form_type(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                entry = execute(
                    actor=request.user, key=uuid.UUID(key), account_id=account.pk, kind=kind,
                    amount=data["amount"], pin=data["pin"], description=data["description"],
                    recipient=data.get("to_account_number", ""), address=client_ip(request),
                )
            except TransactionError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Transaction complete. Reference {entry.reference_number}.")
                return redirect("dashboard:home")
    else:
        eligible = accounts.filter(status=BankAccount.AccountStatus.ACTIVE).exclude(
            account_type__in=(BankAccount.AccountType.GOAL, BankAccount.AccountType.FIXED),
        )
        chosen = request.GET.get("account")
        if chosen:
            if not chosen.isascii() or not chosen.isdecimal() or len(chosen) > 18:
                raise Http404
            account = get_object_or_404(eligible, pk=int(chosen))
        else:
            account = eligible.filter(account_type=BankAccount.AccountType.CHEQUE).first() or eligible.first()
        if account is None:
            messages.error(request, "You have no active account.")
            return redirect("dashboard:home")
        token = signing.dumps([request.user.pk, account.pk, kind, str(uuid.uuid4())], salt=TOKEN_SALT)
        form = form_type(initial={"request_token": token})

    return render(request, f"transactions/{TEMPLATES[kind]}.html", {"form": form, "account": account})


@login_required
@never_cache
def history_view(request):
    form = HistoryForm(request.GET or None, user=request.user)
    if form.is_bound and not form.is_valid():
        entries = Transaction.objects.none()
    else:
        entries = customer_history(request.user, form.cleaned_data if form.is_bound else {})
    page = Paginator(entries, 20).get_page(request.GET.get("page"))
    parameters = request.GET.copy()
    parameters.pop("page", None)
    return render(request, "transactions/history.html", {
        "transactions": page, "page": page, "form": form, "parameters": parameters.urlencode(),
    })


@login_required
@require_http_methods(["GET", "POST"])
def category_view(request, reference):
    entry = get_object_or_404(Transaction.objects.select_related("account", "label__category"),
                              account__user=request.user, reference_number=reference)
    label = getattr(entry, "label", None)
    initial = {"selection": f"custom:{label.category_id}" if label and label.category_id
               else label.built_in if label else ""}
    form = CategoryForm(request.POST if request.method == "POST" else None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            set_label(request.user, entry, **form.cleaned_data)
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Transaction category saved.")
            return redirect("transactions:history")
    from banking.views import form_page
    return form_page(request, "Categorize transaction", form, "Save category", back="transactions:history")


@login_required
@never_cache
@require_http_methods(["GET"])
def statement_view(request):
    form = StatementForm(request.GET if "download" in request.GET else None, user=request.user,
                         initial={"account": request.GET.get("account")})
    if form.is_bound:
        if form.is_valid():
            data = form.cleaned_data
            output = statement(data["account"], data["start"], data["end"])
            return FileResponse(output, as_attachment=True, filename="pepkorbank-statement.pdf",
                                content_type="application/pdf")
    return render(request, "transactions/statement.html", {"form": form})


@login_required
@never_cache
@require_http_methods(["GET"])
def receipt_view(request, reference):
    entry = get_object_or_404(Transaction.objects.select_related("account__user", "recipient_account__user"),
                              account__user=request.user, reference_number=reference,
                              transaction_type__in=(Types.PAYMENT, Types.TRANSFER),
                              recipient_account__isnull=False, status=Transaction.TransactionStatus.COMPLETED)
    output = receipt(entry)
    return FileResponse(output, as_attachment=True, filename=f"pepkorbank-receipt-{entry.reference_number}.pdf",
                        content_type="application/pdf")
