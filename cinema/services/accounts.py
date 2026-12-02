import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from fastapi import HTTPException
from pwdlib import PasswordHash
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cinema.models.accounts import EmailToken, LoginSession, OutboundEmail, User
from cinema.models.base import utcnow

PASSWORD_HASH = PasswordHash.recommended()
DUMMY_PASSWORD_HASH = PASSWORD_HASH.hash(secrets.token_urlsafe(24))
ISSUER = "online-cinema"
ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=7)
EMAIL_TOKEN_TTL = {"activate": timedelta(hours=24), "reset-password": timedelta(hours=1)}


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def unauthorized() -> HTTPException:
    return HTTPException(401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"})


def check_password(password: str) -> None:
    if (
        not 12 <= len(password) <= 128 or not any(char.islower() for char in password)
        or not any(char.isupper() for char in password) or not any(char.isdigit() for char in password)
        or not any(not char.isalnum() and not char.isspace() for char in password)
    ):
        raise HTTPException(422, "Use 12 to 128 characters with uppercase, lowercase, a digit, and a symbol")


def jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "")
    if len(secret.encode()) < 32:
        raise HTTPException(503, "Authentication is not configured")
    return secret


def encode_token(user_id: int, session_id: str, kind: str, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    return jwt.encode({
        "sub": str(user_id), "sid": session_id, "jti": str(uuid4()),
        "kind": kind, "iat": now, "exp": now + ttl, "iss": ISSUER,
    }, jwt_secret(), algorithm="HS256")


def resolve_session(db: Session, token: str, kind: str) -> tuple[User, LoginSession]:
    if len(token) > 4096:
        raise unauthorized()
    try:
        claims = jwt.decode(token, jwt_secret(), algorithms=["HS256"], issuer=ISSUER, options={
            "require": ["sub", "sid", "jti", "kind", "iat", "exp", "iss"],
        })
        if claims["kind"] != kind:
            raise unauthorized()
        user_id, session_id = int(claims["sub"]), str(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise unauthorized() from exc
    session = db.get(LoginSession, session_id)
    if session is None or session.user_id != user_id or session.expires_at <= utcnow():
        raise unauthorized()
    user = db.get(User, user_id)
    if user is None or not user.active:
        raise unauthorized()
    if kind == "refresh" and not secrets.compare_digest(session.refresh_digest, digest(token)):
        raise unauthorized()
    return user, session


def issue_login(db: Session, user: User) -> tuple[str, str]:
    session_id = str(uuid4())
    refresh = encode_token(user.id, session_id, "refresh", REFRESH_TTL)
    access = encode_token(user.id, session_id, "access", ACCESS_TTL)
    db.add(LoginSession(
        id=session_id, user_id=user.id, refresh_digest=digest(refresh),
        expires_at=utcnow() + REFRESH_TTL,
    ))
    return access, refresh


def find_user(db: Session, email: str, *, lock: bool = False) -> User | None:
    query = select(User).where(User.email == email.strip().casefold())
    return db.scalar(query.with_for_update() if lock else query)


def queue_email(
    db: Session, recipient: str, subject: str, body: str, expires_at: datetime | None = None,
) -> None:
    db.add(OutboundEmail(recipient=recipient, subject=subject, body=body, expires_at=expires_at))


def issue_email_token(db: Session, user: User, purpose: str) -> None:
    current = db.get(EmailToken, (user.id, purpose))
    now = utcnow()
    if purpose == "activate" and current and current.expires_at > now:
        return
    raw = secrets.token_urlsafe(32)
    expires_at = now + EMAIL_TOKEN_TTL[purpose]
    if current:
        current.digest = digest(raw)
        current.expires_at = expires_at
    else:
        db.add(EmailToken(user_id=user.id, purpose=purpose, digest=digest(raw), expires_at=expires_at))
    base = os.getenv("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")
    queue_email(
        db, user.email, "Activate your account" if purpose == "activate" else "Reset your password",
        f"Continue using this one-time link:\n\n{base}/accounts/email/{purpose}#token={raw}\n", expires_at,
    )


def consume_email_token(db: Session, raw: str, purpose: str) -> User:
    key = digest(raw)
    candidate = db.scalar(select(EmailToken.user_id).where(
        EmailToken.digest == key, EmailToken.purpose == purpose,
    ))
    if candidate is None:
        raise HTTPException(400, "Invalid or expired email token")
    user = db.scalar(select(User).where(User.id == candidate).with_for_update())
    consumed = db.scalar(delete(EmailToken).where(
        EmailToken.digest == key, EmailToken.purpose == purpose, EmailToken.expires_at > utcnow(),
    ).returning(EmailToken.user_id))
    if consumed is None or user is None:
        raise HTTPException(400, "Invalid or expired email token")
    return user


def revoke_user_sessions(db: Session, user_id: int) -> None:
    db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
