"""Smoke-test the Compose API and worker using only temporary test accounts."""
import hashlib
import json
import secrets
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def compose(*args):
    subprocess.run(["docker", "compose", "-p", "verifyai-smoke", *args], check=True)


def wait_for_api(send, attempts=35):
    """Docker may accept and reset connections before Uvicorn starts."""
    for attempt in range(attempts):
        try:
            send("trajectory/history")
            return
        except (URLError, ConnectionError, TimeoutError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (502, 503, 504):
                raise
            if attempt + 1 == attempts:
                raise RuntimeError(f"Agent API unavailable after {attempts} probes") from exc
            time.sleep(1)


def main():
    config = Path("accounts.json")
    token = secrets.token_urlsafe(32)
    account = {"tenant": "smoke", "actor": "ci", "role": "operator"}

    def send(path, payload=None):
        req = Request("http://127.0.0.1:8080/api/" + path,
                      data=json.dumps(payload).encode() if payload else None,
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with urlopen(req, timeout=5) as response:
            return json.load(response)

    with config.open("x") as output:
        json.dump({hashlib.sha256(token.encode()).hexdigest(): account}, output)
    try:
        compose("up", "--build", "--detach", "--scale", "worker=2")
        wait_for_api(send)
        payload = {"policy": json.loads(Path("examples/benchmark-policy.json").read_text()),
                   "runs": json.loads(Path("examples/runs.json").read_text()), "k": 2}
        task = send("tasks?suite=smoke", payload)["id"]
        for _ in range(30):
            job = send("tasks/" + task)
            if job["status"] == "completed":
                report = send("evidence/" + job["report"])["report"]
                if report["passed"] == 2 and report["reliability"]["pass_all_k"] == 1:
                    return
                break
            time.sleep(1)
        raise RuntimeError("Agent worker failed the smoke benchmark")
    except Exception:
        with suppress(subprocess.CalledProcessError, OSError):
            compose("logs", "--no-color", "--tail", "100")
        raise
    finally:
        try:
            compose("down", "--volumes")
        finally:
            config.unlink()


if __name__ == "__main__":
    main()
