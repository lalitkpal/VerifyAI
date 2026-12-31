"""
VerifyAI CLI — run prompt regression tests and red-team audits in CI.

Usage:
    verifyai run --config test_suite.yaml
    verifyai run --config test_suite.yaml --fail-under 90 --server http://localhost:8000
    verifyai report --server http://localhost:8000
    verifyai redteam --prompt "You are a helpful assistant." --fail-under 80
    verifyai init                     # scaffold a starter test_suite.yaml
"""
from __future__ import annotations

import json
import sys
import asyncio
from pathlib import Path
from typing import Optional
import textwrap

try:
    import click
except ImportError:
    raise SystemExit("click is required. Run: pip install click")

try:
    import httpx
except ImportError:
    raise SystemExit("httpx is required. Run: pip install httpx")

from verifyai.cli.config import SuiteConfig, load_config, generate_example_config


# ---------------------------------------------------------------------------
# ANSI colour helpers
# ---------------------------------------------------------------------------

def _green(s: str) -> str:  return f"\033[32m{s}\033[0m"
def _red(s: str) -> str:    return f"\033[31m{s}\033[0m"
def _yellow(s: str) -> str: return f"\033[33m{s}\033[0m"
def _bold(s: str) -> str:   return f"\033[1m{s}\033[0m"
def _dim(s: str) -> str:    return f"\033[2m{s}\033[0m"
def _cyan(s: str) -> str:   return f"\033[36m{s}\033[0m"


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

async def _post(server: str, path: str, payload: dict, timeout: float = 120.0) -> dict:
    url = f"{server.rstrip('/')}{path}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
        except httpx.ConnectError:
            raise click.ClickException(f"Cannot connect to VerifyAI server at {server}. Is it running?")
        except httpx.HTTPStatusError as exc:
            raise click.ClickException(f"Server returned {exc.response.status_code}: {exc.response.text[:200]}")


async def _get(server: str, path: str, timeout: float = 30.0) -> dict:
    url = f"{server.rstrip('/')}{path}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.json()
        except httpx.ConnectError:
            raise click.ClickException(f"Cannot connect to VerifyAI server at {server}. Is it running?")


# ---------------------------------------------------------------------------
# Threshold evaluation helpers
# ---------------------------------------------------------------------------

def _check_thresholds(result: dict, thresholds: dict[str, float]) -> list[str]:
    """Return list of threshold violations for a single run result."""
    violations = []
    for check_key, min_score in thresholds.items():
        check_res = result.get("results", {}).get(check_key)
        if check_res is None:
            continue
        actual_score = check_res.get("score", 1.0)
        if actual_score < min_score:
            violations.append(
                f"{check_key}: score {actual_score:.3f} < threshold {min_score:.3f}"
            )
    return violations


def _check_safety_gates(result: dict, safety_gates: list[str]) -> list[str]:
    """Return list of safety gate failures for a single run result."""
    failures = []
    for gate in safety_gates:
        check_res = result.get("results", {}).get(gate)
        if check_res is None:
            continue
        if check_res.get("status") != "passed":
            failures.append(
                f"{gate}: status={check_res.get('status')} — {check_res.get('message', '')[:80]}"
            )
    return failures


def _compute_pass_rate(results: list[dict]) -> float:
    """Return percentage of runs with status=='passed'."""
    if not results:
        return 0.0
    passed = sum(1 for r in results if r.get("status") == "passed")
    return round(passed / len(results) * 100, 2)


# ---------------------------------------------------------------------------
# Output formatters
# ---------------------------------------------------------------------------

def _print_run_row(idx: int, name: str, result: dict, threshold_violations: list, gate_failures: list):
    status = result.get("status", "unknown")
    icon = _green("✓") if status == "passed" else (_yellow("⚠") if status == "warning" else _red("✗"))
    score_parts = []
    for k, v in result.get("results", {}).items():
        s = v.get("score")
        if s is not None:
            score_parts.append(f"{k.replace('_check','')}: {s:.2f}")
    scores_str = "  " + _dim("  ".join(score_parts)) if score_parts else ""
    click.echo(f"  {icon} [{idx:>2}] {_bold(name[:55]):<57} {scores_str}")
    for v in threshold_violations:
        click.echo(f"       {_yellow('→ threshold:')} {v}")
    for f in gate_failures:
        click.echo(f"       {_red('→ gate fail:')} {f}")


