from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from tracker.forms import BalanceForm
from tracker.models import BankAccount, available_balance


@login_required
def home(request):
    return redirect("bank-accounts")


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
