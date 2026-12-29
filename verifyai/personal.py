"""Local pattern screening. Detection never returns matched values in findings."""
import hashlib
import hmac
import os
import re
import unicodedata
from collections import Counter

PATTERNS = {
    "gstin": r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b",
    "pan": r"\b[A-Z]{5}\d{4}[A-Z]\b",
    "abha": r"\b\d{2}-\d{4}-\d{4}-\d{4}\b",
    "card": r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)",
    "aadhaar": r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)",
    "passport_in": r"\b[A-Z]\d{7}\b",
    "voter_in": r"\b[A-Z]{3}\d{7}\b",
    "licence_in": r"\b[A-Z]{2}[- ]?\d{2}[- ]?\d{11}\b",
    "iban": r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b",
    "email": r"[\w.+-]{1,128}@[\w.-]{1,255}\.\w+",
    "upi": r"[\w.+-]{1,128}@[a-z][a-z0-9]{1,63}\b",
    "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
    "phone": r"(?<!\d)(?:\+?\d{1,3}[ -]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)",
    "ipv4": r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    "labelled": r"(?<!\w)(?:name|नाम|नाव|address|पता|account number|medical record|dob|date of birth|customer id|employee id|biometric|location|device id)\s*[:=]\s*[^,;\n]{1,250}",
}
MATCH = re.compile("|".join(f"(?P<{k}>{v})" for k, v in PATTERNS.items()), re.I)


def screen(text, mode="metadata", key=None):
    if mode not in ("metadata", "detect", "mask", "redact", "tokenize", "block"):
        raise ValueError("Unknown privacy mode")
    if mode == "tokenize" and not key:
        raise ValueError("Tokenization requires a private key")
    counts = Counter()

    def replace(match):
        counts[match.lastgroup] += 1
        raw = match.group()
        if mode == "mask":
            return "***" + raw[-2:]
        if mode == "tokenize":
            return hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()[:32]
        return "[" + match.lastgroup.upper() + "]"

    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in normalized if unicodedata.category(c) != "Cf")
    output = MATCH.sub(replace, normalized)
    result = {"categories": dict(counts), "blocked": mode == "block" and bool(counts)}
    if mode in ("mask", "redact", "tokenize"):
        result["text"] = output
    return result


def history_mode():
    value = os.getenv("VERIFYAI_HISTORY_MODE", "metadata")
    return value if value in ("zero", "redact", "mask", "tokenize", "block") else "metadata"


def sanitize(run):
    """Do not copy free-form check messages, even from historical rows."""
    mode = history_mode()
    clean = dict(run)
    key = os.getenv("VERIFYAI_TOKEN_KEY", "").encode()
    for field in ("source", "prompt", "message", "expected_output"):
        value = run.get(field) or ""
        clean[field] = screen(value, mode, key).get("text", "") if mode in ("redact", "mask", "tokenize") else ""
    clean["results"] = {k: {f: v[f] for f in ("status", "score") if f in v}
                        for k, v in (run.get("results") or {}).items() if isinstance(v, dict)}
    return clean


def outgoing(prompt):
    """Protect model-bound text independently of history storage."""
    mode = os.getenv("VERIFYAI_MODEL_PRIVACY", "block")
    if mode not in ("redact", "mask", "tokenize", "block"):
        raise ValueError("Invalid model privacy mode")
    result = screen(prompt, mode, os.getenv("VERIFYAI_TOKEN_KEY", "").encode())
    if result["blocked"]:
        raise ValueError("Personal data blocked before model invocation")
    return result.get("text", prompt)