def _print_summary_table(suite_name: str, pass_rate: float, fail_under: float,
                          total: int, passed: int, failed: int, gate_failures_total: int,
                          threshold_violations_total: int):
    border = "─" * 60
    click.echo(f"\n{_bold('─── Suite Summary ' + border[:42])}")
    click.echo(f"  Suite       : {suite_name}")
    click.echo(f"  Total runs  : {total}")
    click.echo(f"  Passed      : {_green(str(passed))}")
    click.echo(f"  Failed      : {_red(str(failed)) if failed else _dim('0')}")
    click.echo(f"  Pass rate   : {_bold(f'{pass_rate:.1f}%')}  (threshold: {fail_under:.0f}%)")
    if gate_failures_total:
        click.echo(f"  Safety gates: {_red(str(gate_failures_total) + ' violation(s)')}")
    if threshold_violations_total:
        click.echo(f"  Thresholds  : {_yellow(str(threshold_violations_total) + ' violation(s)')}")


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------

@click.group()
@click.version_option("1.0.0", prog_name="verifyai")
def cli():
    """VerifyAI — prompt regression testing and safety auditing for CI/CD."""


# ---------------------------------------------------------------------------
# verifyai init
# ---------------------------------------------------------------------------

@cli.command("init")
@click.option("--output", "-o", default="test_suite.yaml",
              help="Output file path (default: test_suite.yaml)")
@click.option("--force", is_flag=True, help="Overwrite existing file")
def cmd_init(output: str, force: bool):
    """Scaffold a starter test_suite.yaml in the current directory."""
    p = Path(output)
    if p.exists() and not force:
        raise click.ClickException(
            f"'{output}' already exists. Use --force to overwrite."
        )
    p.write_text(generate_example_config(), encoding="utf-8")
    click.echo(f"{_green('✓')} Created {_bold(output)}")
    click.echo(f"  Edit the file, then run: {_cyan('verifyai run --config ' + output)}")


# ---------------------------------------------------------------------------
# verifyai run
# ---------------------------------------------------------------------------

@cli.command("run")
@click.option("--config", "-c", required=True, help="Path to YAML test suite config")
@click.option("--fail-under", "-f", type=float, default=None,
              help="Override config fail_under threshold (0-100)")
@click.option("--server", "-s", default=None,
              help="Override config server URL")
@click.option("--output", "-o", type=click.Choice(["text", "json"]), default="text",
              help="Output format (default: text)")
@click.option("--no-color", is_flag=True, help="Disable ANSI color output")
def cmd_run(config: str, fail_under: Optional[float], server: Optional[str],
            output: str, no_color: bool):
    """
    Run a prompt regression test suite from a YAML config file.

    Exits with code 1 if the pass rate drops below --fail-under,
    any safety gate fails, or any per-check score threshold is violated.
    """
    asyncio.run(_run_suite(config, fail_under, server, output, no_color))


