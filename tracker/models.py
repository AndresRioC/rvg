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

    def made_amount(self):
        """Total of this Expense's Made Payments."""
        total = self.payments.filter(status=Payment.MADE).aggregate(
            total=Sum("amount")
        )["total"]
        total = total if total is not None else Decimal("0.00")
        return total.quantize(Decimal("0.01"))

    def outstanding_amount(self):
        """The part of the Expense not yet covered by Made Payments."""
        return (self.amount - self.made_amount()).quantize(Decimal("0.01"))

    def made_payments(self):
        """This Expense's Made Payments, newest first."""
        return self.payments.filter(status=Payment.MADE).order_by("-updated_at")

    def has_made_payment(self):
        """True when any Payment against this Expense has been Made."""
        return self.payments.filter(status=Payment.MADE).exists()

    def is_paid(self):
        """True when Made Payments cover the whole Expense amount."""
        return self.has_made_payment() and self.outstanding_amount() <= Decimal("0.00")

    def open_payment(self):
        """The Expense's one open (pending or Approved) Payment, or None.

        An Expense has at most one open Payment at a time, so this returns a
        single Payment rather than a list.
        """
        return self.payments.filter(status__in=Payment.OPEN_STATUSES).first()

    def approved_amount(self):
        """Total of this Expense's Approved (not yet Made) Payments.

        An Expense has at most one open Payment at a time, so this is the
        amount of its single Approved Payment, or zero when none is Approved.
        """
        total = self.payments.filter(status=Payment.APPROVED).aggregate(
            total=Sum("amount")
        )["total"]
        total = total if total is not None else Decimal("0.00")
        return total.quantize(Decimal("0.01"))

    def has_approved_payment(self):
        """True when an Approved Payment holds against this Expense."""
        return self.payments.filter(status=Payment.APPROVED).exists()


class Payment(models.Model):
    """Money the Company pays out to settle part or all of one Expense.

    It moves from pending to Approved, then to either Made or Canceled.
    Made and Canceled are terminal. A Canceled Payment releases its hold on
    the Available balance and leaves every Bank Account balance unchanged.
    """

    PENDING = "pending"
    APPROVED = "approved"
    MADE = "made"
    CANCELED = "canceled"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (APPROVED, "Approved"),
        (MADE, "Made"),
        (CANCELED, "Canceled"),
    ]
    # "Open" means the Payment still ties up the Expense: pending or Approved.
    OPEN_STATUSES = (PENDING, APPROVED)

    expense = models.ForeignKey(
        Expense,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    # Filled in only once the Payment is Made (a later ticket).
    bank_account = models.ForeignKey(
        BankAccount,
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_status_display()} Payment of {self.amount}"


def available_balance(user):
    """The Company's Available balance.

    Total of the Company's own Bank Account balances minus the Approved
    Payments not yet Made (their amounts are held). May go negative, which
    is shown as a shortfall. Making a Payment releases its hold in a later
    ticket.
    """
    total = BankAccount.objects.filter(owner=user).aggregate(total=Sum("balance"))["total"]
    total = total if total is not None else Decimal("0.00")
    held = Payment.objects.filter(
        expense__owner=user, status=Payment.APPROVED
    ).aggregate(total=Sum("amount"))["total"]
    held = held if held is not None else Decimal("0.00")
    return (total - held).quantize(Decimal("0.01"))
