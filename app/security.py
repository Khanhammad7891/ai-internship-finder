import hashlib
import hmac
import os
import time
from collections import defaultdict, deque
from threading import Lock

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db


def hash_password(password: str) -> str:
    return PasswordHasher(
        time_cost=3,
        memory_cost=65536,
        parallelism=2,
        hash_len=32,
        salt_len=16,
    ).hash(password)


def verify_password(password: str, encoded: str) -> bool:
    if encoded.startswith("$argon2"):
        try:
            return PasswordHasher().verify(encoded, password)
        except (VerifyMismatchError, ValueError):
            return False
    return verify_scrypt_password(password, encoded)


def verify_scrypt_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, expected_hex = encoded.split("$")
        if algorithm != "scrypt":
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
        )
        return hmac.compare_digest(derived.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


class LoginRateLimiter:
    def __init__(self, limit: int = 10, window_seconds: int = 900):
        self.limit = limit
        self.window_seconds = window_seconds
        self.attempts: dict[str, deque[float]] = defaultdict(deque)
        self.lock = Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self.lock:
            attempts = self.attempts[key]
            while attempts and now - attempts[0] > self.window_seconds:
                attempts.popleft()
            if len(attempts) >= self.limit:
                raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
            attempts.append(now)


login_limiter = LoginRateLimiter()


async def require_csrf(request: Request) -> None:
    token = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token", "")
    if not token or not hmac.compare_digest(str(token), supplied):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Refresh the page and try again.")


async def current_user(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in to continue.")
    from app.models import User

    user = db.get(User, user_id)
    if user is None or not user.active:
        request.session.clear()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your session has expired.")
    return {"id": user.id, "email": user.email, "role": user.role}


async def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required.")
    return user


def session_secret() -> str:
    secret = os.getenv("SESSION_SECRET", "local-development-secret-change-before-deploy")
    if os.getenv("APP_ENV", "development").lower() == "production" and secret == "local-development-secret-change-before-deploy":
        raise RuntimeError("SESSION_SECRET must be configured in production.")
    return secret
