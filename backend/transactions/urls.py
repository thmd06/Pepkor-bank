from django.urls import path
from . import views
from .models import Transaction

app_name = "transactions"

urlpatterns = [
    path("deposit/", views.transaction_view, {"kind": Transaction.TransactionType.DEPOSIT}, name="deposit"),
    path("withdraw/", views.transaction_view, {"kind": Transaction.TransactionType.WITHDRAWAL}, name="withdraw"),
    path("transfer/", views.transaction_view, {"kind": Transaction.TransactionType.TRANSFER}, name="transfer"),
    path("history/",  views.history_view,  name="history"),
    path("history/<uuid:reference>/category/", views.category_view, name="category"),
    path("receipts/<uuid:reference>/", views.receipt_view, name="receipt"),
    path("statements/", views.statement_view, name="statement"),
]
