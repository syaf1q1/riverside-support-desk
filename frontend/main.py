"""ONE app for customers and staff, with ONE log-in screen.

Run (from the repository folder):   streamlit run frontend/main.py

Who sees what (decided again on every click, from the logged-in user's role in the users table):
    not logged in / role 'customer' -> Check your order page (customer_chat.py)
    role 'emp' (staff)              -> Agent work page (staff_agent.py), Pending approval, Dashboard

Customers never see the staff pages: they are not in the menu, and every staff page checks the role again
(staff_common.require_staff), so typing the page address does not work either.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))   # the agent, database and checks

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

import cases_db
import privacy_db as db

user = st.session_state.get("user")
is_staff = bool(user and user.get("role") == "emp")

st.set_page_config(page_title="Riverside Gadgets", page_icon=":package:",
                   layout="wide" if is_staff else "centered")

if is_staff:
    pending = cases_db.pending_count()
    nav = st.navigation({"Staff": [
        st.Page("staff_agent.py", title="Agent work page", icon=":material/support_agent:", default=True),
        st.Page("staff_pending.py", title=f"Pending approval ({pending})", icon=":material/pending_actions:"),
        st.Page("staff_dashboard.py", title="Dashboard", icon=":material/monitoring:"),
    ]})
    with st.sidebar:
        st.success(f"Staff: {user['email']}")
        if st.button("Log out", width="stretch", key="staff_logout"):
            db.log(st.session_state.get("sid", "staff"), "logout", "staff")
            lang = st.session_state.get("lang", "en")
            st.session_state.clear()             # back to the shared log-in screen, nothing kept
            st.session_state.lang = lang
            st.rerun()
else:
    nav = st.navigation([st.Page("customer_chat.py", title="Riverside Gadgets - Check your order",
                                 icon=":material/package_2:", default=True)], position="hidden")

nav.run()
