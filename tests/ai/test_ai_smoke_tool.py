"""The hand-run smoke tool refuses to send without --test-data-only. Only the refusal path runs here: no key prompt,
no credential store, no network."""
import getpass
import socket

import pytest

from modules import platform_support
from tools import ai_smoke_read


@pytest.fixture
def nothing_may_happen(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the smoke tool reached for a key, the credential store or the network")
    monkeypatch.setattr(getpass, "getpass", forbidden)
    monkeypatch.setattr(platform_support, "credential_read", forbidden)
    monkeypatch.setattr(platform_support, "credential_write", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


@pytest.mark.parametrize("argv", [["bill.pdf", "--model", "m"], ["--list-models"], []])
def test_without_test_data_only_nothing_is_sent(nothing_may_happen, capsys, argv):
    assert ai_smoke_read.main(argv) == 2
    assert "Nothing was sent" in capsys.readouterr().out


def test_the_tool_builds_in_no_model_and_prints_no_key():
    source = (ai_smoke_read.ROOT / "tools" / "ai_smoke_read.py").read_text(encoding="utf-8")
    assert "gemini-" not in source.lower()
    assert "print(key" not in source and "{key}" not in source
