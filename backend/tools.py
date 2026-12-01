"""
Lets build a tool for the AI agent to use: to find order, to find the right policy to quote. 
Since this is a tool for the AI agent, it will be just plain python functions, no LLM is needed here.

Imagining real life scenario:
1. find order tool will call to the business order system that hold the order information.
2. Policy tool will actually do a help(FAQ) search / policy knowledge bank search

"""

import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"
RETURN_WINDOWS_DAYS = 30
LEGAL_WORDS = ("lawyer","legal","sue","chargeback","tribunal","police")

SECTION_FOR ={
    "shipping" : ["Shipping"],
    "refund" : ["Refunds and returns"],
    "product_issue" : ["Damaged or faulty items", "Refunds and returns"],
    "account" : ["Account and password"],
    "legal" : ["Legal threats and chargebacks"],
    "other" : [],
}

# Tools : find order, describe order, greetings, search for policy
def find_order(order_id:str, email:str):
    """Customer Request 3 - Option 1: check order without sign in.
    Identifiable info = order number + e-mail, which the company ALREADY has (PDPA: collect nothing new).
    - order number given -> order number AND e-mail must belong to the same order
    - no order number    -> the latest order of this e-mail
    - no match           -> None, so the AI never sees another customer's order
    """
    email = (email or "").strip().lower()
    if not email:
        return None                                   # no e-mail = we do not know who is asking
    orders = json.loads((DATA/"orders.json").read_text(encoding="utf-8"))
    mine = [o for o in orders if o["customer_email"].lower() == email]   # only THIS customer's orders
    if order_id:
        wanted = re.sub(r"\s+","",order_id).upper()
        return next((o for o in mine if o["order_id"] == wanted), None)
    return min(mine, key=lambda o: o["ordered_days_ago"]) if mine else None

def orders_for_email(email: str):
    """All orders of ONE e-mail (for a logged-in customer whose e-mail is confirmed), newest first."""
    email = (email or "").strip().lower()
    if not email:
        return []
    orders = json.loads((DATA/"orders.json").read_text(encoding="utf-8"))
    return sorted((o for o in orders if o["customer_email"].lower() == email), key=lambda o: o["ordered_days_ago"])


def describe_order(order:dict):
    if order is None:
        return "No matching order was found."
    lines = [f"Order {order['order_id']}: {order['item']}, RM{order['amount_rm']:.2f}, status {order['status']}. "
             f"Ordered {order['ordered_days_ago']} days ago."]
    if order.get("tracking"):
        lines.append(f"Tracking number: {order['tracking']}.")
    if order["delivered_days_ago"] is not None:
        inside = order["delivered_days_ago"]<= RETURN_WINDOWS_DAYS
        lines.append(f"Delivered {order['delivered_days_ago']} days ago. Inside the {RETURN_WINDOWS_DAYS} - day return window: {'Yes' if inside else 'no'}.")
    return " ".join(lines)
    
    
def greeting(order: dict):
    name = (order or {}).get("customer_name", "").strip()
    return f"Hi {name.split()[0]}," if name else "Hi there,"

def search_policy(category: str, ticket: str = "", customer: bool = False):
    """customer=False: STAFF copy (knowledge_base.md, with internal rules such as approval limits).
    customer=True : CUSTOMER copy (customer_policy.md) for text the customer reads directly."""
    text = (DATA / ("customer_policy.md" if customer else "knowledge_base.md")).read_text(encoding="utf-8")
    sections = {}
    for block in re.split(r"^##", text, flags=re.MULTILINE)[1:]:
        title, _, body = block.partition("\n")
        sections[title.strip()] = body.strip()
    wanted = list(SECTION_FOR.get(category, []))
    if any(word in ticket.lower() for word in LEGAL_WORDS):
        wanted.append("Legal threats and chargebacks")
    return "\n\n".join(f"{name}: \n{sections[name]}" for name in wanted if name in sections)

