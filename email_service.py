
import os
import smtplib
import ssl
from email.message import EmailMessage


def send_teacher_invitation(recipient_email, teacher_name, setup_url):
    """Send a teacher password setup invitation using Gmail SMTP."""

    sender_email = os.environ.get("PLICKERS_EMAIL_ADDRESS", "").strip()
    app_password = os.environ.get(
        "PLICKERS_EMAIL_APP_PASSWORD", ""
    ).replace(" ", "").strip()

    if not sender_email or not app_password:
        raise RuntimeError(
            "Gmail configuration is missing. "
            "Check PLICKERS_EMAIL_ADDRESS and "
            "PLICKERS_EMAIL_APP_PASSWORD."
        )

    message = EmailMessage()
    message["Subject"] = "PLICKERS 2.0 - Set Up Your Teacher Account"
    message["From"] = sender_email
    message["To"] = recipient_email

    message.set_content(f"""
Hello {teacher_name},

Your teacher account for PLICKERS 2.0 has been created.

Please click the link below to set your own password:

{setup_url}

This is a one-time link and will expire after 24 hours.

If you were not expecting this invitation, please ignore this email.

Regards,
PLICKERS 2.0 Administration
""")

    context = ssl.create_default_context()

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.ehlo()
        server.starttls(context=context)
        server.ehlo()
        server.login(sender_email, app_password)
        server.send_message(message)

    return True
