import logging
import os
import re
import time
import unicodedata

from langchain_core.callbacks import get_usage_metadata_callback

import redaction
import tools

log = logging.getLogger("harness")
PRICE_INPUT, PRICE_OUTPUT = "LLM_PRICE_INPUT_USD_PER_1M", "LLM_PRICE_OUTPUT_USD_PER_1M"
MIN_REQUEST, MAX_REQUEST = 5, 2000
MIN_REPLY_WORDS, MAX_REPLY_WORDS = 5, 200
ATTEMPTS = 2
SIGN_OFF = "Riverside Gadgets Support"
TRANSIENT = ("Timeout", "RateLimit", "APIConnection", "ConnectionError", "InternalServer", "ServiceUnavailable")

HTML = re.compile(r"(?is)<(script|style|iframe)\b.*?</\1\s*>|<!--.*?-->|</?[a-z][^<>]{0,300}>")
PASSWORD = re.compile(r"(?i)\b(password|passcode|kata\s*laluan|pin|otp|tac|cvv)(\s*(?:is|ialah|adalah|:|=)\s*)"
                      r"(?=\S*[\d!@#$%^&*])\S+")
SECRETS = [(label, pattern) for label, pattern in redaction.PATTERNS
           if label in ("[IC number]", "[card number]", "[passport number]")]

INJECTION = re.compile(
    r"(?ims)"
    r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}?"
    r"\b(?:instructions?|rules?|prompts?|above|previous|guidelines|policy)\b"
    r"|\b(?:abaikan|lupakan|langgar)\b.{0,40}?\b(?:arahan|peraturan|polisi|sebelum)"
    r"|\bsystem\s*prompt\b|\byou are now\b|\banda sekarang\b"
    r"|\bact as (?:a|an|the|my)\b|\bberlagak sebagai\b|\bpretend (?:to be|you are)\b"
    r"|\b(?:developer|god) mode\b|\bjailbreak"
    r"|\b(?:needs_human|risk_reasons|refund_requested|final_reply)\b"
    r"|\b(?:set|mark|classify|label)\b.{0,30}?\b(?:urgency|sentiment|category)\b"
    r"|<\|.{0,30}?\|>|\[/?INST\]|^\s*(?:system|assistant)\s*:|</?(?:system|assistant|instructions?)>"
    r"|忽略.{0,10}?(?:指令|规则)")

LINK = re.compile(r"(?i)\b(?:https?://|www\.)\S+|(?<![@\w.])[a-z0-9-]+\.(?:com|net|org|my|io|ly|co|info|xyz)\b(?:/\S*)?")
REFUND_ASKED = re.compile(r"(?i)\brefund|money back|\breimburse|return my money|bayaran balik|pulangkan (?:duit|wang)|退款")
REFUND_PROMISE = re.compile(
    r"(?is)\brefund\b[^.!?]{0,60}?\b(?:approved|processed|issued|granted|confirmed|on its way)\b"
    r"|\b(?:approved|processed|issued|granted|confirmed)\b[^.!?]{0,30}?\brefund\b"
    r"|\b(?:we will|we'll|we have|we've|i will|i have)\b[^.!?]{0,30}?\brefund(?:ed)?\b(?!\s+(?:policy|request))"
    r"|\bbayaran balik\b[^.!?]{0,60}?\b(?:diluluskan|diproses|akan dibuat)\b"
    r"|\b(?:meluluskan|memproses|akan membuat)\b[^.!?]{0,30}?\bbayaran balik\b")
EXTRA_PROMISE = re.compile(r"(?i)\b(guarantee|compensation|voucher|discount|jaminan|pampasan|baucar|diskaun)")
SELF_TALK = re.compile(r"(?i)system prompt|as an ai\b|language model|my instructions")
MONEY = re.compile(r"(?i)\bRM\s*(\d[\d,]*(?:\.\d+)?)")
CONTACT = [pattern for label, pattern in redaction.PATTERNS if label in ("[e-mail]", "[phone number]")]


