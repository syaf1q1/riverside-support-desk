"""Insert DEMO accounts into the privacy database (PostgreSQL, DATABASE_URL in .env) for class testing.

Run:   python seed_demo_data.py

It creates one confirmed account for every customer in data/orders.json. Each account gets ITS OWN password:
"Riverside" + the number of that customer's first order, eg. mei@example.test (RG-1003) -> Riverside1003.
Passwords are saved only as a salted hash, exactly like a real sign-up.
Safe to run again: an existing demo account gets its demo password back (only @example.test style addresses,
never a real e-mail address).

DEMO ONLY - never load these accounts into a real shop database.
"""
import json

import privacy_db as db
import tools


STAFF_EMAIL = "staff@example.test"       # the one staff member for this demo
STAFF_PASSWORD = "AgentDesk-2026"


def demo_password(first_order_id: str) -> str:
    return "Riverside" + first_order_id.split("-")[-1]


def main():
    db.init_db()
    orders = json.loads((tools.DATA / "orders.json").read_text(encoding="utf-8"))
    customers = {}
    for order in orders:
        customers.setdefault(order["customer_email"].lower(), []).append(order["order_id"])

    print(f"{'e-mail':<24} {'password':<15} {'orders':<20} result")
    print("-" * 80)
    for email, order_ids in customers.items():
        password = demo_password(order_ids[0])
        if not db.is_test_email(email):
            result = "skipped (real e-mail address, not a demo account)"
            password = "-"
        elif (user := db.get_user_by_email(email)) and user["verified_at"]:
            db.set_password(user["id"], password)
            result = "already exists (demo password reset)"
        else:
            db.confirm_signup(db.start_signup(email, password))
            result = "created"
        print(f"{email:<24} {password:<15} {', '.join(order_ids):<20} {result}")

    # ONE staff account (role 'emp'): same log-in screen, but it opens the staff pages
    staff = db.get_user_by_email(STAFF_EMAIL)
    if staff and staff["verified_at"]:
        db.set_password(staff["id"], STAFF_PASSWORD)
        result = "already exists (password reset)"
    else:
        db.confirm_signup(db.start_signup(STAFF_EMAIL, STAFF_PASSWORD))
        staff, result = db.get_user_by_email(STAFF_EMAIL), "created"
    db.set_role(staff["id"], "emp")
    print(f"{STAFF_EMAIL:<24} {STAFF_PASSWORD:<15} {'(STAFF, role emp)':<20} {result}")

    print(f"\nDatabase: {db.database_label()}")
    print("Log in with an e-mail above and ITS password. Customers see their orders; the staff account "
          "opens the agent work page, pending approval and dashboard.")


if __name__ == "__main__":
    main()