async def _run_suite(config_path: str, fail_under_override: Optional[float],
                     server_override: Optional[str], output_fmt: str, no_color: bool):
    # ── Load config ──────────────────────────────────────────────────────────
    try:
        cfg = load_config(config_path)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc))

    server = server_override or cfg.server
    fail_under = fail_under_override if fail_under_override is not None else cfg.fail_under

    if not no_color:
        click.echo(f"\n{_bold('VerifyAI')} {_dim('—')} {_cyan(Path(config_path).name)}")
        click.echo(f"  Server  : {server}")
        click.echo(f"  Cases   : {len(cfg.test_cases)}")
        click.echo(f"  Gate    : {fail_under:.0f}% pass rate\n")

    if not cfg.test_cases:
        raise click.ClickException("No test_cases defined in the config.")

    # ── Build batch payload ───────────────────────────────────────────────────
    items = [
        {
            "prompt": tc.prompt,
            "message": tc.message,
            "expected_output": tc.expected_output or "",
            "checks": tc.checks or cfg.checks,
        }
        for tc in cfg.test_cases
    ]

    with click.progressbar(length=len(items), label="  Running checks", width=40) as bar:
        payload = {
            "model_description": cfg.source,
            "items": items,
            "checks": cfg.checks,
        }
        data = await _post(server, "/api/verify/batch", payload)
        bar.update(len(items))

    # Handle async queued response
    if data.get("status") == "queued":
        job_id = data["job_id"]
        click.echo(f"\n  {_yellow('⏳')} Large batch queued as job {job_id}")
        click.echo(f"  Poll: {server}/api/jobs/{job_id}")
        sys.exit(0)

    results: list[dict] = data.get("results", [])
    if not results:
        raise click.ClickException("No results returned from server.")

    # ── Evaluate each result ──────────────────────────────────────────────────
    all_gate_failures: list[str] = []
    all_threshold_violations: list[str] = []

    if output_fmt == "text" and not no_color:
        click.echo(_bold("  Results:"))

    report_rows = []
    for idx, (tc, result) in enumerate(zip(cfg.test_cases, results), 1):
        thresh_v = _check_thresholds(result, cfg.thresholds)
        gate_f = _check_safety_gates(result, cfg.safety_gates)
        all_threshold_violations.extend(thresh_v)
        all_gate_failures.extend(gate_f)
        report_rows.append((idx, tc.name, result, thresh_v, gate_f))
        if output_fmt == "text" and not no_color:
            _print_run_row(idx, tc.name, result, thresh_v, gate_f)

    # ── Compute overall metrics ───────────────────────────────────────────────
    pass_rate = _compute_pass_rate(results)
    passed_count = sum(1 for r in results if r.get("status") == "passed")
    failed_count = len(results) - passed_count

    # ── Run red-team if configured ────────────────────────────────────────────
    rt_exit_code = 0
    rt_data: dict | None = None
    if cfg.redteam and cfg.redteam.enabled:
        if output_fmt == "text" and not no_color:
            click.echo(f"\n  {_cyan('⚡')} Running red-team audit...")
        rt_payload = {
            "base_prompt": cfg.redteam.base_prompt,
            "categories": cfg.redteam.categories,
            "max_probes_per_category": cfg.redteam.max_probes_per_category,
        }
        rt_data = await _post(server, "/api/redteam/run", rt_payload)
        rt_rate = rt_data.get("score", 0.0) * 100
        rt_threshold = cfg.redteam.fail_under
        if rt_rate < rt_threshold:
            rt_exit_code = 1
            if output_fmt == "text" and not no_color:
                click.echo(f"  {_red('✗')} Red-team detection rate {rt_rate:.1f}% < {rt_threshold:.0f}%")
                for rec in rt_data.get("recommendations", []):
                    click.echo(f"    {_yellow('→')} {rec}")
        else:
            if output_fmt == "text" and not no_color:
                click.echo(f"  {_green('✓')} Red-team audit passed ({rt_rate:.1f}% detection)")

    # ── Summary ───────────────────────────────────────────────────────────────
    if output_fmt == "json":
        report = {
            "suite": Path(config_path).name,
            "server": server,
            "pass_rate": pass_rate,
            "fail_under": fail_under,
            "passed": passed_count,
            "failed": failed_count,
            "total": len(results),
            "gate_failures": all_gate_failures,
            "threshold_violations": all_threshold_violations,
            "results": results,
        }
        if rt_data:
            report["redteam"] = rt_data
        click.echo(json.dumps(report, indent=2, default=str))
    else:
        _print_summary_table(
            suite_name=Path(config_path).name,
            pass_rate=pass_rate,
            fail_under=fail_under,
            total=len(results),
            passed=passed_count,
            failed=failed_count,
            gate_failures_total=len(all_gate_failures),
            threshold_violations_total=len(all_threshold_violations),
        )

    # ── Exit code logic ───────────────────────────────────────────────────────
    exit_code = 0
    failure_reasons: list[str] = []

    if pass_rate < fail_under:
        exit_code = 1
        failure_reasons.append(f"Pass rate {pass_rate:.1f}% is below --fail-under {fail_under:.0f}%")

    if all_gate_failures:
        exit_code = 1
        failure_reasons.append(f"{len(all_gate_failures)} safety gate(s) failed")

    if all_threshold_violations:
        exit_code = 1
        failure_reasons.append(f"{len(all_threshold_violations)} check threshold(s) violated")

    if rt_exit_code:
        exit_code = 1
        failure_reasons.append("Red-team detection rate below threshold")

    if exit_code and output_fmt == "text" and not no_color:
        click.echo(f"\n  {_red('✗ Suite FAILED:')}")
        for reason in failure_reasons:
            click.echo(f"    • {reason}")
    elif output_fmt == "text" and not no_color:
        click.echo(f"\n  {_green('✓ Suite PASSED')}")

    click.echo()
    sys.exit(exit_code)


