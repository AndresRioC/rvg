from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q


CENT = Decimal("0.01")


class Refused(Exception):
    """A step was refused; the message is shown to the Company."""


class PaymentRefused(Refused):
    """A Payment lifecycle step was refused."""


class ExpenseRefused(Refused):
    """A change to an Expense was refused."""


def _passes(check, *args):
    try:
        check(*args)
    except Refused:
        return False
    return True


def _total(amounts):
    """Sum of amounts, zero when there are none, rounded to cents."""
    return sum(amounts, Decimal("0.00")).quantize(CENT)


class Section(models.TextChoices):
    """The section of the main page an Expense sits in, in display order."""

    PENDING_APPROVAL = "pending-approval", "Pending approval"
    APPROVED = "approved", "Approved"
    PARTIALLY_PAID = "partially-paid", "Partially paid"
    PAID = "paid", "Paid"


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

    # --- Where it stands --------------------------------------------
    #
    # These work from the Expense's Payments loaded once, so a page that
    # prefetches "payments" runs no query per Expense.

    def _payments(self):
        return list(self.payments.all())

    def _amount_with_status(self, status):
        return _total(p.amount for p in self._payments() if p.status == status)

    def made_amount(self):
        """Total of this Expense's Made Payments."""
        return self._amount_with_status(Payment.MADE)

    def approved_amount(self):
        """Total of this Expense's Approved (not yet Made) Payments."""
        return self._amount_with_status(Payment.APPROVED)

    def outstanding_amount(self):
        """The part of the Expense not yet covered by Made Payments."""
        return (self.amount - self.made_amount()).quantize(CENT)

    def minimum_amount(self):
        """The lowest amount the Expense can be changed to: Made plus Approved."""
        return (self.made_amount() + self.approved_amount()).quantize(CENT)

    def made_payments(self):
        """This Expense's Made Payments, newest first."""
        made = [p for p in self._payments() if p.status == Payment.MADE]
        return sorted(made, key=lambda p: p.updated_at, reverse=True)

    def active_payment(self):
        """The Expense's Active Payment (pending or Approved), or None."""
        return next(
            (p for p in self._payments() if p.status in Payment.ACTIVE_STATUSES), None
        )

    def is_paid(self):
        """True when Made Payments cover the whole Expense amount."""
        return self.made_amount() >= self.amount

    def section(self):
        """The section the Expense sits in; the first that applies wins."""
        if self.is_paid():
            return Section.PAID
        if any(p.status == Payment.APPROVED for p in self._payments()):
            return Section.APPROVED
        if self.made_amount() > Decimal("0"):
            return Section.PARTIALLY_PAID
        return Section.PENDING_APPROVAL

    # --- What may be done to it --------------------------------------
    #
    # Each check_* raises the refusal its action would; each can_* asks the
    # same check, so every rule is written once.

    def check_change(self, amount=None):
        if self.is_paid():
            raise ExpenseRefused("A Paid Expense can't be edited.")
        if amount is not None:
            if amount <= Decimal("0"):
                raise ExpenseRefused("Amount must be greater than zero.")
            minimum = self.minimum_amount()
            if amount < minimum:
                raise ExpenseRefused(
                    f"Amount can't be below the Made plus Approved amount ({minimum})."
                )

    def can_change(self):
        return _passes(self.check_change)

    def check_discard(self):
        if any(p.status != Payment.PENDING for p in self._payments()):
            raise ExpenseRefused(
                "This Expense has a Made, Approved or Canceled Payment and can't be deleted."
            )

    def can_discard(self):
        return _passes(self.check_discard)

    def check_take_payment(self, amount=None):
        if self.active_payment() is not None:
            raise PaymentRefused("This Expense already has an Active Payment.")
        if self.is_paid():
            raise PaymentRefused("A Paid Expense can't take a new Payment.")
        if amount is not None:
            _refuse_unless_above_zero(amount)

    def can_take_payment(self):
        return _passes(self.check_take_payment)

    # --- Actions -----------------------------------------------------
    #
    # Each locks the Expense row, checks the reloaded copy and raises the
    # refusal on failure.

    def change(self, description, supplier, amount, date):
        """Change the Expense's details."""
        with transaction.atomic():
            expense = self._locked()
            expense.check_change(amount)
            expense.description = description
            expense.supplier = supplier
            expense.amount = amount
            expense.date = date
            expense.save()
            for field in ("description", "supplier", "amount", "date"):
                setattr(self, field, getattr(expense, field))

    def discard(self):
        """Delete the Expense, along with its pending Payments."""
        with transaction.atomic():
            expense = self._locked()
            expense.check_discard()
            expense.delete()

    def add_payment(self, amount):
        """Create a pending Payment against this Expense."""
        with transaction.atomic():
            expense = self._locked()
            expense.check_take_payment(amount)
            return Payment.objects.create(
                expense=expense, amount=amount, status=Payment.PENDING
            )

    def _locked(self):
        return Expense.objects.select_for_update().get(pk=self.pk)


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
    # Each step runs in one transaction: it locks the rows it depends on
    # (always Bank Accounts, then the Expense, then the Payment),
    # reloads this Payment, checks the reloaded copy (never the caller's
    # possibly stale object), writes, then brings the caller's object up to
    # date. Every refusal raises PaymentRefused.

    def check_change_amount(self, amount=None):
        if not self.is_pending:
            raise PaymentRefused("Only a pending Payment can be edited.")
        if amount is not None:
            _refuse_unless_above_zero(amount)

    def change_amount(self, amount):
        """Change a pending Payment's amount."""
        with transaction.atomic():
            payment = self._locked()
            payment.check_change_amount(amount)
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
            self.expense._locked()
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
            self.expense._locked()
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
            self.expense._locked()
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
    balances = BankAccount.objects.filter(owner=company).values_list("balance", flat=True)
    held = Payment.objects.filter(
        expense__owner=company, status=Payment.APPROVED
    ).values_list("amount", flat=True)
    return (_total(balances) - _total(held)).quantize(CENT)
