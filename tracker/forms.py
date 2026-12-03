from django import forms

from tracker.models import BankAccount


class BalanceForm(forms.ModelForm):
    """Lets a Company edit only the balance of a Bank Account."""

    class Meta:
        model = BankAccount
        fields = ["balance"]