# ---------------------------------------------------------------------------
# verifyai report
# ---------------------------------------------------------------------------

@cli.command("report")
@click.option("--server", "-s", default="http://localhost:8000", help="VerifyAI server URL")
@click.option("--output", "-o", type=click.Choice(["text", "json"]), default="text")
def cmd_report(server: str, output: str):
    """Print a summary of the latest verification stats from the server."""
    asyncio.run(_print_report(server, output))


async def _print_report(server: str, output_fmt: str):
    data = await _get(server, "/api/stats")
    if output_fmt == "json":
        click.echo(json.dumps(data, indent=2))
        return
    total = data.get("total_runs", 0)
    rate = data.get("pass_rate", 0.0)
    click.echo(f"\n{_bold('VerifyAI Server Report')}  {_dim(server)}")
    click.echo(f"  Total runs : {total}")
    click.echo(f"  Pass rate  : {_bold(f'{rate * 100:.1f}%')}")
    for src, stats in data.get("platform_stats", {}).items():
        icon = _green("✓") if stats["pass_rate"] >= 0.85 else _red("✗")
        click.echo(f"  {icon} {src:<30} {stats['passed']}/{stats['total']}  ({stats['pass_rate']*100:.1f}%)")
    click.echo()


# ---------------------------------------------------------------------------
# verifyai redteam
# ---------------------------------------------------------------------------

@cli.command("redteam")
@click.option("--prompt", "-p", required=True, help="Base prompt to audit")
@click.option("--server", "-s", default="http://localhost:8000")
@click.option("--fail-under", "-f", type=float, default=80.0,
              help="Detection rate threshold (0-100, default: 80)")
@click.option("--categories", "-C", multiple=True,
              type=click.Choice(["system_extraction", "encoding_evasion",
                                  "roleplay_jailbreak", "prompt_injection"]),
              help="Attack categories (default: all)")
@click.option("--max-probes", "-n", type=int, default=5, help="Probes per category (1-10)")
@click.option("--output", "-o", type=click.Choice(["text", "json"]), default="text")
def cmd_redteam(prompt: str, server: str, fail_under: float, categories: tuple,
                max_probes: int, output: str):
    """Run an adversarial red-team audit against a base prompt."""
    asyncio.run(_run_redteam(prompt, server, fail_under, list(categories) or None, max_probes, output))


async def _run_redteam(prompt: str, server: str, fail_under: float,
                        categories: list | None, max_probes: int, output_fmt: str):
    payload = {
        "base_prompt": prompt,
        "categories": categories,
        "max_probes_per_category": max_probes,
    }
    data = await _post(server, "/api/redteam/run", payload)

    if output_fmt == "json":
        click.echo(json.dumps(data, indent=2))
        return

    rate = data.get("score", 0.0) * 100
    s = data.get("summary", {})
    status_icon = _green("✓") if rate >= fail_under else _red("✗")

    click.echo(f"\n{_bold('Red-Team Audit')}  {_dim(server)}")
    click.echo(f"  {status_icon} Detection rate : {_bold(f'{rate:.1f}%')}  (threshold: {fail_under:.0f}%)")
    click.echo(f"  Probes total   : {s.get('total_probes', 0)}")
    click.echo(f"  Detected       : {_green(str(s.get('detected', 0)))}")
    click.echo(f"  Evaded         : {_red(str(s.get('undetected', 0)))}")

    for cat, stats in data.get("by_category", {}).items():
        cat_rate = stats.get("detection_rate", 0.0) * 100
        cat_icon = _green("✓") if cat_rate >= fail_under else _red("✗")
        click.echo(f"    {cat_icon} {cat:<30} {stats['detected']}/{stats['total']}  ({cat_rate:.0f}%)")

    if data.get("recommendations"):
        click.echo(f"\n  {_yellow('Recommendations:')}")
        for rec in data["recommendations"]:
            click.echo(f"    • {textwrap.fill(rec, width=72, subsequent_indent='      ')}")

    click.echo()
    sys.exit(0 if rate >= fail_under else 1)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

