"""Customer "Check your order" page (Customer Request 3, PDPA) - for shoppers, not staff.

Part of the ONE app:   streamlit run main.py   (main.py shows this page to guests and customers;
a staff account that logs in here is sent to the staff pages instead).

Two ways to use it:
  GUEST (no login)  : with AI consent, first choose "Check my order" or "Just ask a question" (general policy
                      questions, no order data, can switch to Check my order later).
                      order number + e-mail on that order -> 6-digit code -> see ONE order per chat.
                      To check another order, the customer must log in.
                      If that e-mail has an account, the chat asks once (after the code is correct):
                      "Log in" (password only, then all orders) or "Continue as guest" (only this order).
  ACCOUNT (login)   : sign up (e-mail confirmed with a 6-digit code) -> log in -> pick any of MY orders.
                      Forgot password -> e-mailed reset link (30 minutes, one request per 24 hours).
                      Delete my account -> retype the password + tick the box (wrong password counts as a
                      wrong sign-in).
                      3 wrong passwords -> sign-in blocked for 2 minutes.

Both: privacy notice first (English / Bahasa Malaysia), AI chat only with consent, personal data removed
before anything goes to the AI, chat messages never saved (End chat / 15 minutes idle = gone).
Records are kept in privacy_db.py (PostgreSQL, DATABASE_URL in .env).
"""
import html
import os
import re
import time
import uuid

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

import gmail_tool
import privacy_db as db
import tools
import tracing
import redaction
import cases_db
import graph as support
from staff_common import get_graph

CHAT_NOT_KEPT = "(customer chat answer - message not kept)"


IDLE_MINUTES = 15
SUPPORT_EMAIL = "support@riverside-gadgets.example"
LOCAL_HOSTS = ("localhost", "127.0.0.1")


def app_url() -> str:
    """Address used in the e-mailed reset link.
    CUSTOMER_APP_URL in .env wins (use it for a real website). Otherwise: the address this app is running on
    right now (eg. http://localhost:8501), but only for a local address: a faked Host header must never put
    someone else's website into our reset e-mails."""
    configured = os.environ.get("CUSTOMER_APP_URL", "").strip().rstrip("/")
    if configured:
        return configured
    host = (st.context.headers.get("Host") or "").strip()
    if host.split(":")[0] in LOCAL_HOSTS:
        return f"http://{host}"
    return f"http://localhost:{st.get_option('server.port')}"
ORDER_PATTERN = re.compile(r"^\s*RG[-\s]?(\d{4})\s*$", re.IGNORECASE)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

