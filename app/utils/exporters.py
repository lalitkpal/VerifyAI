"""
MLOps Exporters — push verification results to external observability platforms.

Supported backends (configured via environment variables):
  1. OTLP (OpenTelemetry Protocol) — Arize Phoenix, Grafana Tempo, Jaeger, etc.
  2. LangSmith — LangChain's tracing platform
  3. Custom Webhook — any HTTP endpoint accepting JSON POST

All exports are fire-and-forget (async, non-blocking). Failures are logged
but never block the verification pipeline.

Environment variables:
  VERIFYAI_EXPORT_ENABLED   = "true" to enable auto-export on every run
  VERIFYAI_OTLP_ENDPOINT    = "http://localhost:4318/v1/traces"  (OTLP HTTP)
  VERIFYAI_OTLP_HEADERS     = "Authorization=Bearer xxx,X-Custom=val"
  VERIFYAI_LANGSMITH_API_KEY = "ls-..."
  VERIFYAI_LANGSMITH_PROJECT = "verifyai-prod"
  VERIFYAI_WEBHOOK_URL      = "https://your-endpoint.com/ingest"
  VERIFYAI_WEBHOOK_HEADERS  = "Authorization=Bearer xxx"
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime
from typing import Any, Optional

import httpx


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

class ExportConfig:
    """Read export configuration from environment variables."""

    @staticmethod
    def is_enabled() -> bool:
        return os.environ.get("VERIFYAI_EXPORT_ENABLED", "").lower() in ("true", "1", "yes")

    @staticmethod
    def otlp_endpoint() -> str:
        return os.environ.get("VERIFYAI_OTLP_ENDPOINT", "")

    @staticmethod
    def otlp_headers() -> dict[str, str]:
        raw = os.environ.get("VERIFYAI_OTLP_HEADERS", "")
        if not raw:
            return {}
        headers = {}
        for pair in raw.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                headers[k.strip()] = v.strip()
        return headers

    @staticmethod
    def langsmith_api_key() -> str:
        return os.environ.get("VERIFYAI_LANGSMITH_API_KEY", "")

    @staticmethod
    def langsmith_project() -> str:
        return os.environ.get("VERIFYAI_LANGSMITH_PROJECT", "verifyai")

    @staticmethod
    def webhook_url() -> str:
        return os.environ.get("VERIFYAI_WEBHOOK_URL", "")

    @staticmethod
    def webhook_headers() -> dict[str, str]:
        raw = os.environ.get("VERIFYAI_WEBHOOK_HEADERS", "")
        if not raw:
            return {}
        headers = {}
        for pair in raw.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                headers[k.strip()] = v.strip()
        return headers

    @classmethod
    def active_backends(cls) -> list[str]:
        """Return list of configured (non-empty) backend names."""
        backends = []
        if cls.otlp_endpoint():
            backends.append("otlp")
        if cls.langsmith_api_key():
            backends.append("langsmith")
        if cls.webhook_url():
            backends.append("webhook")
        return backends

    @classmethod
    def summary(cls) -> dict:
        """Return a safe summary of export configuration (no secrets)."""
        return {
            "enabled": cls.is_enabled(),
            "backends": cls.active_backends(),
            "otlp_endpoint": cls.otlp_endpoint() or None,
            "langsmith_project": cls.langsmith_project() if cls.langsmith_api_key() else None,
            "webhook_url": cls.webhook_url() or None,
        }


# ---------------------------------------------------------------------------
# Payload builder
# ---------------------------------------------------------------------------

def _build_export_payload(run: dict) -> dict:
    """
    Normalize a verification run into a standard export payload.

    This is the canonical format sent to all backends.
    """
    results = run.get("results", {})
    scores = {}
    for check_key, check_data in results.items():
        if isinstance(check_data, dict):
            scores[check_key] = {
                "status": check_data.get("status"),
                "score": check_data.get("score"),
                "message": check_data.get("message", "")[:200],
            }

    return {
        "run_id": run.get("id"),
        "timestamp": run.get("timestamp", datetime.utcnow().isoformat()),
        "source": run.get("source", ""),
        "status": run.get("status", ""),
        "prompt": run.get("prompt", "")[:1000],
        "response": run.get("message", "")[:1000],
        "expected_output": (run.get("expected_output") or "")[:500],
        "summary": run.get("summary", {}),
        "scores": scores,
        "metadata": {
            "platform": "verifyai",
            "version": "1.0.0",
            "export_time": datetime.utcnow().isoformat(),
        },
    }


# ---------------------------------------------------------------------------
# OTLP Exporter
# ---------------------------------------------------------------------------

async def _export_otlp(payload: dict) -> dict:
    """
    Export a verification run as an OTLP span to any OpenTelemetry-compatible backend.

    Uses the OTLP HTTP/JSON protocol (not gRPC) for maximum compatibility.
    """
    endpoint = ExportConfig.otlp_endpoint()
    if not endpoint:
        return {"backend": "otlp", "status": "skipped", "reason": "no endpoint configured"}

    # Build a minimal OTLP trace payload
    span_id = os.urandom(8).hex()
    trace_id = os.urandom(16).hex()
    start_ns = int(time.time() * 1e9)
    end_ns = start_ns + 1_000_000  # 1ms duration (symbolic)

    span = {
        "resourceSpans": [{
            "resource": {
                "attributes": [
                    {"key": "service.name", "value": {"stringValue": "verifyai"}},
                    {"key": "service.version", "value": {"stringValue": "1.0.0"}},
                ]
            },
            "scopeSpans": [{
                "scope": {"name": "verifyai.verification"},
                "spans": [{
                    "traceId": trace_id,
                    "spanId": span_id,
                    "name": f"verify/{payload.get('source', 'unknown')}",
                    "kind": 1,  # SPAN_KIND_INTERNAL
                    "startTimeUnixNano": str(start_ns),
                    "endTimeUnixNano": str(end_ns),
                    "attributes": [
                        {"key": "verifyai.run_id", "value": {"stringValue": payload.get("run_id", "")}},
                        {"key": "verifyai.status", "value": {"stringValue": payload.get("status", "")}},
                        {"key": "verifyai.source", "value": {"stringValue": payload.get("source", "")}},
                        {"key": "verifyai.prompt", "value": {"stringValue": payload.get("prompt", "")[:500]}},
                        {"key": "verifyai.scores", "value": {"stringValue": json.dumps(payload.get("scores", {}))}},
                    ],
                    "status": {
                        "code": 1 if payload.get("status") == "passed" else 2,  # OK=1, ERROR=2
                    },
                }]
            }]
        }]
    }

    headers = {"Content-Type": "application/json", **ExportConfig.otlp_headers()}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(endpoint, json=span, headers=headers)
            return {
                "backend": "otlp",
                "status": "success" if resp.status_code < 400 else "error",
                "http_status": resp.status_code,
                "trace_id": trace_id,
            }
    except Exception as exc:
        return {"backend": "otlp", "status": "error", "error": str(exc)}


# ---------------------------------------------------------------------------
# LangSmith Exporter
# ---------------------------------------------------------------------------

async def _export_langsmith(payload: dict) -> dict:
    """
    Export a verification run to LangSmith as a completed run.

    Uses the LangSmith REST API: POST /runs
    """
    api_key = ExportConfig.langsmith_api_key()
    if not api_key:
        return {"backend": "langsmith", "status": "skipped", "reason": "no API key configured"}

    project = ExportConfig.langsmith_project()

    run_payload = {
        "id": payload.get("run_id"),
        "name": f"verifyai-{payload.get('source', 'run')}",
        "run_type": "evaluation",
        "inputs": {
            "prompt": payload.get("prompt", ""),
            "expected_output": payload.get("expected_output", ""),
        },
        "outputs": {
            "response": payload.get("response", ""),
            "status": payload.get("status", ""),
            "scores": payload.get("scores", {}),
            "summary": payload.get("summary", {}),
        },
        "extra": {
            "metadata": payload.get("metadata", {}),
        },
        "session_name": project,
        "start_time": payload.get("timestamp"),
        "end_time": payload.get("metadata", {}).get("export_time"),
    }

    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.smith.langchain.com/runs",
                json=run_payload,
                headers=headers,
            )
            return {
                "backend": "langsmith",
                "status": "success" if resp.status_code < 400 else "error",
                "http_status": resp.status_code,
                "project": project,
            }
    except Exception as exc:
        return {"backend": "langsmith", "status": "error", "error": str(exc)}


# ---------------------------------------------------------------------------
# Webhook Exporter
# ---------------------------------------------------------------------------

async def _export_webhook(payload: dict) -> dict:
    """
    Export a verification run to a custom webhook endpoint.

    Sends the full normalized payload as JSON POST.
    """
    url = ExportConfig.webhook_url()
    if not url:
        return {"backend": "webhook", "status": "skipped", "reason": "no URL configured"}

    headers = {"Content-Type": "application/json", **ExportConfig.webhook_headers()}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            return {
                "backend": "webhook",
                "status": "success" if resp.status_code < 400 else "error",
                "http_status": resp.status_code,
            }
    except Exception as exc:
        return {"backend": "webhook", "status": "error", "error": str(exc)}


# ---------------------------------------------------------------------------
# Unified export dispatcher
# ---------------------------------------------------------------------------

async def export_run(run: dict) -> list[dict]:
    """
    Export a verification run to all configured backends.

    Args:
        run: A verification run dict (as returned by the pipeline or database).

    Returns:
        List of per-backend result dicts.
    """
    payload = _build_export_payload(run)
    backends = ExportConfig.active_backends()

    if not backends:
        return [{"backend": "none", "status": "skipped", "reason": "no backends configured"}]

    tasks = []
    if "otlp" in backends:
        tasks.append(_export_otlp(payload))
    if "langsmith" in backends:
        tasks.append(_export_langsmith(payload))
    if "webhook" in backends:
        tasks.append(_export_webhook(payload))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    return [
        r if isinstance(r, dict) else {"backend": "unknown", "status": "error", "error": str(r)}
        for r in results
    ]


async def export_run_background(run: dict) -> None:
    """
    Fire-and-forget export. Schedules export_run as a background task.
    Errors are swallowed (logged to stderr).
    """
    try:
        await export_run(run)
    except Exception as exc:
        import sys
        print(f"[VerifyAI Export] Background export failed: {exc}", file=sys.stderr)


def schedule_export(run: dict) -> None:
    """
    Schedule an async export without awaiting it.
    Safe to call from sync or async contexts.
    """
    if not ExportConfig.is_enabled():
        return
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(export_run_background(run))
    except RuntimeError:
        # No running loop — skip (shouldn't happen in FastAPI context)
        pass
