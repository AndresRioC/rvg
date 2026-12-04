from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from tracker.models import BankAccount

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