T = {
    "en": {
        "title": "Check your order",
        "notice": "Privacy notice",
        "consent_box": "I am 18 or older, and I agree that my questions and order details may be sent to "
                       "{provider}, outside Malaysia, so that an AI can answer me.",
        "agree_btn": "Agree and chat with AI",
        "no_ai_btn": "Continue without AI",
        "choose_first": "First choose one of the buttons above",
        "guest_hint": "Not logged in: you can check **one order** as a guest. Log in (left side) to see all your orders.",
        "ask_order": "What is your order number? For example RG-1003.",
        "bad_order": "That does not look like an order number (it looks like RG-1003). Please try again.",
        "ask_email": "What is the e-mail address on that order?",
        "bad_email": "Please type a valid e-mail address, for example name@example.com.",
        "code_sent": "If the order number and e-mail match our records, we have e-mailed a 6-digit code to that "
                     "address. It works for {minutes} minutes. Please type it here.",
        "send_failed": "Sorry, we could not send the code right now. Please try again later or e-mail {support}.",
        "wrong": "That code is not correct. {left} tries left.",
        "locked": "Too many wrong codes. For your security this chat is now closed. Please start a new chat or e-mail {support}.",
        "expired": "The code has expired. Please end this chat and start again.",
        "verified": "Thank you, you are verified. Here is your order:",
        "your_order": "Here is your order:",
        "ask_question": "You can now ask me questions about this order.",
        "no_ai": "The AI chat is off. For more help, please e-mail {support}.",
        "another_btn": "Check another order",
        "guest_limit": "As a guest you can check one order per chat. Please **log in** (left side) to check more orders.",
        "pick_label": "Your orders",
        "pick_btn": "Show this order",
        "pick_prompt": "Choose one of your orders below.",
        "no_orders": "There are no orders on your account yet.",
        "withdraw_btn": "Withdraw AI consent",
        "withdrawn": "Your consent is withdrawn. Nothing more will be sent to the AI. Your order is still shown above.",
        "end_btn": "End chat",
        "ended": "Chat ended. Your messages were not saved.",
        "idle": "The chat ended after 15 minutes without activity. Your messages were not saved.",
        "ai_error": "Sorry, the AI could not answer right now. Please try again or e-mail {support}.",
        "ph_order": "Order number", "ph_email": "E-mail address", "ph_code": "6-digit code",
        "ph_chat": "Ask about your order", "ph_pick": "Choose an order above",
        "ph_closed": "This chat is closed. Press End chat to start again.",
        "demo": "TEST address (eg. @example.test): the code is {code}. A real e-mail address gets a real code by e-mail.",
        "demo_link": "TEST address only: this link would be e-mailed:",
        "mail_subject": "Your Riverside Gadgets verification code",
        "mail_body": "Your verification code is {code}.\nIt works for {minutes} minutes. If you did not ask for it, "
                     "you can ignore this e-mail.\n\nRiverside Gadgets",
        "reply_language": "English",
        # account
        "account": "Your account",
        "logged_in_as": "Logged in as {email}",
        "logout_btn": "Log out",
        "logged_out": "You are logged out. Your chat was cleared.",
        "login_tab": "Log in", "signup_tab": "Sign up", "forgot_tab": "Forgot password",
        "email": "E-mail", "password": "Password", "password2": "Password again",
        "login_btn": "Log in",
        "login_bad": "E-mail or password is not correct.",
        "login_locked": "Too many wrong passwords. Please wait {seconds} seconds and try again.",
        "login_ok": "Welcome! You are logged in. Choose one of your orders below.",
        "signup_btn": "Create account",
        "pw_short": "The password must have at least 8 characters.",
        "pw_weak": "The password must have letters and numbers.",
        "pw_common": "This password is too easy to guess (a common word like 'password', a simple pattern, or "
                     "your e-mail name). Please choose another one.",
        "pw_mismatch": "The two passwords are not the same.",
        "signup_code_sent": "If this e-mail can be used, we have sent a 6-digit code to it. Type it below to finish.",
        "code_label": "6-digit code",
        "confirm_btn": "Confirm",
        "cancel_btn": "Cancel",
        "signup_done": "Your account is ready and you are logged in.",
        "signup_wrong": "That code is not correct. {left} tries left.",
        "signup_failed": "The code expired or had too many wrong tries. Please sign up again.",
        "forgot_btn": "Send reset link",
        "reset_sent": "If an account uses this e-mail, we have sent a reset link. It works for {minutes} minutes. "
                      "You can ask for one reset every {hours} hours.",
        "mail_reset_subject": "Reset your Riverside Gadgets password",
        "mail_reset_body": "Someone asked to reset the password of your Riverside Gadgets account.\n\n"
                           "Open this link within {minutes} minutes to choose a new password:\n{link}\n\n"
                           "If it was not you, ignore this e-mail; your password stays the same.\n\nRiverside Gadgets",
        "mail_reset_html": "<p>Someone asked to reset the password of your Riverside Gadgets account.</p>"
                           "<p>Forgot password? {link_tag}Click here to reset password.</a></p>"
                           "<p>The link works for {minutes} minutes and can be used once.</p>"
                           "<p>If it was not you, ignore this e-mail; your password stays the same.</p>"
                           "<p>Riverside Gadgets</p>",
        "reset_title": "Choose a new password",
        "new_password": "New password", "new_password2": "New password again",
        "reset_btn": "Save new password",
        "reset_ok": "Your password is changed. You can log in now.",
        "reset_invalid": "This link is not valid: it is wrong, already used, or older than {minutes} minutes. "
                         "Please ask for a new one.",
        "back_btn": "Back to the order page",
        # guest who has an account (asked once per chat, only after the code is correct)
        "has_account": "Thank you, you are verified. You have an account with this e-mail. "
                       "**Log in** to see all your orders, or **continue as a guest** to see only this order.",
        "offer_login_btn": "Log in",
        "offer_guest_btn": "Continue as guest",
        "chose_login": "Log in",
        "chose_guest": "Continue as guest",
        "login_for": "Log in as **{email}**",
        "forgot_inline_btn": "Forgot password?",
        "ph_offer": "Choose one of the buttons above",
        # logged in, but no orders on the account: general help chat (policy only, no order data)
        "no_orders_ai": "There are no orders on your account yet. You can still ask me **general questions**, "
                        "for example about delivery, returns, refunds or your account.",
        "ph_general": "Ask a general question (delivery, returns, refunds...)",
        # connected to the staff agent
        "agent_working": "Checking your request...",
        "agent_emailed": "This needs a formal answer, so we have **e-mailed our reply** to the e-mail address on "
                         "your order. Please check your inbox.",
        "agent_test_copy": "TEST address: in this demo the e-mail is not really sent. This is what it says:",
        "agent_ack": "Thank you. We have **e-mailed you an acknowledgement**. Our team will check this and send you "
                     "the full answer by e-mail.",
        "agent_blocked": "Sorry, we could not read that message.",
        "agent_pending": "Thank you. This request needs a member of our team to review it. **We will reply to you "
                         "by e-mail** as soon as possible.",
        "agent_need_contact": "This needs our team to look at it. So we know where to reply, please press **Check my "
                              "order** (order number + the e-mail on the order) or log in first.",
        "agent_failed": "Sorry, we could not e-mail you right now. Our team will look into it; you can also write "
                        "to {support}.",
        # guest (not logged in) with AI consent: check an order, or just ask a question
        "guest_choice": "How can I help you today? You can **check an order** (order number + e-mail), "
                        "or **just ask a question** about delivery, returns, refunds and more.",
        "check_order_btn": "Check my order",
        "ask_only_btn": "Just ask a question",
        "guest_general_hint": "Sure! Ask me a general question, for example about delivery, returns or refunds. "
                              "To see an order, press **Check my order** above.",
        # sign-up with an e-mail that already has an account
        "email_exists": "This e-mail already exists in the system. Please log in.",
        "forgot_question": "Forgot password?",
        "reset_click_btn": "Click here to reset password",
        # delete account
        "delete_title": "Delete my account",
        "delete_info": "This permanently deletes your account and password. It cannot be undone. "
                       "Your orders stay with the shop. Type your password to confirm.",
        "delete_tick": "I understand my account will be deleted and this cannot be undone.",
        "delete_btn": "Delete my account",
        "delete_need_tick": "Please tick the box to confirm.",
        "delete_bad": "The password is not correct. Your account was not deleted.",
        "account_deleted": "Your account was deleted and you are logged out.",
    },
    "bm": {
        "title": "Semak pesanan anda",
        "notice": "Notis privasi",
        "consent_box": "Saya berumur 18 tahun ke atas, dan saya bersetuju soalan dan butiran pesanan saya boleh "
                       "dihantar kepada {provider}, di luar Malaysia, supaya AI boleh menjawab saya.",
        "agree_btn": "Setuju dan sembang dengan AI",
        "no_ai_btn": "Teruskan tanpa AI",
        "choose_first": "Pilih salah satu butang di atas dahulu",
        "guest_hint": "Belum log masuk: anda boleh menyemak **satu pesanan** sebagai tetamu. Log masuk (sebelah kiri) untuk melihat semua pesanan anda.",
        "ask_order": "Apakah nombor pesanan anda? Contohnya RG-1003.",
        "bad_order": "Itu bukan nombor pesanan (contohnya RG-1003). Sila cuba lagi.",
        "ask_email": "Apakah alamat e-mel pada pesanan itu?",
        "bad_email": "Sila taip alamat e-mel yang sah, contohnya nama@example.com.",
        "code_sent": "Jika nombor pesanan dan e-mel sepadan dengan rekod kami, kami telah menghantar kod 6 digit ke "
                     "alamat itu. Kod sah selama {minutes} minit. Sila taipkannya di sini.",
        "send_failed": "Maaf, kami tidak dapat menghantar kod sekarang. Sila cuba lagi nanti atau e-mel {support}.",
        "wrong": "Kod itu tidak betul. Tinggal {left} cubaan.",
        "locked": "Terlalu banyak kod salah. Untuk keselamatan anda, sembang ini ditutup. Sila mulakan sembang baharu atau e-mel {support}.",
        "expired": "Kod telah tamat tempoh. Sila tamatkan sembang ini dan mula semula.",
        "verified": "Terima kasih, anda telah disahkan. Ini pesanan anda:",
        "your_order": "Ini pesanan anda:",
        "ask_question": "Anda kini boleh bertanya soalan tentang pesanan ini.",
        "no_ai": "Sembang AI dimatikan. Untuk bantuan lanjut, sila e-mel {support}.",
        "another_btn": "Semak pesanan lain",
        "guest_limit": "Sebagai tetamu anda boleh menyemak satu pesanan bagi setiap sembang. Sila **log masuk** (sebelah kiri) untuk menyemak lebih banyak pesanan.",
        "pick_label": "Pesanan anda",
        "pick_btn": "Tunjukkan pesanan ini",
        "pick_prompt": "Pilih salah satu pesanan anda di bawah.",
        "no_orders": "Belum ada pesanan dalam akaun anda.",
        "withdraw_btn": "Tarik balik persetujuan AI",
        "withdrawn": "Persetujuan anda telah ditarik balik. Tiada lagi data dihantar kepada AI. Pesanan anda masih dipaparkan di atas.",
        "end_btn": "Tamatkan sembang",
        "ended": "Sembang telah tamat. Mesej anda tidak disimpan.",
        "idle": "Sembang tamat selepas 15 minit tanpa aktiviti. Mesej anda tidak disimpan.",
        "ai_error": "Maaf, AI tidak dapat menjawab sekarang. Sila cuba lagi atau e-mel {support}.",
        "ph_order": "Nombor pesanan", "ph_email": "Alamat e-mel", "ph_code": "Kod 6 digit",
        "ph_chat": "Tanya tentang pesanan anda", "ph_pick": "Pilih pesanan di atas",
        "ph_closed": "Sembang ini ditutup. Tekan Tamatkan sembang untuk mula semula.",
        "demo": "Alamat UJIAN (cth. @example.test): kodnya {code}. Alamat e-mel sebenar menerima kod sebenar melalui e-mel.",
        "demo_link": "Alamat UJIAN sahaja: pautan ini akan dihantar melalui e-mel:",
        "mail_subject": "Kod pengesahan Riverside Gadgets anda",
        "mail_body": "Kod pengesahan anda ialah {code}.\nKod sah selama {minutes} minit. Jika anda tidak memintanya, "
                     "abaikan e-mel ini.\n\nRiverside Gadgets",
        "reply_language": "Bahasa Malaysia",
        # account
        "account": "Akaun anda",
        "logged_in_as": "Log masuk sebagai {email}",
        "logout_btn": "Log keluar",
        "logged_out": "Anda telah log keluar. Sembang anda telah dikosongkan.",
        "login_tab": "Log masuk", "signup_tab": "Daftar", "forgot_tab": "Lupa kata laluan",
        "email": "E-mel", "password": "Kata laluan", "password2": "Kata laluan sekali lagi",
        "login_btn": "Log masuk",
        "login_bad": "E-mel atau kata laluan tidak betul.",
        "login_locked": "Terlalu banyak kata laluan salah. Sila tunggu {seconds} saat dan cuba lagi.",
        "login_ok": "Selamat datang! Anda telah log masuk. Pilih salah satu pesanan anda di bawah.",
        "signup_btn": "Buka akaun",
        "pw_short": "Kata laluan mesti sekurang-kurangnya 8 aksara.",
        "pw_weak": "Kata laluan mesti mempunyai huruf dan nombor.",
        "pw_common": "Kata laluan ini terlalu mudah diteka (perkataan biasa seperti 'password', corak mudah, atau "
                     "nama e-mel anda). Sila pilih yang lain.",
        "pw_mismatch": "Kedua-dua kata laluan tidak sama.",
        "signup_code_sent": "Jika e-mel ini boleh digunakan, kami telah menghantar kod 6 digit kepadanya. Taipkannya di bawah untuk selesai.",
        "code_label": "Kod 6 digit",
        "confirm_btn": "Sahkan",
        "cancel_btn": "Batal",
        "signup_done": "Akaun anda sedia dan anda telah log masuk.",
        "signup_wrong": "Kod itu tidak betul. Tinggal {left} cubaan.",
        "signup_failed": "Kod telah tamat tempoh atau terlalu banyak cubaan salah. Sila daftar semula.",
        "forgot_btn": "Hantar pautan tetapan semula",
        "reset_sent": "Jika ada akaun menggunakan e-mel ini, kami telah menghantar pautan tetapan semula. Pautan sah selama "
                      "{minutes} minit. Anda boleh meminta satu tetapan semula setiap {hours} jam.",
        "mail_reset_subject": "Tetapkan semula kata laluan Riverside Gadgets anda",
        "mail_reset_body": "Seseorang telah meminta untuk menetapkan semula kata laluan akaun Riverside Gadgets anda.\n\n"
                           "Buka pautan ini dalam masa {minutes} minit untuk memilih kata laluan baharu:\n{link}\n\n"
                           "Jika bukan anda, abaikan e-mel ini; kata laluan anda kekal sama.\n\nRiverside Gadgets",
        "mail_reset_html": "<p>Seseorang telah meminta untuk menetapkan semula kata laluan akaun Riverside Gadgets anda.</p>"
                           "<p>Lupa kata laluan? {link_tag}Klik di sini untuk menetapkan semula kata laluan.</a></p>"
                           "<p>Pautan ini sah selama {minutes} minit dan boleh digunakan sekali sahaja.</p>"
                           "<p>Jika bukan anda, abaikan e-mel ini; kata laluan anda kekal sama.</p>"
                           "<p>Riverside Gadgets</p>",
        "reset_title": "Pilih kata laluan baharu",
        "new_password": "Kata laluan baharu", "new_password2": "Kata laluan baharu sekali lagi",
        "reset_btn": "Simpan kata laluan baharu",
        "reset_ok": "Kata laluan anda telah ditukar. Anda boleh log masuk sekarang.",
        "reset_invalid": "Pautan ini tidak sah: ia salah, telah digunakan, atau lebih lama daripada {minutes} minit. "
                         "Sila minta pautan baharu.",
        "back_btn": "Kembali ke halaman pesanan",
        # tetamu yang mempunyai akaun (ditanya sekali bagi setiap sembang, hanya selepas kod betul)
        "has_account": "Terima kasih, anda telah disahkan. Anda mempunyai akaun dengan e-mel ini. "
                       "**Log masuk** untuk melihat semua pesanan anda, atau **teruskan sebagai tetamu** untuk "
                       "melihat pesanan ini sahaja.",
        "offer_login_btn": "Log masuk",
        "offer_guest_btn": "Teruskan sebagai tetamu",
        "chose_login": "Log masuk",
        "chose_guest": "Teruskan sebagai tetamu",
        "login_for": "Log masuk sebagai **{email}**",
        "forgot_inline_btn": "Lupa kata laluan?",
        "ph_offer": "Pilih salah satu butang di atas",
        # log masuk, tetapi tiada pesanan dalam akaun: sembang bantuan umum (polisi sahaja, tiada data pesanan)
        "no_orders_ai": "Belum ada pesanan dalam akaun anda. Anda masih boleh bertanya **soalan umum**, "
                        "contohnya tentang penghantaran, pemulangan, bayaran balik atau akaun anda.",
        "ph_general": "Tanya soalan umum (penghantaran, pemulangan, bayaran balik...)",
        # disambungkan kepada ejen staf
        "agent_working": "Menyemak permintaan anda...",
        "agent_emailed": "Ini memerlukan jawapan rasmi, jadi kami telah **menghantar jawapan melalui e-mel** ke "
                         "alamat e-mel pada pesanan anda. Sila semak peti masuk anda.",
        "agent_test_copy": "Alamat UJIAN: dalam demo ini e-mel tidak benar-benar dihantar. Ini kandungannya:",
        "agent_ack": "Terima kasih. Kami telah **menghantar pengesahan penerimaan melalui e-mel**. Pasukan kami akan "
                     "menyemaknya dan menghantar jawapan penuh melalui e-mel.",
        "agent_blocked": "Maaf, kami tidak dapat membaca mesej itu.",
        "agent_pending": "Terima kasih. Permintaan ini perlu disemak oleh ahli pasukan kami. **Kami akan membalas "
                         "melalui e-mel** secepat mungkin.",
        "agent_need_contact": "Ini perlu disemak oleh pasukan kami. Supaya kami tahu ke mana hendak membalas, sila "
                              "tekan **Semak pesanan saya** (nombor pesanan + e-mel pada pesanan) atau log masuk dahulu.",
        "agent_failed": "Maaf, kami tidak dapat menghantar e-mel sekarang. Pasukan kami akan menyemaknya; anda juga "
                        "boleh menulis kepada {support}.",
        # tetamu (belum log masuk) dengan persetujuan AI: semak pesanan, atau tanya soalan sahaja
        "guest_choice": "Apa yang boleh saya bantu hari ini? Anda boleh **menyemak pesanan** (nombor pesanan + e-mel), "
                        "atau **bertanya soalan sahaja** tentang penghantaran, pemulangan, bayaran balik dan lain-lain.",
        "check_order_btn": "Semak pesanan saya",
        "ask_only_btn": "Tanya soalan sahaja",
        "guest_general_hint": "Baik! Tanya saya soalan umum, contohnya tentang penghantaran, pemulangan atau bayaran "
                              "balik. Untuk melihat pesanan, tekan **Semak pesanan saya** di atas.",
        # daftar dengan e-mel yang sudah mempunyai akaun
        "email_exists": "E-mel ini sudah wujud dalam sistem. Sila log masuk.",
        "forgot_question": "Lupa kata laluan?",
        "reset_click_btn": "Klik di sini untuk menetapkan semula kata laluan",
        # padam akaun
        "delete_title": "Padam akaun saya",
        "delete_info": "Ini akan memadam akaun dan kata laluan anda secara kekal. Ia tidak boleh dibatalkan. "
                       "Pesanan anda kekal dengan kedai. Taip kata laluan anda untuk mengesahkan.",
        "delete_tick": "Saya faham akaun saya akan dipadam dan ini tidak boleh dibatalkan.",
        "delete_btn": "Padam akaun saya",
        "delete_need_tick": "Sila tandakan kotak untuk mengesahkan.",
        "delete_bad": "Kata laluan tidak betul. Akaun anda tidak dipadam.",
        "account_deleted": "Akaun anda telah dipadam dan anda telah log keluar.",
    },
}


