"""Send emails and keep a copy of each one in the outbox.

Two ways to send, chosen automatically from the settings in .env (or the host's environment variables):
  1. Brevo (HTTP API)  - works on hosts that block email ports, such as Render's free plan
  2. Gmail (SMTP)      - simple option when running on your own computer
"""

import json
import os
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage

BANK_NAME = "Trustwide Bank"


def brevo_configured():
    return bool(os.environ.get("BREVO_API_KEY") and os.environ.get("MAIL_FROM"))


def gmail_configured():
    return bool(os.environ.get("MAIL_USERNAME") and os.environ.get("MAIL_PASSWORD"))


def email_configured():
    return brevo_configured() or gmail_configured()


def _send_with_brevo(to_address, subject, body):
    """Send one plain-text email through Brevo's web API. Raises an error if it fails."""
    payload = {
        "sender": {"name": BANK_NAME, "email": os.environ["MAIL_FROM"]},
        "to": [{"email": to_address}],
        "subject": subject,
        "textContent": body,
    }
    request = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"api-key": os.environ["BREVO_API_KEY"], "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            response.read()
    except urllib.error.HTTPError as error:
        # Brevo explains the problem in its JSON reply (e.g. sender email not verified)
        detail = json.loads(error.read() or b"{}").get("message", str(error))
        raise RuntimeError(detail) from None


def _send_with_gmail(to_address, subject, body):
    """Send one plain-text email through Gmail's SMTP server. Raises an error if it fails."""
    msg = EmailMessage()
    msg["From"] = f"{BANK_NAME} <{os.environ['MAIL_USERNAME']}>"
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
        server.starttls()  # encrypt the connection before logging in
        server.login(os.environ["MAIL_USERNAME"], os.environ["MAIL_PASSWORD"])
        server.send_message(msg)


def notify(db, user_id, channel, to, subject, body):
    """Try to send an email, then save it to the outbox with the result.

    Sending problems never stop the app: they are recorded as the message status.
    """
    if not to:
        status = "skipped: no address"
    elif not email_configured():
        status = "not sent: email not set up"
    else:
        try:
            if brevo_configured():
                _send_with_brevo(to, subject, body)
            else:
                _send_with_gmail(to, subject, body)
            status = "sent"
        except Exception as error:  # network, login or provider errors
            status = f"failed: {error}"[:200]

    db.execute(
        "INSERT INTO messages (user_id, channel, recipient, subject, body, status) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, "email", to, subject, body, status),
    )
    db.commit()
    print(f"[EMAIL] to {to}: {status}")
    return status
