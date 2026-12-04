from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from tracker.models import BankAccount, Expense, Payment

User = get_user_model()


class BankAccountInline(admin.TabularInline):
    model = BankAccount
    extra = 2


class CompanyUserAdmin(UserAdmin):
    """User admin with a Bank Accounts inline so a Company is onboarded on one page."""

    inlines = [BankAccountInline]


admin.site.unregister(User)
admin.site.register(User, CompanyUserAdmin)


@admin.register(BankAccount)
class BankAccountAdmin(admin.ModelAdmin):
    list_display = ("name", "account_number", "balance", "owner")
    list_filter = ("owner",)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("description", "supplier", "amount", "date", "owner")
    list_filter = ("owner",)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """Read-only: every Payment change goes through the Payment lifecycle."""

    list_display = ("expense", "amount", "status", "bank_account", "created_at")
    list_filter = ("status",)
    readonly_fields = ("expense", "amount", "status", "bank_account", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