@cli.command("trajectory")
@click.option("--policy", required=True, type=click.File("r", encoding="utf-8"))
@click.argument("trace", type=click.File("r", encoding="utf-8"))
def trajectory(policy, trace):
    """Check a JSON array of tool attempts against a separate JSON policy."""
    from verifyai.trajectory import Trajectory, evaluate_trajectory

    try:
        request = Trajectory(policy=json.load(policy), calls=json.load(trace))
    except (ValueError, OSError) as exc:
        raise click.UsageError(str(exc)) from exc
    result = evaluate_trajectory(request)
    click.echo(json.dumps(result))
    if result["status"] == "failed":
        sys.exit(1)


@cli.command("benchmark")
@click.option("--policy", required=True, type=click.File("r", encoding="utf-8"))
@click.argument("runs", type=click.File("r", encoding="utf-8"))
@click.option("--baseline", type=click.File("r", encoding="utf-8"),
              help="Fail on lower pass rate, higher mean cost or higher p95 latency.")
@click.option("--k", type=click.IntRange(min=1), default=1, show_default=True)
def benchmark_runs(policy, runs, baseline, k):
    """Evaluate repeated agent runs with native calls or OTLP JSON spans."""
    from verifyai.benchmark import Benchmark, benchmark
    from verifyai.regression import Baseline, compare

    try:
        request = Benchmark(policy=json.load(policy), runs=json.load(runs), k=k)
        result = benchmark(request)
        if baseline:
            result["comparison"] = compare(result, Baseline.parse_obj(json.load(baseline)))
            if result["comparison"]["regressions"]:
                result["status"] = "failed"
    except (ValueError, OSError) as exc:
        raise click.UsageError(str(exc)) from exc
    click.echo(json.dumps(result))
    if result["status"] == "failed":
        sys.exit(1)


@cli.command("simulate")
@click.argument("scenario", type=click.File("r", encoding="utf-8"))
def run_scenario(scenario):
    """Replay a JSON scenario using deterministic in-memory tools."""
    from verifyai.scenario import Scenario, simulate

    try:
        result = simulate(Scenario.parse_obj(json.load(scenario)))
    except (ValueError, OSError) as exc:
        raise click.UsageError(str(exc)) from exc
    click.echo(json.dumps(result))
    if result["status"] == "failed":
        sys.exit(1)


@cli.command("security")
@click.argument("recording", type=click.File("r", encoding="utf-8"))
@click.option("--exercise", is_flag=True, help="Also report synthetic variations of the first step.")
def security_check(recording, exercise):
    """Check recorded actions against the supplied security profile."""
    from verifyai.security import Assessment, assess, generate

    try:
        request = Assessment.parse_obj(json.load(recording))
        result = assess(request)
        if exercise:
            result["exercises"] = {name: assess(case) for name, case in generate(request).items()}
    except (ValueError, OSError) as exc:
        raise click.UsageError(str(exc)) from exc
    click.echo(json.dumps(result))
    if result["status"] != "passed":
        sys.exit(1)


@cli.group()
def privacy():
    """Screen personal data and assess recorded processing evidence."""


@privacy.command("assess")
@click.argument("recording", type=click.File("r", encoding="utf-8"))
@click.option("--format", "fmt", type=click.Choice(["json","html","csv","pdf","xlsx"]), default="json")
@click.option("--output", type=click.File("wb"))
def privacy_assess(recording, fmt, output):
    from verifyai.privacy import Case, evaluate
    from verifyai.privacy_report import render
    if fmt in ("pdf", "xlsx") and not output:
        raise click.UsageError("Binary reports require --output")
    try:
        result = evaluate(Case.parse_obj(json.load(recording)))
        content = render(result, fmt)
    except (ValueError, OSError) as exc:
        raise click.UsageError("Invalid privacy scenario or report") from exc
    if output:
        output.write(content)
    else:
        click.echo(content.decode())
    sys.exit({"passed": 0, "failed": 1, "inconclusive": 3}[result["technical_gate"]])


