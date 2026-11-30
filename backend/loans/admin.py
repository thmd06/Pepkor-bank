"""
loans/admin.py — Admin with approve/reject actions.
"""
from django.contrib import admin, messages
from django.utils.html import format_html
from core.admin import ReadOnlyAdmin

from .models import Loan, LoanRepayment
from .services import LoanError, approve_and_disburse, mark_under_review, reject_loan


class LoanRepaymentInline(admin.TabularInline):
    model = LoanRepayment
    extra = 0
    readonly_fields = (
        "instalment_number", "due_date", "amount_due",
        "amount_paid", "status", "paid_at",
    )
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = (
        "id", "user", "loan_type", "principal_amount",
        "interest_rate", "term_months", "monthly_instalment",
        "status_badge", "applied_at",
    )
    list_filter = ("status", "loan_type")
    search_fields = ("user__email", "user__first_name", "user__last_name")
    readonly_fields = (
        "applied_at", "approved_at", "disbursed_at",
        "monthly_instalment", "total_repayable", "status", "user", "account", "loan_type",
        "principal_amount", "interest_rate", "term_months", "outstanding_balance",
        "due_date", "settled_at",
    )
    inlines = [LoanRepaymentInline]
    actions = ["action_approve", "action_reject", "action_under_review"]

    def status_badge(self, obj):
        colours = {
            "APPLIED": "#fd7e14",
            "UNDER_REVIEW": "#0dcaf0",
            "APPROVED": "#198754",
            "REJECTED": "#dc3545",
            "ACTIVE": "#0d6efd",
            "SETTLED": "#6c757d",
            "DEFAULTED": "#212529",
        }
        colour = colours.get(obj.status, "#6c757d")
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;'
            'border-radius:4px;font-size:0.8rem;">{}</span>',
            colour, obj.get_status_display(),
        )
    status_badge.short_description = "Status"

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_disburse_permission(self, request):
        return request.user.has_perm("loans.disburse_loan")

    @admin.action(description="✅ Approve and disburse selected loans", permissions=["disburse"])
    def action_approve(self, request, queryset):
        for loan in queryset:
            try:
                loan = approve_and_disburse(loan=loan, actor=request.user)
                self.message_user(
                    request,
                    f"Loan #{loan.pk} approved and disbursed — R{loan.principal_amount} → account {loan.account.account_number}",
                    messages.SUCCESS,
                )
            except LoanError as e:
                self.message_user(request, f"Loan #{loan.pk}: {e}", messages.ERROR)

    @admin.action(description="❌ Reject selected loans", permissions=["change"])
    def action_reject(self, request, queryset):
        for loan in queryset:
            try:
                reject_loan(loan=loan, actor=request.user, reason="Rejected by administrator.")
                self.message_user(request, f"Loan #{loan.pk} rejected.", messages.WARNING)
            except LoanError as e:
                self.message_user(request, f"Loan #{loan.pk}: {e}", messages.ERROR)

    @admin.action(description="🔍 Mark selected loans as Under Review", permissions=["change"])
    def action_under_review(self, request, queryset):
        updated = mark_under_review(loans=queryset, actor=request.user)
        self.message_user(request, f"{updated} loan(s) marked as Under Review.", messages.INFO)


@admin.register(LoanRepayment)
class LoanRepaymentAdmin(ReadOnlyAdmin):
    list_display = ("loan", "instalment_number", "due_date", "amount_due", "amount_paid", "status")
    list_filter = ("status",)
    readonly_fields = ("loan", "instalment_number", "due_date", "amount_due")
