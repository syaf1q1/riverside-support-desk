"""Run ONE request through the agent without the web pages or the database. Used by evaluation/eval.py.

    case = plain_case("customer@example.test", order, "Where is my parcel?")
    done = assess(case, my_orders, harness.check_input(text))
    done["route"]   -> chat / auto / ack / staff / blocked
    done["values"]  -> the agent's final state (category, refund_requested, draft or answer, risk_reasons, log...)
    done["stats"]   -> seconds, retries, input / output tokens (harness.run)

Nothing is e-mailed for real by the evaluation (eval.py replaces gmail_tool.send_email) and paused cases stay in memory.
"""
import graph as support
import harness

_graph = None


def _memory_graph():
    global _graph
    if _graph is None:
        _graph = support.build_graph(memory=True)      # never the database
    return _graph


def plain_case(email: str, order: dict | None, text: str) -> dict:
    """The starting state of one request. `order` = the order the customer is asking about (already verified), or None."""
    return support.start_state(text, email, source="evaluation", order=order)


def assess(case: dict, mine: list[dict], screened: dict) -> dict:
    """Run the agent on one request. `mine` = all orders of this customer (the only ones it may look at).
    `screened` = harness.check_input(...) of the original message."""
    if screened.get("blocked"):
        return {"route": "blocked", "values": {"risk_reasons": [screened["blocked"]], "log": []},
                "stats": harness.no_usage(), "error": None}
    graph = _memory_graph()
    config = {"configurable": {"thread_id": support.new_thread_id()}}
    start = {**case, "ticket": screened.get("text", case["ticket"]), "orders": mine}
    error, stats = None, harness.no_usage()
    try:
        stats = harness.run(graph, config, start)
    except Exception as err:                           # still report what we have
        error = f"{type(err).__name__}: {err}"[:200]
    values = dict(graph.get_state(config).values)
    values.setdefault("risk_reasons", [])
    values.setdefault("log", [])
    waiting = support.pending_review(graph, config["configurable"]["thread_id"]) is not None
    route = "staff" if waiting else values.get("route") or ("staff" if error else "blocked")
    return {"route": route, "values": values, "stats": stats, "error": error}
