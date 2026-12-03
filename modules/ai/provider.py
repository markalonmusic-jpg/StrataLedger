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


class CutOffError(ProviderError):
    """The reply was cut off at the output limit. Carries the token counts it used, as numbers (build prompt 5)."""

    def __init__(self, message, input_tokens=0, output_tokens=0):
        super().__init__(message)
        self.input_tokens, self.output_tokens = input_tokens, output_tokens


@dataclass(frozen=True)
class ProviderReply:
    text: object            # the raw reply: str or bytes; untrusted
    input_tokens: int = 0
    output_tokens: int = 0

    def __repr__(self):
        return f"ProviderReply(<{len(self.text or '')} characters>, in={self.input_tokens}, out={self.output_tokens})"


CHAT_MAX_TOKENS = 2_000     # one chat round's reply (build prompt 19, Part B; planning figure)
CHAT_ROLES = ("user", "assistant")


def transcript_text(turns):
    """The chat turns as one text, for an agent on this computer that takes a single message (build prompt 19)."""
    return "\n\n".join(f"{'PERSON' if role == 'user' else 'YOU'}: {text}" for role, text in turns)


class ReaderProvider(ABC):
    @abstractmethod
    def read_document(self, schema, file_bytes, mime_type, type_hint, retry_note=None):
        """Send one document with the reply schema; return a ProviderReply. Raise ProviderError on failure.
        `retry_note` is one fixed sentence from validator.RETRY_NOTES on the retry, else None."""

    def read_statement_part(self, schema, file_bytes, mime_type, pages, retry_note=None, page_text=None):
        """One part of a statement: the header when `pages` is None, else the lines on pages (first, last). With
        `page_text` (the part's text, pulled out on this computer) that text is sent in place of the file. Raise
        CutOffError when the reply hit the output limit, ProviderError on any other failure."""
        raise NotImplementedError

    def chat_round(self, instructions, turns):
        """One chat round (build prompt 19, Part B): the fixed instruction and the turns so far, [(role, text)] with
        role "user" or "assistant", starting and ending with "user". No tools, no schema: the reply is plain JSON
        text, read by chat.parse_reply. Returns a ProviderReply; raises ProviderError or CutOffError."""
        raise NotImplementedError


@dataclass(frozen=True)
class FakeCall:
    """What the fake was asked: never the file itself, only its size."""
    schema: dict
    file_size: int
    mime_type: str
    type_hint: object
    pages: object = None       # a statement part's page range
    retry_note: object = None  # the fixed sentence a retry adds
    text_size: object = None   # a statement part sent as text: the text's length, never the text


class FakeProvider(ReaderProvider):
    """Returns canned replies in order, one per call. It records each call and touches no network or file.

    `replies` is a list of ProviderReply, str, or ProviderError (raised when its turn comes). Calling it more often
    than it has replies raises ProviderError, so a test sees an unexpected extra call at once.
    """

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = []
        self.chats = []            # each chat round's turns, as sent (build prompt 19)

    def chat_round(self, instructions, turns):
        self.chats.append(list(turns))
        return self._next(FakeCall({"chat": True}, 0, None, None))

    def read_document(self, schema, file_bytes, mime_type, type_hint, retry_note=None):
        return self._next(FakeCall(schema, len(file_bytes or b""), mime_type, type_hint, None, retry_note))

    def read_statement_part(self, schema, file_bytes, mime_type, pages, retry_note=None, page_text=None):
        return self._next(FakeCall(schema, len(file_bytes or b""), mime_type, None, pages, retry_note,
                                   None if page_text is None else len(page_text)))

    def _next(self, call):
        self.calls.append(call)
        if not self._replies:
            raise ProviderError("The fake provider has no more replies.")
        reply = self._replies.pop(0)
        if isinstance(reply, ProviderError):
            raise reply
        if isinstance(reply, ProviderReply):
            return reply
        return ProviderReply(reply, input_tokens=1000, output_tokens=200)