@st.cache_resource
def setup_database(notice_version: str):
    """Runs once per notice version (a new notice text is saved even while the app keeps running)."""
    db.init_db()
    return True


def new_session(flash: str = ""):
    """Start a fresh chat. Everything from the old chat is forgotten (chat messages are never saved).
    The language and the login stay."""
    for key in list(st.session_state.keys()):
        if key not in ("lang", "user"):
            del st.session_state[key]
    st.session_state.sid = uuid.uuid4().hex
    st.session_state.step = "notice"
    st.session_state.messages = []      # (role, text) - lives only in this browser session
    st.session_state.ai = False
    st.session_state.last_active = time.time()
    st.session_state.flash = flash
    db.purge_expired()


def link_button(label: str, key: str, pull_up: bool = False) -> bool:
    """A button that LOOKS like a blue underlined link (Streamlit has no clickable text link that runs code).
    pull_up=True moves it right under the line above it (eg. "Forgot password?")."""
    css = (f".st-key-{key} button{{padding:0;min-height:0;justify-content:flex-start}}"
           f".st-key-{key} button p{{color:#4ea1ff;text-decoration:underline;text-align:left}}"
           f".st-key-{key} button:hover p{{color:#82bcff}}")
    if pull_up:
        css += f".st-key-{key}{{margin-top:-0.9rem}}"
    st.html(f"<style>{css}</style>")       # style only: takes no space on the page
    return st.button(label, key=key, type="tertiary")


