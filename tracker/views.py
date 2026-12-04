from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from tracker.forms import BalanceForm, ExpenseForm, PaymentForm
from tracker.models import BankAccount, Expense, Payment, available_balance


@login_required
def home(request):
    return redirect("expenses")


@login_required
def expenses(request):
    owned = Expense.objects.filter(owner=request.user).order_by("-date", "-pk")
    # Sections apply first-wins in the order Paid, Approved, Partially paid,
    # Pending approval. Making a Payment (Paid / Partially paid) arrives in a
    # later ticket, so for now an Expense is Approved if it has an Approved
    # Payment, else Pending approval.
    pending, approved = [], []
    for expense in owned:
        if expense.has_approved_payment():
            approved.append(expense)
        else:
            pending.append(expense)
    sections = [
        ("Pending approval", pending),
        ("Approved", approved),
        ("Partially paid", []),
        ("Paid", []),
        ("Canceled Payments", []),
    ]
    return render(
        request,
        "tracker/expenses.html",
        {
            "sections": sections,
            "available_balance": available_balance(request.user),
        },
    )


@login_required
def expense_create(request):
    if request.method == "POST":
        form = ExpenseForm(request.POST)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.owner = request.user
            expense.save()
            return redirect("expenses")
    else:
        form = ExpenseForm()
    return render(request, "tracker/expense_form.html", {"form": form, "editing": False})


@login_required
def expense_edit(request, pk):
    expense = get_object_or_404(Expense, pk=pk, owner=request.user)
    if request.method == "POST":
        form = ExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            # An Approved Payment's amount is held, so the Expense amount
            # can't drop below it.
            approved = expense.approved_amount()
            if form.cleaned_data["amount"] < approved:
                form.add_error(
                    "amount",
                    f"Amount can't be below the Approved Payment amount ({approved}).",
                )
            else:
                form.save()
                return redirect("expenses")
    else:
        form = ExpenseForm(instance=expense)
    return render(request, "tracker/expense_form.html", {"form": form, "editing": True})


@login_required
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk, owner=request.user)
    if expense.has_approved_payment():
        messages.error(
            request, "This Expense has an Approved Payment and can't be deleted."
        )
        return redirect("expenses")
    expense.delete()
    return redirect("expenses")


@login_required
def payment_create(request, expense_pk):
    expense = get_object_or_404(Expense, pk=expense_pk, owner=request.user)
    if expense.open_payment() is not None:
        messages.error(
            request, "This Expense already has an open Payment."
        )
        return redirect("expenses")
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            payment = form.save(commit=False)
            payment.expense = expense
            payment.status = Payment.PENDING
            payment.save()
            return redirect("expenses")
    else:
        form = PaymentForm()
    return render(
        request,
        "tracker/payment_form.html",
        {"form": form, "expense": expense, "editing": False},
    )


@login_required
def payment_edit(request, pk):
    payment = get_object_or_404(Payment, pk=pk, expense__owner=request.user)
    if payment.status != Payment.PENDING:
        messages.error(
            request, "Only a pending Payment can be edited."
        )
        return redirect("expenses")
    if request.method == "POST":
        form = PaymentForm(request.POST, instance=payment)
        if form.is_valid():
            form.save()
            return redirect("expenses")
    else:
        form = PaymentForm(instance=payment)
    return render(
        request,
        "tracker/payment_form.html",
        {"form": form, "expense": payment.expense, "editing": True},
    )


@login_required
@require_POST
def payment_delete(request, pk):
    payment = get_object_or_404(Payment, pk=pk, expense__owner=request.user)
    if payment.status != Payment.PENDING:
        messages.error(
            request, "Only a pending Payment can be deleted."
        )
        return redirect("expenses")
    payment.delete()
    return redirect("expenses")


@login_required
@require_POST
def payment_approve(request, pk):
    payment = get_object_or_404(Payment, pk=pk, expense__owner=request.user)
    if payment.status != Payment.PENDING:
        messages.error(request, "Only a pending Payment can be approved.")
        return redirect("expenses")
    # Three checks, each failing on its own with a message naming the check.
    if payment.amount <= Decimal("0"):
        messages.error(
            request, "Approval refused: the Payment amount must be greater than zero."
        )
        return redirect("expenses")
    if payment.amount > payment.expense.outstanding_amount():
        messages.error(
            request,
            "Approval refused: the Payment amount exceeds the Expense's Outstanding amount.",
        )
        return redirect("expenses")
    if payment.amount > available_balance(request.user):
        messages.error(
            request,
            "Approval refused: the Payment amount exceeds the Available balance.",
        )
        return redirect("expenses")
    payment.status = Payment.APPROVED
    payment.save()
    return redirect("expenses")


@login_required
def bank_accounts(request):
    accounts = BankAccount.objects.filter(owner=request.user).order_by("name")
    return render(
        request,
        "tracker/bank_accounts.html",
        {
            "accounts": accounts,
            "available_balance": available_balance(request.user),
        },
    )


@login_required
def bank_account_edit(request, pk):
    account = get_object_or_404(BankAccount, pk=pk, owner=request.user)
    if request.method == "POST":
        form = BalanceForm(request.POST, instance=account)
        if form.is_valid():
            form.save()
            return redirect("bank-accounts")
    else:
        form = BalanceForm(instance=account)
    return render(
        request,
        "tracker/bank_account_edit.html",
        {"form": form, "account": account},
    )
