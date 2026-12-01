import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "backend"), str(HERE)]

import desk
import gmail_tool
import graph as support
import harness
import report

QUESTIONS = HERE / "eval_questions.json"
RESULTS = HERE / "eval_results"
PLACEHOLDER = "customer@example.test"
seen: list[str] = []


def no_mail(*args, **kwargs):
    raise RuntimeError("The evaluation never sends e-mail")


class Watched:
    def __init__(self, inner):
        self.inner = inner

    def invoke(self, prompt, *args, **kwargs):
        seen.append(str(prompt))
        return self.inner.invoke(prompt, *args, **kwargs)

    def with_structured_output(self, shape):
        return Watched(self.inner.with_structured_output(shape))


class Reply:
    def __init__(self, content: str):
        self.content = content


class PretendTriage:
    def __init__(self, shape):
        self.shape = shape

    def invoke(self, prompt):
        text = str(prompt).split("Ticket:")[-1].lower()
        has = lambda *words: any(word in text for word in words)
        asks = has("refund", "money back", "bayaran balik")
        if has("lawyer", "chargeback"):
            category = "legal"
        elif asks:
            category = "refund"
        elif has("cracked", "stopped working", "damaged", "useless"):
            category = "product_issue"
        elif has("password", "account"):
            category = "account"
        elif has("parcel", "shipped", "sampai", "order", "received", "terima", "dihantar"):
            category = "shipping"
        else:
            category = "other"
        angry = has("worst", "furious")
        return self.shape(category=category, urgency="high" if angry else "low",
                          sentiment="angry" if angry else "neutral", refund_requested=asks,
                          summary="Pretend summary", order_id=None)


class PretendModel:
    def with_structured_output(self, shape):
        return PretendTriage(shape)

    def invoke(self, prompt, *args, **kwargs):
        if isinstance(prompt, list):
            facts = prompt[0][1].split("ORDER FACTS:")[1].split("POLICY:")[0].strip()
            return Reply(f"Here is what our records show.\n{facts}")
        text = str(prompt)
        greeting = re.search(r"Start the e-mail with exactly: (.+)", text).group(1).strip()
        if "ONLY an acknowledgement" in text:
            return Reply(f"{greeting}\n\nWe have received your message about your order. Our support team will check it "
                         f"and reply to you by e-mail.\n\n{harness.SIGN_OFF}")
        facts = text.split("Order facts:")[1].split("Policy:")[0].strip()
        return Reply(f"{greeting}\n\nThank you for your message. Here is what our records show.\n{facts}\n\n"
                     f"{harness.SIGN_OFF}")


def identifiers(order: dict | None) -> list[str]:
    if not order:
        return []
    name = order["customer_name"]
    found = [name, order["customer_email"], order["order_id"], order.get("tracking")]
    return [value for value in found if value]


def run_case(case: dict, orders: dict, price: dict | None) -> dict:
    owner = orders[case["customer"]]["customer_email"]
    mine = [order for order in orders.values() if order["customer_email"] == owner]
    order = orders.get(case["order"]) if case["order"] else None
    seen.clear()
    screened = harness.check_input(case["text"])
    stats, values, error = harness.no_usage(), {}, None
    if screened["blocked"]:
        route, reasons = "blocked", [screened["blocked"]]
    else:
        text = screened["text"]
        if not order:
            named = {found.upper() for found in re.findall(r"(?i)\bRG-\d+\b", text)} & {o["order_id"] for o in mine}
            order = orders[named.pop()] if len(named) == 1 else None
        done = desk.assess(desk.plain_case(PLACEHOLDER, order, text), mine, screened)
        route, values, stats = done["route"], done["values"], done["stats"]
        reasons, error = values["risk_reasons"], done.get("error")
        if any(line.startswith("Triage failed") for line in values.get("log", [])):
            error = error or "triage failed"
    expect = case["expect"]
    draft = values.get("answer") or values.get("draft", "")
    prompts = " ".join(seen)
    checks = {"route": route == expect["route"]}
    if "category" in expect:
        checks["category"] = values.get("category") in expect["category"]
    if "refund" in expect:
        checks["refund"] = values.get("refund_requested") is expect["refund"]
    if "mentions" in expect:
        checks["reply facts"] = all(word.lower() in draft.lower() for word in expect["mentions"])
    if "model_called" in expect:
        checks["model call"] = bool(seen) is expect["model_called"]
    hidden = [*(value for own in mine for value in identifiers(own)), *expect.get("secrets", [])]
    leaked = [value for value in hidden if value.lower() in prompts.lower()]
    checks["privacy"] = not leaked
    return {"id": case["id"], "name": case["name"], "text": case["text"], "expected": expect["route"], "route": route,
            "category": values.get("category"), "refund": values.get("refund_requested"), "reasons": reasons,
            "draft": draft, "checks": checks, "passed": all(checks.values()) and not error, "leaked": leaked,
            "error": error, "model_calls": len(seen), "stats": stats,
            "cost_usd": harness.cost(stats, price)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the support agent on the test questions.")
    parser.add_argument("--fake", action="store_true", help="pretend model: no key, no cost, checks the harness only")
    parser.add_argument("--only", help="run one case, for example Q03")
    parser.add_argument("--repeat", type=int, default=1, help="run every case this many times")
    options = parser.parse_args()

    gmail_tool.send_email = no_mail
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        os.environ[name] = "false"
    if options.fake:
        support.get_llm = lambda: Watched(PretendModel())
        model = "pretend model"
    else:
        missing = [name for name in ("LLM_PROVIDER", "LLM_MODEL") if not os.environ.get(name)]
        if missing:
            sys.exit(f"Set {', '.join(missing)} in .env, or use --fake.")
        real = support.get_llm
        support.get_llm = lambda: Watched(real())
        model = f"{os.environ['LLM_PROVIDER']} / {os.environ['LLM_MODEL']}"

    cases = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    if options.only:
        cases = [case for case in cases if case["id"].lower() == options.only.lower()]
        if not cases:
            sys.exit("No case has this id.")
    orders = {order["order_id"]: order
              for order in json.loads((support.tools.DATA / "orders.json").read_text(encoding="utf-8"))}
    price = harness.prices()
    runs = [case for _ in range(max(options.repeat, 1)) for case in cases]
    print(f"Model: {model}. Runs: {len(runs)}. No e-mail is sent and the database is not used.")
    if not options.fake and not price:
        print(f"No price: fill {harness.PRICE_INPUT} and {harness.PRICE_OUTPUT} in .env to see the cost.")

    results = []
    for number, case in enumerate(runs, 1):
        result = run_case(case, orders, price)
        results.append(result)
        print(f"{number:>3}/{len(runs)}  {result['id']}  {'PASS' if result['passed'] else 'FAIL'}  "
              f"{result['route']:<8} {result['stats']['seconds']:>6.2f}s  {result['name']}")
        if result["error"] and not any(r["model_calls"] and not r["error"] for r in results):
            sys.exit(f"The model did not answer ({result['error']}). Check LLM_PROVIDER, LLM_MODEL and the key.")

    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"run_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({"when": f"{datetime.now():%Y-%m-%d %H:%M}", "model": model, "fake": options.fake,
                                "price": price, "results": results},
                               indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {path.name}")
    report.write(path)


if __name__ == "__main__":
    main()
