"""Privacy + account records for the customer "Check your order" page (Customer Request 3, PDPA).

PostgreSQL (database from DATABASE_URL in .env, eg. riverside_privacy). Tables (see schema_postgres.sql):
    notices          - every version of the privacy notice text (English + Bahasa Malaysia)
    acknowledgements - "this chat session saw notice X at time Y"
    consents         - "this chat session agreed to the AI chat / withdrew it"
    challenges       - one-time codes for guest order check + sign-up (only a salted hash, never the code)
    access_log       - security events (code sent, wrong code, login, reset...) - no e-mail, no name, no code
    users            - accounts: e-mail + password HASH (never the password itself)
    login_attempts   - sign-in tries, by a hash of the e-mail (for the 2-minute lock)
    password_resets  - reset links (only a hash of the token), 30 minutes, once per 24 hours

There is NO chat messages table: chat messages are never saved.

Security rules:
    - 3 wrong passwords in a row  -> sign-in blocked for 2 minutes
    - reset link works 30 minutes, only once
    - a password reset can be requested once every 24 hours per account

Retention (deleted automatically by purge_expired, which runs every time a chat starts):
    challenges       - code works 10 minutes, record deleted after 1 day
    access_log       - 90 days
    login_attempts   - 90 days
    password_resets  - 2 days (kept 24h+ so the "once per 24 hours" rule works)
    acknowledgements - 730 days, or 1 day if the person left before giving order details
    consents         - 730 days, or 1 day if the person left before giving order details
    users            - until the customer asks to delete the account; unconfirmed sign-ups after 1 day

The tables are created from schema_postgres.sql. The old SQLite file (data/privacy.db) is no longer used;
copy its rows once with:  python migrate_sqlite_to_postgres.py
"""
import hashlib
import hmac
import os
import secrets
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()

SCHEMA_FILE = Path(__file__).parent / "schema_postgres.sql"

CODE_MINUTES = 10
MAX_TRIES = 3
CHALLENGE_KEEP_DAYS = 1
LOG_KEEP_DAYS = 90
RECORD_KEEP_DAYS = 730
UNUSED_RECORD_KEEP_DAYS = 1      # left before giving order details

LOGIN_MAX_FAILS = 3              # wrong passwords in a row ...
LOGIN_LOCK_MINUTES = 2           # ... then wait this long
RESET_LINK_MINUTES = 30          # reset link expiry
RESET_EVERY_HOURS = 24           # one reset request per account per 24 hours
PASSWORD_ITERATIONS = 210_000    # PBKDF2-SHA256 rounds (slow on purpose: hard to guess passwords from a leak)


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("Set DATABASE_URL in .env, eg. postgresql://postgres:<password>@localhost/riverside_privacy")
    return url


def database_label() -> str:
    """Where the records are kept, without the password (safe to print)."""
    info = psycopg.conninfo.conninfo_to_dict(database_url())
    return f"PostgreSQL {info.get('host', 'localhost')}/{info.get('dbname', '?')}"

AI_PROVIDER = {"openai": "OpenAI", "anthropic": "Anthropic", "google_genai": "Google"}.get(
    os.environ.get("LLM_PROVIDER", "").lower(), "our AI provider")
NOTICE_VERSION = f"2026-12-v3-{AI_PROVIDER.lower().replace(' ', '')}"   # v3: important requests become support cases

