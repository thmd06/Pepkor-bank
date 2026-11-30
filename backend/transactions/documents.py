"""Produce owner-scoped simulated statements and receipts."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from accounts.interest import ledger_balance_before

from .history import local_boundaries
from .models import Transaction

NAVY = colors.HexColor("#003366")


def masked(account):
    return f"Account ending {account.account_number[-4:]}"


def money(value):
    return f"R {value:,.2f}" if value is not None else "Unavailable"


def _paragraph(text, styles, style="BodyText"):
    return Paragraph(escape(str(text)), styles[style])


def _render(title, details, rows=None, header=None):
    output = BytesIO()
    styles = getSampleStyleSheet()
    document = SimpleDocTemplate(output, pagesize=A4, rightMargin=32, leftMargin=32, title=title,
                                 author="PepkorBank Simulation")
    contents = [_paragraph("PepkorBank Simulation", styles, "Heading1"), _paragraph(title, styles, "Heading2")]
    for key, value in details:
        contents.append(_paragraph(f"{key}  {value}", styles))
    if rows is not None:
        contents.append(Spacer(1, 12))
        table_rows = [[_paragraph(col, styles) for col in header]]
        table_rows += [[_paragraph(col, styles) for col in row] for row in rows]
        table = Table(table_rows, colWidths=[72, 175, 85, 85, 105], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCEAF8")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F7FC")]),
        ]))
        contents.append(table)
    contents.extend([Spacer(1, 12), _paragraph("This document is from a simulated banking platform.", styles)])
    document.build(contents)
    output.seek(0)
    return output


def statement(account, start, end):
    lower, upper = local_boundaries(start, end)
    opening, closing = ledger_balance_before(account, lower), ledger_balance_before(account, upper)
    rows = account.transactions.filter(
        status=Transaction.TransactionStatus.COMPLETED, created_at__gte=lower, created_at__lt=upper,
    ).order_by("created_at", "pk")
    activity = [
        (timezone.localtime(entry.created_at).strftime("%d %b %Y"),
         f"{entry.reference_number} {entry.description}",
         money(entry.amount) if entry.direction == "Debit" else "",
         money(entry.amount) if entry.direction == "Credit" else "",
         money(entry.balance_after))
        for entry in rows
    ]
    details = [
        ("Account holder", account.user.get_full_name() or "Account holder"),
        ("Account", f"{account.name} · {masked(account)}"),
        ("Period", f"{start:%d %b %Y} to {end:%d %b %Y}"),
        ("Opening balance", money(opening)), ("Closing balance", money(closing)),
        ("Generated", timezone.localtime().strftime("%d %b %Y %H:%M %Z")),
    ]
    if not activity:
        details.append(("Activity", "No posted transactions in this period."))
    if opening is None or closing is None:
        details.append(("Balance note", "A legacy balance snapshot is unavailable for this period."))
    return _render("Account statement", details, activity,
                   ["Date", "Reference and description", "Debit", "Credit", "Running balance"])


def receipt(entry):
    source, target = entry.account, entry.recipient_account
    return _render("Payment receipt", [
        ("Transaction reference", entry.reference_number),
        ("Payment date", timezone.localtime(entry.created_at).strftime("%d %b %Y %H:%M %Z")),
        ("Sender", f"{source.user.get_full_name() or 'Account holder'} · {masked(source)}"),
        ("Recipient", f"{target.user.get_full_name() or 'Account holder'} · {masked(target)}"),
        ("Amount", money(entry.amount)), ("Payment reference", entry.description),
        ("Status", entry.get_status_display()),
    ])
