import re

PATTERNS = (
    ("[e-mail]", re.compile(r"[^@\s,;<>()\"]+@[^@\s,;<>()\"]+\.[A-Za-z]{2,}")),
    ("[IC number]", re.compile(r"(?<!\d)\d{6}[-\s]?\d{2}[-\s]?\d{4}(?!\d)")),
    ("[card number]", re.compile(r"(?<!\d)(?:\d[-\s]?){12,18}\d(?!\d)")),
    ("[phone number]", re.compile(r"(?<![\w-])(?:\+?60|0)[-\s]?\d(?:[-\s]?\d){6,9}(?!\d)")),
    ("[passport number]", re.compile(r"\b[A-Z]\d{7,8}\b")),
    ("[long number]", re.compile(r"(?<!\d)\d{9,}(?!\d)")),
)

WORD = r"[A-Z][a-zA-Z'’-]*"
TITLE = r"(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Encik|En|Puan|Pn|Cik|Tuan|Dato'|Dato|Datuk|Datin|Haji|Hajah)"
LINKED_NAME = re.compile(rf"\b(?:{WORD}\s+){{1,3}}(?:bin|binti|bte|bt|a/l|a/p|A/L|A/P)\s+{WORD}(?:\s+{WORD}){{0,2}}")
INTRODUCED_NAME = re.compile(
    r"(?i)\b(my name is|my name's|name\s*:|nama saya(?:\s+(?:ialah|adalah))?|saya bernama|nama\s*:)(\s*)"
    r"(?:(?!(?:and|but|where|my|i|dan|tapi|di|mana|pesanan|order)\b)[^\W\d_][\w'’/-]*(?:[ \t]+(?=\w))?){1,5}")
TITLED_NAME = re.compile(rf"\b({TITLE}\.?\s+){WORD}(?:\s+{WORD}){{0,3}}")
I_AM_NAME = re.compile(
    rf"\b((?:I am|I'm|I’m)\s+)(?!(?:Not|Still|Waiting|Very|So|The|From|In|At)\b){WORD}(?:\s+{WORD}){{0,3}}")
THIS_IS_NAME = re.compile(rf"\b([Tt]his is\s+){WORD}(?:\s+{WORD}){{1,3}}")

PLACE = r"(?:jalan|jln|lorong|lrg|persiaran|lebuhraya|lebuh|taman|tmn|pangsapuri|kondominium|residensi)"
ANY_PLACE = rf"(?:{PLACE}|kampung|kg|bandar|desa|seksyen|apartment|apartmen|blok|block|unit)"
STATES = (r"(?:Kuala Lumpur|Selangor|Pulau Pinang|Penang|Johor Bahru|Johor|Perak|Kedah|Kelantan|Terengganu|Pahang|"
          r"Melaka|Malacca|Negeri Sembilan|Perlis|Sabah|Sarawak|Putrajaya|Labuan|Petaling Jaya|Shah Alam|"
          r"Subang Jaya|Ipoh|George Town)")
POSTCODE = r"(?<![\w-])(?<!RM )\d{5},?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}"
ADDRESSES = (
    re.compile(rf"(?i:(?<![\w-])(?:no\.?\s*)?\d+[a-z]?(?:[-/]\d+[a-z]?)*\s*,?\s*\b{PLACE}\b\.?\s+[\w/'-]+)"
               r"(?:\s+[A-Z0-9][\w/'-]*){0,4}"),
    re.compile(rf"\b(?i:{ANY_PLACE})\b(?:\.?\s+(?!(?:Is|Was|Of)\b)[A-Z0-9][\w/'-]*){{1,5}}"),
    re.compile(r"(?<![\w-])\d+[A-Za-z]?,?\s+(?:[A-Z][a-z]+\s+){1,3}(?:Road|Street|Avenue|Lane|Drive|Close|Crescent)\b"),
    re.compile(POSTCODE),
)
AFTER_ADDRESS = re.compile(rf"\[address\](?:\s*,\s*(?:\[address\]|{STATES}))+")

ORDER_NUMBER = re.compile(r"\b[A-Z]{2}-\d{3,10}\b", re.IGNORECASE)
TRACKING_NUMBER = re.compile(r"\b[A-Z]{3,}-?\d{4,}[A-Z]*\b", re.IGNORECASE)
CODE = re.compile(r"\b(ORDER|TRACKING)_(\d+)\b", re.IGNORECASE)


def names_of(orders: list[dict]) -> set[str]:
    found = set()
    for order in orders:
        name = order.get("customer_name", "").strip()
        found.update(part for part in [name, *name.split()] if len(part) >= 3)
    return found


def redact(text: str, known=()) -> str:
    text = text or ""
    for label, pattern in PATTERNS:
        text = pattern.sub(label, text)
    for value in sorted(known, key=len, reverse=True):
        text = re.sub(rf"(?i)(?<!\w){re.escape(value)}(?!\w)", "[name]", text)
    text = LINKED_NAME.sub("[name]", text)
    text = INTRODUCED_NAME.sub(lambda found: f"{found.group(1)}{found.group(2)}[name]", text)
    for pattern in (TITLED_NAME, I_AM_NAME, THIS_IS_NAME):
        text = pattern.sub(r"\1[name]", text)
    for pattern in ADDRESSES:
        text = pattern.sub("[address]", text)
    return AFTER_ADDRESS.sub("[address]", text)


def hide_numbers(text: str, orders: list[dict]) -> str:
    for position, order in enumerate(orders, 1):
        for field, label in (("order_id", "ORDER"), ("tracking", "TRACKING")):
            if order.get(field):
                text = re.sub(re.escape(order[field]), f"{label}_{position}", text, flags=re.IGNORECASE)
    return TRACKING_NUMBER.sub("[tracking number]", ORDER_NUMBER.sub("[order number]", text))


def show_numbers(text: str, orders: list[dict]) -> str:
    def real(found: re.Match) -> str:
        position = int(found.group(2)) - 1
        field = "order_id" if found.group(1).upper() == "ORDER" else "tracking"
        if 0 <= position < len(orders) and orders[position].get(field):
            return orders[position][field]
        return found.group()

    return CODE.sub(real, text)
