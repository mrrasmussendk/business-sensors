"""Key configuration at the application boundary."""
import os
import secrets

KEY_BYTES = 32
_PROCESS_KEY = secrets.token_bytes(KEY_BYTES)


def capture_key() -> bytes:
    configured = os.environ.get("BUSINESS_SENSORS_HMAC_KEY")
    if configured is None:
        return _PROCESS_KEY
    key = bytes.fromhex(configured)
    if len(key) != KEY_BYTES:
        raise ValueError("Expected a 32-byte evidence key in hex")
    return key
