"""A reply that should be one JSON object: its shape, and the one object it holds (build prompt 14, Part B).

    shape_of(text)    why a reply is not one JSON object, by its SHAPE only (never its text): EMPTY, TEXT_BEFORE,
                      TEXT_AFTER, FENCED, CUT_OFF, MANY_OBJECTS or NO_OBJECT; None when it is one JSON object
    one_object(text)  the text of the one JSON object a reply holds, or None. Accepted: exactly one object, alone,
                      inside one ```json (or ```) fence, or with only blank lines or one short line of prose before
                      and after it. Two objects, or none, are not accepted, so the validator still says "not JSON".

Used for the agents on this computer (Claude Code's plain reply) and the Claude API's plain-JSON fallback; the
validator uses shape_of for its "not JSON" reason, which the smoke tool prints.
"""
import json
import re

EMPTY = "empty"
TEXT_BEFORE = "text before the JSON"
TEXT_AFTER = "text after the JSON"
FENCED = "wrapped in a code fence"
CUT_OFF = "cut off"
MANY_OBJECTS = "more than one JSON object"
NO_OBJECT = "no JSON object"
SHORT_PROSE_CHARS = 200          # "a short line of prose": one line, at most this long
_FENCE_OPEN = re.compile(r"```[A-Za-z]*[ \t]*\Z")
_FENCE_CLOSE = re.compile(r"\A```")
_DECODER = json.JSONDecoder()


def _objects(text):
    """(start, end) of each top-level JSON object found left to right, and whether one runs to the end of the text
    unfinished (a cut-off reply). Scanning stops there, so an inner object of a cut-off reply is never taken for the
    whole; a brace in prose that is not an object is skipped."""
    found, i = [], 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return found, False
        try:
            value, end = _DECODER.raw_decode(text, i)
        except json.JSONDecodeError as error:
            if error.pos >= len(text.rstrip()) - 1 or error.msg.startswith("Unterminated"):
                return found, True
            i += 1
            continue
        except (ValueError, RecursionError):
            i += 1
            continue
        if isinstance(value, dict):
            found.append((i, end))
            i = end
        else:
            i += 1


def _parts(text):
    """(before, object text, after, fenced) for a reply with exactly one object; None otherwise."""
    found, cut = _objects(text)
    if len(found) != 1 or cut:
        return None
    start, end = found[0]
    before, after = text[:start], text[end:]
    fenced = False
    lines_before = before.rstrip().rsplit("\n", 1)
    if _FENCE_OPEN.search(lines_before[-1].strip()) and _FENCE_CLOSE.match(after.strip()):
        fenced = True
        before = lines_before[0] if len(lines_before) == 2 else ""
        after = after.strip()[3:]
    return before.strip(), text[start:end], after.strip(), fenced


def _short(prose):
    return prose == "" or ("\n" not in prose and len(prose) <= SHORT_PROSE_CHARS and "```" not in prose)


def shape_of(text):
    """None when `text` is exactly one JSON object and nothing else; else the shape's name."""
    if not isinstance(text, str) or not text.strip():
        return EMPTY
    stripped = text.strip()
    try:
        whole = json.loads(stripped)
    except (ValueError, RecursionError):
        whole = None
    else:
        return None if isinstance(whole, dict) else NO_OBJECT     # a list, a number, a string: not one object
    found, cut = _objects(stripped)
    if cut:
        return CUT_OFF
    if len(found) > 1:
        return MANY_OBJECTS
    if not found:
        return NO_OBJECT
    before, _, after, fenced = _parts(stripped)
    if fenced:
        return FENCED
    return TEXT_BEFORE if before else TEXT_AFTER if after else NO_OBJECT


def one_object(text):
    """The one JSON object's text when the reply is accepted (see the module note), else None."""
    if not isinstance(text, str) or not text.strip():
        return None
    stripped = text.strip()
    shape = shape_of(stripped)
    if shape is None:
        return stripped
    if shape not in (FENCED, TEXT_BEFORE, TEXT_AFTER):
        return None
    parts = _parts(stripped)
    if parts is None:
        return None
    before, obj, after, _ = parts
    return obj if _short(before) and _short(after) else None
