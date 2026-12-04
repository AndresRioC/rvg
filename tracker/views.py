from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from tracker.forms import BalanceForm, ExpenseForm, PaymentForm
from tracker.models import (
    BankAccount,
    Expense,
    Payment,
    PaymentRefused,
    available_balance,
)


@login_required
def home(request):
    return redirect("expenses")


@login_required
def expenses(request):
    owned = Expense.objects.filter(owner=request.user).order_by("-date", "-pk")
    # Sections apply first-wins in the order Paid, Approved, Partially paid,
    # Pending approval.
    paid, approved, partially, pending = [], [], [], []
    for expense in owned:
        if expense.is_paid():
            paid.append(expense)
        elif expense.has_approved_payment():
            approved.append(expense)
        elif expense.has_made_payment():
            partially.append(expense)
        else:
            pending.append(expense)
    sections = [
        ("Pending approval", pending),
        ("Approved", approved),
        ("Partially paid", partially),
        ("Paid", paid),
        ("Canceled Payments", []),
    ]
    canceled_payments = Payment.objects.filter(
        expense__owner=request.user, status=Payment.CANCELED
    ).order_by("-updated_at")
    return render(
        request,
        "tracker/expenses.html",
        {
            "sections": sections,
            "canceled_payments": canceled_payments,
            "bank_accounts": BankAccount.objects.filter(owner=request.user).order_by("name"),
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
    if expense.is_paid():
        messages.error(request, "A Paid Expense can't be edited.")
        return redirect("expenses")
    if request.method == "POST":
        form = ExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            # Made amounts have left a Bank Account and Approved amounts are
            # held, so the Expense amount can't drop below their total.
            floor = (expense.made_amount() + expense.approved_amount()).quantize(
                Decimal("0.01")
            )
            if form.cleaned_data["amount"] < floor:
                form.add_error(
                    "amount",
                    f"Amount can't be below the Made plus Approved amount ({floor}).",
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
    if expense.has_approved_payment() or expense.has_made_payment():
        messages.error(
            request,
            "This Expense has an Approved or Made Payment and can't be deleted.",
        )
        return redirect("expenses")
    expense.delete()
    return redirect("expenses")


def _refused(request, refusal):
    messages.error(request, str(refusal))
    return redirect("expenses")


@login_required
def payment_create(request, expense_pk):
    expense = get_object_or_404(Expense, pk=expense_pk, owner=request.user)
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            try:
                expense.add_payment(form.cleaned_data["amount"])
            except PaymentRefused as refusal:
                return _refused(request, refusal)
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
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            try:
                payment.change_amount(form.cleaned_data["amount"])
            except PaymentRefused as refusal:
                return _refused(request, refusal)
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
    try:
        payment.discard()
    except PaymentRefused as refusal:
        return _refused(request, refusal)
    return redirect("expenses")


@login_required
@require_POST
def payment_approve(request, pk):
    payment = get_object_or_404(Payment, pk=pk, expense__owner=request.user)
    try:
        payment.approve()
    except PaymentRefused as refusal:
        return _refused(request, refusal)
    return redirect("expenses")


@login_required
@require_POST
def payment_cancel(request, pk):
    payment = get_object_or_404(Payment, pk=pk, expense__owner=request.user)
    try:
        payment.cancel()
    except PaymentRefused as refusal:
        return _refused(request, refusal)
    return redirect("expenses")


@login_required
@require_POST
def payment_make(request, pk):
    payment = get_object_or_404(Payment, pk=pk, expense__owner=request.user)
    account_pk = request.POST.get("bank_account")
    if not account_pk:
        messages.error(request, "Choose a Bank Account to make this Payment.")
        return redirect("expenses")
    account = get_object_or_404(BankAccount, pk=account_pk, owner=request.user)
    try:
        payment.make(account)
    except PaymentRefused as refusal:
        return _refused(request, refusal)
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
