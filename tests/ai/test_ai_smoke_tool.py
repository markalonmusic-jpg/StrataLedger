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


def test_each_provider_uses_its_own_stored_key_and_reader(tmp_path, monkeypatch, capsys):
    """--provider claude reads the "<secret-ref>.claude" key and builds a ClaudeReader; nothing reaches the network."""
    from modules.ai import claude as C
    from modules.ai.ai_key import FakeKeyStore
    refs, built = [], []
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: refs.append(ref) or FakeKeyStore("k-1"))

    def fake_reader_for(provider, model, store, **options):
        built.append((provider, model, sorted(options)))
        return C.ClaudeReader(model, store, transport=lambda *a: (401, b""))
    monkeypatch.setattr(ai_smoke_read, "reader_for", fake_reader_for)
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude", "--model", "m-1", str(bill)]) == 1
    assert refs == ["smoke-test.claude"] and built == [("claude", "m-1", [])]
    assert "HTTP status 401" in capsys.readouterr().out
    ai_smoke_read.main(["--test-data-only", "--model", "m-1", str(bill)])
    assert refs[-1] == "smoke-test.gemini" and built[-1] == ("gemini", "m-1", ["schema_style"])