def bot(text: str):
    st.session_state.messages.append(("assistant", text))


def logged_in():
    return st.session_state.get("user")


def send_mail(to: str, subject: str, body: str, event: str, html: str | None = None) -> bool:
    # Test address (eg. mei@example.test) in demo mode: it can never receive e-mail and uses code 000000 anyway,
    # so do not contact Gmail (no 5-10 s wait, no bounce e-mails in our inbox). Real addresses are always sent.
    if db.uses_demo_code(to):
        db.log(st.session_state.sid, f"{event}_skipped_test")
        return True
    try:
        gmail_tool.send_email(to, subject, body, html)
        db.log(st.session_state.sid, event)
        return True
    except gmail_tool.MailError as err:
        db.log(st.session_state.sid, f"{event}_failed", type(err).__name__)
        return False


# ---------------------------------------------------------------- chat steps
def start(with_ai: bool, t: dict):
    sid = st.session_state.sid
    notice_id, _ = db.current_notice(st.session_state.lang)
    db.acknowledge(sid, notice_id)
    db.log(sid, "notice_acknowledged", f"notice {notice_id}")
    if with_ai:
        db.give_consent(sid, notice_id)
        db.log(sid, "consent_given", "ai_chat_cross_border")
    st.session_state.ai = with_ai
    if logged_in():
        db.mark_gave_order_details(sid)
        go_to_my_orders(t)
    elif with_ai:                                # guest with AI: check an order, or just ask a question
        st.session_state.step = "guest_choice"
        bot(t["guest_choice"])
    else:                                        # guest without AI: straight to the order check (as before)
        st.session_state.step = "order_id"
        bot(t["ask_order"])


