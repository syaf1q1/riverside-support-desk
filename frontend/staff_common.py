"""Shared by the staff pages (app.py, staff_pending.py, staff_dashboard.py)."""
import streamlit as st

import cases_db
import graph as support


def require_staff() -> dict:
    """Stop the page unless a STAFF account (role 'emp') is logged in. Returns the staff user."""
    user = st.session_state.get("user")
    if not (user and user.get("role") == "emp"):
        st.error("Staff only. Please log in with a staff account on the main page.")
        st.stop()
    return user


@st.cache_resource
def get_graph():
    """One LangGraph app for all staff pages; paused cases are saved in PostgreSQL (graph.make_checkpointer)."""
    return support.build_graph()


def save_case(app_graph, case_id: str, staff_id: int) -> str:
    """Copy the summary of a case (status, category...) into the cases table. Returns the status."""
    values = support.case_state(app_graph, case_id)
    waiting = support.pending_review(app_graph, case_id) is not None
    return cases_db.sync_case(case_id, values, waiting, staff_id)
