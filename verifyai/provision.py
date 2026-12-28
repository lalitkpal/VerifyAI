"""Create a new accounts file and emit one-time tokens to the local terminal."""
import argparse
import hashlib
import json
import secrets
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tenant")
    parser.add_argument("--file", type=Path, default=Path("accounts.json"))
    args = parser.parse_args()
    import re
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,62}", args.tenant):
        parser.error("Choose a lowercase tenant name with letters, numbers, _ or -")
    if not sys.stdout.isatty():
        parser.error("Run interactively to avoid logging generated tokens")
    keys = {role: secrets.token_urlsafe(32) for role in ("operator", "viewer", "auditor", "collector", "agent")}
    entries = {hashlib.sha256(token.encode()).hexdigest(): {
        "actor": role, "role": role, "tenant": args.tenant} for role, token in keys.items()}
    with args.file.open("x") as output:
        json.dump(entries, output, indent=2)
    for role, token in keys.items():
        print(role, token)


if __name__ == "__main__":
    main()
