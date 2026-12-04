# Database structure

Four tables. A **Company** is Django's built-in `auth_user`: one login per Company, with no separate Company table. Everything else is owned by a Company, directly or through its Expense. Terms in bold are defined in [GLOSSARY.md](../GLOSSARY.md).

```mermaid
erDiagram
    auth_user ||--o{ tracker_bankaccount : "owns"
    auth_user ||--o{ tracker_expense : "owns"
    tracker_expense ||--o{ tracker_payment : "settled by"
    tracker_bankaccount |o--o{ tracker_payment : "pays (once Made)"

    auth_user {
        int id PK
        string username "the Company's login"
        string password "hashed"
        bool is_staff "can open Django admin"
    }
    tracker_bankaccount {
        int id PK
        int owner_id FK "auth_user, CASCADE"
        string name
        string account_number
        decimal balance "12 digits, 2 decimals"
    }
    tracker_expense {
        int id PK
        int owner_id FK "auth_user, CASCADE"
        string description
        string supplier
        decimal amount "above 0"
        date date
    }
    tracker_payment {
        int id PK
        int expense_id FK "tracker_expense, CASCADE"
        decimal amount
        string status "pending, approved, made, canceled"
        int bank_account_id FK "nullable, PROTECT; set when Made"
        datetime created_at
        datetime updated_at
    }
```

## Rules the database enforces

- **One Active Payment per Expense**: a partial unique index, `one_active_payment_per_expense`, on `tracker_payment(expense_id)` where `status` is `pending` or `approved`.
- **A Bank Account that has paid can't be deleted**: `tracker_payment.bank_account_id` uses `PROTECT`.
- **Deleting a Company deletes its data**: Bank Accounts and Expenses use `CASCADE` on `owner_id`, and Payments `CASCADE` from their Expense. The app itself never deletes a Company; only Django admin can.

## Values that are computed, never stored

| Value | Computed as |
|---|---|
| **Outstanding amount** | Expense amount − its Made Payments |
| **Available balance** | sum of the Company's Bank Account balances − its Approved Payments |
| Section | `Expense.section()`, see [flows.md](flows.md#3-which-section-an-expense-is-in) |
| Minimum amount an Expense can be edited to | its Made + Approved Payments |

## Rules enforced in code, not in the database

These live in `tracker/models.py` and run inside a transaction with row locks:

- A Payment's status only moves pending → Approved → Made or Canceled.
- Approval checks: amount above 0, at most the Outstanding amount, at most the Available balance.
- Make debits one Bank Account, which must be the Company's own and cover the amount.
- An Expense can be deleted only while all its Payments are pending.

## Where to look at the data

- **`/overview/`**: the signed-in Company's own Bank Accounts, Expenses and Payments on one read-only page, with totals per section and per Payment state.
- **`/admin/`**: Django admin, for creating Companies and their Bank Accounts. Payments are read-only there.
