from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from tracker.models import BankAccount

User = get_user_model()

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demo-password"

FILLER_ACCOUNTS = [
    {"name": "Checking", "account_number": "0001", "balance": Decimal("5000.00")},
    {"name": "Savings", "account_number": "0002", "balance": Decimal("12000.00")},
    {"name": "Petty Cash", "account_number": "0003", "balance": Decimal("300.00")},
]


class Command(BaseCommand):
    help = "Create a demo Company with filler Bank Accounts. Running it twice makes no duplicates."

    def handle(self, *args, **options):
        company, created = User.objects.get_or_create(username=DEMO_USERNAME)
        if created:
            company.set_password(DEMO_PASSWORD)
            company.save()
            self.stdout.write(f"Created demo Company '{DEMO_USERNAME}'.")
        else:
            self.stdout.write(f"Demo Company '{DEMO_USERNAME}' already exists.")

        for data in FILLER_ACCOUNTS:
            _, acct_created = BankAccount.objects.get_or_create(
                owner=company,
                account_number=data["account_number"],
                defaults={"name": data["name"], "balance": data["balance"]},
            )
            if acct_created:
                self.stdout.write(f"  Added Bank Account '{data['name']}'.")

        self.stdout.write(self.style.SUCCESS("Seed complete."))
