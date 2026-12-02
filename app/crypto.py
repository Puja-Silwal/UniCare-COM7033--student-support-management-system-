import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
from sqlalchemy.types import TypeDecorator, Text


class EncryptedText(TypeDecorator):
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return Fernet(self._fernet_key()).encrypt(value.encode("utf-8")).decode("ascii")

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        try:
            return (
                Fernet(self._fernet_key())
                .decrypt(value.encode("ascii"))
                .decode("utf-8")
            )
        except (InvalidToken, UnicodeDecodeError, ValueError):
            raise RuntimeError("Protected data could not be decrypted.")

    def _fernet_key(self):
        key = current_app.config.get("ENCRYPTION_KEY")
        if not key:
            raise RuntimeError("ENCRYPTION_KEY is not configured.")
        try:
            # Fernet requires a URL-safe 32-byte key derived from the configured secret.
            return base64.urlsafe_b64encode(
                hashlib.sha256(key.encode("utf-8")).digest()
            )
        except AttributeError as exc:
            raise RuntimeError("ENCRYPTION_KEY is invalid.") from exc
