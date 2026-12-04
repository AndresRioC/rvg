from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from tracker.forms import BalanceForm, ExpenseForm, PaymentForm
from tracker.models import (
    BankAccount,
    Expense,
    ExpenseRefused,
    Payment,
    PaymentRefused,
    Section,
    available_balance,
)


@login_required
def home(request):
    return redirect("expenses")


@login_required
def expenses(request):
    owned = (
        Expense.objects.filter(owner=request.user)
        .prefetch_related("payments__bank_account")
        .order_by("-date", "-pk")
    )
    grouped = {section: [] for section in Section}
    for expense in owned:
        grouped[expense.section()].append(expense)
    canceled_payments = (
        Payment.objects.filter(expense__owner=request.user, status=Payment.CANCELED)
        .select_related("expense")
        .order_by("-updated_at")
    )
    return render(
        request,
        "tracker/expenses.html",
        {
            "sections": list(grouped.items()),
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
    try:
        expense.check_change()
    except ExpenseRefused as refusal:
        return _refused(request, refusal)
    if request.method == "POST":
        form = ExpenseForm(request.POST)
        if form.is_valid():
            try:
                expense.change(**form.cleaned_data)
            except ExpenseRefused as refusal:
                form.add_error(None, str(refusal))
            else:
                return redirect("expenses")
    else:
        form = ExpenseForm(instance=expense)
    return render(request, "tracker/expense_form.html", {"form": form, "editing": True})


@login_required
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk, owner=request.user)
    try:
        expense.discard()
    except ExpenseRefused as refusal:
        return _refused(request, refusal)
    return redirect("expenses")


def _refused(request, refusal):
    messages.error(request, str(refusal))
    return redirect("expenses")


@login_required
def payment_create(request, expense_pk):
    expense = get_object_or_404(Expense, pk=expense_pk, owner=request.user)
    try:
        expense.check_take_payment()
    except PaymentRefused as refusal:
        return _refused(request, refusal)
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
    try:
        payment.check_change_amount()
    except PaymentRefused as refusal:
        return _refused(request, refusal)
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
