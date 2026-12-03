"""Build prompt 8, Part B: a PDF statement's text is pulled out on this computer (pdfplumber) and sent in place of the
file, part by part; a part with a page without usable text (a scanned page) goes as the whole file, as before. The
validator, the tie-out and the refusal sentence are unchanged. Every PDF here is made up and built in the test."""
import json
import re
from pathlib import Path

import pytest

from modules.ai import pdf_text as PT
from modules.ai import statement as S
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.instructions import STATEMENT_TEXT_NOTE
from modules.ai.provider import FakeProvider
from modules.ai.statement_fields import header_schema, lines_schema
from tests.ai.test_ai_statement import header

TODAY = "2026-12-01"
ROOT = Path(__file__).resolve().parent.parent.parent


# --- A made-up PDF, built here --------------------------------------------------------------------------------------

def _escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages):
    """`pages` is a list; each item is a list of text lines (a text page) or None (a scanned-style page: one image,
    no text). Returns the bytes of a valid PDF with a correct cross-reference table."""
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    image = bytes(range(64)) * 1
    objects[4] = (b"<< /Type /XObject /Subtype /Image /Width 8 /Height 8 /ColorSpace /DeviceGray "
                  b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(image)) + image + b"\nendstream"
    kids, number = [], 5
    for lines in pages:
        if lines is None:
            content = b"q 400 0 0 500 100 150 cm /Im1 Do Q"
        else:
            body = " T* ".join(f"({_escape(line)}) Tj" for line in lines)
            content = f"BT /F1 11 Tf 14 TL 50 740 Td {body} ET".encode("latin-1")
        objects[number + 1] = b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"
        objects[number] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                           b"/Resources << /Font << /F1 3 0 R >> /XObject << /Im1 4 0 R >> >> >>" % (number + 1))
        kids.append(number)
        number += 2
    objects[2] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(f"{k} 0 R" for k in kids).encode(),
                                                                len(kids))
    out, offsets = bytearray(b"%PDF-1.4\n"), {}
    for n in sorted(objects):
        offsets[n] = len(out)
        out += b"%d 0 obj\n" % n + objects[n] + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offsets[n] for n in sorted(objects))
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def page(n):
    return [f"Made-Up Bank  Statement page {n} of the test", f"11/{n:02d}/2026  Deposit made up  100.00",
            f"11/{n:02d}/2026  Check 10{n}  25.00"]


TEXT_PDF = make_pdf([page(1), page(2), page(3)])
SCAN_PDF = make_pdf([None, None])
MIXED_PDF = make_pdf([page(1), page(2), page(3), None])


# --- The text pulled out -----------------------------------------------------------------------------------------------

def test_each_pages_text_is_pulled_out_and_a_scanned_page_has_none():
    texts = PT.page_texts(MIXED_PDF)
    assert len(texts) == 4 and "Statement page 2" in texts[1] and "Check 103" in texts[2]
    assert [PT.usable(t) for t in texts] == [True, True, True, False]


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.4 made up", TEXT_PDF[:200]])
def test_a_file_that_cannot_be_read_for_text_gives_none_never_an_error(data):
    assert PT.page_texts(data) is None


def test_a_parts_text_marks_each_page_and_any_page_without_text_sends_the_file():
    texts = PT.page_texts(MIXED_PDF)
    text = PT.part_text(texts, (2, 3))
    assert text.startswith("=== Page 2 ===\n") and "=== Page 3 ===\n" in text and "page 1 of" not in text
    assert PT.part_text(texts, (3, 4)) is None and PT.part_text(texts, None) is None      # page 4 is scanned
    assert PT.part_text(texts, (4, 5)) is None and PT.part_text(None, (1, 1)) is None
    assert PT.part_text(PT.page_texts(TEXT_PDF), None).count("=== Page") == 3
    every_page_text = PT.page_texts(TEXT_PDF)                           # three pages, all with text
    assert PT.part_text(every_page_text, (3, 4)) is None and PT.part_text(every_page_text, (4, 4)) is None
    assert PT.part_text(every_page_text, (0, 1)) is None and PT.part_text(every_page_text, (2, 1)) is None


def test_usable_means_enough_letters_or_digits():
    assert not PT.usable("") and not PT.usable(None) and not PT.usable(" . - " * 40)
    assert PT.usable("a" * PT.USABLE_MIN_CHARACTERS) and not PT.usable("a" * (PT.USABLE_MIN_CHARACTERS - 1))


# --- The statement reader sends text, or the file -----------------------------------------------------------------------

def lines_reply(first, last):
    return json.dumps({"type": "bank_statement_lines", "lines": []})


