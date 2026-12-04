from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.urls import reverse

from tracker.models import (
    BankAccount,
    Expense,
    ExpenseRefused,
    Payment,
    PaymentRefused,
    Section,
    available_balance,
)

User = get_user_model()


class LoginRequirementTests(TestCase):
    def test_bank_accounts_redirects_anonymous_to_login(self):
        response = self.client.get(reverse("bank-accounts"))
        self.assertRedirects(
            response, f"{reverse('login')}?next={reverse('bank-accounts')}"
        )

    def test_root_redirects_anonymous_to_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_no_signup_page(self):
        response = self.client.get("/accounts/signup/")
        self.assertEqual(response.status_code, 404)


class SignInOutTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="s3cret-pass")

    def test_company_can_sign_in(self):
        response = self.client.post(
            reverse("login"),
            {"username": "acme", "password": "s3cret-pass"},
        )
        self.assertRedirects(response, reverse("bank-accounts"))

    def test_company_can_sign_out(self):
        self.client.force_login(self.company)
        response = self.client.post(reverse("logout"))
        self.assertEqual(response.status_code, 302)
        # After logout the bank accounts page sends us back to login.
        response = self.client.get(reverse("bank-accounts"))
        self.assertIn(reverse("login"), response["Location"])


class BankAccountsPageTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.a1 = BankAccount.objects.create(
            owner=self.company, name="Checking", account_number="1111", balance=Decimal("100.00")
        )
        self.a2 = BankAccount.objects.create(
            owner=self.company, name="Savings", account_number="2222", balance=Decimal("250.50")
        )
        self.other_acct = BankAccount.objects.create(
            owner=self.other, name="Theirs", account_number="9999", balance=Decimal("999.00")
        )
        self.client.force_login(self.company)

    def test_lists_only_own_accounts_with_details(self):
        response = self.client.get(reverse("bank-accounts"))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Checking", content)
        self.assertIn("1111", content)
        self.assertIn("100.00", content)
        self.assertIn("Savings", content)
        self.assertIn("2222", content)
        self.assertNotIn("Theirs", content)
        self.assertNotIn("9999", content)

    def test_available_balance_is_total_of_own_balances(self):
        response = self.client.get(reverse("bank-accounts"))
        content = response.content.decode()
        self.assertIn("350.50", content)
        self.assertNotIn("1349.50", content)  # must exclude the other Company

    def test_company_can_edit_a_balance(self):
        response = self.client.post(
            reverse("bank-account-edit", args=[self.a1.pk]),
            {"balance": "175.25"},
        )
        self.assertRedirects(response, reverse("bank-accounts"))
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.balance, Decimal("175.25"))

    def test_editing_other_companys_account_returns_404(self):
        response = self.client.post(
            reverse("bank-account-edit", args=[self.other_acct.pk]),
            {"balance": "0.00"},
        )
        self.assertEqual(response.status_code, 404)
        self.other_acct.refresh_from_db()
        self.assertEqual(self.other_acct.balance, Decimal("999.00"))

    def test_viewing_other_companys_account_edit_returns_404(self):
        response = self.client.get(
            reverse("bank-account-edit", args=[self.other_acct.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_no_add_or_delete_controls(self):
        response = self.client.get(reverse("bank-accounts"))
        content = response.content.decode().lower()
        self.assertNotIn("add account", content)
        self.assertNotIn("delete", content)


class ExpenseTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.client.force_login(self.company)

    def _create(self, **overrides):
        data = {
            "description": "Office chairs",
            "supplier": "Furniture Co",
            "amount": "250.00",
            "date": "2026-12-01",
        }
        data.update(overrides)
        return self.client.post(reverse("expense-create"), data)

    def test_create_expense_appears_under_pending_approval_with_outstanding(self):
        response = self._create()
        self.assertRedirects(response, reverse("expenses"))
        expense = Expense.objects.get(owner=self.company)
        self.assertEqual(expense.amount, Decimal("250.00"))

        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("Pending approval", content)
        self.assertIn("Office chairs", content)
        self.assertIn("Furniture Co", content)
        # Outstanding amount equals the amount while there are no Payments.
        self.assertIn("250.00", content)

    def test_amount_zero_or_less_is_refused_with_message(self):
        for bad in ("0", "0.00", "-5.00"):
            response = self._create(amount=bad)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Amount must be greater than zero.")
        self.assertEqual(Expense.objects.count(), 0)

    def test_company_can_edit_own_expense(self):
        self._create()
        expense = Expense.objects.get(owner=self.company)
        response = self.client.post(
            reverse("expense-edit", args=[expense.pk]),
            {
                "description": "Standing desks",
                "supplier": "Furniture Co",
                "amount": "500.00",
                "date": "2026-12-02",
            },
        )
        self.assertRedirects(response, reverse("expenses"))
        expense.refresh_from_db()
        self.assertEqual(expense.description, "Standing desks")
        self.assertEqual(expense.amount, Decimal("500.00"))

    def test_company_can_delete_own_expense(self):
        self._create()
        expense = Expense.objects.get(owner=self.company)
        response = self.client.post(reverse("expense-delete", args=[expense.pk]))
        self.assertRedirects(response, reverse("expenses"))
        self.assertFalse(Expense.objects.filter(pk=expense.pk).exists())

    def test_delete_accepts_only_post(self):
        self._create()
        expense = Expense.objects.get(owner=self.company)
        response = self.client.get(reverse("expense-delete", args=[expense.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())

    def test_main_page_shows_only_own_expenses(self):
        self._create(description="Mine chairs")
        Expense.objects.create(
            owner=self.other,
            description="Their secret desks",
            supplier="X",
            amount=Decimal("99.00"),
            date="2026-12-01",
        )
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("Mine chairs", content)
        self.assertNotIn("Their secret desks", content)

    def test_viewing_other_companys_expense_edit_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        response = self.client.get(reverse("expense-edit", args=[other_expense.pk]))
        self.assertEqual(response.status_code, 404)

    def test_editing_other_companys_expense_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        response = self.client.post(
            reverse("expense-edit", args=[other_expense.pk]),
            {"description": "Hacked", "supplier": "X", "amount": "1.00", "date": "2026-12-01"},
        )
        self.assertEqual(response.status_code, 404)
        other_expense.refresh_from_db()
        self.assertEqual(other_expense.description, "Theirs")

    def test_deleting_other_companys_expense_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        response = self.client.post(reverse("expense-delete", args=[other_expense.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Expense.objects.filter(pk=other_expense.pk).exists())

    def test_main_page_shows_section_tabs_and_available_balance(self):
        BankAccount.objects.create(
            owner=self.company, name="Checking", account_number="1", balance=Decimal("40.00")
        )
        content = self.client.get(reverse("expenses")).content.decode()
        for tab in ["Pending approval", "Approved", "Partially paid", "Paid", "Canceled Payments"]:
            self.assertIn(tab, content)
        self.assertIn("Available balance", content)
        self.assertIn("40.00", content)

    def test_anonymous_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(reverse("expenses"))
        self.assertIn(reverse("login"), response["Location"])


def D(value):
    return Decimal(value)


class LifecycleFixture:
    """A Company with one Bank Account (1000.00) and one Expense (250.00).

    Payments are only ever created and moved through the Payment lifecycle,
    never by writing a status to the database.
    """

    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.account = BankAccount.objects.create(
            owner=self.company, name="Checking", account_number="1", balance=D("1000.00")
        )
        self.expense = self.new_expense()

    def new_expense(self, amount="250.00", owner=None, description="Office chairs"):
        return Expense.objects.create(
            owner=owner or self.company,
            description=description,
            supplier="Furniture Co",
            amount=D(amount),
            date="2026-12-01",
        )

    def pending(self, amount="100.00", expense=None):
        return (expense or self.expense).add_payment(D(amount))

    def approved(self, amount="100.00", expense=None):
        payment = self.pending(amount, expense)
        payment.approve()
        return payment

    def made(self, amount="100.00", expense=None, account=None):
        payment = self.approved(amount, expense)
        payment.make(account or self.account)
        return payment

    def canceled(self, amount="100.00", expense=None):
        payment = self.approved(amount, expense)
        payment.cancel()
        return payment

    def assertRefused(self, message, step, *args):
        with self.assertRaisesMessage(PaymentRefused, message):
            step(*args)


class AddPaymentTests(LifecycleFixture, TestCase):
    def test_adds_a_pending_payment(self):
        payment = self.pending("100.00")
        self.assertTrue(payment.is_pending)
        self.assertEqual(payment.amount, D("100.00"))
        self.assertEqual(self.expense.active_payment(), payment)

    def test_refused_while_a_pending_payment_is_active(self):
        self.pending("100.00")
        self.assertRefused("already has an Active Payment", self.expense.add_payment, D("50.00"))

    def test_refused_while_an_approved_payment_is_active(self):
        self.approved("100.00")
        self.assertRefused("already has an Active Payment", self.expense.add_payment, D("50.00"))

    def test_allowed_after_the_active_payment_is_made_canceled_or_discarded(self):
        self.made("100.00")
        self.canceled("50.00")
        self.pending("20.00").discard()
        payment = self.pending("30.00")
        self.assertTrue(payment.is_pending)

    def test_refused_on_a_paid_expense(self):
        self.made("250.00")
        self.assertRefused("A Paid Expense can't take a new Payment", self.expense.add_payment, D("1.00"))

    def test_refused_when_amount_not_above_zero(self):
        self.assertRefused("greater than zero", self.expense.add_payment, D("0.00"))
        self.assertRefused("greater than zero", self.expense.add_payment, D("-5.00"))
        self.assertIsNone(self.expense.active_payment())


class ChangeAndDiscardTests(LifecycleFixture, TestCase):
    def test_pending_payment_amount_can_change(self):
        payment = self.pending("100.00")
        payment.change_amount(D("175.00"))
        self.assertEqual(payment.amount, D("175.00"))
        self.assertEqual(self.expense.active_payment().amount, D("175.00"))

    def test_change_refuses_amount_not_above_zero(self):
        payment = self.pending("100.00")
        self.assertRefused("greater than zero", payment.change_amount, D("0.00"))
        self.assertEqual(self.expense.active_payment().amount, D("100.00"))

    def test_change_refused_unless_pending(self):
        for payment in (self.approved("10.00"), ):
            self.assertRefused("Only a pending Payment can be edited", payment.change_amount, D("5.00"))
        payment.make(self.account)
        self.assertRefused("Only a pending Payment can be edited", payment.change_amount, D("5.00"))
        canceled = self.canceled("20.00")
        self.assertRefused("Only a pending Payment can be edited", canceled.change_amount, D("5.00"))

    def test_pending_payment_can_be_discarded(self):
        self.pending("100.00").discard()
        self.assertIsNone(self.expense.active_payment())

    def test_discard_refused_unless_pending(self):
        approved = self.approved("10.00")
        self.assertRefused("Only a pending Payment can be deleted", approved.discard)
        approved.make(self.account)
        self.assertRefused("Only a pending Payment can be deleted", approved.discard)
        canceled = self.canceled("20.00")
        self.assertRefused("Only a pending Payment can be deleted", canceled.discard)


class ApproveTests(LifecycleFixture, TestCase):
    def test_approves_and_holds_the_amount(self):
        payment = self.approved("100.00")
        self.assertTrue(payment.is_approved)
        self.assertEqual(available_balance(self.company), D("900.00"))

    def test_refused_when_amount_exceeds_outstanding(self):
        payment = self.pending("300.00")
        self.assertRefused("exceeds the Expense's Outstanding amount", payment.approve)
        self.assertTrue(payment.is_pending)

    def test_refused_when_amount_exceeds_available_balance(self):
        self.account.balance = D("50.00")
        self.account.save()
        payment = self.pending("100.00")
        self.assertRefused("exceeds the Available balance", payment.approve)

    def test_succeeds_at_exact_limits(self):
        self.account.balance = D("250.00")
        self.account.save()
        payment = self.approved("250.00")
        self.assertTrue(payment.is_approved)

    def test_two_approvals_cannot_both_count_on_the_same_money(self):
        self.account.balance = D("150.00")
        self.account.save()
        self.approved("100.00")
        second = self.pending("100.00", expense=self.new_expense("200.00", description="Desks"))
        self.assertRefused("exceeds the Available balance", second.approve)

    def test_refused_while_in_shortfall(self):
        self.approved("100.00")
        self.account.balance = D("40.00")
        self.account.save()
        payment = self.pending("10.00", expense=self.new_expense("200.00", description="Desks"))
        self.assertRefused("exceeds the Available balance", payment.approve)

    def test_after_a_made_payment_uses_the_reduced_outstanding(self):
        self.made("100.00")
        payment = self.pending("160.00")
        self.assertRefused("Outstanding amount", payment.approve)
        payment.change_amount(D("150.00"))
        payment.approve()
        self.assertTrue(payment.is_approved)

    def test_refused_unless_pending(self):
        approved = self.approved("10.00")
        self.assertRefused("Only a pending Payment can be approved", approved.approve)
        approved.make(self.account)
        self.assertRefused("Only a pending Payment can be approved", approved.approve)
        canceled = self.canceled("20.00")
        self.assertRefused("Only a pending Payment can be approved", canceled.approve)


class MakeTests(LifecycleFixture, TestCase):
    def test_debits_the_account_records_it_and_marks_made(self):
        payment = self.made("100.00")
        self.assertEqual(payment.status, Payment.MADE)
        self.assertEqual(payment.bank_account, self.account)
        self.assertEqual(self.account.balance, D("900.00"))
        self.assertEqual(BankAccount.objects.get(pk=self.account.pk).balance, D("900.00"))

    def test_releases_the_hold_without_double_counting(self):
        self.made("100.00")
        self.assertEqual(available_balance(self.company), D("900.00"))

    def test_refused_when_the_account_alone_is_short(self):
        savings = BankAccount.objects.create(
            owner=self.company, name="Savings", account_number="2", balance=D("50.00")
        )
        payment = self.approved("100.00")
        self.assertRefused("can't cover the Payment amount", payment.make, savings)
        self.assertTrue(payment.is_approved)
        self.assertEqual(BankAccount.objects.get(pk=savings.pk).balance, D("50.00"))

    def test_refused_for_another_companys_account(self):
        theirs = BankAccount.objects.create(
            owner=self.other, name="Theirs", account_number="9", balance=D("9999.00")
        )
        payment = self.approved("100.00")
        self.assertRefused("belongs to another Company", payment.make, theirs)
        self.assertEqual(BankAccount.objects.get(pk=theirs.pk).balance, D("9999.00"))

    def test_refused_unless_approved(self):
        pending = self.pending("10.00")
        self.assertRefused("Only an Approved Payment can be Made", pending.make, self.account)
        pending.approve()
        pending.make(self.account)
        self.assertRefused("Only an Approved Payment can be Made", pending.make, self.account)
        canceled = self.canceled("20.00")
        self.assertRefused("Only an Approved Payment can be Made", canceled.make, self.account)
        self.assertEqual(BankAccount.objects.get(pk=self.account.pk).balance, D("990.00"))


class CancelTests(LifecycleFixture, TestCase):
    def test_cancels_and_releases_the_hold_leaving_balances_alone(self):
        payment = self.canceled("100.00")
        self.assertEqual(payment.status, Payment.CANCELED)
        self.assertEqual(available_balance(self.company), D("1000.00"))
        self.assertEqual(BankAccount.objects.get(pk=self.account.pk).balance, D("1000.00"))

    def test_refused_unless_approved(self):
        pending = self.pending("10.00")
        self.assertRefused("Only an Approved Payment can be Canceled", pending.cancel)
        pending.approve()
        pending.make(self.account)
        self.assertRefused("Only an Approved Payment can be Canceled", pending.cancel)
        canceled = self.canceled("20.00")
        self.assertRefused("Only an Approved Payment can be Canceled", canceled.cancel)


class StaleCopyTests(LifecycleFixture, TestCase):
    """Two copies of the same Payment, used one after the other, stand in for
    two requests arriving at once: each step re-checks the stored state."""

    def copy(self, payment):
        return Payment.objects.get(pk=payment.pk)

    def test_second_make_is_refused_and_the_account_is_debited_once(self):
        first = self.approved("100.00")
        second = self.copy(first)
        first.make(self.account)
        self.assertRefused("Only an Approved Payment can be Made", second.make, self.account)
        self.assertEqual(BankAccount.objects.get(pk=self.account.pk).balance, D("900.00"))

    def test_second_approve_of_the_same_payment_is_refused(self):
        first = self.pending("100.00")
        second = self.copy(first)
        first.approve()
        self.assertRefused("Only a pending Payment can be approved", second.approve)
        self.assertEqual(available_balance(self.company), D("900.00"))

    def test_cancel_after_make_is_refused(self):
        first = self.approved("100.00")
        second = self.copy(first)
        first.make(self.account)
        self.assertRefused("Only an Approved Payment can be Canceled", second.cancel)

    def test_make_after_cancel_is_refused(self):
        first = self.approved("100.00")
        second = self.copy(first)
        first.cancel()
        self.assertRefused("Only an Approved Payment can be Made", second.make, self.account)
        self.assertEqual(BankAccount.objects.get(pk=self.account.pk).balance, D("1000.00"))

    def test_stale_expense_copy_cannot_add_a_second_active_payment(self):
        stale = Expense.objects.get(pk=self.expense.pk)
        self.pending("100.00")
        self.assertRefused("already has an Active Payment", stale.add_payment, D("50.00"))


class DatabaseGuardTests(LifecycleFixture, TestCase):
    def test_database_refuses_a_second_active_payment(self):
        self.pending("100.00")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(expense=self.expense, amount=D("50.00"), status=Payment.APPROVED)

    def test_sqlite_takes_the_write_lock_when_a_transaction_starts(self):
        self.assertEqual(connection.settings_dict["OPTIONS"].get("transaction_mode"), "IMMEDIATE")


class ExpenseSectionPageTests(LifecycleFixture, TestCase):
    """Where an Expense shows up on the main page, as the Company sees it."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.company)

    def page(self):
        return self.client.get(reverse("expenses")).content.decode()

    def assertListedUnder(self, section_id, description="Office chairs"):
        content = self.page()
        start = content.find(f'id="{section_id}"')
        self.assertNotEqual(start, -1)
        following = content.find("<section", start + 1)
        listing = content[start:] if following == -1 else content[start:following]
        self.assertIn(description, listing)

    def test_expense_with_a_pending_payment_is_under_pending_approval(self):
        self.pending("100.00")
        self.assertListedUnder("pending-approval")

    def test_expense_with_an_approved_payment_is_under_approved(self):
        self.approved("100.00")
        self.assertListedUnder("approved")

    def test_partly_made_expense_is_under_partially_paid(self):
        self.made("100.00")
        self.assertListedUnder("partially-paid")
        self.assertIn("150.00", self.page())

    def test_fully_made_expense_is_under_paid_without_a_pay_link(self):
        self.made("250.00")
        self.assertListedUnder("paid")
        self.assertNotIn(reverse("payment-create", args=[self.expense.pk]), self.page())

    def test_after_cancel_the_expense_returns_to_pending_approval(self):
        self.canceled("100.00")
        self.assertListedUnder("pending-approval")

    def test_after_cancel_with_a_made_payment_it_returns_to_partially_paid(self):
        self.made("100.00")
        self.canceled("50.00")
        self.assertListedUnder("partially-paid")

    def test_canceled_payments_tab_lists_only_own(self):
        self.canceled("100.00")
        theirs = self.new_expense("500.00", owner=self.other, description="Their secret desks")
        BankAccount.objects.create(owner=self.other, name="T", account_number="8", balance=D("1000.00"))
        self.canceled("77.00", expense=theirs)
        self.assertListedUnder("canceled-payments")
        self.assertNotIn("Their secret desks", self.page())

    def test_available_balance_shows_the_hold(self):
        self.approved("100.00")
        self.assertIn("900.00", self.page())
        self.assertIn("900.00", self.client.get(reverse("bank-accounts")).content.decode())

    def test_lowering_a_balance_into_shortfall_is_allowed_and_shown(self):
        self.approved("100.00")
        self.client.post(reverse("bank-account-edit", args=[self.account.pk]), {"balance": "40.00"})
        content = self.client.get(reverse("bank-accounts")).content.decode()
        self.assertIn("-60.00", content)
        self.assertIn("shortfall", content.lower())


class ExpenseSectionTests(LifecycleFixture, TestCase):
    def section(self):
        return Expense.objects.get(pk=self.expense.pk).section()

    def test_no_payment_is_pending_approval(self):
        self.assertEqual(self.section(), Section.PENDING_APPROVAL)

    def test_pending_payment_is_pending_approval(self):
        self.pending("100.00")
        self.assertEqual(self.section(), Section.PENDING_APPROVAL)

    def test_approved_payment_is_approved(self):
        self.approved("100.00")
        self.assertEqual(self.section(), Section.APPROVED)

    def test_part_made_is_partially_paid(self):
        self.made("100.00")
        self.assertEqual(self.section(), Section.PARTIALLY_PAID)

    def test_approved_beats_partially_paid(self):
        self.made("100.00")
        self.approved("50.00")
        self.assertEqual(self.section(), Section.APPROVED)

    def test_fully_made_is_paid(self):
        self.made("100.00")
        self.made("150.00")
        self.assertEqual(self.section(), Section.PAID)

    def test_canceled_payment_returns_to_earlier_section(self):
        self.canceled("100.00")
        self.assertEqual(self.section(), Section.PENDING_APPROVAL)
        self.made("100.00")
        self.canceled("50.00")
        self.assertEqual(self.section(), Section.PARTIALLY_PAID)


class ExpenseChangeTests(LifecycleFixture, TestCase):
    def change(self, amount, description="Office chairs"):
        self.expense.change(description, "Furniture Co", D(amount), "2026-12-01")

    def test_changes_the_details(self):
        self.change("300.00", description="Ergonomic chairs")
        stored = Expense.objects.get(pk=self.expense.pk)
        self.assertEqual(stored.description, "Ergonomic chairs")
        self.assertEqual(stored.amount, D("300.00"))
        self.assertEqual(self.expense.amount, D("300.00"))

    def test_refused_on_a_paid_expense(self):
        self.made("250.00")
        self.assertFalse(self.expense.can_change())
        with self.assertRaisesMessage(ExpenseRefused, "A Paid Expense can't be edited"):
            self.change("999.00")

    def test_amount_cannot_go_below_made_plus_approved(self):
        self.made("100.00")
        self.approved("60.00")
        self.assertEqual(self.expense.minimum_amount(), D("160.00"))
        with self.assertRaisesMessage(ExpenseRefused, "below the Made plus Approved amount (160.00)"):
            self.change("159.99")
        self.change("160.00")
        self.assertEqual(Expense.objects.get(pk=self.expense.pk).amount, D("160.00"))

    def test_amount_must_be_above_zero(self):
        with self.assertRaisesMessage(ExpenseRefused, "greater than zero"):
            self.change("0.00")

    def test_partly_paid_expense_can_still_change(self):
        self.made("100.00")
        self.assertTrue(self.expense.can_change())


class ExpenseDiscardTests(LifecycleFixture, TestCase):
    def test_discards_an_expense_with_no_payments(self):
        self.expense.discard()
        self.assertFalse(Expense.objects.filter(pk=self.expense.pk).exists())

    def test_discards_its_pending_payments_with_it(self):
        payment = self.pending("100.00")
        self.assertTrue(self.expense.can_discard())
        self.expense.discard()
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())

    def test_refused_with_an_approved_made_or_canceled_payment(self):
        message = "has a Made, Approved or Canceled Payment"
        for build in (self.approved, self.made, self.canceled):
            expense = self.new_expense("250.00")
            build("100.00", expense=expense)
            self.assertFalse(expense.can_discard())
            with self.assertRaisesMessage(ExpenseRefused, message):
                expense.discard()
            self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())

    def test_canceled_payments_are_never_erased(self):
        canceled = self.canceled("100.00")
        with self.assertRaises(ExpenseRefused):
            self.expense.discard()
        self.assertTrue(Payment.objects.filter(pk=canceled.pk, status=Payment.CANCELED).exists())

    def test_stale_copy_cannot_discard_after_a_payment_is_approved(self):
        stale = Expense.objects.get(pk=self.expense.pk)
        self.assertTrue(stale.can_discard())
        self.approved("100.00")
        with self.assertRaises(ExpenseRefused):
            stale.discard()


class TakePaymentTests(LifecycleFixture, TestCase):
    def test_can_take_a_payment_until_one_is_active_or_it_is_paid(self):
        self.assertTrue(self.expense.can_take_payment())
        payment = self.pending("250.00")
        self.assertFalse(self.expense.can_take_payment())
        payment.approve()
        payment.make(self.account)
        self.assertFalse(self.expense.can_take_payment())


class MainPageQueryTests(LifecycleFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.company)

    def queries_for_page(self):
        from django.db import connection as conn
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(conn) as captured:
            self.client.get(reverse("expenses"))
        return len(captured)

    def test_query_count_does_not_grow_with_expenses(self):
        self.made("100.00")
        self.approved("50.00")
        one = self.queries_for_page()
        for i in range(5):
            expense = self.new_expense("80.00", description=f"Desk {i}")
            self.made("30.00", expense=expense)
            self.approved("20.00", expense=expense)
        self.assertEqual(self.queries_for_page(), one)


class ExpenseViewTests(LifecycleFixture, TestCase):
    """The Expense views' wiring: refusals reach the page."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.company)

    def page(self):
        return self.client.get(reverse("expenses")).content.decode()

    def edit(self, amount, description="Office chairs"):
        return self.client.post(
            reverse("expense-edit", args=[self.expense.pk]),
            {"description": description, "supplier": "Furniture Co",
             "amount": amount, "date": "2026-12-01"},
        )

    def test_edit_page_of_a_paid_expense_redirects_with_a_message(self):
        self.made("250.00")
        response = self.client.get(reverse("expense-edit", args=[self.expense.pk]))
        self.assertEqual(response.url, reverse("expenses"))
        self.assertIn("A Paid Expense can&#x27;t be edited", self.page())
        self.assertNotIn(reverse("expense-edit", args=[self.expense.pk]), self.page())

    def test_refused_edit_redisplays_the_form_with_the_error(self):
        self.made("100.00")
        self.approved("60.00")
        response = self.edit("150.00")
        self.assertEqual(response.status_code, 200)
        self.assertIn("below the Made plus Approved amount (160.00)", response.content.decode())
        self.assertIn('value="150.00"', response.content.decode())

    def test_edit_saves(self):
        self.assertRedirects(self.edit("300.00"), reverse("expenses"))
        self.assertIn("300.00", self.page())

    def test_refused_delete_shows_a_message_and_hides_the_button(self):
        self.canceled("100.00")
        response = self.client.post(reverse("expense-delete", args=[self.expense.pk]))
        self.assertEqual(response.url, reverse("expenses"))
        content = self.page()
        self.assertIn("can&#x27;t be deleted", content)
        self.assertNotIn(reverse("expense-delete", args=[self.expense.pk]), content)

    def test_pay_page_of_a_paid_expense_redirects_with_a_message(self):
        self.made("250.00")
        response = self.client.get(reverse("payment-create", args=[self.expense.pk]))
        self.assertEqual(response.url, reverse("expenses"))
        self.assertIn("A Paid Expense can&#x27;t take a new Payment", self.page())

    def test_edit_payment_page_of_a_non_pending_payment_redirects_with_a_message(self):
        payment = self.approved("100.00")
        response = self.client.get(reverse("payment-edit", args=[payment.pk]))
        self.assertEqual(response.url, reverse("expenses"))
        self.assertIn("Only a pending Payment can be edited", self.page())


class PaymentViewTests(LifecycleFixture, TestCase):
    """The Payment views' wiring: 404s, POST-only, and refusals reaching the page."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.company)
        self.theirs = self.new_expense("500.00", owner=self.other, description="Theirs")
        BankAccount.objects.create(owner=self.other, name="T", account_number="8", balance=D("1000.00"))

    def page(self):
        return self.client.get(reverse("expenses")).content.decode()

    def post(self, name, payment, data=None):
        return self.client.post(reverse(name, args=[payment.pk]), data or {})

    def test_pay_link_shows_and_pay_adds_a_pending_payment(self):
        self.assertIn(reverse("payment-create", args=[self.expense.pk]), self.page())
        response = self.client.post(
            reverse("payment-create", args=[self.expense.pk]), {"amount": "100.00"}
        )
        self.assertRedirects(response, reverse("expenses"))
        self.assertIn(reverse("payment-edit", args=[self.expense.active_payment().pk]), self.page())

    def test_pay_refusal_reaches_the_page(self):
        self.pending("100.00")
        self.client.post(reverse("payment-create", args=[self.expense.pk]), {"amount": "50.00"})
        self.assertIn("already has an Active Payment", self.page())

    def test_edit_saves_and_refusal_reaches_the_page(self):
        payment = self.pending("100.00")
        self.assertRedirects(self.post("payment-edit", payment, {"amount": "175.00"}), reverse("expenses"))
        self.assertIn("175.00", self.page())
        payment.approve()
        self.post("payment-edit", payment, {"amount": "50.00"})
        self.assertIn("Only a pending Payment can be edited", self.page())

    def test_delete_and_refusal_reaches_the_page(self):
        payment = self.pending("100.00")
        self.assertRedirects(self.post("payment-delete", payment), reverse("expenses"))
        self.assertIsNone(self.expense.active_payment())
        approved = self.approved("100.00")
        self.post("payment-delete", approved)
        self.assertIn("Only a pending Payment can be deleted", self.page())

    def test_approve_and_refusal_reaches_the_page(self):
        payment = self.pending("100.00")
        self.assertRedirects(self.post("payment-approve", payment), reverse("expenses"))
        self.assertIn("900.00", self.page())
        over = self.pending("999.00", expense=self.new_expense("999.00", description="Desks"))
        self.post("payment-approve", over)
        self.assertIn("exceeds the Available balance", self.page())

    def test_make_and_refusal_reaches_the_page(self):
        payment = self.approved("100.00")
        response = self.post("payment-make", payment, {"bank_account": self.account.pk})
        self.assertRedirects(response, reverse("expenses"))
        self.assertIn("Made Payment: 100.00 from Checking", self.page())
        self.post("payment-make", payment, {"bank_account": self.account.pk})
        self.assertIn("Only an Approved Payment can be Made", self.page())

    def test_make_without_a_bank_account_shows_a_message(self):
        payment = self.approved("100.00")
        response = self.post("payment-make", payment)
        self.assertEqual(response.url, reverse("expenses"))
        self.assertIn("Choose a Bank Account to make this Payment.", self.page())

    def test_make_with_another_companys_account_returns_404(self):
        theirs = BankAccount.objects.get(owner=self.other)
        payment = self.approved("100.00")
        self.assertEqual(self.post("payment-make", payment, {"bank_account": theirs.pk}).status_code, 404)

    def test_cancel_and_refusal_reaches_the_page(self):
        payment = self.approved("100.00")
        self.assertRedirects(self.post("payment-cancel", payment), reverse("expenses"))
        self.assertListedCanceled()
        self.post("payment-cancel", payment)
        self.assertIn("Only an Approved Payment can be Canceled", self.page())

    def assertListedCanceled(self):
        content = self.page()
        self.assertIn("Office chairs", content[content.find('id="canceled-payments"'):])

    def test_actions_accept_only_post(self):
        payment = self.pending("100.00")
        for name in ("payment-delete", "payment-approve", "payment-make", "payment-cancel"):
            response = self.client.get(reverse(name, args=[payment.pk]))
            self.assertEqual(response.status_code, 405, name)
        self.assertTrue(self.expense.active_payment().is_pending)

    def test_another_companys_payment_returns_404_everywhere(self):
        payment = self.pending("5.00", expense=self.theirs)
        self.assertEqual(self.client.get(reverse("payment-edit", args=[payment.pk])).status_code, 404)
        self.assertEqual(
            self.client.post(reverse("payment-create", args=[self.theirs.pk]), {"amount": "5.00"}).status_code,
            404,
        )
        for name in ("payment-edit", "payment-delete", "payment-approve", "payment-cancel", "payment-make"):
            response = self.post(name, payment, {"amount": "9.00", "bank_account": self.account.pk})
            self.assertEqual(response.status_code, 404, name)
        self.assertEqual(self.theirs.active_payment().amount, D("5.00"))


class SeedCommandTests(TestCase):
    def test_seed_creates_demo_company_with_accounts(self):
        call_command("seed", stdout=StringIO())
        demo = User.objects.get(username="demo")
        self.assertTrue(demo.check_password("demo-password"))
        self.assertGreaterEqual(demo.bank_accounts.count(), 2)

    def test_seed_is_idempotent(self):
        call_command("seed", stdout=StringIO())
        count_after_first = User.objects.get(username="demo").bank_accounts.count()
        call_command("seed", stdout=StringIO())
        self.assertEqual(User.objects.filter(username="demo").count(), 1)
        demo = User.objects.get(username="demo")
        # Running twice must not duplicate the demo Company or its filler accounts.
        self.assertEqual(demo.bank_accounts.count(), count_after_first)
        self.assertLessEqual(demo.bank_accounts.count(), 3)
        self.assertGreaterEqual(demo.bank_accounts.count(), 2)


class AdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(username="root", password="pw")
        self.client.force_login(self.admin)

    def test_user_admin_has_bank_account_inline(self):
        response = self.client.get("/admin/auth/user/add/")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # The inline exposes bank_accounts formset fields on the user page.
        self.assertIn("bank_accounts", content)


class PaymentAdminTests(LifecycleFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_superuser(username="root", password="pw"))

    def test_payments_are_read_only_in_admin(self):
        payment = self.pending("100.00")
        self.assertEqual(self.client.get("/admin/tracker/payment/add/").status_code, 403)
        change = self.client.get(f"/admin/tracker/payment/{payment.pk}/change/").content.decode()
        self.assertNotIn('name="status"', change)
        self.assertNotIn('name="bank_account"', change)
        self.assertEqual(
            self.client.get(f"/admin/tracker/payment/{payment.pk}/delete/").status_code, 403
        )


class OverviewTests(LifecycleFixture, TestCase):
    """The read-only page showing the signed-in Company's own data."""

    def setUp(self):
        super().setUp()
        theirs = self.new_expense("500.00", owner=self.other, description="Their desks")
        BankAccount.objects.create(owner=self.other, name="Their bank", account_number="8", balance=D("700.00"))
        self.canceled("30.00", expense=theirs)
        self.made("100.00")
        self.approved("50.00")
        self.new_expense("40.00", description="Printer paper")
        self.client.force_login(self.company)

    def page(self):
        return self.client.get(reverse("overview")).content.decode()

    def row(self, content, row_id):
        start = content.index(f'id="{row_id}"')
        return content[start:content.index("</tr>", start)]

    def test_anonymous_is_sent_to_login(self):
        self.client.logout()
        response = self.client.get(reverse("overview"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('overview')}")

    def test_shows_own_bank_accounts_expenses_and_payments(self):
        content = self.page()
        for text in (
            "Checking", "Office chairs", "Printer paper",
            "Made: 100.00 from Checking", "Approved: 50.00", "Available balance: 850.00",
        ):
            self.assertIn(text, content)

    def test_never_shows_another_companys_data(self):
        content = self.page()
        for text in ("Their desks", "Their bank", "700.00", "30.00"):
            self.assertNotIn(text, content)

    def test_totals_per_section(self):
        content = self.page()
        approved = self.row(content, "total-approved")
        self.assertIn("<td>1</td>", approved)
        self.assertIn("250.00", approved)
        self.assertIn("150.00", approved)
        pending = self.row(content, "total-pending-approval")
        self.assertIn("<td>1</td>", pending)
        self.assertIn("40.00", pending)
        self.assertIn("<td>0</td>", self.row(content, "total-paid"))

    def test_payments_by_state_count_only_own(self):
        content = self.page()
        self.assertIn("<tr><td>Made</td><td>1</td><td>100.00</td></tr>", content)
        self.assertIn("<tr><td>Approved</td><td>1</td><td>50.00</td></tr>", content)
        self.assertIn("<tr><td>Canceled</td><td>0</td><td>0.00</td></tr>", content)

    def test_menu_links_to_it(self):
        self.assertIn(reverse("overview"), self.client.get(reverse("expenses")).content.decode())

    def test_only_get_is_allowed(self):
        self.assertEqual(self.client.post(reverse("overview")).status_code, 405)