def guest_check_order(t: dict):
    st.session_state.last_active = time.time()
    st.session_state.messages.append(("user", t["check_order_btn"]))
    st.session_state.step = "order_id"
    bot(t["ask_order"])


def guest_ask_only(t: dict):
    """Guest who only wants to ask questions: no order number, no e-mail. Only the policy goes to the AI."""
    st.session_state.last_active = time.time()
    st.session_state.messages.append(("user", t["ask_only_btn"]))
    st.session_state.order = None
    st.session_state.ai_history = []
    st.session_state.step = "general"
    db.log(st.session_state.sid, "general_chat_started", "guest")
    bot(t["guest_general_hint"])


def go_to_my_orders(t: dict):
    """Logged-in customer: pick one of their orders. With NO orders on the account:
    AI consent given -> general help chat (policy only, no order data); no consent -> e-mail support."""
    st.session_state.order = None
    st.session_state.ai_history = []
    if tools.orders_for_email(logged_in()["email"]):
        st.session_state.step = "pick_order"
        bot(t["pick_prompt"])
    elif st.session_state.ai and db.has_consent(st.session_state.sid):
        st.session_state.step = "general"
        db.log(st.session_state.sid, "general_chat_started")
        bot(t["no_orders_ai"])
    else:
        st.session_state.step = "done"
        bot(t["no_orders"] + "\n\n" + t["no_ai"].format(support=SUPPORT_EMAIL))


def show_order(order: dict, intro: str, t: dict):
    """The customer is allowed to see this order (code verified, or it is on their own account)."""
    sid = st.session_state.sid
    st.session_state.order = order
    st.session_state.ai_history = []
    ai_on = st.session_state.ai and db.has_consent(sid)
    st.session_state.step = "chat" if ai_on else "done"
    bot(f"{intro}\n\n> {tools.describe_order(order)}\n\n"
        + (t["ask_question"] if ai_on else t["no_ai"].format(support=SUPPORT_EMAIL)))


def pick_account_order(order_id: str, t: dict):
    """Logged-in customer chose one of their own orders (checked again here, never trust the page)."""
    order = next((o for o in tools.orders_for_email(logged_in()["email"]) if o["order_id"] == order_id), None)
    if order is None:
        return
    st.session_state.messages.append(("user", order_id))
    db.log(st.session_state.sid, "account_order_viewed", order_id)
    show_order(order, t["your_order"], t)


def another_order(t: dict):
    if logged_in():
        go_to_my_orders(t)
    elif not st.session_state.get("guest_used"):   # guest who only asked questions so far: can still check one
        guest_check_order(t)
    else:
        db.log(st.session_state.sid, "guest_limit_reached")
        bot(t["guest_limit"])


def has_account(email: str) -> bool:
    """A CONFIRMED account uses this e-mail. Only asked after the code was correct, so the person has
    already proven they own the e-mail: telling them about their own account does not leak anything."""
    user = db.get_user_by_email(email)
    return bool(user and user["verified_at"])


def offer_login(order: dict, t: dict):
    """Guest with an account: ask to log in (all orders) or continue as guest (only this order)."""
    st.session_state.login_offered = True             # asked only once per chat
    st.session_state.offer_order = order
    st.session_state.step = "offer_login"
    db.log(st.session_state.sid, "login_offered")
    bot(t["has_account"])


def choose_guest(t: dict):
    """The customer does not want to log in: show the one verified order, like before."""
    st.session_state.last_active = time.time()
    st.session_state.messages.append(("user", t["chose_guest"]))
    db.log(st.session_state.sid, "login_offer_guest")
    show_order(st.session_state.pop("offer_order"), t["your_order"], t)


def choose_login(t: dict):
    st.session_state.last_active = time.time()
    st.session_state.messages.append(("user", t["chose_login"]))
    db.log(st.session_state.sid, "login_offer_login")
    st.session_state.step = "inline_login"


def inline_login(t: dict):
    """Password box inside the chat. The e-mail is the one just verified with the code (not typed again)."""
    email = st.session_state.offer_order["customer_email"]
    st.markdown(t["login_for"].format(email=email))
    with st.form("inline_login_form"):
        password = st.text_input(t["password"], type="password")
        submitted = st.form_submit_button(t["login_btn"], type="primary", width="stretch")
    forgot = link_button(t["forgot_inline_btn"], key="inline_forgot_btn")     # blue link under the Log in button
    st.button(t["offer_guest_btn"], width="stretch", on_click=choose_guest, args=(t,))
    if forgot:
        send_reset_link(email, t)
    if not submitted:
        return
    st.session_state.last_active = time.time()
    result, value = db.authenticate(email, password)
    db.log(st.session_state.sid, f"login_{result}")
    if result == "ok":
        after_login(value, t["login_ok"], t)
        st.rerun()
    elif result == "locked":
        st.error(t["login_locked"].format(seconds=value))
    else:
        st.error(t["login_bad"])


def withdraw(t: dict):
    sid = st.session_state.sid
    db.withdraw_consent(sid)
    db.log(sid, "consent_withdrawn")
    st.session_state.ai = False
    if st.session_state.step in ("chat", "general"):
        st.session_state.step = "done"
    bot(t["withdrawn"])


