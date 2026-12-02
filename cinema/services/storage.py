import logging
import os
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException
from minio import Minio
from minio.error import MinioException, S3Error
from urllib3.exceptions import HTTPError

logger = logging.getLogger(__name__)
MAX_AVATAR_BYTES = 2 * 1024 * 1024
FORMATS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def minio_client() -> tuple[Minio, str]:
    endpoint = os.getenv("MINIO_ENDPOINT")
    key = os.getenv("MINIO_ACCESS_KEY")
    secret = os.getenv("MINIO_SECRET_KEY")
    if not endpoint or not key or not secret:
        raise HTTPException(503, "Avatar storage is not configured")
    return Minio(endpoint, key, secret, secure=os.getenv("MINIO_SECURE", "0") == "1"), os.getenv(
        "MINIO_AVATAR_BUCKET", "cinema-avatars",
    )


def avatar_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def store_avatar(user_id: int, content_type: str, data: bytes) -> str:
    client, bucket = minio_client()
    key = f"{user_id}/{uuid4()}.{FORMATS[content_type]}"
    try:
        if not client.bucket_exists(bucket):
            try:
                client.make_bucket(bucket)
            except S3Error as exc:
                if exc.code not in ("BucketAlreadyExists", "BucketAlreadyOwnedByYou"):
                    raise
        client.put_object(bucket, key, BytesIO(data), len(data), content_type=content_type)
    except (MinioException, HTTPError, OSError) as exc:
        raise HTTPException(503, "Avatar storage is unavailable") from exc
    return key


def read_avatar(key: str) -> tuple[str, bytes]:
    client, bucket = minio_client()
    try:
        response = client.get_object(bucket, key)
        try:
            return response.headers.get("Content-Type", "application/octet-stream"), response.read(MAX_AVATAR_BYTES + 1)
        finally:
            response.close()
            response.release_conn()
    except S3Error as exc:
        if exc.code in ("NoSuchKey", "NoSuchBucket"):
            raise HTTPException(404, "Avatar not found") from exc
        raise HTTPException(503, "Avatar storage is unavailable") from exc
    except (MinioException, HTTPError, OSError) as exc:
        raise HTTPException(503, "Avatar storage is unavailable") from exc


def discard_avatar(key: str) -> None:
    try:
        client, bucket = minio_client()
        client.remove_object(bucket, key)
    except (HTTPException, MinioException, HTTPError, OSError):
        logger.warning("Could not remove an unused avatar object")
