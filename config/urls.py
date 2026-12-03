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
    path("", views.home, name="home"),
]
