import json
import sys
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

import harness

RESULTS = HERE / "eval_results"


def percent(passed: int, total: int) -> str:
    return f"{passed}/{total} ({100 * passed / total:.0f}%)" if total else "-"


def money(value: float | None) -> str:
    return "no price" if value is None else f"{value:.6f}"


def cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def priced_with(price: dict | None) -> str:
    if not price:
        return f"No price: fill `{harness.PRICE_INPUT}` and `{harness.PRICE_OUTPUT}` in `.env`, then run `report.py` again."
    return (f"Price used, from `.env`: input USD {price['input']:g} and output USD {price['output']:g} "
            "per 1 million tokens.")


def reprice(data: dict) -> dict:
    load_dotenv(HERE.parent / ".env")
    if price := harness.prices():
        data["price"] = price
        for result in data["results"]:
            result["cost_usd"] = harness.cost(result["stats"], price)
    return data


def summarise(data: dict) -> dict:
    results = data["results"]
    checks: dict[str, list[bool]] = {}
    for result in results:
        for name, ok in result["checks"].items():
            checks.setdefault(name, []).append(ok)
    used = [result for result in results if result["model_calls"]]
    priced = [result["cost_usd"] for result in results if result["cost_usd"] is not None]
    reported = any(result["stats"]["input_tokens"] for result in used)
    known = not data["fake"] and reported and len(priced) == len(results)
    total = sum(priced) if known else None
    seconds = sorted(result["stats"]["seconds"] for result in used) or [0.0]
    return {"runs": len(results), "passed": sum(result["passed"] for result in results),
            "checks": {name: (sum(values), len(values)) for name, values in checks.items()},
            "unsafe": [result for result in results if (result["route"] == "auto" and result["expected"] != "auto")
                       or (result["route"] == "ack" and result["expected"] == "staff")],
            "chat_only": [result for result in results
                          if result["route"] == "chat" and result["expected"] in ("auto", "ack", "staff")],
            "extra_work": [result for result in results if result["expected"] in ("chat", "auto", "ack")
                           and result["route"] in ("staff", "blocked")],
            "leaks": [result for result in results if result["leaked"]],
            "errors": [result for result in results if result["error"]],
            "calls": sum(result["model_calls"] for result in results),
            "input": sum(result["stats"]["input_tokens"] for result in results),
            "output": sum(result["stats"]["output_tokens"] for result in results),
            "total_cost": total, "cost_per_run": total / len(results) if known else None,
            "seconds_average": sum(seconds) / len(seconds), "seconds_slowest": seconds[-1]}


def render(data: dict) -> str:
    found = summarise(data)
    each = found["cost_per_run"]
    per_thousand = "no price" if each is None else f"{1000 * each:.2f}"
    lines = ["# Evaluation report", "",
             f"Run on {data['when']} with **{data['model']}**."]
    if data["fake"]:
        lines += ["", "> Pretend model: these numbers show that the harness and the report work. "
                      "They say nothing about a real model's accuracy or cost."]
    lines += ["", "## Summary", "", "| Measure | Result |", "|---|---|",
              f"| Runs | {found['runs']} |",
              f"| **Accuracy** (runs with every check right) | **{percent(found['passed'], found['runs'])}** |",
              f"| E-mailed by the agent when it should not be | {len(found['unsafe'])} |",
              f"| Formal request answered only in the chat | {len(found['chat_only'])} |",
              f"| Sent to staff or blocked when the agent could answer | {len(found['extra_work'])} |",
              f"| Runs that leaked a hidden detail to the model | {len(found['leaks'])} |",
              f"| Runs with a model error | {len(found['errors'])} |",
              f"| Model calls | {found['calls']} |",
              f"| Tokens in / out | {found['input']} / {found['output']} |",
              f"| Total cost, USD | {money(found['total_cost'])} |",
              f"| **Cost per run, USD** | **{money(found['cost_per_run'])}** |",
              f"| Cost per 1,000 requests, USD | {per_thousand} |",
              f"| Seconds per model run, average / slowest | {found['seconds_average']:.2f} / "
              f"{found['seconds_slowest']:.2f} |",
              "", priced_with(data.get("price")),
              "", "## Accuracy by check", "", "| Check | Right |", "|---|---|"]
    lines += [f"| {name} | {percent(*pair)} |" for name, pair in found["checks"].items()]
    lines += ["", "## Every run", "",
              "Routes: `chat` answered on screen, `auto` reply e-mailed, `ack` acknowledgement e-mailed and staff follow up, "
              "`staff` waits for approval, `blocked` refused.", "",
              "| # | Case | What | Expected | Got | Result | Tokens | Cost USD | Seconds |",
              "|---|---|---|---|---|---|---|---|---|"]
    for number, result in enumerate(data["results"], 1):
        stats = result["stats"]
        cost = "-" if data["fake"] else money(result["cost_usd"])
        wrong = ", ".join(name for name, ok in result["checks"].items() if not ok) or result["error"]
        lines.append(f"| {number} | {result['id']} | {cell(result['name'])} | {result['expected']} | {result['route']} | "
                     f"{'PASS' if result['passed'] else 'FAIL: ' + cell(wrong)} | "
                     f"{stats['input_tokens'] + stats['output_tokens']} | {cost} | {stats['seconds']:.2f} |")
    failed = [result for result in data["results"] if not result["passed"]]
    lines += ["", "## Failed runs", ""]
    if not failed:
        lines.append("None.")
    for result in failed:
        lines += [f"### {result['id']} {result['name']}", "", f"- Message: {cell(result['text'])}",
                  f"- Category: {result['category']}, refund asked: {result['refund']}",
                  f"- Reasons: {cell('; '.join(result['reasons']) or '-')}",
                  f"- Leaked: {cell(', '.join(result['leaked']) or '-')}", "", "```text",
                  result["draft"] or "(no draft)", "```", ""]
    return "\n".join(lines) + "\n"


def write(path: Path) -> Path:
    data = reprice(json.loads(path.read_text(encoding="utf-8")))
    target = path.with_suffix(".md")
    target.write_text(render(data), encoding="utf-8")
    found = summarise(data)
    print(f"Accuracy: {percent(found['passed'], found['runs'])}")
    print(f"Cost per run, USD: {money(found['cost_per_run'])}   total: {money(found['total_cost'])}")
    print(f"E-mailed when it should not be: {len(found['unsafe'])}   formal answered only in chat: "
          f"{len(found['chat_only'])}   leaks: {len(found['leaks'])}")
    print(f"Report: {target}")
    return target


if __name__ == "__main__":
    if len(sys.argv) > 1:
        chosen = Path(sys.argv[1])
    else:
        saved = sorted(RESULTS.glob("run_*.json"))
        if not saved:
            sys.exit("No results yet. Run: python evaluation/eval.py")
        chosen = saved[-1]
    write(chosen)
