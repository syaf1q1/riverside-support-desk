"""STAFF page: Agent work page. Opened through main.py after a staff account (role 'emp') logs in."""
import json
import os
import tools
import tracing
import gmail_tool
import streamlit as st
import graph as support
from pathlib import Path
from datetime import datetime

from staff_common import get_graph, require_staff, save_case

staff = require_staff()                  # customers / guests stop here

datas = json.loads((tools.DATA / "sample_tickets.json").read_text(encoding="utf-8"))

app_graph = get_graph()


def load_data():
    data = datas[st.session_state.sample_idx]
    st.session_state.ticket_text = data["text"]
    st.session_state.ticket_email = data["email"]


def ask(action: str):
    st.session_state.action = action


if "ticket_text" not in st.session_state:
    st.session_state.sample_idx = 0
    load_data()
    st.session_state.history = []
    st.session_state.thread_id = None

with st.sidebar:
    st.header("Support Desk Agent")
    st.selectbox("Sample tickets", range(len(datas)), format_func=lambda i: datas[i]["title"],
                 key="sample_idx", on_change=load_data)
    st.markdown("**Ticket Flow State**")
    st.markdown(
        "1. **Input checks** (nonsense → blocked; prompt injection or link → a person, no AI)\n"
        "2. Triage: AI reads the ticket (names, e-mails, numbers hidden)\n"
        "3. Look up the order (this customer's own orders only)\n"
        "4. Find the policy\n"
        "5. **Chat or e-mail?** Unimportant → reply in the chat (END)\n"
        "6. **Decide** (rules): auto · ack · staff\n"
        "7. Draft the e-mail\n"
        "8. **Output checks** (amounts, promises, links...)\n"
        "9. auto / ack → send · staff → human review → send or escalate"
    )
    st.caption(f"**auto**: a refund the rules allow (RM {support.REFUND_LIMIT_RM} or less, delivered, within 30 days). "
               "**ack**: an acknowledgement is e-mailed at once and staff follow up (damaged item, parcel not "
               f"received, angry customer...). **staff**: refund above RM {support.REFUND_LIMIT_RM}, refund with no "
               "order or outside the rules, refund for a missing parcel, a legal word, a failed triage, an input or "
               "output check.")
    # Langfuse tracing status (the tracing itself happens inside graph.start_case / resume_case)
    if tracing.tracing_on():
        st.caption(f"Langfuse tracing: ON ({os.environ.get('LANGFUSE_BASE_URL') or os.environ.get('LANGFUSE_HOST')})")
    else:
        st.caption("Langfuse tracing: OFF (no keys in .env)")

st.title("Customer ticket support desk")
st.write("A LangGraph agent that triages a ticket, answers unimportant questions straight in the chat, "
         "drafts a formal e-mail for important ones, and pauses for a person to review when the case is risky.")


def show_update(node: str, changes: dict, box):
    box.write(f"**{support.NODE_TITLES[node]}**: {' '.join(changes.get('log', []))}")


def stream_into_status(stream, label: str):
    with st.status(label, expanded=True) as status:
        try: 
            for update in stream:
                for node, changes in update.items():
                    if node != "__interrupt__":
                        show_update(node, changes, st)
            status.update(label="Agent step finished", state="complete", expanded=False)
        except gmail_tool.MailError as error:
            st.error(f"Not SENT: {error}")
            status.update(label="Not SENT", state="error", expanded=True)


left, right = st.columns(2, gap="large")

with left:
    st.text_area("Customer ticket", key="ticket_text", height=180)
    st.text_input("Customer email", key="ticket_email")          # FIX: key, not ket
    st.button("Run the agent", type="primary", on_click=ask, args=("run",), width="stretch")

