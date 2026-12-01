"""The provider port for reader calls, and a fake provider for tests (no real adapter in step 1).

A real adapter (prompt 2) implements `ReaderProvider.read_document`: one model call with the JSON schema, the file
sent inline, no tools (contract section 1 items 1 and 2). It returns the raw reply text and token counts; it never
interprets the reply. Everything it returns is untrusted and goes through `validator.validate_reply`.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(Exception):
    """The provider could not answer (offline, refused, timed out). Carries a fixed sentence, never content, and the
    HTTP status number when there was one (build prompt 3, item 5). Nothing else rides along."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ProviderReply:
    text: object            # the raw reply: str or bytes; untrusted
    input_tokens: int = 0
    output_tokens: int = 0

    def __repr__(self):
        return f"ProviderReply(<{len(self.text or '')} characters>, in={self.input_tokens}, out={self.output_tokens})"


class ReaderProvider(ABC):
    @abstractmethod
    def read_document(self, schema, file_bytes, mime_type, type_hint):
        """Send one document with the reply schema; return a ProviderReply. Raise ProviderError on failure."""


@dataclass(frozen=True)
class FakeCall:
    """What the fake was asked: never the file itself, only its size."""
    schema: dict
    file_size: int
    mime_type: str
    type_hint: object


class FakeProvider(ReaderProvider):
    """Returns canned replies in order, one per call. It records each call and touches no network or file.

    `replies` is a list of ProviderReply, str, or ProviderError (raised when its turn comes). Calling it more often
    than it has replies raises ProviderError, so a test sees an unexpected extra call at once.
    """

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = []

    def read_document(self, schema, file_bytes, mime_type, type_hint):
        self.calls.append(FakeCall(schema, len(file_bytes or b""), mime_type, type_hint))
        if not self._replies:
            raise ProviderError("The fake provider has no more replies.")
        reply = self._replies.pop(0)
        if isinstance(reply, ProviderError):
            raise reply
        if isinstance(reply, ProviderReply):
            return reply
        return ProviderReply(reply, input_tokens=1000, output_tokens=200)