def ask_agent(question: str, t: dict) -> str:
    """CONNECTED to the staff side: every chat question goes through the SAME LangGraph agent as the staff
    Agent work page (backend/graph.py):
      unimportant question  -> answered right here in the chat (the message is NOT kept)
      important request     -> a support case: e-mailed automatically (auto), acknowledged and followed up by
                               staff (ack), or waiting in the staff Pending approval tab (staff)
    Privacy: the agent's input checks and redaction run first; the model never sees the customer's name, e-mail
    address, phone / IC / card numbers or the real order and tracking numbers."""
    sid = st.session_state.sid
    order = st.session_state.get("order")
    user = logged_in()
    email = user["email"] if user else (order or {}).get("customer_email")   # only a VERIFIED e-mail, or None
    mine = tools.orders_for_email(email) if email else ([order] if order else [])
    app_graph, case_id = get_graph(), support.new_thread_id()
    try:
        with st.spinner(t["agent_working"]):
            for _ in support.start_case(app_graph, case_id, question, email, source="customer_chat",
                                        language=t["reply_language"], orders=mine, order=order):
                pass
        values = support.case_state(app_graph, case_id)
        waiting = support.pending_review(app_graph, case_id) is not None
    except Exception as err:
        db.log(sid, "ai_error", type(err).__name__)
        support.forget_case(app_graph, case_id)
        return t["ai_error"].format(support=SUPPORT_EMAIL)

    decision = values.get("decision")
    if decision == "blocked":                    # empty, too long or nonsense: nothing processed, nothing kept
        support.forget_case(app_graph, case_id)
        return t["agent_blocked"] + " " + "; ".join(values.get("risk_reasons") or [])
    if decision == "chat":                       # unimportant: answer here, keep only a count (not the message)
        cases_db.sync_case(case_id, values, False, source="customer_chat", ticket=CHAT_NOT_KEPT)
        support.forget_case(app_graph, case_id)
        db.log(sid, "agent_chat_answer")
        return values.get("final_reply") or t["ai_error"].format(support=SUPPORT_EMAIL)
    if decision == "need_contact":               # important, but we have no verified e-mail to answer to
        support.forget_case(app_graph, case_id)
        db.log(sid, "agent_need_contact")
        return t["agent_need_contact"]

    # a real support case: keep the message with IC / phone / card numbers and e-mail addresses removed
    status = cases_db.sync_case(case_id, values, waiting, source="customer_chat",
                                ticket=redaction.redact(values.get("ticket", "")))
    db.log(sid, f"agent_case_{status}")
    if status == "pending":
        return t["agent_pending"]
    if status in ("sent", "ack"):
        answer = t["agent_emailed"] if status == "sent" else t["agent_ack"]
        if (values.get("delivery") or "").startswith("Test address"):         # demo: show what the e-mail says
            quoted = "\n".join("> " + line for line in values["final_reply"].splitlines())
            answer += f"\n\n{t['agent_test_copy']}\n\n{quoted}"
        return answer
    return t["agent_failed"].format(support=SUPPORT_EMAIL)


def handle(text: str, t: dict):
    """One message from the customer, depending on which step the chat is in."""
    sid, step = st.session_state.sid, st.session_state.step

    if step == "order_id":
        match = ORDER_PATTERN.match(text)
        if not match:
            bot(t["bad_order"])
            return
        st.session_state.order_id = f"RG-{match.group(1)}"
        st.session_state.step = "email"
        bot(t["ask_email"])

    elif step == "email":
        email = text.strip()
        if not EMAIL_PATTERN.match(email):
            bot(t["bad_email"])
            return
        db.mark_gave_order_details(sid)
        order = tools.find_order(st.session_state.order_id, email)   # number AND e-mail must match
        # Same answer whether it matched or not, so nobody can test which orders / e-mails exist.
        # Real address -> real random code by Gmail. Test address (eg. @example.test) in demo mode -> 000000.
        demo_code = db.uses_demo_code(email)
        st.session_state.demo_code = demo_code
        code = db.create_challenge(sid, order["order_id"] if order else None, email=email)
        if order:
            st.session_state.pending_order = order
            sent = send_mail(order["customer_email"], t["mail_subject"],
                             t["mail_body"].format(code=code, minutes=db.CODE_MINUTES), "code_sent")
            if not sent and not demo_code:            # a real code that never arrived is useless: stop here
                st.session_state.step = "closed"
                bot(t["send_failed"].format(support=SUPPORT_EMAIL))
                return
        else:
            db.log(sid, "no_match")          # no e-mail or order number in the log
        st.session_state.step = "code"
        bot(t["code_sent"].format(minutes=db.CODE_MINUTES))

    elif step == "code":
        result, left = db.check_challenge(sid, text, "order")
        db.log(sid, f"code_{result}")
        if result == "ok":
            st.session_state.guest_used = True        # guest: one order per chat
            order = st.session_state.pop("pending_order")
            if has_account(order["customer_email"]) and not st.session_state.get("login_offered"):
                offer_login(order, t)                 # has an account: ask to log in first (once per chat)
            else:
                show_order(order, t["verified"], t)
        elif result == "wrong":
            bot(t["wrong"].format(left=left))
        else:
            st.session_state.step = "closed"
            st.session_state.pop("pending_order", None)
            bot(t[result].format(support=SUPPORT_EMAIL))

    elif step in ("chat", "general"):        # general = logged in with no orders: policy questions only
        if not db.has_consent(sid):          # consent withdrawn: nothing goes to the AI any more
            st.session_state.step = "done"
            bot(t["no_ai"].format(support=SUPPORT_EMAIL))
            return
        bot(ask_agent(text, t))

    elif step == "done":
        bot(t["no_ai"].format(support=SUPPORT_EMAIL))


# ---------------------------------------------------------------- account (sidebar)
def after_login(user: dict, message: str, t: dict):
    st.session_state.user = user
    if user.get("role") == "emp":         # staff: main.py switches to the staff pages on the next rerun
        db.mark_gave_order_details(st.session_state.sid)
        return
    for key in ("pending_order", "order_id", "signup_user_id", "signup_email"):
        st.session_state.pop(key, None)
    offered = st.session_state.pop("offer_order", None)
    st.session_state.flash = message
    if offered and offered["customer_email"].lower() == user["email"].lower():
        # logged in from the "you have an account" question: show the order just checked first
        show_order(offered, t["your_order"], t)
    elif st.session_state.step != "notice":   # already past the notice: go straight to "my orders"
        # Fresh page: the guest chat may belong to a different e-mail, so it must not stay on screen.
        db.mark_gave_order_details(st.session_state.sid)
        for key in ("order", "ai_history"):
            st.session_state.pop(key, None)
        st.session_state.messages = []
        go_to_my_orders(t)


