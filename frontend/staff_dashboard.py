"""STAFF page: Dashboard of the work. Counts come from the cases table (cases_db.py). Days are Malaysian days.
Completed = finished (answered in chat, e-mail sent, escalated, e-mail failed).
Pending = open (waiting for approval, or acknowledged and waiting for the staff follow-up).

Charts: Altair (comes with Streamlit). Colours: a colour-blind-checked categorical palette with separate light and
dark steps (validated with the dataviz palette checker); identity is never colour alone (legend + table view)."""
import altair as alt
import streamlit as st

import cases_db
from staff_common import require_staff

require_staff()

# ---------------------------------------------------------------- colours (light / dark steps of the same hues)
theme = getattr(getattr(st.context, "theme", None), "type", None)
DARK = theme != "light"
SERIES = (["#3987e5", "#d95926", "#199e70", "#c98500"] if DARK          # blue, orange, aqua, yellow (dark steps)
          else ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"])           # same hues, light steps
ONE_HUE = SERIES[0]                                                    # single-series bars
SURFACE = "#0e1117" if DARK else "#ffffff"                             # Streamlit page background: gaps between stacks
TEXT = "#f0efec" if DARK else "#0b0b0b"                                # values wear text ink, never the series colour
RESULTS = ["Answered in chat", "E-mail sent", "Escalated", "E-mail failed"]
ROUTES = {"chat": "Chat answer", "auto": "Agent decided", "ack": "Ack + follow-up", "staff": "Staff approval"}


def axis(**extra):
    return alt.Axis(gridOpacity=0.25, domain=False, ticks=False, labelPadding=6, **extra)


def stacked_days(rows: list[dict]):
    days = sorted({r["day"] for r in rows})
    label = {d: f"{d:%a %d %b}" for d in days}
    order = [label[d] for d in days]
    data = [{"day": label[r["day"]], "result": r["result"], "cases": r["cases"],
             "rank": RESULTS.index(r["result"])} for r in rows if r["cases"]]
    totals = {}
    for r in data:
        totals[r["day"]] = totals.get(r["day"], 0) + r["cases"]
    x = alt.X("day:N", sort=order, scale=alt.Scale(domain=order), title=None, axis=axis(labelAngle=0, grid=False))
    bars = alt.Chart(alt.Data(values=data)).mark_bar(size=26, stroke=SURFACE, strokeWidth=2).encode(
        x=x,
        y=alt.Y("cases:Q", title="Cases", stack="zero", axis=axis(tickMinStep=1)),
        color=alt.Color("result:N", title=None, scale=alt.Scale(domain=RESULTS, range=SERIES),
                        legend=alt.Legend(orient="top", direction="horizontal", symbolType="square")),
        order=alt.Order("rank:Q"),
        tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("result:N", title="Result"),
                 alt.Tooltip("cases:Q", title="Cases")])
    labels = alt.Chart(alt.Data(values=[{"day": d, "total": n} for d, n in totals.items()])).mark_text(
        dy=-8, fontSize=12, color=TEXT).encode(x=x, y="total:Q", text="total:Q")       # one total per day, not every segment
    return (bars + labels).properties(height=280)


def one_series_bars(data: list[dict], label_field: str, order: list[str], title: str):
    y = alt.Y(f"{label_field}:N", sort=order, title=None, axis=axis(grid=False, labelLimit=200))
    bars = alt.Chart(alt.Data(values=data)).mark_bar(size=18, cornerRadiusEnd=4, color=ONE_HUE).encode(
        x=alt.X("cases:Q", title="Cases", axis=axis(tickMinStep=1)), y=y,
        tooltip=[alt.Tooltip(f"{label_field}:N", title=title), alt.Tooltip("cases:Q", title="Cases")])
    values = bars.mark_text(align="left", dx=6, fontSize=12, color=TEXT).encode(text="cases:Q")
    return (bars + values).properties(height=max(120, 42 * len(order)))


# ---------------------------------------------------------------- page
st.title("Dashboard")
st.caption("Completed = finished: answered in the chat, e-mail sent, escalated to a team lead, or e-mail failed. "
           "Pending = still open: waiting for approval, or acknowledged and waiting for the staff follow-up.")

c = cases_db.dashboard_counts()
done, open_ = st.columns([3, 2], gap="large")
with done:
    st.markdown("**Jobs completed**")
    k1, k2, k3 = st.columns(3)
    k1.metric("Past 7 days", c["week"], border=True)
    k2.metric("Yesterday", c["yesterday"], border=True)
    k3.metric("Today", c["today"], border=True)
with open_:
    st.markdown("**Pending**")
    k4, k5 = st.columns(2)
    k4.metric("Today", c["pending_today"], border=True,
              help="Open cases created today: waiting for approval or for a follow-up")
    k5.metric("All open", c["pending_all"], border=True,
              help=f"Waiting for approval: {c['waiting_approval']} · needs follow-up: {c['waiting_follow_up']}")

st.subheader("Jobs completed per day")
daily = cases_db.completed_by_day(7)
st.altair_chart(stacked_days(daily), use_container_width=True)
with st.expander("Show the numbers"):                   # table view: the chart never relies on colour alone
    table = {}
    for r in daily:
        row = table.setdefault(r["day"], {"day": f"{r['day']:%a %d %b}"})
        row[r["result"]] = r["cases"]
    st.dataframe([{**row, "Total": sum(v for k, v in row.items() if k != "day")} for row in table.values()],
                 hide_index=True, width="stretch")

left, right = st.columns(2, gap="large")
with left:
    st.subheader("Who handled it · 7 days")
    mix = {r["route"]: r["cases"] for r in cases_db.route_mix(7)}
    route_rows = [{"route": ROUTES[k], "cases": mix.get(k, 0)} for k in ROUTES]
    st.altair_chart(one_series_bars(route_rows, "route", list(ROUTES.values()), "Handled by"),
                    use_container_width=True)
with right:
    st.subheader("What it was about · 7 days")
    cats = [{"category": r["category"].replace("_", " "), "cases": r["cases"]} for r in cases_db.category_mix(7)]
    if cats:
        st.altair_chart(one_series_bars(cats, "category", [r["category"] for r in cats], "Category"),
                        use_container_width=True)
    else:
        st.info("No cases in the last 7 days.")

st.subheader("Open work")
o1, o2 = st.columns(2)
o1.metric("Waiting for approval", c["waiting_approval"], border=True, help="Nothing sent yet")
o2.metric("Needs follow-up", c["waiting_follow_up"], border=True,
          help="Acknowledgement already e-mailed; staff must send the final reply")

st.subheader("Latest cases")
rows = cases_db.recent_cases(20)
if not rows:
    st.info("No cases yet. Run the agent on the Agent work page.")
else:
    source = {"customer_chat": "customer chat", "demo": "demo data"}
    st.dataframe([{"created": f"{r['created']:%d %b %H:%M}",
                   "completed": f"{r['completed']:%d %b %H:%M}" if r["completed"] else "-",
                   "from": source.get(r["source"], "staff"),
                   "order": r["order_id"] or "-", "category": (r["category"] or "-").replace("_", " "),
                   "urgency": r["urgency"] or "-", "status": r["status"], "decision": r["decision"] or "-",
                   "decided by": r["decided_by"] or ("AI" if r["decision"] in ("auto", "chat", "ack") else "-")}
                  for r in rows], hide_index=True, width="stretch")
