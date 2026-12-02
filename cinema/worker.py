import os
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from functools import lru_cache

from celery import Celery
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cinema.database import database_url, make_engine
from cinema.models.accounts import EmailToken, LoginSession, OutboundEmail
from cinema.models.base import utcnow

celery = Celery("online_cinema", broker=os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0"))
celery.conf.update(
    timezone="UTC",
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "delete-expired-tokens": {"task": "cinema.cleanup_tokens", "schedule": 3600.0},
        "deliver-email-outbox": {"task": "cinema.deliver_email", "schedule": 15.0},
    },
)


@lru_cache(maxsize=4)
def worker_engine(url: str):
    return make_engine(url)


def send_email(recipient: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM", "cinema@example.com")
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(
        os.getenv("SMTP_HOST", "localhost"), int(os.getenv("SMTP_PORT", "1025")), timeout=5,
    ) as smtp:
        if os.getenv("SMTP_STARTTLS") == "1":
            smtp.starttls()
        if username := os.getenv("SMTP_USERNAME"):
            smtp.login(username, os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)


@celery.task(name="cinema.cleanup_tokens")
def cleanup_tokens() -> int:
    now = utcnow()
    with Session(worker_engine(database_url())) as db, db.begin():
        email = db.execute(delete(EmailToken).where(EmailToken.expires_at <= now))
        logins = db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
        db.execute(delete(OutboundEmail).where(OutboundEmail.expires_at <= now))
        return email.rowcount + logins.rowcount


@celery.task(name="cinema.deliver_email")
def deliver_email() -> int:
    delivered = 0
    for _ in range(25):
        with Session(worker_engine(database_url())) as db, db.begin():
            now = utcnow()
            message = db.scalar(select(OutboundEmail).where(
                OutboundEmail.next_attempt_at <= now,
                (OutboundEmail.expires_at.is_(None) | (OutboundEmail.expires_at > now)),
            ).order_by(OutboundEmail.id).limit(1).with_for_update(skip_locked=True))
            if message is None:
                break
            try:
                send_email(message.recipient, message.subject, message.body)
            except (OSError, smtplib.SMTPException):
                message.attempts += 1
                message.next_attempt_at = now + timedelta(seconds=min(3600, 30 * 2 ** min(7, message.attempts)))
            else:
                db.delete(message)
                delivered += 1
    return delivered
