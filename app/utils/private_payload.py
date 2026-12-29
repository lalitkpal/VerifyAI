"""Protect transient queue payloads and captured tool arguments at rest."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet

from app.utils import benchmark_history as history
from app.utils.store import setting


def cipher():
    key = setting("VERIFYAI_PAYLOAD_KEY")
    if key:
        return Fernet(key.encode())
    path = Path(history.tenant_db.get()).with_suffix(".privacy-key")
    if not path.exists():
        # Publish only a complete key, including with concurrent API processes.
        with NamedTemporaryFile(dir=path.parent) as tmp:
            tmp.write(Fernet.generate_key())
            tmp.flush()
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass
    return Fernet(path.read_bytes())


def seal(value):
    return cipher().encrypt(value.encode()).decode()


def unseal(value):
    # Existing rows from before encryption can drain during upgrade.
    return value if value.startswith("{") else cipher().decrypt(value.encode()).decode()