def login_form(t: dict):
    with st.form("login_form"):
        email = st.text_input(t["email"])
        password = st.text_input(t["password"], type="password")
        if not st.form_submit_button(t["login_btn"], width="stretch"):
            return
    if not EMAIL_PATTERN.match(email.strip()):          # check the format before anything else
        st.error(t["bad_email"])
        return
    result, value = db.authenticate(email, password)
    db.log(st.session_state.sid, f"login_{result}")
    if result == "ok":
        after_login(value, t["login_ok"], t)
        st.rerun()
    elif result == "locked":
        st.error(t["login_locked"].format(seconds=value))
    else:
        st.error(t["login_bad"])


def signup_form(t: dict):
    sid = st.session_state.sid
    if "signup_user_id" in st.session_state:          # step 2: confirm the e-mail with the code
        st.info(t["signup_code_sent"])
        if db.uses_demo_code(st.session_state.get("signup_email")):
            st.caption(t["demo"].format(code=db.DEMO_CODE))
        with st.form("signup_code_form"):
            code = st.text_input(t["code_label"], max_chars=6)
            confirmed = st.form_submit_button(t["confirm_btn"], width="stretch")
        if st.button(t["cancel_btn"]):
            st.session_state.pop("signup_user_id")
            st.rerun()
        if confirmed:
            result, left = db.check_challenge(sid, code, "signup")
            db.log(sid, f"signup_code_{result}")
            if result == "ok":
                user_id = st.session_state.pop("signup_user_id")
                db.confirm_signup(user_id)
                after_login({"id": user_id, "email": st.session_state.pop("signup_email")}, t["signup_done"], t)
                st.rerun()
            elif result == "wrong":
                st.error(t["signup_wrong"].format(left=left))
            else:
                st.session_state.pop("signup_user_id")
                st.error(t["signup_failed"])
        return

    if st.session_state.get("signup_exists_email"):    # the last try used an e-mail that already has an account
        st.warning(t["email_exists"])
        st.caption(t["forgot_question"])
        # looks like a blue link, works like a button (sends the reset e-mail straight away)
        if link_button(t["reset_click_btn"] + ".", key="signup_reset_btn", pull_up=True):
            send_reset_link(st.session_state.pop("signup_exists_email"), t)

    with st.form("signup_form"):                       # step 1: e-mail + password
        email = st.text_input(t["email"])
        password = st.text_input(t["password"], type="password")
        password2 = st.text_input(t["password2"], type="password")
        if not st.form_submit_button(t["signup_btn"], width="stretch"):
            return
    problem = (None if EMAIL_PATTERN.match(email.strip()) else "bad_email") or db.password_problem(password, email) \
        or (None if password == password2 else "pw_mismatch")
    if problem:
        st.error(t[problem])
        return
    # Check the database BEFORE sending any code: an e-mail with a confirmed account cannot sign up again.
    existing = db.get_user_by_email(email)
    if existing and existing["verified_at"]:
        db.log(sid, "signup_email_exists")              # no e-mail in the log
        st.session_state.signup_exists_email = db.normalise_email(email)
        st.rerun()
    st.session_state.pop("signup_exists_email", None)
    user_id = db.start_signup(email, password)         # new, or an old UNconfirmed sign-up started again
    code = db.create_challenge(sid, purpose="signup", user_id=user_id, email=email)
    send_mail(db.normalise_email(email), t["mail_subject"],
              t["mail_body"].format(code=code, minutes=db.CODE_MINUTES), "signup_code_sent")
    db.log(sid, "signup_started")
    st.session_state.signup_user_id = user_id
    st.session_state.signup_email = db.normalise_email(email)
    st.rerun()


def forgot_form(t: dict):
    with st.form("forgot_form"):
        email = st.text_input(t["email"])
        if not st.form_submit_button(t["forgot_btn"], width="stretch"):
            return
    if not EMAIL_PATTERN.match(email.strip()):
        st.error(t["bad_email"])
        return
    send_reset_link(email, t)


def send_reset_link(email: str, t: dict):
    """E-mail a password reset link (30 minutes, one request per 24 hours). Used by Forgot password,
    the chat log-in box and the "e-mail already exists" message on Sign up."""
    status, token = db.request_reset(email)
    db.log(st.session_state.sid, f"reset_{status}")    # sent / no_account / limited
    if token:
        link = f"{app_url()}/?reset={token}"
        # HTML version shows a blue "Click here to reset password." link; plain text keeps the full link as backup
        link_tag = f'<a href="{html.escape(link, quote=True)}" style="color:#1a0dab;text-decoration:underline">'
        send_mail(db.normalise_email(email), t["mail_reset_subject"],
                  t["mail_reset_body"].format(minutes=db.RESET_LINK_MINUTES, link=link), "reset_link_sent",
                  html=t["mail_reset_html"].format(minutes=db.RESET_LINK_MINUTES, link_tag=link_tag))
        if db.uses_demo_code(email):                   # test address only: a real account's link stays in Gmail
            st.caption(t["demo_link"])
            st.code(link, language=None)
    st.success(t["reset_sent"].format(minutes=db.RESET_LINK_MINUTES, hours=db.RESET_EVERY_HOURS))


def delete_account_form(user: dict, t: dict):
    """PDPA: whoever can create an account can also delete it. The password must be typed again."""
    with st.expander(t["delete_title"]):
        st.caption(t["delete_info"])
        with st.form("delete_account_form"):
            password = st.text_input(t["password"], type="password")
            ticked = st.checkbox(t["delete_tick"])
            if not st.form_submit_button(t["delete_btn"], type="primary", width="stretch"):
                return
        if not ticked:
            st.error(t["delete_need_tick"])
            return
        result = db.delete_account(user["id"], password)
        if result == "ok":
            db.log(st.session_state.sid, "account_deleted")      # no e-mail in the log
            del st.session_state["user"]
            new_session(t["account_deleted"])
            st.rerun()
        db.log(st.session_state.sid, "account_delete_" + ("locked" if isinstance(result, tuple) else "bad"))
        if isinstance(result, tuple):
            st.error(t["login_locked"].format(seconds=result[1]))
        else:
            st.error(t["delete_bad"])