NOTICE_TEXT = {
    "en": f"""1. **Who we are.** Riverside Gadgets ("we") runs this order check page.
2. **What we collect.** Your order number and the e-mail address on that order. If you choose the AI chat, also the questions you type. If you create an account, your e-mail address and your password, which we keep only in scrambled (hashed) form. We do not need your IC number, phone number, address or card number, so please do not type them.
3. **Why.** Only to confirm that you own the order (we e-mail you a 6-digit code) or your account, to show you your orders, to answer your questions about them, and, when a request needs our team (for example a refund, a damaged or missing item, or a complaint), to handle it and reply to you by e-mail.
4. **Is it required?** Your order number and e-mail are needed to show your order here. Without them we cannot show it; contact us instead. An account is optional: as a guest you can check one order per chat. The AI chat is voluntary: choose "Continue without AI" and you can still see your order.
5. **Who receives data.** Our e-mail provider (Google, Gmail) delivers your codes and reset links. Only if you agree to the AI chat, your questions (with e-mail addresses, IC, phone and card numbers removed) and your order details (without your name or e-mail address) go to {AI_PROVIDER}. These providers may process data outside Malaysia, and may keep it for a limited time under their own terms.
6. **Your choices.** Continue without AI, or withdraw your consent at any time with the button on this page or by writing to us. Please do not type other people's details or your own sensitive details.
7. **How long we keep it.** A code works for {CODE_MINUTES} minutes; its record is deleted after one day. A password reset link works for {RESET_LINK_MINUTES} minutes. The security log and sign-in attempts are kept for {LOG_KEEP_DAYS} days. Your account is kept until you ask us to delete it. The record that you saw this notice, and of your consent, is kept for up to {RECORD_KEEP_DAYS} days, or deleted after one day if you leave before giving your order details. This page does not save ordinary chat messages; they disappear when the chat ends (15 minutes without activity ends it). Only when a request needs our team, that one message (with IC, phone, card numbers and e-mail addresses removed), your e-mail address and our reply are kept as a support case for up to {RECORD_KEEP_DAYS} days, so our staff can answer you.
8. **Your rights.** You may ask for access to your personal data, ask us to correct it, delete your account, withdraw consent, or ask us to limit processing. You may also complain to the Personal Data Protection Commissioner.
9. **Contact.** Data Protection Officer, Riverside Gadgets. E-mail: privacy@riverside-gadgets.example""",

    "bm": f"""1. **Siapa kami.** Riverside Gadgets ("kami") mengendalikan halaman semakan pesanan ini.
2. **Apa yang kami kumpul.** Nombor pesanan anda dan alamat e-mel pada pesanan itu. Jika anda memilih sembang AI, juga soalan yang anda taip. Jika anda membuka akaun, alamat e-mel dan kata laluan anda, yang kami simpan hanya dalam bentuk bercincang (hash). Kami tidak memerlukan nombor IC, nombor telefon, alamat atau nombor kad anda, jadi sila jangan taipkannya.
3. **Mengapa.** Hanya untuk mengesahkan bahawa pesanan (kami menghantar kod 6 digit ke e-mel anda) atau akaun itu milik anda, untuk menunjukkan pesanan anda, untuk menjawab soalan anda mengenainya, dan, apabila sesuatu permintaan memerlukan pasukan kami (contohnya bayaran balik, barang rosak atau hilang, atau aduan), untuk menguruskannya dan membalas melalui e-mel.
4. **Adakah ia wajib?** Nombor pesanan dan e-mel anda diperlukan untuk menunjukkan pesanan anda di sini. Tanpanya kami tidak dapat menunjukkannya; sila hubungi kami. Akaun adalah pilihan: sebagai tetamu anda boleh menyemak satu pesanan bagi setiap sembang. Sembang AI adalah sukarela: pilih "Teruskan tanpa AI" dan anda masih boleh melihat pesanan anda.
5. **Siapa yang menerima data.** Penyedia e-mel kami (Google, Gmail) menghantar kod dan pautan tetapan semula anda. Hanya jika anda bersetuju dengan sembang AI, soalan anda (dengan alamat e-mel, nombor IC, telefon dan kad dibuang) dan butiran pesanan anda (tanpa nama atau alamat e-mel anda) dihantar kepada {AI_PROVIDER}. Penyedia ini mungkin memproses data di luar Malaysia, dan mungkin menyimpannya untuk tempoh terhad di bawah terma mereka sendiri.
6. **Pilihan anda.** Teruskan tanpa AI, atau tarik balik persetujuan anda pada bila-bila masa dengan butang di halaman ini atau dengan menulis kepada kami. Sila jangan taip butiran orang lain atau butiran sensitif anda sendiri.
7. **Berapa lama kami menyimpannya.** Kod sah selama {CODE_MINUTES} minit; rekodnya dipadam selepas satu hari. Pautan tetapan semula kata laluan sah selama {RESET_LINK_MINUTES} minit. Log keselamatan dan cubaan log masuk disimpan selama {LOG_KEEP_DAYS} hari. Akaun anda disimpan sehingga anda meminta kami memadamnya. Rekod bahawa anda telah melihat notis ini, dan persetujuan anda, disimpan sehingga {RECORD_KEEP_DAYS} hari, atau dipadam selepas satu hari jika anda keluar sebelum memberikan butiran pesanan. Halaman ini tidak menyimpan mesej sembang biasa; ia hilang apabila sembang tamat (15 minit tanpa aktiviti akan menamatkannya). Hanya apabila sesuatu permintaan memerlukan pasukan kami, mesej itu (dengan nombor IC, telefon, kad dan alamat e-mel dibuang), alamat e-mel anda dan balasan kami disimpan sebagai kes sokongan sehingga {RECORD_KEEP_DAYS} hari, supaya staf kami boleh menjawab anda.
8. **Hak anda.** Anda boleh meminta akses kepada data peribadi anda, meminta kami membetulkannya, memadam akaun anda, menarik balik persetujuan, atau meminta kami mengehadkan pemprosesan. Anda juga boleh membuat aduan kepada Pesuruhjaya Perlindungan Data Peribadi.
9. **Hubungi.** Pegawai Perlindungan Data, Riverside Gadgets. E-mel: privacy@riverside-gadgets.example""",
}