with right:
    action = st.session_state.pop("action", None)
    if action == "run":
        st.session_state.thread_id = support.new_thread_id()
        stream_into_status(
            support.start_case(app_graph, st.session_state.thread_id,
                               st.session_state.ticket_text, st.session_state.ticket_email),
            "Agent is running....")
        save_case(app_graph, st.session_state.thread_id, staff["id"])      # pending / sent -> cases table
    elif action in ("approve", "reject") and st.session_state.thread_id:
        thread = st.session_state.thread_id
        original = (support.pending_review(app_graph, thread) or {}).get("draft", "")
        edited = st.session_state.get(f"edit_{thread}", original)
        answer = {"action": "reject" if action == "reject"
                  else ("edit" if edited.strip() != original.strip() else "approve"),
                  "text": edited, "note": st.session_state.get(f"note_{thread}", "")}
        stream_into_status(support.resume_case(app_graph, thread, answer), "Finishing the case....")
        save_case(app_graph, thread, staff["id"])                            # approved / rejected

    thread = st.session_state.thread_id
    if not thread:
        st.caption("Press Run the agent to start processing a case.")
    else:
        values = support.case_state(app_graph, thread)
        review = support.pending_review(app_graph, thread)

        if values.get("category"):
            c1, c2, c3, c4, c5 = st.columns(5)
            c1.metric("Category", values["category"].replace("_", " "))
            c2.metric("Urgency", values["urgency"])
            c3.metric("Sentiment", values["sentiment"])
            c4.metric("Refund asked", "yes" if values.get("refund_requested") else "no")
            c5.metric("Route", values.get("route") or "-", help=values.get("route_reason"))
            st.caption(f"The customer wants: {values['summary']}")
            if values.get("route_reason"):
                st.caption(f"Chat or e-mail: {values['route_reason']}")
        if "order" in values:
            st.info(tools.describe_order(values["order"]))
        if values.get("policy"):
            with st.expander("Policy text the agent was allowed to use"):
                st.text(values["policy"])

        if review:
            st.warning("A human agent must decide: " + " | ".join(review["reasons"]))
            st.text_area("Draft reply (edit if you need)", value=review["draft"], key=f"edit_{thread}", height=240)
            st.text_input("Note (used when rejecting)", key=f"note_{thread}")
            b1, b2, _ = st.columns([1,2,3])
            b1.button("Approve & send", type="primary", on_click=ask, args=("approve",), width="stretch")
            b2.button("Reject & escalate", on_click=ask, args=("reject",), width="stretch")
        elif values.get("decision"):
            decision = values["decision"]
            if decision == "blocked":
                st.error("Input refused: " + "; ".join(values.get("risk_reasons") or []))
            elif decision == "rejected":
                st.error("Escalated to a team lead. No reply was sent.")
            elif decision == "chat":
                st.success("Unimportant inquiry: answered directly in the chat. No e-mail, no human review needed.")
                with st.chat_message("assistant"):
                    st.write(values["final_reply"])
            else:
                label = {"auto": "Sent automatically: the agent may decide this (refund inside the rules).",
                         "ack": "Acknowledgement e-mailed automatically. The case stays OPEN: send the final reply "
                                "from Pending approval → Acknowledged – needs follow-up.",
                         "approved": "Sent after a person approved it.",
                         "edited": "Sent after a person edited it."}.get(decision, decision)
                delivery = values.get("delivery", "")
                if delivery.startswith("E-mail NOT sent"):
                    st.error(delivery)                      # Gmail failed: say so, do not claim it was sent
                else:
                    st.success(label)
                    if delivery:
                        st.caption(delivery)                # eg "Gmail accepted the e-mail for ..."
                st.text_area("Reply that was sent", value=values["final_reply"], height=240, disabled=True)
            # one row per case: check by case id (thread), so the same ticket run twice shows as 2 rows
            if thread not in {row.get("case_id") for row in st.session_state.history}:
                delivery = values.get("delivery", "")
                order = values.get("order") or {}
                st.session_state.history.append({
                    "case_id": thread,
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "customer": values.get("customer_email", ""),
                    "order": order.get("order_id", "-"),
                    "ticket": values["ticket"][:60] + ("..." if len(values["ticket"]) > 60 else ""),
                    "category": values.get("category", "-"),
                    "urgency": values.get("urgency", ""),
                    "route": values.get("route", "-"),
                    "risk reasons": "; ".join(values.get("risk_reasons") or []) or "-",
                    "decision": decision,
                    "email": ("chat reply (no e-mail)" if decision == "chat"
                              else "nothing (input refused)" if decision == "blocked"
                              else "not sent (escalated)" if decision == "rejected"
                              else "acknowledgement sent, open" if decision == "ack"
                              else "failed" if delivery.startswith("E-mail NOT sent")
                              else "sent"),
                    "langfuse": tracing.session_url(thread),
                })

        with st.expander("Agent log"):
            for line in values.get("log", []):
                st.write("- " + line)

        langfuse_link = tracing.session_url(thread)
        if langfuse_link:
            st.link_button("Open this case in Langfuse", langfuse_link)

if st.session_state.history:
    history = st.session_state.history
    st.subheader("Cases handled in this session")
    st.dataframe([{k: v for k, v in row.items() if k != "case_id"} for row in history],
                 width="stretch", hide_index=True,
                 column_config={"langfuse": st.column_config.LinkColumn("Langfuse", display_text="Open trace")})