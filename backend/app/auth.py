from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from .store import DesignError, Store

PASSWORD_N, PASSWORD_R, PASSWORD_P = 1 << 14, 8, 1
SESSION_SECONDS = 12 * 60 * 60


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=PASSWORD_N, r=PASSWORD_R, p=PASSWORD_P, dklen=32)
    return f"scrypt${PASSWORD_N}${PASSWORD_R}${PASSWORD_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "scrypt" or (int(n), int(r), int(p)) != (PASSWORD_N, PASSWORD_R, PASSWORD_P):
            return False
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=PASSWORD_N, r=PASSWORD_R, p=PASSWORD_P, dklen=32)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


_DUMMY_PASSWORD_HASH = hash_password("invalid-account-password")


class AuthService:
    def __init__(self, store: Store):
        self.store = store

    def status(self):
        return {"setup_required": not bool(self.store.users())}

    def _issue_session(self, user):
        token = secrets.token_urlsafe(32)
        created_at = int(time.time())
        expires_at = created_at + SESSION_SECONDS
        self.store.save_session(hashlib.sha256(token.encode("ascii")).hexdigest(), user["id"], created_at, expires_at)
        return {"token": token, "expires_at": expires_at, "user": user}

    def setup_admin(self, username: str, password: str):
        user = self.store.create_initial_admin(username.casefold(), hash_password(password))
        return self._issue_session(user)

    def login(self, username: str, password: str):
        stored = self.store.user_by_username(username)
        encoded = stored["password_hash"] if stored else _DUMMY_PASSWORD_HASH
        valid = verify_password(password, encoded)
        if not stored or not valid:
            raise DesignError("invalid_credentials", "用户名或密码错误", 401)
        stored.pop("password_hash")
        return self._issue_session(stored)

    def create_user(self, username: str, password: str):
        return self.store.create_user(username.casefold(), hash_password(password))

    def reset_user_password(self, user_id: str, password: str, current_session_token: str):
        digest = hashlib.sha256(current_session_token.encode("utf-8")).hexdigest()
        return self.store.reset_user_password(user_id, hash_password(password), digest)

    def authenticate(self, token: str | None):
        if not token or len(token) > 200:
            raise DesignError("unauthorized", "会话无效或已过期，请重新登录", 401)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        user = self.store.session_user(digest, int(time.time()))
        if user is None:
            raise DesignError("unauthorized", "会话无效或已过期，请重新登录", 401)
        return user

    def logout(self, token: str):
        self.store.revoke_session(hashlib.sha256(token.encode("utf-8")).hexdigest())
