"""API keys (#151): one of the user's AI agents, playing as a Player.

A key is `ast_` followed by 32 random bytes (URL-safe). It is returned once,
by `create_api_key`; only its SHA-256 hash is stored, which is enough for a
key this random (no salt or slow hash needed, as for password reset tokens).
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from asistrader.models.db import ApiKey, ApiKeyScope, User

API_KEY_PREFIX = "ast_"

# `last_used_at` is written at most this often per key, not on every request.
LAST_USED_RESOLUTION = timedelta(minutes=1)


class ApiKeyNameTakenError(Exception):
    """The user already has a live key with this name."""


class ApiKeyNotFoundError(Exception):
    """No live key of the user's has this id."""


class InvalidApiKeyError(Exception):
    """The key is unknown, revoked, or its user is inactive."""


def is_api_key(token: str) -> bool:
    """Whether a bearer token is an API key (rather than an access token)."""
    return token.startswith(API_KEY_PREFIX)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _live(db: Session, user_id: int):
    return db.query(ApiKey).filter(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))


def create_api_key(
    db: Session, user_id: int, name: str, scope: ApiKeyScope = ApiKeyScope.SIMULATION
) -> tuple[ApiKey, str]:
    """Create a named key; returns it with the key itself, which is never readable again."""
    if _live(db, user_id).filter(ApiKey.name == name).first() is not None:
        raise ApiKeyNameTakenError(f"You already have an API key named '{name}'")
    key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    api_key = ApiKey(user_id=user_id, name=name, key_hash=hash_api_key(key), scope=scope.value)
    db.add(api_key)
    db.commit()
    db.refresh(api_key)
    return api_key, key


def list_api_keys(db: Session, user_id: int) -> list[ApiKey]:
    """The user's live (unrevoked) keys, oldest first."""
    return _live(db, user_id).order_by(ApiKey.created_at, ApiKey.id).all()


def revoke_api_key(db: Session, user_id: int, api_key_id: int) -> None:
    """Revoke one of the user's live keys. It is refused from then on."""
    api_key = _live(db, user_id).filter(ApiKey.id == api_key_id).first()
    if api_key is None:
        raise ApiKeyNotFoundError(f"API key {api_key_id} not found")
    api_key.revoked_at = datetime.now(timezone.utc)
    db.commit()


def _as_utc(moment: datetime) -> datetime:
    # SQLite hands timestamps back naive; they were written in UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def authenticate_api_key(db: Session, key: str) -> ApiKey:
    """The live key for `key`, its use recorded in `last_used_at`.

    Raises InvalidApiKeyError when the key is unknown or revoked, or its user
    is missing or inactive."""
    api_key = db.query(ApiKey).filter(ApiKey.key_hash == hash_api_key(key)).first()
    if api_key is None or api_key.revoked_at is not None:
        raise InvalidApiKeyError("Invalid API key")
    user: User | None = api_key.user_rel
    if user is None or not user.is_active:
        raise InvalidApiKeyError("Invalid API key")
    now = datetime.now(timezone.utc)
    if api_key.last_used_at is None or now - _as_utc(api_key.last_used_at) >= LAST_USED_RESOLUTION:
        api_key.last_used_at = now
        db.commit()
    return api_key
