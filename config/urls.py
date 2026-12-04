from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from tracker import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("bank-accounts/", views.bank_accounts, name="bank-accounts"),
    path("bank-accounts/<int:pk>/edit/", views.bank_account_edit, name="bank-account-edit"),
    path("expenses/", views.expenses, name="expenses"),
    path("expenses/new/", views.expense_create, name="expense-create"),
    path("expenses/<int:pk>/edit/", views.expense_edit, name="expense-edit"),
    path("expenses/<int:pk>/delete/", views.expense_delete, name="expense-delete"),
    path("expenses/<int:expense_pk>/pay/", views.payment_create, name="payment-create"),
    path("payments/<int:pk>/edit/", views.payment_edit, name="payment-edit"),
    path("payments/<int:pk>/approve/", views.payment_approve, name="payment-approve"),
    path("payments/<int:pk>/make/", views.payment_make, name="payment-make"),
    path("payments/<int:pk>/cancel/", views.payment_cancel, name="payment-cancel"),
    path("payments/<int:pk>/delete/", views.payment_delete, name="payment-delete"),
    path("overview/", views.overview, name="overview"),
    path("", views.home, name="home"),
]
