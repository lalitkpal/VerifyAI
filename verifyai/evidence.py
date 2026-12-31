"""Portable evidence envelopes. Keys stay outside the report."""
import hashlib
import hmac
import json


def sign(report, key):
    if len(key.encode()) < 32:
        raise ValueError("Configure a dedicated evidence key of at least 32 bytes")
    data = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return dict(report=report, signature=hmac.new(key.encode(), data, hashlib.sha256).hexdigest())


def verify(envelope, key):
    return (isinstance(envelope, dict) and set(envelope) == {"report", "signature"}
            and isinstance(envelope["signature"], str) and envelope["signature"].isascii()
            and hmac.compare_digest(sign(envelope["report"], key)["signature"], envelope["signature"]))
