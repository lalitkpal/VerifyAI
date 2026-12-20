from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import pytest

from scripts.check_agent_service import wait_for_api


@patch("scripts.check_agent_service.time.sleep")
def test_startup_retries_transient_errors(sleep):
    send = Mock(side_effect=[ConnectionResetError(104, "Connection reset by peer"),
                             URLError("refused"), TimeoutError(),
                             HTTPError("url", 503, "Starting", {}, None), []])
    wait_for_api(send, attempts=5)
    assert send.call_count == 5
    assert sleep.call_count == 4


@patch("scripts.check_agent_service.time.sleep")
def test_permanent_reset_preserves_last_error(sleep):
    send = Mock(side_effect=ConnectionResetError())
    with pytest.raises(RuntimeError) as error:
        wait_for_api(send, attempts=3)
    assert isinstance(error.value.__cause__, ConnectionResetError)
    assert send.call_count == 3
    assert sleep.call_count == 2


def test_auth_failure_is_immediate():
    send = Mock(side_effect=HTTPError("url", 401, "Unauthorized", {}, None))
    with pytest.raises(HTTPError):
        wait_for_api(send)
    send.assert_called_once_with("trajectory/history")
