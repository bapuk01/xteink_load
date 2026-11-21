"""Turn a flat list of blocks (with h1..h6 headings) into chapters."""
from __future__ import annotations

from collections import Counter

from .model import Chapter
from .textutil import find_headings
from .xb import HEADINGS, has_content, text_of


def split_level(blocks: list) -> int | None:
    """Pick the heading level at which the document is cut into chapters."""
    counts = Counter(int(b.tag[1]) for b in blocks if b.tag in HEADINGS)
    repeated = sorted(l for l, c in counts.items() if c >= 2)
    if not repeated:
        return None
    return max(repeated[0], min(2, repeated[-1]))


def promote_text_headings(blocks: list) -> None:
    """Documents without real headings: turn 'Глава N' style paragraphs into <h1>."""
    texts = [text_of(b) if b.tag == "p" and b.get("class") != "img" else "" for b in blocks]
    for i in find_headings(texts):
        blocks[i].tag = "h1"
        blocks[i].attrib.pop("class", None)


def chapterize(blocks: list, split: bool = True) -> list[Chapter]:
    if split and split_level(blocks) is None:
        promote_text_headings(blocks)
    level = split_level(blocks) if split else None
    if level is None:
        return [Chapter(None, blocks)] if blocks else []

    chapters: list[Chapter] = []
    cur: Chapter | None = None
    for b in blocks:
        if b.tag in HEADINGS and int(b.tag[1]) <= level:
            cur = Chapter(text_of(b), [b], level=int(b.tag[1]))
            chapters.append(cur)
            continue
        if cur is None:
            cur = Chapter(None, [], level=1)
            chapters.append(cur)
        cur.blocks.append(b)
    # text before the first heading is kept only if it shows something
    if chapters and chapters[0].title is None and not any(has_content(b) for b in chapters[0].blocks):
        chapters.pop(0)
    return chapters
