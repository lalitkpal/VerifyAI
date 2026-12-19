"""Portable smoke tests for the CLI and code verification pipeline."""

from unittest.mock import patch

import pytest
from click.testing import CliRunner

from app.evaluations.check_code import execute_python_sandbox, run_code_verifications
from verifyai.cli.main import cli


@pytest.mark.parametrize("args", [[], ["run"], ["trajectory"], ["benchmark"]])
def test_cli_help(args):
    result = CliRunner().invoke(cli, [*args, "--help"])
    assert result.exit_code == 0, result.output
    assert "Usage:" in result.output


def test_python_block():
    result = run_code_verifications("Here is code:\n```python\nx = 1 + 1\ny = x * 3\n```")
    assert result["status"] == "passed"
    sandbox = result["details"]["sandbox"]
    assert len(sandbox["results"]) == 1
    assert sandbox["results"][0]["status"] == "passed"


def test_non_python_block_skips_sandbox():
    result = run_code_verifications("```javascript\nconst x = 1;\n```")
    assert result["details"]["sandbox"]["results"] == []


def test_runtime_error():
    result = execute_python_sandbox("x = 1 / 0")
    assert result["status"] == "failed"
    assert result["details"]["exception_type"] == "ZeroDivisionError"


def test_blocked_import():
    result = run_code_verifications("```python\nimport os\n```")
    assert result["status"] == "failed"
    assert result["details"]["sandbox"]["results"][0]["details"]["blocked_operation"]


def test_timeout_warning():
    # Simulate a busy worker without leaving an infinite loop running after the test.
    with patch("threading.Thread") as worker:
        worker.return_value.is_alive.return_value = True
        result = execute_python_sandbox("x = 1", timeout=1)
        worker.return_value.join.assert_called_once_with(timeout=1)
    assert result["status"] == "warning"
    assert result["details"]["timeout_seconds"] == 1
