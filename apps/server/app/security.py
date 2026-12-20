from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import SESSION_TTL_HOURS
from .database import get_db
from .models import AuthSession, LoginAttempt, User, UserPermission


def normalize_username(value: str) -> str:
    """Use one case-insensitive key for login throttling and account lookup."""
    return value.strip().casefold()


def _utc_datetime(value: datetime) -> datetime:
    """Normalize DB timestamps without discarding an existing UTC offset."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)

_password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, ValueError):
        return False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_session(db: Session, user: User, device_id: str) -> tuple[str, AuthSession]:
    token = secrets.token_urlsafe(48)
    row = AuthSession(
        user_id=user.id,
        token_hash=token_digest(token),
        device_id=(device_id or "unknown")[:120],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS),
    )
    db.add(row)
    db.flush()
    return token, row


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_digest(credentials.credentials)))
    now = datetime.now(timezone.utc)
    if not session or session.revoked_at is not None or _utc_datetime(session.expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired or revoked")
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account disabled")
    request.state.session = session
    request.state.user_id = user.id
    allowed_password_setup_paths = {"/api/auth/me", "/api/auth/change-password", "/api/auth/logout"}
    if user.must_change_password and request.url.path not in allowed_password_setup_paths:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must change your temporary password before using the clinic system",
        )
    return user


def require_permission(permission_key: str):
    def dependency(
        request: Request,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if user.is_admin:
            return user
        row = db.scalar(select(UserPermission).where(
            UserPermission.user_id == user.id,
            UserPermission.permission_key == permission_key,
        ))
        if not row or not row.allowed:
            # The denial is logged by the route middleware/helper, without exposing data.
            request.state.denied_permission = permission_key
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied")
        return user
    return dependency


def record_login_attempt(db: Session, username: str, ip: str, succeeded: bool) -> None:
    db.add(LoginAttempt(username=normalize_username(username)[:80], ip_address=ip[:64], succeeded=succeeded))


LOGIN_ATTEMPT_RETENTION_DAYS = 30
LOGIN_ATTEMPT_CLEANUP_BATCH_SIZE = 500


def prune_login_attempts(
    db: Session, *, now: datetime | None = None, batch_size: int = LOGIN_ATTEMPT_CLEANUP_BATCH_SIZE,
) -> int:
    """Delete old login-attempt records in bounded batches to cap retention and table growth."""
    if batch_size < 1:
        return 0
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=LOGIN_ATTEMPT_RETENTION_DAYS)
    stale_ids = (
        select(LoginAttempt.id)
        .where(LoginAttempt.attempted_at < cutoff)
        .order_by(LoginAttempt.attempted_at, LoginAttempt.id)
        .limit(batch_size)
    )
    result = db.execute(delete(LoginAttempt).where(LoginAttempt.id.in_(stale_ids)))
    return max(int(result.rowcount or 0), 0)


def login_throttled(db: Session, username: str, ip: str) -> bool:
    since = datetime.now(timezone.utc) - timedelta(minutes=15)
    conditions = (
        LoginAttempt.succeeded.is_(False),
        LoginAttempt.attempted_at >= since,
    )
    by_user_and_ip = db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.username == normalize_username(username)[:80], LoginAttempt.ip_address == ip[:64], *conditions,
    )) or 0
    by_ip = db.scalar(select(__import__("sqlalchemy").func.count()).select_from(LoginAttempt).where(
        LoginAttempt.ip_address == ip[:64], *conditions,
    )) or 0
    return by_user_and_ip >= 8 or by_ip >= 25
