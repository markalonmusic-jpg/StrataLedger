"""The text of a PDF statement, pulled out on this computer before the AI reads it (build prompt 8, Part B; owner
12/01: pdfplumber, MIT licence). A part whose pages all have usable text is sent as that text instead of the file; a
part with any page without usable text (a scanned page) is sent whole, as before.

The text is the statement's own printed text, so it is data in the user's turn exactly as the file was: it goes only
into the request, never into a log, an error or a usage row. Any failure to open or read the file means no text, so
the file is sent as before; nothing here raises to the caller.
"""
import io

USABLE_MIN_CHARACTERS = 20        # letters and digits on a page; fewer is a scanned or empty page
PAGE_MARK = "=== Page {number} ==="


def page_texts(file_bytes):
    """A list with each page's text (page 1 first), or None when the file cannot be read for text."""
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(bytes(file_bytes))) as pdf:
            return [page.extract_text() or "" for page in pdf.pages]
    except Exception:                     # any library or file failure: the file goes whole, as before (expected for a
        return None                       # scanned or damaged PDF, so it is not an error to show or log)


def usable(text):
    return sum(ch.isalnum() for ch in text or "") >= USABLE_MIN_CHARACTERS


def part_text(texts, pages):
    """The text to send for one part, or None to send the file. `pages` is None (the header: every page) or
    (first, last), counting the file's first page as 1. Each page is marked with its number."""
    if not texts:
        return None
    first, last = (1, len(texts)) if pages is None else pages
    if first < 1 or last > len(texts) or first > last:
        return None
    chosen = texts[first - 1:last]
    if not all(usable(text) for text in chosen):
        return None
    return "\n".join(PAGE_MARK.format(number=n) + "\n" + text for n, text in zip(range(first, last + 1), chosen))
