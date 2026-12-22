"""Email, sent as SENDER through the mail server of SENDER's own domain.
Try it with POST /email_send."""

import secrets
import smtplib
import ssl
from email.message import EmailMessage

from .config import Settings

# Where onepieceauto.com.au keeps its mailboxes (the domain's MX record). Not Gmail:
SMTP_HOST = "mail.onepieceauto.com.au"
SMTP_PORT = 465
SENDER = "arshia.a@onepieceauto.com.au"

def get_random_code() -> str:
    """A 6-digit login code. From secrets, not random: a code that can be predicted is a way in."""
    return f"{secrets.randbelow(10**6):06d}"


def mail_login(settings: Settings, to: str, subject: str, text: str, html: str | None = None) -> None:
    """text is the plain version; html, when given, is the one most mail apps show.
    Blocks until the mail server has taken the mail, so a route must call it with asyncio.to_thread."""
    if not settings.smtp_password:
        raise RuntimeError("Email is not set up: put SENDER's mailbox password in server/.env as SMTP_PASSWORD")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SENDER
    msg["To"] = to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")

    # smtplib checks no certificate unless given a context, and the password travels over this.
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30, context=ssl.create_default_context()) as smtp:
        smtp.login(SENDER, settings.smtp_password)
        smtp.send_message(msg)


def mail_send(receiver: str, subject: str, code: str) -> None:
    mail_login(
        Settings(),
        receiver,
        subject,
        f"Your verification code is {code}",
        f"<p>Your code is <b>{code}</b></p>",
    )
    print("Sent.")