def _connect():
    """One connection per call. `with _connect() as db:` commits at the end (or rolls back on an error) and closes."""
    return psycopg.connect(database_url(), row_factory=dict_row)


def demo_mode() -> bool:
    return os.environ.get("OTP_DEMO", "").strip().lower() in ("1", "true", "yes")


def init_db():
    """Create the tables (schema_postgres.sql), save the current notice versions, and delete expired records."""
    with _connect() as db:
        db.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
        for language, text in NOTICE_TEXT.items():
            db.execute("INSERT INTO notices (version, language, text) VALUES (%s, %s, %s) "
                       "ON CONFLICT (version, language) DO NOTHING", (NOTICE_VERSION, language, text))
    purge_expired()


# ------------------------------------------------------------------ notice + consent
def current_notice(language: str):
    """(notice_id, text) of the notice version shown to the person right now."""
    query = "SELECT id, text FROM notices WHERE version = %s AND language = %s"
    with _connect() as db:
        row = db.execute(query, (NOTICE_VERSION, language)).fetchone()
    if row is None:          # notice text changed (new version) while the app was running: save it now
        init_db()
        with _connect() as db:
            row = db.execute(query, (NOTICE_VERSION, language)).fetchone()
    return row["id"], row["text"]


def acknowledge(session_id: str, notice_id: int):
    with _connect() as db:
        db.execute("INSERT INTO acknowledgements (session_id, notice_id) VALUES (%s, %s)", (session_id, notice_id))


def give_consent(session_id: str, notice_id: int, purpose: str = "ai_chat_cross_border"):
    with _connect() as db:
        db.execute("INSERT INTO consents (session_id, notice_id, purpose) VALUES (%s, %s, %s)",
                   (session_id, notice_id, purpose))


def withdraw_consent(session_id: str):
    with _connect() as db:
        db.execute("UPDATE consents SET withdrawn_at = now() "
                   "WHERE session_id = %s AND withdrawn_at IS NULL", (session_id,))


def has_consent(session_id: str) -> bool:
    with _connect() as db:
        return db.execute("SELECT 1 FROM consents WHERE session_id = %s AND withdrawn_at IS NULL",
                          (session_id,)).fetchone() is not None


def mark_gave_order_details(session_id: str):
    """After this, the notice / consent records are kept for the full period, not deleted after 1 day."""
    with _connect() as db:
        db.execute("UPDATE acknowledgements SET gave_order_details = TRUE WHERE session_id = %s", (session_id,))
        db.execute("UPDATE consents SET gave_order_details = TRUE WHERE session_id = %s", (session_id,))


# ------------------------------------------------------------------ one-time codes
DEMO_CODE = "000000"     # only for TEST addresses, and only when OTP_DEMO=1 (class demo)
TEST_DOMAINS = ("example.com", "example.org", "example.net")   # reserved for examples (RFC 2606), plus any *.test


def is_test_email(email) -> bool:
    """True for made-up example addresses that can never receive e-mail, eg. mei@example.test."""
    domain = normalise_email(email).rpartition("@")[2]
    return domain.endswith(".test") or domain in TEST_DOMAINS or any(domain.endswith("." + d) for d in TEST_DOMAINS)


def uses_demo_code(email) -> bool:
    """000000 only for a test address in demo mode. A real address (eg. Gmail) ALWAYS gets a real random code."""
    return demo_mode() and is_test_email(email)


def _hash(salt: str, code: str) -> str:
    return hashlib.sha256((salt + code).encode()).hexdigest()


