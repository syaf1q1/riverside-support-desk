
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

ONE_ADDRESS = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}")


class MailError(Exception):
    """The e-mail was not sent. The message says why."""


def setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def check_address(address: str) -> str:
    """Exactly one address: a list or a hidden second line must not slip through."""
    address = (address or "").strip()
    if not ONE_ADDRESS.fullmatch(address):
        raise MailError(f"'{address}' is not a single e-mail address.")
    return address


def build_message(sender: str, recipient: str, subject: str, body: str, html: str | None = None) -> EmailMessage:
    """Plain text always; with `html`, also an HTML version (eg. a blue "Click here" link).
    E-mail apps show the HTML version and fall back to the plain text if they cannot."""
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = " ".join(subject.split())
    message.set_content(body)
    if html:
        message.add_alternative(html, subtype="html")
    return message


def send_email(to: str, subject: str, body: str, html: str | None = None) -> str:
    """Send one e-mail. Returns a sentence saying what really happened."""
    recipient = check_address(to)
    user, password = setting("GMAIL_ADDRESS"), setting("GMAIL_APP_PASSWORD").replace(" ", "")
    if not user or not password:
        raise MailError("Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env.")

    message = build_message(user, recipient, subject, body, html)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as server:
            server.login(user, password)
            server.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise MailError("Gmail refused the sign-in. Use an app password, not your normal password.") from None
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(f"Gmail did not accept the e-mail ({type(error).__name__}).") from None
    return f"Gmail accepted the e-mail for {recipient}."
