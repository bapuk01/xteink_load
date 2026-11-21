"""RTF -> plain paragraphs (formatting is dropped, text and encodings are kept)."""
from __future__ import annotations

import re

from ..model import Book, Source
from ..textutil import chapters_from_paragraphs, split_paragraphs

_TOKEN = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|([^\\{}]+)")

# destinations whose content is never shown as body text
_SKIP_DEST = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "headerl",
    "headerr", "footerl", "footerr", "footnote", "themedata", "colorschememapping", "latentstyles",
    "datastore", "listtable", "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "fldinst",
    "private", "bkmkstart", "bkmkend", "shpinst", "operator", "title", "author",
}
_SYMBOLS = {
    "par": "\n", "line": "\n", "sect": "\n", "page": "\n", "tab": "\t", "emdash": "—", "endash": "–",
    "emspace": " ", "enspace": " ", "bullet": "•", "lquote": "‘", "rquote": "’", "ldblquote": "“",
    "rdblquote": "”",
}
_CODEPAGES = {"ansi": 1252, "mac": 10000, "pc": 437, "pca": 850}


def rtf_to_text(data: bytes) -> str:
    s = data.decode("latin-1")
    out: list[str] = []
    stack: list[tuple[bool, int]] = []
    skip, uc = False, 1
    cp = "cp1252"
    seen_cyrillic_charset = False
    pending_skip = 0  # characters to ignore after \uN
    first_group_word = True

    for m in _TOKEN.finditer(s):
        word, num, hexval, sym, brace, text = m.groups()
        if brace == "{":
            stack.append((skip, uc))
            first_group_word = True
            continue
        if brace == "}":
            if stack:
                skip, uc = stack.pop()
            continue
        if text is not None:
            if pending_skip:
                text = text[pending_skip:]
                pending_skip = 0
            if not skip:
                out.append(text.replace("\r", "").replace("\n", ""))
            continue
        if word is not None:
            if word in _SKIP_DEST and first_group_word:
                skip = True
            elif word == "ansicpg" and num:
                cp = f"cp{num}"
            elif word == "fcharset" and num == "204":
                seen_cyrillic_charset = True
            elif word == "uc" and num:
                uc = int(num)
            elif word == "u" and num:
                if not skip:
                    n = int(num)
                    out.append(chr(n + 65536 if n < 0 else n))
                pending_skip = uc
            elif word in _SYMBOLS and not skip:
                out.append(_SYMBOLS[word])
            first_group_word = False
            continue
        if hexval is not None:
            if pending_skip:
                pending_skip -= 1
            elif not skip:
                enc = "cp1251" if seen_cyrillic_charset and cp == "cp1252" else cp
                try:
                    out.append(bytes([int(hexval, 16)]).decode(enc, errors="replace"))
                except LookupError:
                    out.append(bytes([int(hexval, 16)]).decode("cp1252", errors="replace"))
            continue
        if sym is not None:
            if sym == "*":
                skip = True  # \* marks an ignorable destination
            elif sym == "~" and not skip:
                out.append("\u00a0")
            elif sym == "-" and not skip:
                out.append("\u00ad")
            elif sym == "_" and not skip:
                out.append("\u2011")
            elif sym in "{}\\" and not skip:
                out.append(sym)
            elif sym == "\n" or sym == "\r":
                if not skip:
                    out.append("\n")
            first_group_word = False
    return "".join(out)


def read(book: Book, src: Source) -> None:
    text = rtf_to_text(src.data)
    paras = split_paragraphs(text, wrapped=False)
    book.chapters = chapters_from_paragraphs(paras, book.options.split_chapters)
