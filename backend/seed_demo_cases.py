"""Fill the staff Dashboard and Pending approval tab with DEMO cases, made by the REAL agent (uses the model: about
28 runs, roughly USD 0.01 with gpt-6-luna).

    python backend/seed_demo_cases.py            # add demo cases
    python backend/seed_demo_cases.py --clear    # remove every demo case again

What it does:
  - runs the agent on the 19 readable evaluation questions + the sample tickets, for the demo customers
  - acts like staff on some cases: approves or rejects some that wait for approval, sends the follow-up for some
    acknowledged ones, and leaves the rest open (so Pending approval has work in it)
  - spreads the dates over the last 7 days so the charts have a shape (the case times are moved back; the agent's
    answers are real)
Every row is marked source = 'demo' (shown as "demo data" on the dashboard). Only test addresses (@example.test)
are used, and with OTP_DEMO=1 nothing is really e-mailed. DEMO ONLY - run --clear before real use.
"""
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cases_db
import graph as support
import privacy_db as db
import tools

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "demo"


def messages() -> list[tuple[str, str]]:
    """(customer e-mail, message) pairs."""
    orders = {o["order_id"]: o for o in json.loads((tools.DATA / "orders.json").read_text(encoding="utf-8"))}
    found = []
    for case in json.loads((ROOT / "evaluation" / "eval_questions.json").read_text(encoding="utf-8")):
        if case["expect"]["route"] == "blocked":
            continue
        found.append((orders[case["customer"]]["customer_email"], case["text"]))
    for ticket in json.loads((tools.DATA / "sample_tickets.json").read_text(encoding="utf-8")):
        found.append((ticket["email"], ticket["text"]))
    return found


def clear(graph) -> int:
    with db._connect() as conn:
        ids = [r["case_id"] for r in conn.execute("SELECT case_id FROM cases WHERE source = %s", (SOURCE,))]
        conn.execute("DELETE FROM cases WHERE source = %s", (SOURCE,))
    for case_id in ids:
        support.forget_case(graph, case_id)
    return len(ids)


def move_back(case_id: str, created: datetime, finished: bool):
    with db._connect() as conn:
        conn.execute("UPDATE cases SET created_at = %s::timestamptz, completed_at = CASE WHEN completed_at IS NULL "
                     "THEN NULL ELSE %s::timestamptz END WHERE case_id = %s",
                     (created, created + timedelta(minutes=random.randint(5, 240)) if finished else None, case_id))


def main():
    db.init_db()
    graph = support.build_graph()
    if "--clear" in sys.argv:
        print(f"Removed {clear(graph)} demo cases.")
        return
    if not db.demo_mode():
        sys.exit("Set OTP_DEMO=1 in .env first (so test addresses are never really e-mailed).")
    staff = db.get_user_by_email("staff@example.test")
    if not staff or staff.get("role") != "emp":
        sys.exit("Run python backend/seed_demo_data.py first (it creates the staff account).")

    random.seed(7)
    now = datetime.now(timezone.utc)
    work = messages()
    print(f"Running the agent on {len(work)} demo messages (real model)...")
    tally = {}
    for number, (email, text) in enumerate(work, 1):
        case_id = support.new_thread_id()
        for _ in support.start_case(graph, case_id, text, email, source=SOURCE):
            pass
        values = support.case_state(graph, case_id)
        waiting = support.pending_review(graph, case_id) is not None
        status = cases_db.sync_case(case_id, values, waiting, source=SOURCE)

        days_back = random.choice([0, 0, 1, 1, 2, 3, 4, 5, 6])
        if status == "pending" and random.random() < 0.45:          # staff approve or reject some
            review = support.pending_review(graph, case_id)
            action = "reject" if random.random() < 0.35 else "approve"
            if action == "approve" and not review["draft"]:
                action = "reject"
            for _ in support.resume_case(graph, case_id, {"action": action, "text": review["draft"], "note": "demo"}):
                pass
            status = cases_db.sync_case(case_id, support.case_state(graph, case_id), False, staff["id"], SOURCE)
        elif status == "ack" and random.random() < 0.5:            # staff send the follow-up for some
            reply = (f"{tools.greeting(values.get('order'))}\n\nWe have checked your case with our team and will "
                     "arrange the next step with you by e-mail.\n\nRiverside Gadgets Support")
            status = cases_db.close_follow_up(case_id, staff["id"], reply,
                                              support.deliver(email, "Your support request", reply))
        if status in ("pending", "ack"):
            days_back = random.choice([0, 0, 0, 1, 2])              # open work is recent
        hour = random.randint(1, 9)                                 # 09:00-17:00 Malaysian time = 01:00-09:00 UTC
        created = (now - timedelta(days=days_back)).replace(hour=hour, minute=random.randint(0, 59))
        move_back(case_id, min(created, now - timedelta(minutes=30)), status in cases_db.FINISHED)
        tally[status] = tally.get(status, 0) + 1
        print(f"  {number:>2}/{len(work)}  {status:<9} {text[:60]}")
    print("\nDemo cases by status:", tally)
    print("Open the staff Dashboard and Pending approval. Remove them with: python backend/seed_demo_cases.py --clear")


if __name__ == "__main__":
    main()