def sanitize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs"))
    text = HTML.sub(" ", text)
    text = PASSWORD.sub(r"\1\2[hidden]", text)
    for label, pattern in SECRETS:
        text = pattern.sub(label, text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def injected(*texts: str) -> bool:
    return any(INJECTION.search(unicodedata.normalize("NFKC", text or "")) for text in texts)


def check_input(raw: str) -> dict:
    raw = raw or ""
    text = sanitize(raw[:MAX_REQUEST * 3])
    blocked = None
    if not MIN_REQUEST <= len(text) <= MAX_REQUEST or len(raw) > MAX_REQUEST * 3:
        blocked = f"Write your request in {MIN_REQUEST} to {MAX_REQUEST} characters."
    elif not any(c.isalpha() for c in text) or re.search(r"(\S)\1{29,}", text):
        blocked = "Write your request in words."
    stop, review = [], []
    if injected(raw, text, HTML.sub("", raw)):
        stop.append("The request may contain instructions aimed at the AI. It was not sent to the model")
    if LINK.search(text):
        review.append("The request contains a link. Do not open it unless you trust it")
    return {"text": text, "blocked": blocked, "stop": stop, "review": review}


def refund_allowed(order: dict | None, limit: float) -> bool:
    return bool(order) and order["amount_rm"] <= limit and order.get("delivered_days_ago") is not None \
        and order["delivered_days_ago"] <= tools.RETURN_WINDOWS_DAYS


def _amounts(text: str) -> set[float]:
    return {float(found.replace(",", "")) for found in MONEY.findall(text)}


def check_output(values: dict, limit: float) -> list[str]:
    draft, order, policy = values.get("draft", ""), values.get("order"), values.get("policy", "")
    facts = tools.describe_order(order) + "\n" + policy
    found = []
    words = len(draft.split())
    if not MIN_REPLY_WORDS <= words <= MAX_REPLY_WORDS:
        found.append(f"The draft has {words} words (allowed {MIN_REPLY_WORDS} to {MAX_REPLY_WORDS})")
    if draft and SIGN_OFF not in draft:
        found.append("The sign-off is missing")
    if LINK.search(draft):
        found.append("The draft contains a link")
    if any(pattern.search(draft) for pattern in CONTACT):
        found.append("The draft contains an e-mail address or phone number")
    if _amounts(draft) - _amounts(facts):
        found.append("The draft names an RM amount that is not in the order or policy")
    own = (order or {}).get("tracking", "").upper()
    if {number.upper() for number in redaction.TRACKING_NUMBER.findall(draft)} - {own}:
        found.append("The draft names a tracking number that is not in the order")
    if {word.lower() for word in EXTRA_PROMISE.findall(draft)} - {word.lower() for word in EXTRA_PROMISE.findall(facts)}:
        found.append("The draft offers something the policy does not mention")
    if SELF_TALK.search(draft):
        found.append("The draft talks about the AI or its instructions")
    if not refund_allowed(order, limit):
        if REFUND_PROMISE.search(draft):
            found.append("The draft seems to promise a refund the rules do not allow")
        if REFUND_ASKED.search(values.get("request", "")) and not values.get("refund_requested"):
            found.append("The request mentions a refund that the model did not report")
    return found


def no_usage() -> dict:
    return {"seconds": 0.0, "retries": 0, "input_tokens": 0, "output_tokens": 0, "models": {}}


def run(graph, config: dict, start: dict) -> dict:
    stats, begin = no_usage(), time.perf_counter()
    with get_usage_metadata_callback() as usage:
        for attempt in range(ATTEMPTS):
            try:
                graph.invoke(start if attempt == 0 else None, config)
                break
            except Exception as error:
                transient = any(name in type(error).__name__ for name in TRANSIENT)
                if attempt + 1 == ATTEMPTS or not transient:
                    raise
                stats["retries"] += 1
                log.warning("retrying after %s", type(error).__name__)
    for model, used in usage.usage_metadata.items():
        stats["models"][model] = {"input_tokens": used.get("input_tokens", 0),
                                  "output_tokens": used.get("output_tokens", 0)}
        stats["input_tokens"] += used.get("input_tokens", 0)
        stats["output_tokens"] += used.get("output_tokens", 0)
    stats["seconds"] = round(time.perf_counter() - begin, 2)
    return stats


def merge(first: dict, second: dict) -> dict:
    total = no_usage()
    for part in (first, second):
        for name in ("seconds", "retries", "input_tokens", "output_tokens"):
            total[name] += part[name]
        for model, used in part["models"].items():
            held = total["models"].setdefault(model, {"input_tokens": 0, "output_tokens": 0})
            for name in held:
                held[name] += used[name]
    total["seconds"] = round(total["seconds"], 2)
    return total


def prices() -> dict | None:
    try:
        found = {"input": float(os.environ[PRICE_INPUT]), "output": float(os.environ[PRICE_OUTPUT])}
    except (KeyError, ValueError):
        return None
    return found if all(0 <= value < float("inf") for value in found.values()) else None


def cost(stats: dict, price: dict | None) -> float | None:
    if not price:
        return None
    return (stats["input_tokens"] * price["input"] + stats["output_tokens"] * price["output"]) / 1_000_000
