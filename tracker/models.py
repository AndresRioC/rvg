from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum


class BankAccount(models.Model):
    """An account of the Company that holds money."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bank_accounts",
    )
    name = models.CharField(max_length=200)
    account_number = models.CharField(max_length=50)
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    def __str__(self):
        return f"{self.name} ({self.account_number})"


class Expense(models.Model):
    """A cost the Company has incurred, such as a supplier invoice."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="expenses",
    )
    description = models.CharField(max_length=200)
    supplier = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()

    def __str__(self):
        return f"{self.description} ({self.supplier})"

    def outstanding_amount(self):
        """The part of the Expense not yet covered by Made Payments.

        Payments arrive in a later ticket; for now nothing is Made, so the
        Outstanding amount equals the Expense amount.
        """
        return self.amount.quantize(Decimal("0.01"))


def available_balance(user):
    """Total of the Company's Bank Account balances.

    Payments start reducing this in later tickets; for now it is just the
    sum of the Company's own Bank Account balances.
    """
    total = BankAccount.objects.filter(owner=user).aggregate(total=Sum("balance"))["total"]
    total = total if total is not None else Decimal("0.00")
    return total.quantize(Decimal("0.01"))