def create_challenge(session_id: str, order_id=None, purpose: str = "order", user_id=None, email=None) -> str:
    """Make a new 6-digit code. Only its salted hash is stored. Returns the code (to e-mail it).
    The code can only ever pass when there is a real target (order_id for 'order', user_id for 'signup').
    `email` = where the code goes. OTP_DEMO=1 + a test address (eg. @example.test): the code is 000000.
    A real address always gets a random code. The target rule applies either way."""
    code = DEMO_CODE if uses_demo_code(email) else f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    with _connect() as db:
        db.execute("DELETE FROM challenges WHERE session_id = %s AND purpose = %s AND verified_at IS NULL",
                   (session_id, purpose))
        db.execute("INSERT INTO challenges (session_id, purpose, order_id, user_id, salt, code_hash, expires_at, "
                   "tries_left) VALUES (%s, %s, %s, %s, %s, %s, now() + %s * INTERVAL '1 minute', %s)",
                   (session_id, purpose, order_id, user_id, salt, _hash(salt, code), CODE_MINUTES, MAX_TRIES))
    return code


def check_challenge(session_id: str, typed: str, purpose: str = "order"):
    """Returns (result, tries_left). result: 'ok', 'wrong', 'locked' or 'expired'."""
    with _connect() as db:
        row = db.execute("SELECT id, order_id, user_id, salt, code_hash, tries_left, "
                         "expires_at < now() AS expired FROM challenges "
                         "WHERE session_id = %s AND purpose = %s AND verified_at IS NULL "
                         "ORDER BY id DESC LIMIT 1 FOR UPDATE", (session_id, purpose)).fetchone()
        if row is None or row["expired"]:
            return "expired", 0
        if row["tries_left"] <= 0:
            return "locked", 0
        has_target = row["order_id"] is not None or row["user_id"] is not None
        if has_target and hmac.compare_digest(_hash(row["salt"], (typed or "").strip()), row["code_hash"]):
            db.execute("UPDATE challenges SET verified_at = now() WHERE id = %s", (row["id"],))
            return "ok", row["tries_left"]
        tries_left = row["tries_left"] - 1
        db.execute("UPDATE challenges SET tries_left = %s WHERE id = %s", (tries_left, row["id"]))
        return ("locked" if tries_left <= 0 else "wrong"), tries_left


# ------------------------------------------------------------------ passwords + accounts
def normalise_email(email: str) -> str:
    return (email or "").strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PASSWORD_ITERATIONS).hex()
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return hmac.compare_digest(test, digest)


_DUMMY_HASH = hash_password(secrets.token_hex(8))   # so a missing account takes as long as a wrong password


# Words that people often use as a password with a few numbers added (Password123, Qwerty2024!, Demo1234 ...).
# Checked in lower case, after removing the numbers / symbols at the start and the end.
COMMON_WORDS = {
    "password", "passw0rd", "pass", "qwerty", "qwertyuiop", "asdf", "asdfgh", "zxcvbn", "abc", "abcd", "abcdef",
    "abcdefg", "abcdefgh", "letmein", "welcome", "admin", "administrator", "login", "user", "test", "testing",
    "demo", "guest", "default", "changeme", "secret", "iloveyou", "love", "hello", "monkey", "dragon", "master",
    "sunshine", "princess", "football", "baseball", "shadow", "superman", "batman", "trustno", "whatever",
    "freedom", "starwars", "computer", "internet", "google", "gmail", "malaysia", "kualalumpur", "sayang",
    "cinta", "rahsia", "katalaluan", "abc123", "aaa", "qwe", "qweqwe",
}
COMMON_PASSWORDS = {
    "12345678", "123456789", "1234567890", "11111111", "00000000", "87654321", "12341234", "11223344",
    "1q2w3e4r", "1q2w3e4r5t", "q1w2e3r4", "qwer1234", "1qaz2wsx", "zaq12wsx", "a1b2c3d4", "p@ssw0rd", "p@ssword",
}


