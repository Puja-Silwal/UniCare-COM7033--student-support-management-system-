import smtplib
import ssl
from email.message import EmailMessage

from flask import current_app


def email_delivery_configured():
    return bool(
        current_app.config.get("MAIL_SERVER")
        and current_app.config.get("MAIL_DEFAULT_SENDER")
        and (
            bool(current_app.config.get("MAIL_USERNAME"))
            == bool(current_app.config.get("MAIL_PASSWORD"))
        )
    )


def send_email(recipient, subject, body):
    mail_server = current_app.config.get("MAIL_SERVER")
    mail_sender = current_app.config.get("MAIL_DEFAULT_SENDER")
    mail_username = current_app.config.get("MAIL_USERNAME")
    mail_password = current_app.config.get("MAIL_PASSWORD")
    if not mail_server or not mail_sender:
        raise RuntimeError("Email delivery is not configured.")
    if bool(mail_username) != bool(mail_password):
        raise RuntimeError("Configure both MAIL_USERNAME and MAIL_PASSWORD.")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = mail_sender
    message["To"] = recipient
    message.set_content(body)

    with smtplib.SMTP(
        mail_server,
        current_app.config["MAIL_PORT"],
        timeout=10,
    ) as smtp:
        if current_app.config.get("MAIL_USE_TLS"):
            smtp.starttls(context=ssl.create_default_context())
        if mail_username:
            smtp.login(mail_username, mail_password)
        smtp.send_message(message)
