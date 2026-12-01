"""Langfuse tracing for the Support Desk agent.

Every time the graph runs (start a case, or resume it after human review) it produces one trace in Langfuse.
- trace name : what happened ("support_case_start" / "support_case_resume")
- session id : the ticket's thread_id, so the start + resume of the SAME ticket are grouped in one session
- user id    : the customer email, so you can filter all tickets of one customer
The keys come from LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_HOST in .env.
If the keys are missing (or langfuse is not installed) the agent still works, just without traces.
"""
import logging
import os
from contextlib import ExitStack, contextmanager
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def tracing_on() -> bool:
    """Tracing is on when the Langfuse keys are set in the environment (.env)."""
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


@contextmanager
def traced(name: str, session_id: str, user_id=None):
    """Use around one graph run:

        with traced("support_case_start", thread_id, user_id=email) as extra:
            graph.stream(inputs, {**config, **extra})

    `extra` is {"callbacks": [CallbackHandler()]} when tracing is on, or {} when it is off.
    """
    stack = ExitStack()
    extra: dict = {}
    if tracing_on():
        try:
            from langfuse import propagate_attributes
            from langfuse.langchain import CallbackHandler

            attributes = {"trace_name": name, "session_id": str(session_id)[:200]}
            if user_id:
                attributes["user_id"] = str(user_id)
            stack.enter_context(propagate_attributes(**attributes))
            extra = {"callbacks": [CallbackHandler()]}
        except Exception:
            logger.exception("Langfuse tracing could not start; running the agent without a trace")
            stack.close()
            stack = ExitStack()
            extra = {}
    with stack:
        yield extra


_project_id = None


def session_url(session_id: str):
    """Link to this case's session page in Langfuse (all traces of the ticket). None if tracing is off."""
    global _project_id
    if not tracing_on():
        return None
    host = (os.environ.get("LANGFUSE_BASE_URL") or os.environ.get("LANGFUSE_HOST"))
    try:
        if _project_id is None:                       # ask Langfuse once which project the keys belong to
            from langfuse import get_client

            _project_id = get_client().api.projects.get().data[0].id
        return f"{host}/project/{_project_id}/sessions/{str(session_id)[:200]}"
    except Exception:
        logger.exception("Could not build the Langfuse link")
        return None


def flush() -> None:
    """Send the traces that are still waiting, so they show up in Langfuse straight away."""
    if tracing_on():
        try:
            from langfuse import get_client

            get_client().flush()
        except Exception:
            logger.exception("Langfuse flush failed")
