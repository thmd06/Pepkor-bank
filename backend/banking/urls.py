from django.urls import path

from . import views

app_name = "banking"

urlpatterns = [
    path("beneficiaries/", views.beneficiaries, name="beneficiaries"),
    path("beneficiaries/add/", views.edit_beneficiary, name="beneficiary_add"),
    path("beneficiaries/<int:pk>/", views.beneficiary_detail, name="beneficiary"),
    path("beneficiaries/<int:pk>/edit/", views.edit_beneficiary, name="beneficiary_edit"),
    path("beneficiaries/<int:pk>/remove/", views.delete_beneficiary, name="beneficiary_remove"),
    path("beneficiaries/<int:pk>/pay/", views.pay_view, name="beneficiary_pay"),
    path("payments/", views.payments, name="payments"),
    path("payments/new/", views.edit_payment, name="payment_new"),
    path("payments/<int:pk>/", views.payment_detail, name="payment"),
    path("payments/<int:pk>/edit/", views.edit_payment, name="payment_edit"),
    path("payments/<int:pk>/action/", views.payment_action, name="payment_action"),
]
