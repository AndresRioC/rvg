from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from tracker.models import BankAccount, Expense, Payment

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


class PaymentTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.client.force_login(self.company)
        self.expense = Expense.objects.create(
            owner=self.company,
            description="Office chairs",
            supplier="Furniture Co",
            amount=Decimal("250.00"),
            date="2026-12-01",
        )

    def _pay(self, expense, amount="100.00"):
        return self.client.post(
            reverse("payment-create", args=[expense.pk]), {"amount": amount}
        )

    def test_pay_button_appears_on_expense(self):
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn(reverse("payment-create", args=[self.expense.pk]), content)

    def test_pay_adds_pending_payment_shown_under_expense(self):
        response = self._pay(self.expense, "100.00")
        self.assertRedirects(response, reverse("expenses"))
        payment = Payment.objects.get(expense=self.expense)
        self.assertEqual(payment.status, Payment.PENDING)
        self.assertEqual(payment.amount, Decimal("100.00"))

        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("100.00", content)
        self.assertIn(reverse("payment-edit", args=[payment.pk]), content)

    def test_company_can_edit_pending_payment(self):
        self._pay(self.expense, "100.00")
        payment = Payment.objects.get(expense=self.expense)
        response = self.client.post(
            reverse("payment-edit", args=[payment.pk]), {"amount": "175.00"}
        )
        self.assertRedirects(response, reverse("expenses"))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal("175.00"))

    def test_company_can_delete_pending_payment(self):
        self._pay(self.expense, "100.00")
        payment = Payment.objects.get(expense=self.expense)
        response = self.client.post(reverse("payment-delete", args=[payment.pk]))
        self.assertRedirects(response, reverse("expenses"))
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())

    def test_payment_delete_accepts_only_post(self):
        self._pay(self.expense, "100.00")
        payment = Payment.objects.get(expense=self.expense)
        response = self.client.get(reverse("payment-delete", args=[payment.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())

    def test_after_deleting_a_payment_a_new_one_can_be_added(self):
        self._pay(self.expense, "100.00")
        payment = Payment.objects.get(expense=self.expense)
        self.client.post(reverse("payment-delete", args=[payment.pk]))
        response = self._pay(self.expense, "120.00")
        self.assertRedirects(response, reverse("expenses"))
        self.assertEqual(Payment.objects.filter(expense=self.expense).count(), 1)

    def test_adding_payment_with_open_payment_is_refused_with_message(self):
        self._pay(self.expense, "100.00")
        response = self._pay(self.expense, "50.00")
        # Redirect back to Expenses without creating a second Payment.
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("expenses"))
        self.assertEqual(Payment.objects.filter(expense=self.expense).count(), 1)
        # The message is shown on the page the Company lands on.
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("already has an open Payment", content)

    def test_approved_payment_also_blocks_a_new_one(self):
        # Forward-looking: an Approved Payment counts as open too.
        Payment.objects.create(
            expense=self.expense, amount=Decimal("100.00"), status=Payment.APPROVED
        )
        response = self._pay(self.expense, "50.00")
        self.assertRedirects(response, reverse("expenses"))
        self.assertEqual(Payment.objects.filter(expense=self.expense).count(), 1)

    def test_expense_with_pending_payment_stays_under_pending_approval(self):
        self._pay(self.expense, "100.00")
        content = self.client.get(reverse("expenses")).content.decode()
        pending_index = content.find("Pending approval")
        approved_index = content.find('id="approved"')
        self.assertNotEqual(pending_index, -1)
        # The Expense (and its Payment) render before the Approved section.
        self.assertLess(pending_index, content.find("Office chairs"))
        self.assertLess(content.find("Office chairs"), approved_index)

    def test_viewing_other_companys_payment_edit_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        payment = Payment.objects.create(
            expense=other_expense, amount=Decimal("5.00"), status=Payment.PENDING
        )
        self.assertEqual(
            self.client.get(reverse("payment-edit", args=[payment.pk])).status_code,
            404,
        )

    def test_editing_other_companys_payment_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        payment = Payment.objects.create(
            expense=other_expense, amount=Decimal("5.00"), status=Payment.PENDING
        )
        response = self.client.post(
            reverse("payment-edit", args=[payment.pk]), {"amount": "9.00"}
        )
        self.assertEqual(response.status_code, 404)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal("5.00"))

    def test_deleting_other_companys_payment_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        payment = Payment.objects.create(
            expense=other_expense, amount=Decimal("5.00"), status=Payment.PENDING
        )
        response = self.client.post(reverse("payment-delete", args=[payment.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())

    def test_paying_other_companys_expense_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("10.00"), date="2026-12-01",
        )
        response = self.client.post(
            reverse("payment-create", args=[other_expense.pk]), {"amount": "5.00"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Payment.objects.count(), 0)


class MakePaymentTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.client.force_login(self.company)
        self.account = BankAccount.objects.create(
            owner=self.company, name="Checking", account_number="1", balance=Decimal("1000.00")
        )
        self.expense = Expense.objects.create(
            owner=self.company,
            description="Office chairs",
            supplier="Furniture Co",
            amount=Decimal("250.00"),
            date="2026-12-01",
        )

    def _approved(self, amount="100.00", expense=None):
        expense = expense or self.expense
        return Payment.objects.create(
            expense=expense, amount=Decimal(amount), status=Payment.APPROVED
        )

    def _make(self, payment, account=None):
        account = account or self.account
        return self.client.post(
            reverse("payment-make", args=[payment.pk]),
            {"bank_account": account.pk},
        )

    # --- Make action basics ------------------------------------------
    def test_make_accepts_only_post(self):
        payment = self._approved("100.00")
        response = self.client.get(reverse("payment-make", args=[payment.pk]))
        self.assertEqual(response.status_code, 405)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)

    def test_make_only_applies_to_approved_payment(self):
        payment = Payment.objects.create(
            expense=self.expense, amount=Decimal("100.00"), status=Payment.PENDING
        )
        self._make(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)
        self.assertIsNone(payment.bank_account)

    def test_make_requires_own_bank_account(self):
        other_account = BankAccount.objects.create(
            owner=self.other, name="Theirs", account_number="9", balance=Decimal("9999.00")
        )
        payment = self._approved("100.00")
        response = self._make(payment, account=other_account)
        self.assertEqual(response.status_code, 404)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)
        other_account.refresh_from_db()
        self.assertEqual(other_account.balance, Decimal("9999.00"))

    def test_make_refused_when_balance_below_amount(self):
        self.account.balance = Decimal("50.00")
        self.account.save()
        payment = self._approved("100.00")
        self._make(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("50.00"))
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("Bank Account balance", content)

    def test_make_reduces_balance_records_account_and_marks_made(self):
        payment = self._approved("100.00")
        response = self._make(payment)
        self.assertRedirects(response, reverse("expenses"))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.MADE)
        self.assertEqual(payment.bank_account, self.account)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("900.00"))

    def test_available_balance_not_double_counted_after_make(self):
        payment = self._approved("100.00")
        self._make(payment)
        # Bank balance is now 900 and the hold is released, so Available
        # balance is 900, not 800.
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("900.00", content)
        self.assertNotIn("800.00", content)

    # --- Sections -----------------------------------------------------
    def test_partially_paid_expense_appears_under_partially_paid(self):
        payment = self._approved("100.00")
        self._make(payment)  # 100 of 250 made, 150 outstanding
        content = self.client.get(reverse("expenses")).content.decode()
        partially_index = content.find('id="partially-paid"')
        office_index = content.find("Office chairs")
        approved_index = content.find('id="approved"')
        self.assertNotEqual(partially_index, -1)
        self.assertLess(approved_index, partially_index)
        self.assertLess(partially_index, office_index)
        self.assertIn("150.00", content)  # reduced outstanding

    def test_fully_paid_expense_appears_under_paid(self):
        payment = self._approved("250.00")
        self._make(payment)
        content = self.client.get(reverse("expenses")).content.decode()
        paid_index = content.find('id="paid"')
        office_index = content.find("Office chairs")
        self.assertNotEqual(paid_index, -1)
        self.assertLess(paid_index, office_index)

    # --- Paid Expense is locked --------------------------------------
    def test_paid_expense_has_no_pay_button(self):
        payment = self._approved("250.00")
        self._make(payment)
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertNotIn(reverse("payment-create", args=[self.expense.pk]), content)

    def test_paid_expense_cannot_be_edited(self):
        payment = self._approved("250.00")
        self._make(payment)
        response = self.client.post(
            reverse("expense-edit", args=[self.expense.pk]),
            {"description": "Hacked", "supplier": "Furniture Co",
             "amount": "999.00", "date": "2026-12-01"},
        )
        self.assertRedirects(response, reverse("expenses"))
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.description, "Office chairs")
        self.assertEqual(self.expense.amount, Decimal("250.00"))

    # --- Expense with a Made Payment ---------------------------------
    def test_expense_with_made_payment_cannot_be_deleted(self):
        payment = self._approved("100.00")
        self._make(payment)
        self.client.post(reverse("expense-delete", args=[self.expense.pk]))
        self.assertTrue(Expense.objects.filter(pk=self.expense.pk).exists())

    def test_expense_amount_cannot_go_below_made_plus_approved(self):
        made = self._approved("100.00")
        self._make(made)  # 100 made, 150 outstanding
        self._approved("60.00")  # 60 approved -> floor is 160
        response = self.client.post(
            reverse("expense-edit", args=[self.expense.pk]),
            {"description": "Office chairs", "supplier": "Furniture Co",
             "amount": "150.00", "date": "2026-12-01"},
        )
        self.assertEqual(response.status_code, 200)
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("250.00"))
        # At or above the floor it's allowed.
        response = self.client.post(
            reverse("expense-edit", args=[self.expense.pk]),
            {"description": "Office chairs", "supplier": "Furniture Co",
             "amount": "160.00", "date": "2026-12-01"},
        )
        self.assertRedirects(response, reverse("expenses"))
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("160.00"))

    # --- Partial payments run one after another ----------------------
    def test_new_payment_can_be_added_after_previous_is_made(self):
        made = self._approved("100.00")
        self._make(made)
        response = self.client.post(
            reverse("payment-create", args=[self.expense.pk]), {"amount": "120.00"}
        )
        self.assertRedirects(response, reverse("expenses"))
        self.assertEqual(
            Payment.objects.filter(expense=self.expense, status=Payment.PENDING).count(),
            1,
        )

    def test_approval_after_made_uses_reduced_outstanding(self):
        made = self._approved("100.00")
        self._make(made)  # outstanding now 150
        over = Payment.objects.create(
            expense=self.expense, amount=Decimal("160.00"), status=Payment.PENDING
        )
        self.client.post(reverse("payment-approve", args=[over.pk]))
        over.refresh_from_db()
        self.assertEqual(over.status, Payment.PENDING)  # exceeds reduced outstanding
        over.amount = Decimal("150.00")
        over.save()
        self.client.post(reverse("payment-approve", args=[over.pk]))
        over.refresh_from_db()
        self.assertEqual(over.status, Payment.APPROVED)

    # --- Made Payment is locked --------------------------------------
    def test_made_payment_cannot_be_edited(self):
        payment = self._approved("100.00")
        self._make(payment)
        response = self.client.post(
            reverse("payment-edit", args=[payment.pk]), {"amount": "175.00"}
        )
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal("100.00"))
        self.assertNotEqual(response.status_code, 200)

    def test_made_payment_cannot_be_deleted(self):
        payment = self._approved("100.00")
        self._make(payment)
        self.client.post(reverse("payment-delete", args=[payment.pk]))
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())


class CancelPaymentTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.client.force_login(self.company)
        self.account = BankAccount.objects.create(
            owner=self.company, name="Checking", account_number="1", balance=Decimal("1000.00")
        )
        self.expense = Expense.objects.create(
            owner=self.company,
            description="Office chairs",
            supplier="Furniture Co",
            amount=Decimal("250.00"),
            date="2026-12-01",
        )

    def _approved(self, amount="100.00", expense=None):
        expense = expense or self.expense
        return Payment.objects.create(
            expense=expense, amount=Decimal(amount), status=Payment.APPROVED
        )

    def _cancel(self, payment):
        return self.client.post(reverse("payment-cancel", args=[payment.pk]))

    # --- Cancel action basics ----------------------------------------
    def test_cancel_accepts_only_post(self):
        payment = self._approved("100.00")
        response = self.client.get(reverse("payment-cancel", args=[payment.pk]))
        self.assertEqual(response.status_code, 405)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)

    def test_cancel_moves_approved_to_canceled(self):
        payment = self._approved("100.00")
        response = self._cancel(payment)
        self.assertRedirects(response, reverse("expenses"))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.CANCELED)

    def test_cancel_refused_on_pending_payment(self):
        payment = Payment.objects.create(
            expense=self.expense, amount=Decimal("100.00"), status=Payment.PENDING
        )
        self._cancel(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)

    def test_cancel_refused_on_made_payment(self):
        payment = self._approved("100.00")
        self.client.post(
            reverse("payment-make", args=[payment.pk]),
            {"bank_account": self.account.pk},
        )
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.MADE)
        self._cancel(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.MADE)

    def test_canceling_other_companys_payment_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("500.00"), date="2026-12-01",
        )
        payment = Payment.objects.create(
            expense=other_expense, amount=Decimal("5.00"), status=Payment.APPROVED
        )
        response = self._cancel(payment)
        self.assertEqual(response.status_code, 404)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)

    # --- Releasing the hold, leaving Bank Accounts alone -------------
    def test_cancel_releases_hold_and_leaves_balances_unchanged(self):
        payment = self._approved("100.00")
        # Held: Available balance is 900 while Approved.
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("900.00", content)
        self._cancel(payment)
        # Released: Available balance rises back to 1000.
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("1000.00", content)
        # No Bank Account balance changed.
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("1000.00"))

    # --- Expense returns to its section and takes a new Payment -------
    def test_expense_returns_to_pending_approval_after_cancel(self):
        payment = self._approved("100.00")
        self._cancel(payment)
        content = self.client.get(reverse("expenses")).content.decode()
        pending_index = content.find('id="pending-approval"')
        office_index = content.find("Office chairs")
        approved_index = content.find('id="approved"')
        self.assertLess(pending_index, office_index)
        self.assertLess(office_index, approved_index)

    def test_expense_returns_to_partially_paid_after_cancel_when_made_exists(self):
        made = self._approved("100.00")
        self.client.post(
            reverse("payment-make", args=[made.pk]),
            {"bank_account": self.account.pk},
        )  # 100 made, 150 outstanding
        later = self._approved("50.00")
        self._cancel(later)
        content = self.client.get(reverse("expenses")).content.decode()
        partially_index = content.find('id="partially-paid"')
        office_index = content.find("Office chairs")
        self.assertNotEqual(partially_index, -1)
        self.assertLess(partially_index, office_index)

    def test_new_payment_can_be_added_after_cancel(self):
        payment = self._approved("100.00")
        self._cancel(payment)
        response = self.client.post(
            reverse("payment-create", args=[self.expense.pk]), {"amount": "120.00"}
        )
        self.assertRedirects(response, reverse("expenses"))
        self.assertEqual(
            Payment.objects.filter(expense=self.expense, status=Payment.PENDING).count(),
            1,
        )

    # --- Canceled Payments tab ---------------------------------------
    def test_canceled_payments_tab_lists_only_own(self):
        mine = self._approved("100.00")
        self._cancel(mine)
        other_expense = Expense.objects.create(
            owner=self.other, description="Their secret desks", supplier="X",
            amount=Decimal("500.00"), date="2026-12-01",
        )
        Payment.objects.create(
            expense=other_expense, amount=Decimal("77.00"), status=Payment.CANCELED
        )
        content = self.client.get(reverse("expenses")).content.decode()
        canceled_index = content.find('id="canceled-payments"')
        self.assertNotEqual(canceled_index, -1)
        # My Canceled Payment and its Expense are listed in the tab...
        canceled_section = content[canceled_index:]
        self.assertIn("Office chairs", canceled_section)
        # ...but not the other Company's Canceled Payment, anywhere.
        self.assertNotIn("Their secret desks", content)

    # --- A Canceled Payment is final ---------------------------------
    def test_canceled_payment_cannot_be_approved(self):
        payment = self._approved("100.00")
        self._cancel(payment)
        self.client.post(reverse("payment-approve", args=[payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.CANCELED)

    def test_canceled_payment_cannot_be_made(self):
        payment = self._approved("100.00")
        self._cancel(payment)
        self.client.post(
            reverse("payment-make", args=[payment.pk]),
            {"bank_account": self.account.pk},
        )
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.CANCELED)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("1000.00"))

    def test_canceled_payment_cannot_be_edited(self):
        payment = self._approved("100.00")
        self._cancel(payment)
        response = self.client.post(
            reverse("payment-edit", args=[payment.pk]), {"amount": "175.00"}
        )
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal("100.00"))
        self.assertNotEqual(response.status_code, 200)

    def test_canceled_payment_cannot_be_deleted(self):
        payment = self._approved("100.00")
        self._cancel(payment)
        self.client.post(reverse("payment-delete", args=[payment.pk]))
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())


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


