import smtplib

from flask import current_app, url_for

from app.mailer import email_delivery_configured, send_email
from app.models import User

NOTIFICATION_EVENTS = {
    "new_case": "New support request submitted",
    "assignment": "Case assignment updated",
    "status": "Case status updated",
    "message": "New case message",
    "admin_review_requested": "Administrator review requested",
    "admin_review_resolved": "Administrator review completed",
    "admin_work_requested": "Additional staff work requested",
}


def active_administrators():
    return User.query.filter_by(
        role="administrator",
        is_active=True,
        is_approved=True,
    ).all()


def send_case_notification(event, case_id, recipients):
    if event not in NOTIFICATION_EVENTS:
        raise ValueError(f"Unsupported case notification event: {event}")
    if not email_delivery_configured():
        current_app.logger.warning(
            "Case notification email was not sent because email delivery is not configured."
        )
        return False

    base_url = current_app.config["PASSWORD_RESET_BASE_URL"].rstrip("/")
    case_url = f"{base_url}{url_for('cases.view_case', case_id=case_id)}"
    subject = f"UniCare: {NOTIFICATION_EVENTS[event]} (case #{case_id})"
    body = (
        f"{NOTIFICATION_EVENTS[event]} for case #{case_id}.\n\n"
        f"Open the case in UniCare: {case_url}\n\n"
        "This email does not include case details."
    )
    unique_recipients = {}
    for recipient in recipients:
        unique_recipients[recipient.id] = recipient

    delivery_succeeded = True
    for recipient in unique_recipients.values():
        if not recipient.email:
            current_app.logger.error(
                "Case notification could not be sent: user %s has no email address.",
                recipient.id,
            )
            delivery_succeeded = False
            continue
        try:
            send_email(recipient.email, subject, body)
        except (OSError, RuntimeError, smtplib.SMTPException) as error:
            current_app.logger.error(
                "Case notification delivery failed for user %s (%s).",
                recipient.id,
                type(error).__name__,
            )
            delivery_succeeded = False
    return delivery_succeeded
