"""Staff work records: one row per support ticket the agent handled (table `cases`, see schema_postgres.sql).

Used by the staff pages:
    Agent work page  -> sync_case() after every run / resume
    Pending approval -> pending_cases() (waiting for approval) and follow_up_cases() (acknowledged, still open)
    Dashboard        -> dashboard_counts(), recent_cases()

The paused LangGraph run itself (draft, reasons...) is saved by LangGraph's PostgresSaver (graph.py);
this table only keeps the summary that is easy to count and list.
"""
import privacy_db as db

BUSINESS_TZ = "Asia/Kuala_Lumpur"        # "today" / "yesterday" are Malaysian days
FINISHED = ("sent", "escalated", "failed", "chat")
OPEN = ("pending", "ack")                 # pending = waiting for approval; ack = acknowledged, staff must follow up


def status_of(values: dict, waiting_for_review: bool) -> str:
    if waiting_for_review:
        return "pending"
    decision = values.get("decision")
    if decision == "chat":
        return "chat"                       # unimportant inquiry, answered in the chat box (no e-mail)
    if decision == "rejected":
        return "escalated"
    if decision == "ack" and not (values.get("delivery") or "").startswith("E-mail NOT sent"):
        return "ack"                        # acknowledgement e-mailed; the case stays open for staff
    if decision:
        return "failed" if (values.get("delivery") or "").startswith("E-mail NOT sent") else "sent"
    return "running"


def sync_case(case_id: str, values: dict, waiting_for_review: bool, staff_id=None, source: str = "staff",
              ticket: str | None = None):
    """Save / update the summary of one case from the graph state. `staff_id` = the logged-in staff member.
    source: 'staff' or 'customer_chat'. `ticket` replaces the message text (eg. a placeholder for chat answers)."""
    status = status_of(values, waiting_for_review)
    order = values.get("order") or {}
    human = values.get("decision") in ("approved", "edited", "rejected")
    with db._connect() as conn:
        conn.execute(
            """INSERT INTO cases (case_id, ticket, customer_email, order_id, category, urgency, sentiment,
                                  risk_reasons, status, decision, created_by, source)
               VALUES (%(id)s, %(ticket)s, %(email)s, %(order)s, %(cat)s, %(urg)s, %(sent)s, %(risk)s,
                       %(status)s, %(decision)s, %(staff)s, %(source)s)
               ON CONFLICT (case_id) DO UPDATE SET
                   order_id = EXCLUDED.order_id, category = EXCLUDED.category, urgency = EXCLUDED.urgency,
                   sentiment = EXCLUDED.sentiment, risk_reasons = EXCLUDED.risk_reasons,
                   status = EXCLUDED.status, decision = EXCLUDED.decision""",
            {"id": case_id, "ticket": values.get("ticket", "") if ticket is None else ticket,
             "email": values.get("customer_email"), "source": source,
             "order": order.get("order_id"), "cat": values.get("category"), "urg": values.get("urgency"),
             "sent": values.get("sentiment"), "risk": "; ".join(values.get("risk_reasons") or []) or None,
             "status": status, "decision": values.get("decision"), "staff": staff_id})
        if status in FINISHED:
            conn.execute("UPDATE cases SET completed_at = COALESCE(completed_at, now()), "
                         "decided_by = COALESCE(decided_by, %s) WHERE case_id = %s",
                         (staff_id if human else None, case_id))
    return status


def pending_cases():
    with db._connect() as conn:
        return conn.execute("SELECT * FROM cases WHERE status = 'pending' ORDER BY created_at").fetchall()


def follow_up_cases():
    with db._connect() as conn:
        return conn.execute("SELECT * FROM cases WHERE status = 'ack' ORDER BY created_at").fetchall()


def pending_count() -> int:
    """Open work for staff: waiting for approval + acknowledged cases that still need a follow-up."""
    with db._connect() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM cases WHERE status IN ('pending', 'ack')").fetchone()["n"]


def close_follow_up(case_id: str, staff_id: int, reply: str, delivery: str):
    """Staff sent the final reply after an acknowledgement: the case is completed."""
    status = "failed" if delivery.startswith("E-mail NOT sent") else "sent"
    with db._connect() as conn:
        conn.execute("UPDATE cases SET status = %s, decision = 'followed_up', follow_up = %s, decided_by = %s, "
                     "completed_at = now() WHERE case_id = %s AND status = 'ack'", (status, reply, staff_id, case_id))
    return status