def read(pdf, page_count, parts):
    fake = FakeProvider([header(pages=page_count)] + [lines_reply(*p) for p in parts])
    result = S.read_statement(fake, pdf, "application/pdf", today=TODAY)
    return fake, result


def test_a_text_statement_sends_text_for_every_part():
    fake, result = read(TEXT_PDF, 3, [(1, 3)])
    assert [c.pages for c in fake.calls] == [None, (1, 3)]
    assert all(c.text_size for c in fake.calls)
    assert result.ok and result.statement.page_count == 3                      # opening 1000.00, no lines: ties out


def test_a_scanned_statement_sends_the_file_as_before():
    fake, _ = read(SCAN_PDF, 2, [(1, 2)])
    assert [c.text_size for c in fake.calls] == [None, None]
    assert all(c.file_size == len(SCAN_PDF) for c in fake.calls)


def test_a_mixed_statement_sends_text_only_for_parts_whose_pages_all_have_text(monkeypatch):
    monkeypatch.setattr(S, "PAGES_PER_CALL", 2)
    fake, _ = read(MIXED_PDF, 4, [(1, 2), (3, 4)])
    sent = {c.pages: c.text_size for c in fake.calls}
    assert sent[None] is None                         # the header covers every page, one of them scanned
    assert sent[(1, 2)] and sent[(3, 4)] is None


def test_the_validator_and_refusal_are_unchanged_for_a_text_part():
    """A text part's reply goes through the same validator: a line from a page not asked for is still refused."""
    bad = json.dumps({"type": "bank_statement_lines", "lines": [
        dict(date="2026-11-10", description="x", amount="5.00", direction="in", check_number="", balance_after="",
             page=9)]})
    fake = FakeProvider([header(pages=3), bad, bad])
    result = S.read_statement(fake, TEXT_PDF, "application/pdf", today=TODAY)
    assert result.refusal == S.COULD_NOT_READ and all(c.text_size for c in fake.calls)


# --- The adapters put the text where the file was ------------------------------------------------------------------------

class Wire:
    def __init__(self, body):
        self.body, self.sent = body, []

    def __call__(self, method, url, headers, body, timeout):
        self.sent.append(json.loads(body))
        return 200, self.body


def test_claude_sends_the_note_and_the_text_and_no_document():
    reply = json.dumps({"content": [{"type": "text", "text": json.dumps({"document": json.loads(lines_reply(1, 1))})}],
                        "stop_reason": "end_turn"}).encode()
    wire = Wire(reply)
    ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire).read_statement_part(
        lines_schema(), TEXT_PDF, "application/pdf", (1, 1), page_text="=== Page 1 ===\nmade up")
    content = wire.sent[0]["messages"][0]["content"]
    assert [b["type"] for b in content] == ["text", "text", "text"]
    assert content[0]["text"] == STATEMENT_TEXT_NOTE and content[1]["text"] == "=== Page 1 ===\nmade up"
    assert "document" not in json.dumps(content) and "base64" not in json.dumps(wire.sent[0])


def test_gemini_sends_the_note_and_the_text_and_no_inline_file():
    reply = json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(
        {"document": json.loads(lines_reply(1, 1))})}]}, "finishReason": "STOP"}]}).encode()
    wire = Wire(reply)
    GeminiReader("m-1", FakeKeyStore("k-1"), transport=wire).read_statement_part(
        lines_schema(), TEXT_PDF, "application/pdf", (1, 1), page_text="=== Page 1 ===\nmade up")
    parts = wire.sent[0]["contents"][0]["parts"]
    assert [p.get("text") for p in parts][1:] == [STATEMENT_TEXT_NOTE, "=== Page 1 ===\nmade up"]
    assert "inlineData" not in json.dumps(wire.sent[0])


@pytest.mark.parametrize("adapter", [ClaudeReader, GeminiReader])
def test_without_text_the_file_goes_as_before(adapter):
    wire = Wire(b"{}")
    try:
        adapter("m-1", FakeKeyStore("k-1"), transport=wire).read_statement_part(
            header_schema(), TEXT_PDF, "application/pdf", None)
    except Exception:
        pass                                                   # the reply is not the point here
    sent = json.dumps(wire.sent[0])
    assert STATEMENT_TEXT_NOTE not in sent and ("base64" in sent or "inlineData" in sent)


# --- The dependency -------------------------------------------------------------------------------------------------------

def test_pdfplumber_is_pinned_and_the_installed_version_matches():
    import pdfplumber
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    [pin] = re.findall(r"^pdfplumber==(\S+)\s*$", text, flags=re.M)
    assert pdfplumber.__version__ == pin