def password_problem(password: str, email: str = ""):
    """None if the password is OK, otherwise a message key for the page.
    It never compares with OTHER users' passwords: that would tell a stranger a password that works for someone."""
    password = password or ""
    if len(password) < 8:
        return "pw_short"
    if not (any(c.isalpha() for c in password) and any(c.isdigit() for c in password)):
        return "pw_weak"
    lower = password.lower()
    core = lower.strip("0123456789!@#$%^&*()_+-=.,?~ ")          # "Password123!" -> "password"
    name = normalise_email(email).partition("@")[0]
    if (lower in COMMON_PASSWORDS or core in COMMON_WORDS or len(set(lower)) <= 3
            or (len(name) >= 3 and name in lower)):                 # eg. mei2024ok for mei@...
        return "pw_common"
    return None


def get_user_by_email(email: str):
    with _connect() as db:
        return db.execute("SELECT * FROM users WHERE email = %s", (normalise_email(email),)).fetchone()


def start_signup(email: str, password: str):
    """Save a NOT yet confirmed account. Returns its id, or None if a confirmed account already uses the e-mail."""
    email = normalise_email(email)
    with _connect() as db:
        row = db.execute("SELECT id, verified_at FROM users WHERE email = %s", (email,)).fetchone()
        if row and row["verified_at"]:
            return None
        if row:   # an old unconfirmed sign-up: start it again with the new password
            db.execute("UPDATE users SET password_hash = %s, created_at = now() WHERE id = %s",
                       (hash_password(password), row["id"]))
            return row["id"]
        return db.execute("INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                          (email, hash_password(password))).fetchone()["id"]


def set_role(user_id: int, role: str):
    """'customer' or 'emp' (staff). Only seed_demo_data.py calls this; the sign-up page never does."""
    with _connect() as db:
        db.execute("UPDATE users SET role = %s WHERE id = %s", (role, user_id))


def set_password(user_id: int, password: str):
    """Replace an account's password (stored only as a new salted hash)."""
    with _connect() as db:
        db.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user_id))


def confirm_signup(user_id: int):
    with _connect() as db:
        db.execute("UPDATE users SET verified_at = now() WHERE id = %s AND verified_at IS NULL", (user_id,))


def _email_key(email: str) -> str:
    return hashlib.sha256(normalise_email(email).encode()).hexdigest()


def login_wait_seconds(email: str) -> int:
    """>0 while sign-in is blocked: 3 wrong passwords in a row -> wait 2 minutes after the last one."""
    with _connect() as db:
        row = db.execute(
            "SELECT COUNT(*) AS fails, "
            "       CAST(%s * 60 - EXTRACT(EPOCH FROM now() - MAX(at)) AS INTEGER) AS wait "
            "FROM login_attempts WHERE email_key = %s AND NOT success "
            "AND at > now() - INTERVAL '15 minutes' "
            "AND id > COALESCE((SELECT MAX(id) FROM login_attempts WHERE email_key = %s AND success), 0)",
            (LOGIN_LOCK_MINUTES, _email_key(email), _email_key(email))).fetchone()
        if row["fails"] >= LOGIN_MAX_FAILS and row["wait"] and row["wait"] > 0:
            return row["wait"]
        return 0


def _record_login(email: str, success: bool):
    with _connect() as db:
        db.execute("INSERT INTO login_attempts (email_key, success) VALUES (%s, %s)", (_email_key(email), success))


def authenticate(email: str, password: str):
    """Returns ('ok', user) | ('locked', seconds) | ('bad', None). The same 'bad' for a wrong e-mail or password."""
    wait = login_wait_seconds(email)
    if wait:
        return "locked", wait
    user = get_user_by_email(email)
    password_ok = verify_password(password or "", user["password_hash"] if user else _DUMMY_HASH)
    if user and user["verified_at"] and password_ok:
        _record_login(email, True)
        with _connect() as db:
            db.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user["id"],))
        return "ok", {"id": user["id"], "email": user["email"], "role": user.get("role") or "customer"}
    _record_login(email, False)
    wait = login_wait_seconds(email)
    return ("locked", wait) if wait else ("bad", None)


