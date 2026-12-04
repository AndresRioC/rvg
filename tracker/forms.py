from decimal import Decimal

from django import forms

from tracker.models import BankAccount, Expense, Payment


class BalanceForm(forms.ModelForm):
    """Lets a Company edit only the balance of a Bank Account."""

    class Meta:
        model = BankAccount
        fields = ["balance"]


class ExpenseForm(forms.ModelForm):
    """Create or edit an Expense. The amount must be above zero."""

    class Meta:
        model = Expense
        fields = ["description", "supplier", "amount", "date"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"})}

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount is None or amount <= Decimal("0"):
            raise forms.ValidationError("Amount must be greater than zero.")
        return amount


class PaymentForm(forms.ModelForm):
    """Create or edit a pending Payment's amount.

    The approval checks (amount above zero, within the Outstanding amount and
    the Available balance) live with the Approve action in a later ticket, so
    this form only captures the amount.
    """

    class Meta:
        model = Payment
        fields = ["amount"]