class ApprovalTests(TestCase):
    def setUp(self):
        self.company = User.objects.create_user(username="acme", password="pw")
        self.other = User.objects.create_user(username="other", password="pw")
        self.client.force_login(self.company)
        self.account = BankAccount.objects.create(
            owner=self.company, name="Checking", account_number="1", balance=Decimal("1000.00")
        )
        self.expense = Expense.objects.create(
            owner=self.company,
            description="Office chairs",
            supplier="Furniture Co",
            amount=Decimal("250.00"),
            date="2026-12-01",
        )

    def _pending(self, amount="100.00", expense=None):
        expense = expense or self.expense
        return Payment.objects.create(
            expense=expense, amount=Decimal(amount), status=Payment.PENDING
        )

    def _approve(self, payment):
        return self.client.post(reverse("payment-approve", args=[payment.pk]))

    # --- Approve action basics ---------------------------------------
    def test_approve_accepts_only_post(self):
        payment = self._pending("100.00")
        response = self.client.get(reverse("payment-approve", args=[payment.pk]))
        self.assertEqual(response.status_code, 405)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)

    def test_approve_moves_pending_to_approved(self):
        payment = self._pending("100.00")
        response = self._approve(payment)
        self.assertRedirects(response, reverse("expenses"))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)

    def test_approving_other_companys_payment_returns_404(self):
        other_expense = Expense.objects.create(
            owner=self.other, description="Theirs", supplier="X",
            amount=Decimal("500.00"), date="2026-12-01",
        )
        payment = Payment.objects.create(
            expense=other_expense, amount=Decimal("5.00"), status=Payment.PENDING
        )
        response = self._approve(payment)
        self.assertEqual(response.status_code, 404)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)

    # --- The three checks --------------------------------------------
    def test_refused_when_amount_not_above_zero(self):
        payment = Payment.objects.create(
            expense=self.expense, amount=Decimal("0.00"), status=Payment.PENDING
        )
        self._approve(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("greater than zero", content)

    def test_refused_when_amount_exceeds_outstanding(self):
        payment = self._pending("300.00")  # expense amount is 250
        self._approve(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("Outstanding amount", content)

    def test_refused_when_amount_exceeds_available_balance(self):
        self.account.balance = Decimal("50.00")
        self.account.save()
        payment = self._pending("100.00")  # within outstanding (250) but over balance (50)
        self._approve(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("Available balance", content)

    def test_approve_succeeds_at_exact_limits(self):
        self.account.balance = Decimal("250.00")
        self.account.save()
        payment = self._pending("250.00")  # == outstanding == available balance
        self._approve(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.APPROVED)

    # --- Hold on the Available balance -------------------------------
    def test_available_balance_drops_by_approved_amount(self):
        payment = self._pending("100.00")
        self._approve(payment)
        content = self.client.get(reverse("expenses")).content.decode()
        self.assertIn("900.00", content)
        content = self.client.get(reverse("bank-accounts")).content.decode()
        self.assertIn("900.00", content)

    def test_two_approvals_cannot_both_count_on_same_money(self):
        self.account.balance = Decimal("150.00")
        self.account.save()
        e2 = Expense.objects.create(
            owner=self.company, description="Desks", supplier="F",
            amount=Decimal("200.00"), date="2026-12-01",
        )
        p1 = self._pending("100.00")
        p2 = self._pending("100.00", expense=e2)
        self._approve(p1)
        self._approve(p2)  # only 50 left after first hold
        p1.refresh_from_db()
        p2.refresh_from_db()
        self.assertEqual(p1.status, Payment.APPROVED)
        self.assertEqual(p2.status, Payment.PENDING)

    # --- Sections -----------------------------------------------------
    def test_expense_with_approved_payment_appears_under_approved(self):
        payment = self._pending("100.00")
        self._approve(payment)
        content = self.client.get(reverse("expenses")).content.decode()
        approved_index = content.find('id="approved"')
        pending_index = content.find('id="pending-approval"')
        office_index = content.find("Office chairs")
        self.assertNotEqual(approved_index, -1)
        self.assertLess(approved_index, office_index)
        self.assertLess(pending_index, approved_index)

    # --- Locking the Approved Payment --------------------------------
    def test_editing_approved_payment_is_refused(self):
        payment = self._pending("100.00")
        self._approve(payment)
        response = self.client.post(
            reverse("payment-edit", args=[payment.pk]), {"amount": "175.00"}
        )
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal("100.00"))
        self.assertNotEqual(response.status_code, 200)

    def test_deleting_approved_payment_is_refused(self):
        payment = self._pending("100.00")
        self._approve(payment)
        self.client.post(reverse("payment-delete", args=[payment.pk]))
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())

    # --- Locking the Expense -----------------------------------------
    def test_deleting_expense_with_approved_payment_is_refused(self):
        payment = self._pending("100.00")
        self._approve(payment)
        self.client.post(reverse("expense-delete", args=[self.expense.pk]))
        self.assertTrue(Expense.objects.filter(pk=self.expense.pk).exists())

    def test_cannot_edit_expense_amount_below_approved_amount(self):
        payment = self._pending("100.00")
        self._approve(payment)
        response = self.client.post(
            reverse("expense-edit", args=[self.expense.pk]),
            {"description": "Office chairs", "supplier": "Furniture Co",
             "amount": "50.00", "date": "2026-12-01"},
        )
        self.assertEqual(response.status_code, 200)
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("250.00"))

    def test_can_edit_expense_amount_at_or_above_approved_amount(self):
        payment = self._pending("100.00")
        self._approve(payment)
        response = self.client.post(
            reverse("expense-edit", args=[self.expense.pk]),
            {"description": "Office chairs", "supplier": "Furniture Co",
             "amount": "120.00", "date": "2026-12-01"},
        )
        self.assertRedirects(response, reverse("expenses"))
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("120.00"))

    # --- Shortfall ----------------------------------------------------
    def test_lowering_balance_into_shortfall_is_allowed_and_shown(self):
        payment = self._pending("100.00")
        self._approve(payment)  # holds 100, available now 900
        self.client.post(
            reverse("bank-account-edit", args=[self.account.pk]), {"balance": "40.00"}
        )
        content = self.client.get(reverse("bank-accounts")).content.decode()
        self.assertIn("-60.00", content)
        self.assertIn("shortfall", content.lower())

    def test_approval_refused_while_in_shortfall(self):
        p1 = self._pending("100.00")
        self._approve(p1)
        self.account.balance = Decimal("40.00")
        self.account.save()  # available now -60
        e2 = Expense.objects.create(
            owner=self.company, description="Desks", supplier="F",
            amount=Decimal("200.00"), date="2026-12-01",
        )
        p2 = self._pending("10.00", expense=e2)
        self._approve(p2)
        p2.refresh_from_db()
        self.assertEqual(p2.status, Payment.PENDING)
