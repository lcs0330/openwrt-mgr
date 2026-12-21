"""Fernet-based encryption for stored router credentials.

The key lives in the persistent data dir with 0600 permissions, so credentials
survive upgrades but are never exposed through the API.
"""
import os

from cryptography.fernet import Fernet

from .config import SECRET_KEY_PATH


def _load_key() -> bytes:
    if SECRET_KEY_PATH.exists():
        return SECRET_KEY_PATH.read_bytes().strip()
    key = Fernet.generate_key()
    SECRET_KEY_PATH.write_bytes(key)
    os.chmod(SECRET_KEY_PATH, 0o600)
    return key


_FERNET = Fernet(_load_key())


def encrypt(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _FERNET.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    return _FERNET.decrypt(ciphertext.encode("ascii")).decode("utf-8")
