"""The AI key in Windows Credential Manager (build prompt 2, B3)."""
import sys
import uuid

import pytest

from modules import platform_support
from modules.ai.ai_key import TARGET_PREFIX, AiKeyStore, FakeKeyStore, target_for

KEY = "AIzaFAKE-test-key-0000-XYZW"


class FakeCredentials:
    def __init__(self):
        self.store = {}

    def read(self, target):
        return self.store.get(target)

    def write(self, target, secret):
        self.store[target] = secret

    def delete(self, target):
        return self.store.pop(target, None) is not None


def test_one_entry_per_company_named_by_secret_ref():
    creds = FakeCredentials()
    a, b = AiKeyStore(creds, "company-1"), AiKeyStore(creds, "company-2")
    assert a.set(KEY) == "XYZW"
    assert a.get() == KEY and b.get() is None and set(creds.store) == {TARGET_PREFIX + "company-1"}
    assert a.last4() == "XYZW" and a.has_key() and not b.has_key()
    assert a.delete() and not a.delete() and a.get() is None and a.last4() is None


@pytest.mark.parametrize("ref", ["", "a/b", "x" * 101, "company 1", "..\\evil", None])
def test_a_secret_ref_is_a_plain_name(ref):
    with pytest.raises(ValueError):
        target_for(ref)


@pytest.mark.parametrize("key", ["", "   ", "two words", None, 42])
def test_a_key_is_one_word_of_text(key):
    with pytest.raises(ValueError):
        AiKeyStore(FakeCredentials(), "c1").set(key)
    with pytest.raises(ValueError):
        FakeKeyStore().set(key)


def test_a_store_is_the_adapters_key_source_and_never_prints_the_key():
    creds = FakeCredentials()
    store = AiKeyStore(creds, "c1")
    store.set(KEY)
    fake = FakeKeyStore(KEY)
    assert store() == KEY and fake() == KEY
    assert KEY not in repr(store) and KEY not in repr(fake) and "XYZW" not in repr(fake)


def test_the_fake_has_the_same_methods():
    fake = FakeKeyStore()
    assert fake.set(KEY) == "XYZW" and fake.has_key() and fake.last4() == "XYZW"
    assert fake.delete() and not fake.has_key() and not fake.delete()


def test_a_short_key_has_no_last4():
    assert FakeKeyStore("abc").last4() is None


# --- platform_support: the Credential Manager calls ---------------------------------------------------------

def test_off_windows_the_store_fails_with_one_fixed_error(monkeypatch):
    monkeypatch.setattr(platform_support, "IS_WINDOWS", False)
    for call in (lambda: platform_support.credential_read("Melara.ai/x"),
                 lambda: platform_support.credential_write("Melara.ai/x", "secret"),
                 lambda: platform_support.credential_delete("Melara.ai/x")):
        with pytest.raises(platform_support.CredentialStoreError) as caught:
            call()
        assert str(caught.value) == platform_support.CREDENTIAL_STORE_UNAVAILABLE


def test_a_windows_failure_is_the_fixed_error_without_the_secret(monkeypatch, caplog):
    def broken(action, target, secret):
        raise OSError(f"Windows error 5 for {secret}")
    monkeypatch.setattr(platform_support, "IS_WINDOWS", True)
    monkeypatch.setattr(platform_support, "_call_credential", broken)
    with pytest.raises(platform_support.CredentialStoreError) as caught:
        platform_support.credential_write("Melara.ai/x", KEY)
    assert caught.value.__cause__ is None and KEY not in str(caught.value) and KEY not in caplog.text


@pytest.mark.parametrize("target, secret", [("", "s"), ("x" * 257, "s"), ("t", ""), ("t", "x" * 3000), ("t", 5)])
def test_bad_targets_and_secrets_are_refused_before_any_call(target, secret, monkeypatch):
    monkeypatch.setattr(platform_support, "_call_credential", lambda *a: pytest.fail("called"))
    with pytest.raises(ValueError):
        platform_support.credential_write(target, secret)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_a_round_trip_through_the_real_credential_manager():
    """Writes a made-up secret under a unique test target and always removes it."""
    store = AiKeyStore(platform_support.CREDENTIALS, f"suite-test-{uuid.uuid4().hex}")
    try:
        assert store.get() is None
        assert store.set(KEY) == "XYZW"
        assert store.get() == KEY and store.last4() == "XYZW"
        store.set(KEY + "2")
        assert store.get() == KEY + "2"
    finally:
        store.delete()
    assert store.get() is None and store.delete() is False
