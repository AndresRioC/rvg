# rvg

A web app where a **Company** records the money it owes and the money it pays out.

## Language

**Company**:
An organization that signs in to the app and sees only its own **Expenses**, **Payments** and **Bank Accounts**. Each **Company** has exactly one login.
_Avoid_: Client, tenant, account, user

**Expense**:
A cost the **Company** has incurred, such as a supplier invoice or a purchase.
_Avoid_: Bill, cost, charge

**Payment**:
Money the **Company** pays out to settle part or all of one **Expense**. It moves from pending to **Approved**, then to either **Made** or **Canceled**. An **Expense** has at most one **Active Payment** at a time.
_Avoid_: Transaction, installment, settlement

**Active Payment**:
A **Payment** that is pending or **Approved**; an **Expense** has at most one.
_Avoid_: Open payment, current payment, in-flight payment

**Approved**:
Said of a **Payment** that passed every check and waits to be **Made**; its amount is held against the **Available balance**.
_Avoid_: Confirmed, cleared, scheduled

**Made**:
Said of a **Payment** the app has carried out; its amount has left a **Bank Account**.
_Avoid_: Sent, executed, completed, paid out

**Available balance**:
The total of all **Bank Account** balances minus the **Approved** **Payments** not yet **Made**.
_Avoid_: Balance, funds, budget

**Canceled**:
Said of an **Approved** **Payment** the **Company** called off instead of making it. A **Canceled** **Payment** can never be reactivated; its **Expense** stays open for a new **Payment**.
_Avoid_: Voided, reversed, refunded, rejected

**Bank Account**:
An account of the **Company** that holds money and is drawn down as **Payments** are **Made**. A **Company** can have several.
_Avoid_: Budget, funds, wallet

**Outstanding amount**:
The part of an **Expense** not yet covered by **Made** **Payments**.
_Avoid_: Balance, remaining, due

### Expense sections

Every **Expense** sits in exactly one section; the first that applies wins.

**Paid**:
**Made** **Payments** cover the whole **Expense**.
_Avoid_: Settled, closed, complete

**Approved** (section):
The **Expense** has an **Approved** **Payment** waiting to be **Made** or **Canceled**.

**Partially paid**:
Some **Made** **Payments**, but an **Outstanding amount** is left.
_Avoid_: In progress, part-paid

**Pending approval**:
No **Made** **Payment** yet and nothing **Approved**, including an **Expense** with no **Payment** at all.
_Avoid_: Draft, open, new

**Canceled Payments**:
A separate list of every **Canceled** **Payment**. An **Expense** itself is never canceled.
