"""STAFF page: Pending approval. All open work, from the Agent work page AND from customers' chat:
  1. Waiting for approval      - nothing has been sent; a person approves, edits or rejects the draft
  2. Acknowledged, follow-up   - an acknowledgement was e-mailed automatically; staff check and send the final reply
The paused cases come from PostgreSQL (LangGraph checkpoint), so they are still here after a restart."""
import streamlit as st

import cases_db
import graph as support
from staff_common import get_graph, require_staff, save_case

staff = require_staff()
app_graph = get_graph()

st.title("Pending approval")
if st.session_state.get("pending_flash"):
    st.success(st.session_state.pop("pending_flash"))


def origin(case) -> str:
    return "💬 customer chat" if case.get("source") == "customer_chat" else "🧑‍💼 staff ticket"


def title(case) -> str:
    return (f"{case['created_at']:%d %b %H:%M} · {origin(case)} · {case['order_id'] or 'no order'} · "
            f"{(case['category'] or '-').replace('_', ' ')} · urgency {case['urgency'] or '-'}")


def decide(case_id: str, action: str, original: str):
    edited = st.session_state.get(f"pa_edit_{case_id}", original)
    if action != "reject" and not edited.strip():
        st.session_state.pending_flash = "Write a reply before approving (the AI did not draft one for this case)."
        return
    answer = {"action": "reject" if action == "reject"
              else ("edit" if edited.strip() != original.strip() else "approve"),
              "text": edited, "note": st.session_state.get(f"pa_note_{case_id}", "")}
    for _ in support.resume_case(app_graph, case_id, answer):
        pass
    status = save_case(app_graph, case_id, staff["id"])
    st.session_state.pending_flash = {
        "sent": "Approved and e-mailed to the customer.", "escalated": "Rejected and escalated to a team lead.",
        "failed": "Approved, but the e-mail could NOT be sent (see the Dashboard)."}.get(status, f"Status: {status}")


def follow_up(case: dict):
    reply = st.session_state.get(f"fu_text_{case['case_id']}", "").strip()
    if not reply:
        st.session_state.pending_flash = "Write the final reply first."
        return
    subject = "Your support request" + (f" for order {case['order_id']}" if case["order_id"] else "")
    delivery = support.deliver(case["customer_email"], subject, reply)
    status = cases_db.close_follow_up(case["case_id"], staff["id"], reply, delivery)
    st.session_state.pending_flash = ("Final reply e-mailed. The case is completed." if status == "sent"
                                      else f"Could not e-mail the reply: {delivery}")


tab_approve, tab_follow = st.tabs([f"Waiting for approval ({len(cases_db.pending_cases())})",
                                   f"Acknowledged – needs follow-up ({len(cases_db.follow_up_cases())})"])

with tab_approve:
    st.caption("Nothing has been sent to these customers yet. Approve (you may edit the reply first) or reject to "
               "escalate to a team lead. The customer gets the reply by e-mail.")
    cases = cases_db.pending_cases()
    if not cases:
        st.info("Nothing is waiting for approval.")
    for case in cases:
        review = support.pending_review(app_graph, case["case_id"])
        with st.expander(title(case), expanded=len(cases) == 1):
            st.warning("Why a person must decide: " + (case["risk_reasons"] or "-"))
            st.markdown(f"**Customer:** {case['customer_email'] or '-'}")
            st.text_area("Message", value=case["ticket"], height=110, disabled=True, key=f"pa_ticket_{case['case_id']}")
            if review is None:
                st.error("This case can no longer be resumed (it was started before cases were saved in the database).")
                continue
            if not review["draft"]:
                st.caption("The AI was not used for this message (input check). Write the reply yourself.")
            st.text_area("Reply (edit if you need)", value=review["draft"], height=220, key=f"pa_edit_{case['case_id']}")
            st.text_input("Note (used when rejecting)", key=f"pa_note_{case['case_id']}")
            b1, b2, _ = st.columns([1, 1, 2])
            b1.button("Approve & send", type="primary", width="stretch", key=f"pa_ok_{case['case_id']}",
                      on_click=decide, args=(case["case_id"], "approve", review["draft"]))
            b2.button("Reject & escalate", width="stretch", key=f"pa_no_{case['case_id']}",
                      on_click=decide, args=(case["case_id"], "reject", review["draft"]))

with tab_follow:
    st.caption("The customer already received an automatic acknowledgement (no outcome promised). Check the case "
               "(courier, warehouse, photos...), then send the final reply to close it.")
    cases = cases_db.follow_up_cases()
    if not cases:
        st.info("No acknowledged case is waiting for a follow-up.")
    for case in cases:
        values = support.case_state(app_graph, case["case_id"])
        with st.expander(title(case), expanded=len(cases) == 1):
            st.markdown(f"**Customer:** {case['customer_email'] or '-'}")
            if case["risk_reasons"]:
                st.caption("Notes: " + case["risk_reasons"])
            st.text_area("Message", value=case["ticket"], height=110, disabled=True, key=f"fu_ticket_{case['case_id']}")
            if values.get("final_reply"):
                with st.popover("Acknowledgement already sent"):
                    st.text(values["final_reply"])
            st.text_area("Final reply to the customer", height=200, key=f"fu_text_{case['case_id']}",
                         placeholder="Hi ...,\n\nWe checked your case and ...\n\nRiverside Gadgets Support")
            st.button("Send final reply & close", type="primary", key=f"fu_ok_{case['case_id']}",
                      on_click=follow_up, args=(case,))
