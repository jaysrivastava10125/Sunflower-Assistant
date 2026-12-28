"""Ed25519 signature verification and HS256 JWT mint/verification."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def verify_ed25519_signature(
    public_key_b64: str, message: bytes, signature_b64: str
) -> bool:
    try:
        pub_bytes = base64.b64decode(public_key_b64, validate=True)
        sig_bytes = base64.b64decode(signature_b64, validate=True)
        public_key = Ed25519PublicKey.from_public_bytes(pub_bytes)
        public_key.verify(sig_bytes, message)
        return True
    except (ValueError, InvalidSignature):
        return False


def mint_device_jwt(
    device_id: str, platform: str, secret: str, ttl_seconds: int
) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": device_id,
        "platform": platform,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_device_jwt(token: str, secret: str) -> dict:
    return jwt.decode(token, secret, algorithms=["HS256"])
