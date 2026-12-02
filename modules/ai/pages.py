"""How many pages a file has, as far as that can be read without a PDF library."""
import re

_DICT = re.compile(rb"<<[^<>]*>>")
_TYPE_PAGES = re.compile(rb"/Type\s*/Pages\b")
_PARENT = re.compile(rb"/Parent\b")
_COUNT = re.compile(rb"/Count\s+([0-9]{1,6})\b")


def _counts(file_bytes, only_root):
    return [int(c) for d in _DICT.findall(file_bytes)
            if _TYPE_PAGES.search(d) and not (only_root and _PARENT.search(d)) for c in _COUNT.findall(d)]


def visible_page_count(file_bytes):
    """At least this many pages: the largest count in the PDF's page tree, or None when it is stored compressed."""
    counts = _counts(file_bytes, False)
    return max(counts) if counts else None


def known_page_count(file_bytes, mime_type):
    """The file's page count when it is known: 1 for an image, the page tree's root for a PDF that shows it, else None.
    A branch's count is not used here: it can be lower than the file's."""
    if mime_type.startswith("image/"):
        return 1
    return (max(_counts(file_bytes, True), default=0) or None) if mime_type == "application/pdf" else None
