from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q, Sum


class PaymentRefused(Exception):
    """A Payment lifecycle step was refused; the message is shown to the Company."""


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

    def active_payment(self):
        """The Expense's Active Payment (pending or Approved), or None."""
        return self.payments.filter(status__in=Payment.ACTIVE_STATUSES).first()

    def add_payment(self, amount):
        """Create a pending Payment against this Expense.

        Refused when the Expense already has an Active Payment, when it is
        Paid, or when the amount is 0 or less.
        """
        with transaction.atomic():
            # Lock the Expense so two requests can't both pass the
            # Active Payment check; the database constraint backs this up.
            expense = Expense.objects.select_for_update().get(pk=self.pk)
            if expense.active_payment() is not None:
                raise PaymentRefused("This Expense already has an Active Payment.")
            if expense.is_paid():
                raise PaymentRefused("A Paid Expense can't take a new Payment.")
            _refuse_unless_above_zero(amount)
            return Payment.objects.create(
                expense=expense, amount=amount, status=Payment.PENDING
            )

    def approved_amount(self):
        """Total of this Expense's Approved (not yet Made) Payments."""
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
    ACTIVE_STATUSES = (PENDING, APPROVED)

    expense = models.ForeignKey(
        Expense,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    # The Bank Account the Payment was Made from; empty until it is Made.
    bank_account = models.ForeignKey(
        BankAccount,
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["expense"],
                condition=Q(status__in=["pending", "approved"]),
                name="one_active_payment_per_expense",
            )
        ]

    def __str__(self):
        return f"{self.get_status_display()} Payment of {self.amount}"

    @property
    def is_pending(self):
        return self.status == self.PENDING

    @property
    def is_approved(self):
        return self.status == self.APPROVED

    # --- Lifecycle ----------------------------------------------------
    #
    # Each step runs in one transaction: it locks the rows it depends on,
    # reloads this Payment, checks the reloaded copy (never the caller's
    # possibly stale object), writes, then brings the caller's object up to
    # date. Every refusal raises PaymentRefused.

    def change_amount(self, amount):
        """Change a pending Payment's amount."""
        with transaction.atomic():
            payment = self._locked()
            if not payment.is_pending:
                raise PaymentRefused("Only a pending Payment can be edited.")
            _refuse_unless_above_zero(amount)
            payment.amount = amount
            payment.save()
            self._sync_from(payment)

    def discard(self):
        """Delete a pending Payment."""
        with transaction.atomic():
            payment = self._locked()
            if not payment.is_pending:
                raise PaymentRefused("Only a pending Payment can be deleted.")
            payment.delete()

    def approve(self):
        """Approve a pending Payment, holding its amount against the Available balance."""
        with transaction.atomic():
            company = self.expense.owner
            _lock_bank_accounts(company)
            payment = self._locked()
            if not payment.is_pending:
                raise PaymentRefused("Only a pending Payment can be approved.")
            if payment.amount <= Decimal("0"):
                raise PaymentRefused(
                    "Approval refused: the Payment amount must be greater than zero."
                )
            if payment.amount > payment.expense.outstanding_amount():
                raise PaymentRefused(
                    "Approval refused: the Payment amount exceeds the Expense's "
                    "Outstanding amount."
                )
            if payment.amount > available_balance(company):
                raise PaymentRefused(
                    "Approval refused: the Payment amount exceeds the Available balance."
                )
            payment.status = self.APPROVED
            payment.save()
            self._sync_from(payment)

    def make(self, bank_account):
        """Make an Approved Payment from one of the Company's Bank Accounts."""
        with transaction.atomic():
            company = self.expense.owner
            accounts = _lock_bank_accounts(company)
            payment = self._locked()
            if not payment.is_approved:
                raise PaymentRefused("Only an Approved Payment can be Made.")
            account = accounts.get(bank_account.pk)
            if account is None:
                raise PaymentRefused(
                    "Make refused: that Bank Account belongs to another Company."
                )
            if account.balance < payment.amount:
                raise PaymentRefused(
                    "Make refused: the Bank Account balance can't cover the Payment amount."
                )
            account.balance = (account.balance - payment.amount).quantize(Decimal("0.01"))
            account.save()
            payment.bank_account = account
            payment.status = self.MADE
            payment.save()
            self._sync_from(payment)
            bank_account.balance = account.balance

    def cancel(self):
        """Cancel an Approved Payment, releasing its hold; no Bank Account changes."""
        with transaction.atomic():
            payment = self._locked()
            if not payment.is_approved:
                raise PaymentRefused("Only an Approved Payment can be Canceled.")
            payment.status = self.CANCELED
            payment.save()
            self._sync_from(payment)

    def _locked(self):
        return Payment.objects.select_for_update().select_related("expense").get(pk=self.pk)

    def _sync_from(self, payment):
        self.amount = payment.amount
        self.status = payment.status
        self.bank_account = payment.bank_account
        self.updated_at = payment.updated_at


def _refuse_unless_above_zero(amount):
    if amount is None or amount <= Decimal("0"):
        raise PaymentRefused("Amount must be greater than zero.")


def _lock_bank_accounts(company):
    """Lock the Company's Bank Account rows; returns them by primary key."""
    return {
        account.pk: account
        for account in BankAccount.objects.select_for_update().filter(owner=company)
    }


def available_balance(company):
    """The Company's Available balance.

    Total of the Company's own Bank Account balances minus its Approved
    Payments not yet Made (their amounts are held). May go negative, which
    is shown as a shortfall.
    """
    total = BankAccount.objects.filter(owner=company).aggregate(total=Sum("balance"))["total"]
    total = total if total is not None else Decimal("0.00")
    held = Payment.objects.filter(
        expense__owner=company, status=Payment.APPROVED
    ).aggregate(total=Sum("amount"))["total"]
    held = held if held is not None else Decimal("0.00")
    return (total - held).quantize(Decimal("0.01"))
