"""Text helpers: encoding detection, language guess, paragraph and chapter detection."""
from __future__ import annotations

import codecs
import re
from collections import Counter
from typing import Optional

from .model import Chapter
from .xb import clean, el

# ---------------------------------------------------------------- encodings

_BOMS = [
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
]
# the 15 most frequent Russian letters, about three quarters of all letters in real text
_COMMON_RU = frozenset("оеаинтсрвлкмдпуя")
# encodings we trust charset_normalizer to pick (it can guess exotic ones for short texts)
_SANE = ("cp125", "iso8859", "latin", "gb", "big5", "shift", "euc", "cp9", "koi8", "utf")


def _ru_score(s: str) -> float:
    """How much `s` looks like correctly decoded Russian (0..1).

    Mis-decoded text is still Cyrillic, but its letters are not the frequent ones (о, е, а, и, н, т...).
    """
    s = s.lower()
    letters = sum(1 for c in s if c.isalpha())
    cyr = sum(1 for c in s if "Ѐ" <= c <= "ӿ")
    if not letters or cyr < 0.3 * letters:
        return 0.0
    common = sum(1 for c in s if c in _COMMON_RU)
    return common / cyr


def decode_text(data: bytes, forced: Optional[str] = None, hint: Optional[str] = None) -> tuple[str, str]:
    """Decode bytes to str. Returns (text, encoding name).

    `forced` is the user's choice and wins over everything but a BOM,
    `hint` is an encoding declared inside the file (used when UTF-8 fails).
    """
    for bom, enc in _BOMS:
        if data.startswith(bom):
            return data.decode(enc, errors="replace"), enc
    if forced:
        try:
            return data.decode(forced, errors="replace"), forced
        except LookupError:
            pass
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    # mostly UTF-8 with a few broken bytes: plenty of valid multi-byte text, very few errors
    loose = data.decode("utf-8", errors="replace")
    bad = loose.count("�")
    good = sum(1 for c in loose if c > "\x7f" and c != "�")
    if bad <= max(3, len(data) // 2000) and good >= 20 * bad:
        return loose, "utf-8"
    if hint:
        try:
            return data.decode(hint, errors="replace"), hint
        except LookupError:
            pass

    sample = data[:200_000]
    best_enc, best = "cp1251", 0.0
    for enc in ("cp1251", "koi8-r", "cp866"):
        score = _ru_score(sample.decode(enc, errors="replace"))
        if score > best:
            best_enc, best = enc, score
    if best >= 0.6:
        return data.decode(best_enc, errors="replace"), best_enc
    try:
        from charset_normalizer import from_bytes

        m = from_bytes(data).best()
        if m is not None and m.encoding.lower().replace("-", "_").startswith(_SANE):
            return str(m), m.encoding
    except Exception:
        pass
    return data.decode("cp1252", errors="replace"), "cp1252"


# ----------------------------------------------------------------- language


def detect_language(text: str, default: str = "en") -> str:
    sample = text[:60_000]
    cyr = sum(1 for c in sample if "Ѐ" <= c <= "ӿ")
    lat = sum(1 for c in sample if c.isascii() and c.isalpha())
    if cyr > lat and cyr > 0:
        uk = sum(1 for c in sample if c in "іїєґІЇЄҐ")
        be = sum(1 for c in sample if c in "ўЎ")
        if uk >= 5 and uk / cyr > 0.005:
            return "uk"
        if be >= 5 and be / cyr > 0.005:
            return "be"
        return "ru"
    return default


# --------------------------------------------------------------- paragraphs

_SENTENCE_END = tuple(".!?…»\"”):;")
_DASH_START = re.compile(r"^[—–-]\s")


def _percentile(sorted_vals: list[int], q: float) -> int:
    return sorted_vals[min(len(sorted_vals) - 1, int(q * (len(sorted_vals) - 1) + 0.5))]


def _hard_wrap_width(blocks: list[list[str]]) -> Optional[int]:
    """Return the line width if the text looks hard-wrapped, else None."""
    lens = sorted(len(l.strip()) for b in blocks for l in b)
    inner = [len(l.strip()) for b in blocks for l in b[:-1]]
    if len(inner) < 5 or not lens:
        return None
    width = _percentile(lens, 0.9)
    if not 30 <= width <= 250:
        return None
    near = sum(1 for n in inner if n >= 0.8 * width) / len(inner)
    return width if near >= 0.6 else None


def _join_lines(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        if not out:
            out = ln
        elif out.endswith("\xad"):
            out = out[:-1] + ln
        elif len(out) >= 2 and out[-1] == "-" and out[-2].isalpha() and ln[:1].islower():
            out = out[:-1] + ln  # word split by a hyphen at the end of a line
        else:
            out += " " + ln
    return out


def split_paragraphs(text: str, wrapped: Optional[bool] = None) -> list[str]:
    """Split plain text into paragraphs, un-wrapping hard-wrapped lines."""
    text = (
        text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", "\n").replace(" ", "\n")
    ).replace("\f", "\n").replace("\t", "    ")
    blocks: list[list[str]] = []
    cur: list[str] = []
    for ln in text.split("\n"):
        ln = ln.rstrip()
        if ln.strip():
            cur.append(ln)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)

    width = _hard_wrap_width(blocks) if wrapped is None else (_hard_wrap_width(blocks) or 60)
    if wrapped is False or width is None:
        return [l.strip() for b in blocks for l in b]

    indents = Counter(len(l) - len(l.lstrip(" ")) for b in blocks for l in b)
    base = indents.most_common(1)[0][0]
    paras: list[str] = []
    for block in blocks:
        cur_lines: list[str] = []
        prev_short = False
        for ln in block:
            s = ln.strip()
            indented = (len(ln) - len(ln.lstrip(" "))) >= base + 2
            dialogue = bool(_DASH_START.match(s)) and cur_lines and cur_lines[-1].endswith(_SENTENCE_END)
            if cur_lines and (prev_short or indented or dialogue):
                paras.append(_join_lines(cur_lines))
                cur_lines = []
            cur_lines.append(s)
            prev_short = len(s) < 0.75 * width
        if cur_lines:
            paras.append(_join_lines(cur_lines))
    return paras


# ----------------------------------------------------------------- chapters

_NUM_RU = (
    r"перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|одиннадцат|двенадцат|"
    r"тринадцат|четырнадцат|пятнадцат|шестнадцат|семнадцат|восемнадцат|девятнадцат|двадцат|тридцат"
)
_NUM_EN = r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|first|second|third|fourth|fifth"
_NUMBER = rf"(?:\d{{1,4}}|(?-i:[IVXLCDM]{{1,8}})|(?:{_NUM_RU})\w*|(?:{_NUM_EN}))"
_KEYWORD = r"(?:глава|часть|книга|раздел|том|chapter|part|book|section|volume)"
_STRONG = re.compile(
    rf"^(?:{_KEYWORD}\s+{_NUMBER}(?:[\s.:–—)-].{{0,80}})?"
    r"|(?:пролог|эпилог|предисловие|введение|вступление|заключение|послесловие|от автора|"
    r"prologue|epilogue|preface|foreword|introduction|afterword|conclusion))\.?$",
    re.I,
)
_WEAK = re.compile(r"^(?:\d{1,3}|(?-i:[IVXLCDM]{1,8}))[.)]?$")
_BARE = re.compile(rf"^(?:{_KEYWORD}\s+)?{_NUMBER}[.)]?$", re.I)
_SEPARATOR = re.compile(r"^[\s*•·~=_#-]{3,}$")


def find_headings(paras: list[str]) -> dict[int, str]:
    strong: dict[int, str] = {}
    weak: dict[int, str] = {}
    for i, p in enumerate(paras):
        if len(p) > 100:
            continue
        if _STRONG.match(p):
            strong[i] = p
        elif _WEAK.match(p):
            weak[i] = p
    found = dict(strong)
    if len(weak) >= 3:
        found.update(weak)
    return found if len(found) >= 2 else {}


def chapters_from_paragraphs(paras: list[str], split: bool = True) -> list[Chapter]:
    """Build chapters from plain paragraphs, detecting 'Глава N' style headings."""
    heads = find_headings(paras) if split else {}
    chapters: list[Chapter] = []
    cur: Optional[Chapter] = None

    def add_para(ch: Chapter, text: str) -> None:
        text = text.replace("\xad", "")
        if _SEPARATOR.match(text):
            ch.blocks.append(el("p", text.strip(), cls="sep"))
        else:
            ch.blocks.append(el("p", text))

    i = 0
    while i < len(paras):
        p = paras[i]
        if i in heads:
            title = p
            nxt = paras[i + 1] if i + 1 < len(paras) else ""
            if (
                _BARE.match(p)
                and nxt
                and i + 1 not in heads
                and len(nxt) <= 70
                and not nxt.endswith((".", "!", "?", "…", ",", ";", ":"))
                and not _DASH_START.match(nxt)
            ):
                title = f"{p.rstrip('.)')}. {nxt}"
                i += 1
            title = clean(title.replace("\xad", ""))
            cur = Chapter(title, [el("h1", title)], level=1)
            chapters.append(cur)
        else:
            if cur is None:
                cur = Chapter(None, [], level=1)
                chapters.append(cur)
            add_para(cur, p)
        i += 1
    return chapters
