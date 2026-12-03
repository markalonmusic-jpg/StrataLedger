"""The AI assistant's API key (owner A20-Q1; build prompt 2, B3).

The key lives in Windows Credential Manager for this Windows user on this computer, one entry per company, named by
the company's `secret_ref` (the connection row stores only that name and the last 4 characters). `AiKeyStore` takes
the credential calls as an injected object (the app passes `platform_support.CREDENTIALS`), so this package never
imports an OS module (the H1 pattern). `FakeKeyStore` is the in-memory stand-in for tests.

The key is never logged, printed or put in an error message: repr shows only whether a key is saved.
"""
import re

TARGET_PREFIX = "Melara.ai/ai-key/"
_SECRET_REF = re.compile(r"[A-Za-z0-9._-]{1,100}")


def target_for(secret_ref):
    if not isinstance(secret_ref, str) or not _SECRET_REF.fullmatch(secret_ref):
        raise ValueError("secret_ref must be 1 to 100 letters, digits, dots, dashes or underscores")
    return TARGET_PREFIX + secret_ref


def last4_of(key):
    return key[-4:] if isinstance(key, str) and len(key) >= 8 else None


def _check_key(key):
    if not isinstance(key, str) or not key.strip() or any(ch.isspace() for ch in key.strip()):
        raise ValueError("The key must be one word of text")
    return key.strip()


class AiKeyStore:
    """get / set / delete / last4 for one company's key in the credential store."""

    def __init__(self, credentials, secret_ref):
        self._credentials = credentials
        self._target = target_for(secret_ref)

    def __repr__(self):
        return f"AiKeyStore({self._target!r})"

    def get(self):
        return self._credentials.read(self._target)

    def set(self, key):
        self._credentials.write(self._target, _check_key(key))
        return last4_of(_check_key(key))

    def delete(self):
        return bool(self._credentials.delete(self._target))

    def last4(self):
        return last4_of(self.get())

    def has_key(self):
        return bool(self.get())

    __call__ = get          # a store is the GeminiReader's key_source


class FakeKeyStore:
    """In-memory key store for tests: same methods, no OS call."""

    def __init__(self, key=None):
        self._key = key

    def __repr__(self):
        return f"FakeKeyStore(saved={self._key is not None})"

    def get(self):
        return self._key

    def set(self, key):
        self._key = _check_key(key)
        return last4_of(self._key)

    def delete(self):
        had, self._key = self._key is not None, None
        return had

    def last4(self):
        return last4_of(self._key)

    def has_key(self):
        return bool(self._key)

    __call__ = get