def dashboard_counts() -> dict:
    """Completed = finished (chat answer, e-mail sent, escalated, e-mail failed). Pending = open:
    waiting for approval, or acknowledged and waiting for the staff follow-up."""
    day = f"(%s AT TIME ZONE '{BUSINESS_TZ}')::date"
    today = f"(now() AT TIME ZONE '{BUSINESS_TZ}')::date"
    with db._connect() as conn:
        return conn.execute(
            f"""SELECT
                  COUNT(*) FILTER (WHERE completed_at IS NOT NULL AND {day % 'completed_at'} >  {today} - 7) AS week,
                  COUNT(*) FILTER (WHERE completed_at IS NOT NULL AND {day % 'completed_at'} =  {today} - 1) AS yesterday,
                  COUNT(*) FILTER (WHERE completed_at IS NOT NULL AND {day % 'completed_at'} =  {today})     AS today,
                  COUNT(*) FILTER (WHERE status IN ('pending', 'ack') AND {day % 'created_at'} = {today})    AS pending_today,
                  COUNT(*) FILTER (WHERE status IN ('pending', 'ack'))                                       AS pending_all,
                  COUNT(*) FILTER (WHERE status = 'pending')                                                 AS waiting_approval,
                  COUNT(*) FILTER (WHERE status = 'ack')                                                     AS waiting_follow_up,
                  COUNT(*) FILTER (WHERE status = 'sent'      AND {day % 'completed_at'} > {today} - 7)      AS week_sent,
                  COUNT(*) FILTER (WHERE status = 'escalated' AND {day % 'completed_at'} > {today} - 7)      AS week_escalated,
                  COUNT(*) FILTER (WHERE status = 'failed'    AND {day % 'completed_at'} > {today} - 7)      AS week_failed,
                  COUNT(*) FILTER (WHERE status = 'chat'      AND {day % 'completed_at'} > {today} - 7)      AS week_chat
                FROM cases""").fetchone()


RESULT_OF_STATUS = {"chat": "Answered in chat", "sent": "E-mail sent", "escalated": "Escalated",
                    "failed": "E-mail failed"}
ROUTE_SQL = """CASE WHEN status = 'chat' THEN 'chat'
                    WHEN decision = 'auto' THEN 'auto'
                    WHEN decision IN ('ack', 'followed_up') OR status = 'ack' THEN 'ack'
                    ELSE 'staff' END"""


def completed_by_day(days: int = 7) -> list[dict]:
    """Finished cases per Malaysian day and result, for the last `days` days (days with nothing are included)."""
    local = f"(completed_at AT TIME ZONE '{BUSINESS_TZ}')::date"
    with db._connect() as conn:
        rows = conn.execute(
            f"""SELECT d::date AS day, s.status, COUNT(c.case_id) AS n
                FROM generate_series((now() AT TIME ZONE '{BUSINESS_TZ}')::date - %s + 1,
                                     (now() AT TIME ZONE '{BUSINESS_TZ}')::date, '1 day') d
                CROSS JOIN (VALUES ('chat'), ('sent'), ('escalated'), ('failed')) s(status)
                LEFT JOIN cases c ON c.status = s.status AND c.completed_at IS NOT NULL AND {local} = d::date
                GROUP BY d, s.status ORDER BY d""", (days,)).fetchall()
    return [{"day": r["day"], "result": RESULT_OF_STATUS[r["status"]], "cases": r["n"]} for r in rows]


def route_mix(days: int = 7) -> list[dict]:
    """Who handled the cases created in the last `days` days: chat / auto / ack / staff."""
    with db._connect() as conn:
        return conn.execute(
            f"""SELECT {ROUTE_SQL} AS route, COUNT(*) AS cases FROM cases
                WHERE (created_at AT TIME ZONE '{BUSINESS_TZ}')::date > (now() AT TIME ZONE '{BUSINESS_TZ}')::date - %s
                GROUP BY 1""", (days,)).fetchall()


def category_mix(days: int = 7) -> list[dict]:
    with db._connect() as conn:
        return conn.execute(
            f"""SELECT COALESCE(category, 'other') AS category, COUNT(*) AS cases FROM cases
                WHERE (created_at AT TIME ZONE '{BUSINESS_TZ}')::date > (now() AT TIME ZONE '{BUSINESS_TZ}')::date - %s
                GROUP BY 1 ORDER BY 2 DESC""", (days,)).fetchall()


def recent_cases(limit: int = 20):
    with db._connect() as conn:
        return conn.execute(
            f"""SELECT c.created_at AT TIME ZONE '{BUSINESS_TZ}' AS created, c.completed_at AT TIME ZONE '{BUSINESS_TZ}'
                       AS completed, c.order_id, c.category, c.urgency, c.status, c.decision, c.source,
                       u.email AS decided_by
                FROM cases c LEFT JOIN users u ON u.id = c.decided_by
                ORDER BY c.created_at DESC LIMIT %s""", (limit,)).fetchall()
