"""Small helpers for building XHTML fragments with lxml."""
from __future__ import annotations

import re

from lxml import etree

# characters that are not allowed in XML 1.0 documents
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")
_NOT_ID = re.compile(r"[^A-Za-z0-9_.-]")

HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")


def clean(s):
    """Remove characters that cannot be stored in an XML document."""
    return _BAD.sub("", s) if s else s


def safe_id(raw: str) -> str:
    """Turn an arbitrary string into a valid, ASCII-only XML id."""
    s = _NOT_ID.sub(lambda m: "_%x_" % ord(m.group()), raw.strip())
    if not s or not (s[0].isalpha() or s[0] == "_"):
        s = "i_" + s
    return s


def el(tag: str, text: str | None = None, cls: str | None = None, **attrs):
    e = etree.Element(tag)
    if text:
        e.text = clean(text)
    if cls:
        e.set("class", cls)
    for k, v in attrs.items():
        if v is not None:
            e.set(k, v)
    return e


def sub(parent, tag: str, text: str | None = None, cls: str | None = None, **attrs):
    e = el(tag, text, cls, **attrs)
    parent.append(e)
    return e


def add_text(parent, s: str | None) -> None:
    """Append text after the last child of `parent` (or into parent.text)."""
    s = clean(s)
    if not s:
        return
    if len(parent):
        last = parent[-1]
        last.tail = (last.tail or "") + s
    else:
        parent.text = (parent.text or "") + s


def text_of(e) -> str:
    """Whitespace-normalised text content of an element."""
    return re.sub(r"\s+", " ", "".join(e.itertext())).strip()


def has_content(e) -> bool:
    """True if the element shows something: text, an image or an anchor."""
    if "".join(e.itertext()).strip():
        return True
    for d in e.iter():
        if d.tag == "img" or d.get("id"):
            return True
    return False