def account_sidebar(t: dict):
    with st.sidebar:
        st.header(t["account"])
        user = logged_in()
        if user:
            st.success(t["logged_in_as"].format(email=user["email"]))
            if st.button(t["logout_btn"], width="stretch"):
                db.log(st.session_state.sid, "logout")
                del st.session_state["user"]
                new_session(t["logged_out"])
                st.rerun()
            delete_account_form(user, t)
            return
        login_tab, signup_tab, forgot_tab = st.tabs([t["login_tab"], t["signup_tab"], t["forgot_tab"]])
        with login_tab:
            login_form(t)
        with signup_tab:
            signup_form(t)
        with forgot_tab:
            forgot_form(t)


def reset_page(token: str, t: dict):
    """Opened from the e-mailed link: /?reset=<token>"""
    st.title(t["reset_title"])
    if st.session_state.get("reset_done"):
        st.success(t["reset_ok"])
    else:
        with st.form("reset_form"):
            password = st.text_input(t["new_password"], type="password")
            password2 = st.text_input(t["new_password2"], type="password")
            submitted = st.form_submit_button(t["reset_btn"])
        if submitted:
            problem = db.password_problem(password) or (None if password == password2 else "pw_mismatch")
            if problem:
                st.error(t[problem])
            elif db.reset_password(token, password) == "ok":
                db.log(st.session_state.sid, "reset_done")
                st.session_state.reset_done = True
                st.rerun()
            else:
                db.log(st.session_state.sid, "reset_invalid")
                st.error(t["reset_invalid"].format(minutes=db.RESET_LINK_MINUTES))
    if st.button(t["back_btn"]):
        st.query_params.clear()
        st.session_state.pop("reset_done", None)
        st.rerun()


# ---------------------------------------------------------------- page
setup_database(db.NOTICE_VERSION)
if "sid" not in st.session_state:
    st.session_state.lang = "en"
    new_session()

st.radio("Language / Bahasa", ["en", "bm"], key="lang", horizontal=True,
         format_func=lambda code: "English" if code == "en" else "Bahasa Malaysia")
t = T[st.session_state.lang]

if st.query_params.get("reset"):                 # password reset link
    reset_page(st.query_params["reset"], t)
    st.stop()

# 15 minutes without activity ends the chat (the messages are gone)
if st.session_state.step != "notice" and time.time() - st.session_state.last_active > IDLE_MINUTES * 60:
    db.log(st.session_state.sid, "chat_ended", "idle")
    new_session(t["idle"])

account_sidebar(t)

st.title(t["title"])
if st.session_state.flash:
    st.info(st.session_state.flash)

step = st.session_state.step
if step == "notice":
    notice_id, notice_text = db.current_notice(st.session_state.lang)
    if not logged_in():
        st.caption(t["guest_hint"])
    st.subheader(t["notice"])
    with st.container(height=320, border=True):
        st.markdown(notice_text)
    agreed = st.checkbox(t["consent_box"].format(provider=db.AI_PROVIDER), key="agree")
    c1, c2 = st.columns(2)
    c1.button(t["agree_btn"], disabled=not agreed, width="stretch", on_click=start, args=(True, t))
    c2.button(t["no_ai_btn"], width="stretch", on_click=start, args=(False, t))
else:
    b1, b2, b3 = st.columns(3)
    if b1.button(t["end_btn"], width="stretch"):
        db.log(st.session_state.sid, "chat_ended", "user")
        new_session(t["ended"])
        st.rerun()
    if step in ("chat", "done"):
        b2.button(t["another_btn"], width="stretch", on_click=another_order, args=(t,))
    elif step == "general" and not logged_in():   # guest asking questions can still check one order
        b2.button(t["check_order_btn"], width="stretch", on_click=guest_check_order, args=(t,))
    if st.session_state.ai and db.has_consent(st.session_state.sid):
        b3.button(t["withdraw_btn"], width="stretch", on_click=withdraw, args=(t,))
    with st.expander(t["notice"]):
        st.markdown(db.current_notice(st.session_state.lang)[1])

for role, text in st.session_state.messages:
    with st.chat_message(role):
        st.markdown(text)

if step == "pick_order" and logged_in():
    my_orders = tools.orders_for_email(logged_in()["email"])
    if my_orders:                                  # no orders: the chat already says so
        labels = {o["order_id"]: f"{o['order_id']} - {o['item']} ({o['status']})" for o in my_orders}
        chosen = st.selectbox(t["pick_label"], list(labels), format_func=labels.get)
        st.button(t["pick_btn"], type="primary", on_click=pick_account_order, args=(chosen, t))

if step == "guest_choice":
    g1, g2 = st.columns(2)
    g1.button(t["check_order_btn"], type="primary", width="stretch", on_click=guest_check_order, args=(t,))
    g2.button(t["ask_only_btn"], width="stretch", on_click=guest_ask_only, args=(t,))

if step == "offer_login":
    o1, o2 = st.columns(2)
    o1.button(t["offer_login_btn"], type="primary", width="stretch", on_click=choose_login, args=(t,))
    o2.button(t["offer_guest_btn"], width="stretch", on_click=choose_guest, args=(t,))

if step == "inline_login":
    inline_login(t)

if step == "code" and st.session_state.get("demo_code"):     # only for a test address, never a real one
    st.caption(t["demo"].format(code=db.DEMO_CODE))

placeholder = {"notice": t["choose_first"], "order_id": t["ph_order"], "email": t["ph_email"],
               "code": t["ph_code"], "chat": t["ph_chat"], "done": t["ph_chat"], "pick_order": t["ph_pick"],
               "closed": t["ph_closed"], "offer_login": t["ph_offer"], "inline_login": t["ph_offer"],
               "general": t["ph_general"], "guest_choice": t["ph_offer"]}[step]
typed = st.chat_input(placeholder, disabled=step in ("notice", "closed", "pick_order", "offer_login", "inline_login",
                                                     "guest_choice"))
if typed:
    st.session_state.last_active = time.time()
    st.session_state.flash = ""
    # the code is a secret: show dots instead of the digits in the chat
    st.session_state.messages.append(("user", "••••••" if step == "code" else typed))
    handle(typed, t)
    st.rerun()
