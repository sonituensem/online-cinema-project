from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from cinema.database import Database
from cinema.models.profiles import UserProfile
from cinema.routes.accounts import CurrentUser
from cinema.schemas.profiles import ProfileDetails, ProfileInput
from cinema.services.commerce import lock_account
from cinema.services.storage import (
    FORMATS,
    MAX_AVATAR_BYTES,
    avatar_type,
    discard_avatar,
    read_avatar,
    store_avatar,
)

router = APIRouter(prefix="/accounts/me", tags=["Profiles"])


def profile_details(profile: UserProfile | None) -> ProfileDetails:
    if profile is None:
        return ProfileDetails()
    values = {name: getattr(profile, name) for name in ProfileInput.model_fields}
    return ProfileDetails(**values, avatar_url="/accounts/me/avatar" if profile.avatar_key else None)


def locked_profile(db: Database, user_id: int) -> UserProfile:
    lock_account(db, user_id)
    profile = db.get(UserProfile, user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id)
        db.add(profile)
    return profile


@router.get("/profile")
def get_profile(user: CurrentUser, db: Database) -> ProfileDetails:
    """Read your profile and check whether an avatar is available."""
    return profile_details(db.get(UserProfile, user.id))


@router.put("/profile")
def put_profile(body: ProfileInput, user: CurrentUser, db: Database) -> ProfileDetails:
    """Replace your profile details. Omitted optional fields are cleared."""
    profile = locked_profile(db, user.id)
    for field, value in body.model_dump().items():
        setattr(profile, field, value)
    db.commit()
    return profile_details(profile)


async def avatar_upload(request: Request, user: CurrentUser) -> tuple[str, bytes]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type not in FORMATS:
        raise HTTPException(415, "Upload a JPEG, PNG, or WebP image")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_AVATAR_BYTES:
            raise HTTPException(413, "Avatar must be 2 MiB or smaller")
        data.extend(chunk)
    image = bytes(data)
    if avatar_type(image) != content_type:
        raise HTTPException(415, "Image data does not match Content-Type")
    return content_type, image


@router.put("/avatar", openapi_extra={
    "requestBody": {"required": True, "content": {
        kind: {"schema": {"type": "string", "format": "binary"}} for kind in FORMATS
    }},
})
def put_avatar(upload: Annotated[tuple[str, bytes], Depends(avatar_upload)], user: CurrentUser, db: Database) -> ProfileDetails:
    """Upload up to 2 MiB of raw JPEG, PNG, or WebP data as your avatar."""
    profile = locked_profile(db, user.id)
    previous = profile.avatar_key
    key = store_avatar(user.id, *upload)
    profile.avatar_key = key
    try:
        db.commit()
    except Exception:
        discard_avatar(key)
        raise
    if previous:
        discard_avatar(previous)
    return profile_details(profile)


@router.get("/avatar", responses={
    200: {"content": {kind: {"schema": {"type": "string", "format": "binary"}} for kind in FORMATS}},
})
def get_avatar(user: CurrentUser, db: Database) -> Response:
    """Download your avatar. The object is private in MinIO."""
    profile = db.get(UserProfile, user.id)
    if not profile or not profile.avatar_key:
        raise HTTPException(404, "Avatar not found")
    media_type, data = read_avatar(profile.avatar_key)
    if len(data) > MAX_AVATAR_BYTES or media_type not in FORMATS:
        raise HTTPException(502, "Stored avatar is invalid")
    return Response(data, media_type=media_type, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.delete("/avatar", status_code=204)
def delete_avatar(user: CurrentUser, db: Database):
    """Delete your avatar."""
    lock_account(db, user.id)
    profile = db.get(UserProfile, user.id)
    if profile and profile.avatar_key:
        key = profile.avatar_key
        profile.avatar_key = None
        db.commit()
        discard_avatar(key)
    return Response(status_code=204)