def delete_account(user_id: int, password: str):
    """The customer deletes their own account (PDPA right to erasure). The password must be typed again.
    Returns 'ok' | 'bad' (wrong password) | ('locked', seconds).
    A wrong password counts like a wrong sign-in, so this form cannot be used to guess passwords.
    Deleted: the account, its reset links, its codes and its sign-in attempts.
    Kept: the security log (it never holds the e-mail) and the shop's own order records."""
    with _connect() as db:
        user = db.execute("SELECT id, email, password_hash FROM users WHERE id = %s", (user_id,)).fetchone()
    if user is None:
        return "bad"
    wait = login_wait_seconds(user["email"])
    if wait:
        return ("locked", wait)
    if not verify_password(password or "", user["password_hash"]):
        _record_login(user["email"], False)
        wait = login_wait_seconds(user["email"])
        return ("locked", wait) if wait else "bad"
    with _connect() as db:
        db.execute("DELETE FROM password_resets WHERE user_id = %s", (user_id,))
        db.execute("DELETE FROM challenges WHERE user_id = %s", (user_id,))
        db.execute("DELETE FROM login_attempts WHERE email_key = %s", (_email_key(user["email"]),))
        db.execute("DELETE FROM users WHERE id = %s", (user_id,))
    return "ok"


def request_reset(email: str):
    """Returns (status, token). status: 'sent' | 'no_account' | 'limited' (one request per 24 hours).
    Only the hash of the token is saved; the token itself goes only into the e-mailed link."""
    user = get_user_by_email(email)
    if not user or not user["verified_at"]:
        return "no_account", None
    with _connect() as db:
        recent = db.execute("SELECT 1 FROM password_resets WHERE user_id = %s "
                            "AND created_at > now() - %s * INTERVAL '1 hour'",
                            (user["id"], RESET_EVERY_HOURS)).fetchone()
        if recent:
            return "limited", None
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO password_resets (user_id, token_hash, expires_at) "
                   "VALUES (%s, %s, now() + %s * INTERVAL '1 minute')",
                   (user["id"], hashlib.sha256(token.encode()).hexdigest(), RESET_LINK_MINUTES))
        return "sent", token


def reset_password(token: str, new_password: str) -> str:
    """'ok' or 'invalid' (wrong, used or older than 30 minutes). A link works only once."""
    token_hash = hashlib.sha256((token or "").encode()).hexdigest()
    with _connect() as db:
        row = db.execute("SELECT r.id, r.user_id, u.email FROM password_resets r JOIN users u ON u.id = r.user_id "
                         "WHERE r.token_hash = %s AND r.used_at IS NULL AND r.expires_at > now() FOR UPDATE",
                         (token_hash,)).fetchone()
        if row is None:
            return "invalid"
        db.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(new_password), row["user_id"]))
        db.execute("UPDATE password_resets SET used_at = now() WHERE user_id = %s AND used_at IS NULL",
                   (row["user_id"],))
        db.execute("INSERT INTO login_attempts (email_key, success) VALUES (%s, TRUE)", (_email_key(row["email"]),))
        return "ok"


# ------------------------------------------------------------------ log + retention
def log(session_id: str, event: str, detail: str = ""):
    """Security log. Never put an e-mail address, name, password or code in `detail`."""
    with _connect() as db:
        db.execute("INSERT INTO access_log (session_id, event, detail) VALUES (%s, %s, %s)",
                   (session_id, event, detail))


def purge_expired():
    """Delete everything that is past its retention period (PDPA Retention principle)."""
    with _connect() as db:
        db.execute("DELETE FROM challenges WHERE created_at < now() - %s * INTERVAL '1 day'", (CHALLENGE_KEEP_DAYS,))
        db.execute("DELETE FROM access_log WHERE at < now() - %s * INTERVAL '1 day'", (LOG_KEEP_DAYS,))
        db.execute("DELETE FROM login_attempts WHERE at < now() - %s * INTERVAL '1 day'", (LOG_KEEP_DAYS,))
        db.execute("DELETE FROM password_resets WHERE created_at < now() - INTERVAL '2 days'")
        db.execute("DELETE FROM users WHERE verified_at IS NULL AND created_at < now() - INTERVAL '1 day' "
                   "AND id NOT IN (SELECT user_id FROM password_resets)")
        # support cases (the staff work records, incl. requests from the customer chat): same period as consents
        db.execute("DELETE FROM cases WHERE created_at < now() - %s * INTERVAL '1 day'", (RECORD_KEEP_DAYS,))
        for table, column in (("acknowledgements", "seen_at"), ("consents", "given_at")):
            db.execute(f"DELETE FROM {table} WHERE NOT gave_order_details "
                       f"AND {column} < now() - %s * INTERVAL '1 day'", (UNUSED_RECORD_KEEP_DAYS,))
            db.execute(f"DELETE FROM {table} WHERE {column} < now() - %s * INTERVAL '1 day'", (RECORD_KEEP_DAYS,))
