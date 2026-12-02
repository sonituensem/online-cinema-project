from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from cinema.database import Database
from cinema.models.accounts import LoginSession, Role, User
from cinema.routes.catalog import PositiveID
from cinema.schemas.accounts import (
    AccessToken,
    ChangePassword,
    ChangeRole,
    Credentials,
    EmailRequest,
    ResetPassword,
    TokenPair,
    TokenRequest,
    UserDetails,
)
from cinema.services.accounts import (
    ACCESS_TTL,
    DUMMY_PASSWORD_HASH,
    PASSWORD_HASH,
    check_password,
    consume_email_token,
    encode_token,
    find_user,
    issue_email_token,
    issue_login,
    resolve_session,
    revoke_user_sessions,
    unauthorized,
)

router = APIRouter(prefix="/accounts", tags=["Accounts"])
bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def current_session(db: Database, credentials: Bearer) -> tuple[User, LoginSession]:
    if credentials is None:
        raise unauthorized()
    return resolve_session(db, credentials.credentials, "access")


def current_user(auth: Annotated[tuple[User, LoginSession], Depends(current_session)]) -> User:
    return auth[0]


CurrentUser = Annotated[User, Depends(current_user)]


def moderator(user: CurrentUser) -> User:
    if user.role not in (Role.MODERATOR, Role.ADMIN):
        raise HTTPException(403, "Moderator access required")
    return user


def administrator(user: CurrentUser) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(403, "Administrator access required")
    return user


Moderator = Annotated[User, Depends(moderator)]
Administrator = Annotated[User, Depends(administrator)]


@router.post("/register", status_code=201)
def register(body: Credentials, db: Database) -> UserDetails:
    """Create an inactive account and queue a 24-hour activation email."""
    password = body.password.get_secret_value()
    check_password(password)
    user = User(email=body.email.casefold(), password_hash=PASSWORD_HASH.hash(password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "Email already registered") from exc
    issue_email_token(db, user, "activate")
    db.commit()
    return UserDetails.model_validate(user, from_attributes=True)


@router.post("/activate", status_code=204)
def activate(body: TokenRequest, db: Database):
    """Activate an account using its single-use email token."""
    user = consume_email_token(db, body.token.get_secret_value(), "activate")
    user.active = True
    db.commit()
    return Response(status_code=204)


@router.post("/resend-activation", status_code=202)
def resend_activation(body: EmailRequest, db: Database):
    """Queue a new activation email if the previous token has expired."""
    user = find_user(db, body.email, lock=True)
    if user and not user.active:
        issue_email_token(db, user, "activate")
        db.commit()
    return Response(status_code=202)


@router.post("/login")
def login(body: Credentials, db: Database) -> TokenPair:
    """Exchange an active account's email and password for a JWT pair."""
    user = find_user(db, body.email, lock=True)
    password = body.password.get_secret_value()
    if len(password) > 128:
        raise unauthorized()
    verified = PASSWORD_HASH.verify(password, user.password_hash if user else DUMMY_PASSWORD_HASH)
    if not (verified and user and user.active):
        raise unauthorized()
    access, refresh = issue_login(db, user)
    db.commit()
    return TokenPair(access_token=access, refresh_token=refresh)


@router.post("/refresh")
def refresh_access(body: TokenRequest, db: Database) -> AccessToken:
    """Issue a new 15-minute access JWT using a valid refresh JWT."""
    user, session = resolve_session(db, body.token.get_secret_value(), "refresh")
    return AccessToken(access_token=encode_token(user.id, session.id, "access", ACCESS_TTL))


@router.post("/logout", status_code=204)
def logout(auth: Annotated[tuple[User, LoginSession], Depends(current_session)], db: Database):
    """Revoke the current session and both of its JWTs."""
    db.delete(auth[1])
    db.commit()
    return Response(status_code=204)


@router.get("/me")
def me(user: CurrentUser) -> UserDetails:
    """Return the authenticated account and its current role."""
    return UserDetails.model_validate(user, from_attributes=True)


@router.post("/password", status_code=204)
def change_password(body: ChangePassword, user: CurrentUser, db: Database):
    """Change the password after verifying the old one, then revoke all sessions."""
    locked = db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(
        populate_existing=True,
    ))
    old_password = body.old_password.get_secret_value()
    if len(old_password) > 128 or not PASSWORD_HASH.verify(old_password, locked.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    password = body.new_password.get_secret_value()
    check_password(password)
    locked.password_hash = PASSWORD_HASH.hash(password)
    revoke_user_sessions(db, locked.id)
    db.commit()
    return Response(status_code=204)


@router.post("/forgot-password", status_code=202)
def forgot_password(body: EmailRequest, db: Database):
    """Queue a one-hour reset token if the email belongs to an active account."""
    user = find_user(db, body.email, lock=True)
    if user and user.active:
        issue_email_token(db, user, "reset-password")
        db.commit()
    return Response(status_code=202)


@router.post("/reset-password", status_code=204)
def reset_password(body: ResetPassword, db: Database):
    """Set a new password using a single-use token and revoke all sessions."""
    password = body.new_password.get_secret_value()
    check_password(password)
    user = consume_email_token(db, body.token.get_secret_value(), "reset-password")
    user.password_hash = PASSWORD_HASH.hash(password)
    revoke_user_sessions(db, user.id)
    db.commit()
    return Response(status_code=204)


@router.patch("/users/{user_id}/role")
def change_role(user_id: PositiveID, body: ChangeRole, admin: Administrator, db: Database) -> UserDetails:
    """Change another account's role as an administrator."""
    if admin.id == user_id:
        raise HTTPException(409, "You cannot change your own role")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    user.role = body.role
    db.commit()
    return UserDetails.model_validate(user, from_attributes=True)


@router.post("/users/{user_id}/activate", status_code=204)
def admin_activate(user_id: PositiveID, admin: Administrator, db: Database):
    """Activate an account manually as an administrator."""
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(404, "User not found")
    user.active = True
    db.commit()
    return Response(status_code=204)
