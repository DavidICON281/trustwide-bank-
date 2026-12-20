"""Send emails (Gmail SMTP) and text messages (Twilio), and keep a copy of each in the outbox."""

import base64
import json
import os
import smtplib
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage


def email_configured():
    return bool(os.environ.get("MAIL_USERNAME") and os.environ.get("MAIL_PASSWORD"))


def sms_configured():
    return all(os.environ.get(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"))


def _send_email(to_address, subject, body):
    """Send one plain-text email through Gmail. Raises an error if it fails."""
    msg = EmailMessage()
    msg["From"] = f"Trustwide Bank <{os.environ['MAIL_USERNAME']}>"
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
        server.starttls()  # encrypt the connection before logging in
        server.login(os.environ["MAIL_USERNAME"], os.environ["MAIL_PASSWORD"])
        server.send_message(msg)


def _send_sms(to_number, body):
    """Send one text message through the Twilio REST API. Raises an error if it fails."""
    sid = os.environ["TWILIO_ACCOUNT_SID"]
    token = os.environ["TWILIO_AUTH_TOKEN"]
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    data = urllib.parse.urlencode({"To": to_number, "From": os.environ["TWILIO_FROM"], "Body": body}).encode()

    request = urllib.request.Request(url, data=data, method="POST")
    login = base64.b64encode(f"{sid}:{token}".encode()).decode()
    request.add_header("Authorization", f"Basic {login}")

    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            response.read()
    except urllib.error.HTTPError as error:
        # Twilio explains the problem in its JSON reply (e.g. unverified number on a trial account)
        detail = json.loads(error.read() or b"{}").get("message", str(error))
        raise RuntimeError(detail) from None


def notify(db, user_id, channel, to, subject, body):
    """Try to send an email or SMS, then save it to the outbox with the result.

    Sending problems never stop the app: they are recorded as the message status.
    """
    if not to:
        status = "skipped: no address"
    elif channel == "email" and not email_configured():
        status = "not sent: email not set up in .env"
    elif channel == "sms" and not sms_configured():
        status = "not sent: SMS not set up in .env"
    else:
        try:
            if channel == "email":
                _send_email(to, subject, body)
            else:
                _send_sms(to, body)
            status = "sent"
        except Exception as error:  # network, login or provider errors
            status = f"failed: {error}"[:200]

    db.execute(
        "INSERT INTO messages (user_id, channel, recipient, subject, body, status) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, channel, to, subject, body, status),
    )
    db.commit()
    print(f"[{channel.upper()}] to {to}: {status}")
    return status
