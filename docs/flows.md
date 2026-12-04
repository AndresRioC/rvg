# Expense and Payment flows

How an **Expense** moves through the app and how its **Payments** move through their lifecycle. Terms in bold are defined in [GLOSSARY.md](../GLOSSARY.md). The rules live in `tracker/models.py`; the views only call them and show any refusal as a message.

## 1. From Expense to Paid

What a **Company** does on the main page, start to finish. Partial payments repeat the loop until the Expense is **Paid**.

```mermaid
flowchart TD
    A["Company records an Expense<br/>(description, supplier, amount, date)"] --> B["Section: Pending approval"]
    B --> C{"Pay: add a Payment<br/>amount above 0?<br/>no Active Payment?<br/>Expense not Paid?"}
    C -- "refused" --> B
    C -- "ok" --> D["Pending Payment<br/>(can be edited or deleted)"]
    D --> E{"Approve<br/>1. amount above 0<br/>2. at most the Outstanding amount<br/>3. at most the Available balance"}
    E -- "refused: message names the check" --> D
    E -- "ok: amount is held against<br/>the Available balance" --> F["Section: Approved"]
    F --> G{"Make: choose a Bank Account<br/>does that account alone<br/>cover the amount?"}
    G -- "refused" --> F
    G -- "ok: account balance is debited" --> H{"Outstanding amount left?"}
    H -- "yes" --> I["Section: Partially paid"]
    H -- "no" --> J["Section: Paid<br/>(locked: no edit, no Pay)"]
    I -- "Pay again" --> C
    F -- "Cancel: hold released,<br/>no balance changes" --> K["Payment listed under<br/>Canceled Payments (final)"]
    K --> L{"Any Made Payment?"}
    L -- "no" --> B
    L -- "yes" --> I
```

## 2. Payment lifecycle

Every state a **Payment** can be in, and the one method that moves it. **Made** and **Canceled** are final. An Expense has at most one **Active Payment** (pending or Approved) at a time; a database constraint enforces it.

```mermaid
stateDiagram-v2
    [*] --> Pending: expense.add_payment(amount)
    Pending --> Pending: change_amount(amount)
    Pending --> [*]: discard()
    Pending --> Approved: approve()
    Approved --> Made: make(bank_account)
    Approved --> Canceled: cancel()
    Made --> [*]
    Canceled --> [*]

    note right of Approved
        Amount is held against
        the Available balance
    end note
    note right of Made
        Amount has left
        one Bank Account
    end note
```

| Step | Allowed from | Refused when | Effect |
|---|---|---|---|
| `add_payment` | Expense | an Active Payment exists, Expense is Paid, amount is 0 or less | creates a pending Payment |
| `change_amount` | pending | not pending, amount is 0 or less | new amount |
| `discard` | pending | not pending | Payment deleted |
| `approve` | pending | amount is 0 or less, above the Outstanding amount, or above the Available balance | Approved; amount held |
| `make` | Approved | account belongs to another Company, or its balance can't cover the amount | Made; account debited; hold released |
| `cancel` | Approved | not Approved | Canceled; hold released; no balance changes |

## 3. Which section an Expense is in

`Expense.section()` checks these in order; the first that applies wins. **Canceled Payments** is a separate list, not a section.

```mermaid
flowchart TD
    S(["Expense"]) --> P{"Made Payments cover<br/>the whole amount?"}
    P -- "yes" --> PAID["Paid"]
    P -- "no" --> A{"Has an Approved Payment?"}
    A -- "yes" --> APP["Approved"]
    A -- "no" --> M{"Any Made Payment?"}
    M -- "yes" --> PP["Partially paid"]
    M -- "no" --> PA["Pending approval"]
```

## 4. What may be done to an Expense

| Action | Allowed when | Otherwise |
|---|---|---|
| Edit (`change`) | the Expense isn't Paid, and the new amount is at least Made plus Approved | the form shows the error |
| Delete (`discard`) | every Payment is pending; they are deleted with it | refused, so Canceled Payments are never erased |
| Pay (`add_payment`) | no Active Payment and not Paid | refused with a message |

## 5. Making a Payment, step by step

Two requests arriving at the same moment can't both pass the checks: every step locks the rows it depends on, always in the order **Bank Accounts → Expense → Payment**, and checks a freshly reloaded copy inside one transaction. On SQLite, transactions also take the write lock as they start (`IMMEDIATE`).

```mermaid
sequenceDiagram
    actor C as Company
    participant V as payment_make view
    participant P as Payment.make()
    participant DB as Database

    C->>V: POST Make (chosen Bank Account)
    V->>DB: Payment and Bank Account belong to this Company?
    alt not theirs
        V-->>C: 404
    else no Bank Account chosen
        V-->>C: "Choose a Bank Account to make this Payment."
    end
    V->>P: make(bank_account)
    P->>DB: BEGIN
    P->>DB: lock the Company's Bank Accounts
    P->>DB: lock the Expense
    P->>DB: lock and reload the Payment
    alt not Approved, or the account is short
        P-->>V: PaymentRefused(message)
        P->>DB: ROLLBACK
        V-->>C: redirect with the message
    else checks pass
        P->>DB: debit the account, mark the Payment Made
        P->>DB: COMMIT
        V-->>C: redirect to the main page
    end
```
