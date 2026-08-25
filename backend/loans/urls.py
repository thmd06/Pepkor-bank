from django.urls import path
from . import views

app_name = "loans"

urlpatterns = [
    path("loans/",              views.loan_list_view,   name="list"),
    path("loans/apply/",        views.loan_apply_view,  name="apply"),
    path("loans/<int:loan_pk>/", views.loan_detail_view, name="detail"),
]