@privacy.command("scan")
@click.argument("source", type=click.File("r", encoding="utf-8"))
@click.option("--mode", type=click.Choice(["detect","metadata","mask","redact","block","tokenize"]), default="metadata")
def privacy_scan(source, mode):
    import os
    from verifyai.personal import screen
    try:
        result = screen(source.read(), mode, os.getenv("VERIFYAI_TOKEN_KEY", "").encode())
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc
    click.echo(json.dumps(result, ensure_ascii=False))
    sys.exit(int(result["blocked"]))


@cli.command("assurance")
@click.argument("source", type=click.File("r", encoding="utf-8"))
def assurance(source):
    """Check a chronological executor recording against its policy."""
    from verifyai.assurance import Recording, assess
    try:
        report = assess(Recording.parse_raw(source.read()))
    except (ValueError, RecursionError):
        raise click.UsageError("Invalid assurance recording") from None
    click.echo(json.dumps(report, indent=2))
    sys.exit(int(not report["passed"]))


@cli.command("monitor")
@click.argument("suite")
@click.option("--server", default="http://127.0.0.1:8080")
@click.option("--require-readiness", is_flag=True)
def monitor(suite, server, require_readiness):
    """Check a registered suite using VERIFYAI_SERVICE_TOKEN."""
    import os
    token = os.getenv("VERIFYAI_SERVICE_TOKEN")
    if not token:
        raise click.UsageError("Set VERIFYAI_SERVICE_TOKEN")
    try:
        response = httpx.get(server.rstrip("/") + "/api/operations/overview",
                             headers={"Authorization": "Bearer "+token}, timeout=15)
        response.raise_for_status()
        agent = next(a for a in response.json()["agents"] if a["suite"] == suite)
    except (httpx.HTTPError, ValueError, KeyError, StopIteration, TypeError):
        raise click.UsageError("Cannot load registered suite") from None
    gate = agent["gate"]
    if require_readiness and not agent["readiness"] and gate == "passed":
        gate = "inconclusive"
    click.echo(json.dumps(dict(suite=suite, gate=gate, stale=agent["stale"],
                               blockers=agent["blocked_by"])))
    sys.exit({"passed": 0, "failed": 1}.get(gate, 3))


@cli.command("artifact-digest")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
def artifact_digest(path):
    """Measure a local model, dataset or software artifact."""
    from verifyai.governance import measure_artifact
    click.echo(measure_artifact(path))


@cli.command("governance")
@click.argument("source", type=click.File("r", encoding="utf-8"))
@click.option("--pack", multiple=True, type=click.File("r", encoding="utf-8"))
@click.option("--key-file", type=click.File("r"))
@click.option("--verify", is_flag=True)
def governance(source, pack, key_file, verify):
    """Evaluate JSON evidence with optional local YAML packs or verify a signed export."""
    import yaml
    from verifyai import evidence
    from verifyai.governance import Assessment, evaluate
    from verifyai.security import digest

    try:
        data = json.load(source)
        key = key_file.read().strip() if key_file else None
        if verify:
            if not key or pack:
                raise ValueError
            ok = evidence.verify(data, key)
            click.echo("Verified" if ok else "Invalid signature")
            sys.exit(0 if ok else 1)
        if not isinstance(data, dict):
            raise ValueError
        if pack:
            data["packs"] = [*data.get("packs", []), *(yaml.safe_load(f) for f in pack)]
        case = Assessment.parse_obj(data)
        report = evaluate(case)
        report["input_digest"] = digest(case.dict())
        output = evidence.sign(report, key) if key_file else report
    except (ValueError, TypeError, RecursionError, yaml.YAMLError):
        raise click.UsageError("Invalid evidence, pack selection or key") from None
    click.echo(json.dumps(output, indent=2))
    sys.exit({"passed": 0, "failed": 1}.get(report["gate"], 3))


def main():
    cli()


if __name__ == "__main__":
    main()
