"""Word .docx: paragraphs, headings, bold/italic, lists, tables, pictures."""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Optional

from lxml import etree

from ..model import Book, ConvertError, Source
from ..structure import chapterize
from ..xb import add_text, clean, el, has_content, sub

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
V = "{urn:schemas-microsoft-com:vml}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def _on(parent, tag: str) -> bool:
    """Is a boolean property such as <w:b/> switched on?"""
    e = parent.find(W + tag) if parent is not None else None
    if e is None:
        return False
    return (e.get(W + "val") or "true").lower() not in ("0", "false", "off", "none")


def _parse(z: zipfile.ZipFile, name: str):
    try:
        return etree.fromstring(z.read(name), etree.XMLParser(huge_tree=True, resolve_entities=False))
    except (KeyError, etree.XMLSyntaxError):
        return None


class _Docx:
    def __init__(self, book: Book, z: zipfile.ZipFile):
        self.book = book
        self.z = z
        self.rels: dict[str, str] = {}
        rels = _parse(z, "word/_rels/document.xml.rels")
        if rels is not None:
            for r in rels.iter(REL + "Relationship"):
                self.rels[r.get("Id")] = r.get("Target")
        self.styles: dict[str, tuple[str, Optional[int]]] = {}  # id -> (lower name, outline level)
        st = _parse(z, "word/styles.xml")
        if st is not None:
            for s in st.iter(W + "style"):
                name = s.find(W + "name")
                ol = s.find(f"{W}pPr/{W}outlineLvl")
                self.styles[s.get(W + "styleId")] = (
                    (name.get(W + "val") if name is not None else "").lower(),
                    int(ol.get(W + "val")) if ol is not None and (ol.get(W + "val") or "").isdigit() else None,
                )
        self.numbering: dict[tuple[str, str], bool] = {}  # (numId, ilvl) -> is ordered
        nm = _parse(z, "word/numbering.xml")
        if nm is not None:
            abstract = {}
            for an in nm.iter(W + "abstractNum"):
                for lvl in an.iter(W + "lvl"):
                    fmt = lvl.find(W + "numFmt")
                    abstract[(an.get(W + "abstractNumId"), lvl.get(W + "ilvl"))] = (
                        fmt.get(W + "val") if fmt is not None else "decimal"
                    ) != "bullet"
            for num in nm.iter(W + "num"):
                aid = num.find(W + "abstractNumId")
                if aid is None:
                    continue
                for (a, lvl), ordered in abstract.items():
                    if a == aid.get(W + "val"):
                        self.numbering[(num.get(W + "numId"), lvl)] = ordered
        self.title = ""

    # ---- helpers
    def image_for(self, rid: str) -> Optional[str]:
        target = self.rels.get(rid)
        if not target:
            return None
        path = posixpath.normpath(posixpath.join("word", target)) if not target.startswith("/") else target[1:]
        try:
            data = self.z.read(path)
        except KeyError:
            return None
        return self.book.add_image(data)

    def style_info(self, p) -> tuple[str, Optional[int]]:
        ppr = p.find(W + "pPr")
        if ppr is None:
            return "", None
        sid = ppr.find(W + "pStyle")
        name, outline = self.styles.get(sid.get(W + "val") if sid is not None else "", ("", None))
        ol = ppr.find(W + "outlineLvl")
        if ol is not None and (ol.get(W + "val") or "").isdigit():
            outline = int(ol.get(W + "val"))
        return name, outline

    def runs(self, p):
        """Yield ('text', str, fmt) / ('image', name) items of a paragraph in order."""
        for node in p.iter():
            if node.tag == W + "r":
                if any(a.tag == W + "del" for a in node.iterancestors()):
                    continue
                rpr = node.find(W + "rPr")
                va = rpr.find(W + "vertAlign") if rpr is not None else None
                fmt = (
                    _on(rpr, "b"),
                    _on(rpr, "i"),
                    (va.get(W + "val") if va is not None else "") if rpr is not None else "",
                )
                for c in node:
                    if c.tag == W + "t":
                        yield ("text", c.text or "", fmt)
                    elif c.tag == W + "tab":
                        yield ("text", "    ", fmt)
                    elif c.tag in (W + "br", W + "cr"):
                        if c.get(W + "type") != "page":
                            yield ("br",)
                    elif c.tag == W + "noBreakHyphen":
                        yield ("text", "‑", fmt)
                    elif c.tag in (W + "drawing", W + "pict"):
                        if any(True for _ in c.iterancestors(MC + "Fallback")):
                            continue  # duplicate of the picture in mc:Choice
                        for blip in c.iter(A + "blip"):
                            name = self.image_for(blip.get(R + "embed") or "")
                            if name:
                                yield ("image", name)
                        for im in c.iter(V + "imagedata"):
                            name = self.image_for(im.get(R + "id") or "")
                            if name:
                                yield ("image", name)

    def paragraph_blocks(self, p, tag: str = "p", cls: Optional[str] = None) -> list:
        """Convert one <w:p> into 0..n blocks (images split the paragraph)."""
        blocks: list = []
        cur = None  # the block being filled
        target = None  # element that receives text: `cur` or a formatting wrapper inside it
        last_fmt = None
        for item in self.runs(p):
            kind = item[0]
            if kind == "text":
                _, text, fmt = item
                if not text:
                    continue
                if cur is None:
                    cur = el(tag, cls=cls)
                    target = None
                if target is None or fmt != last_fmt:
                    target = cur
                    if fmt[2] == "superscript":
                        target = sub(target, "sup")
                    elif fmt[2] == "subscript":
                        target = sub(target, "sub")
                    if fmt[0]:
                        target = sub(target, "strong")
                    if fmt[1]:
                        target = sub(target, "em")
                    last_fmt = fmt
                add_text(target, text)
            elif kind == "br":
                if cur is not None:
                    etree.SubElement(cur, "br")
                    target = None
            else:  # an image ends the current block and stands on its own
                if cur is not None and has_content(cur):
                    blocks.append(cur)
                cur = target = None
                img = el("p", cls="img")
                sub(img, "img", src=f"../images/{item[1]}", alt="")
                blocks.append(img)
        if cur is not None and has_content(cur):
            blocks.append(cur)
        return blocks

    def list_kind(self, p) -> Optional[tuple[str, str]]:
        ppr = p.find(W + "pPr")
        num = ppr.find(W + "numPr") if ppr is not None else None
        if num is None:
            return None
        nid = num.find(W + "numId")
        if nid is None or nid.get(W + "val") in (None, "0"):
            return None
        ilvl = num.find(W + "ilvl")
        key = (nid.get(W + "val"), ilvl.get(W + "val") if ilvl is not None else "0")
        ordered = self.numbering.get(key, False)
        return ("ol" if ordered else "ul", nid.get(W + "val"))

    def table(self, tbl) -> etree._Element:
        t = el("table")
        for tr in tbl.findall(W + "tr"):
            row = sub(t, "tr")
            for tc in tr.findall(W + "tc"):
                cell = sub(row, "td")
                span = tc.find(f"{W}tcPr/{W}gridSpan")
                if span is not None and (span.get(W + "val") or "").isdigit() and span.get(W + "val") != "1":
                    cell.set("colspan", span.get(W + "val"))
                for p in tc.findall(W + "p"):
                    for b in self.paragraph_blocks(p):
                        if len(cell) or cell.text:
                            etree.SubElement(cell, "br")
                        add_text(cell, b.text)  # paragraphs are inlined, separated by <br/>
                        for ch in list(b):
                            cell.append(ch)
        return t

    def body_blocks(self, body) -> list:
        out: list = []
        cur_list = None
        cur_key = None
        for child in self.flat_children(body):
            if child.tag == W + "tbl":
                cur_list = None
                out.append(self.table(child))
                continue
            if child.tag != W + "p":
                continue
            name, outline = self.style_info(child)
            if name.startswith("toc") or name.startswith("table of contents") or name == "оглавление":
                continue
            lk = self.list_kind(child)
            level = None
            m = re.match(r"^(?:heading|заголовок)\s*(\d)$", name)
            if m:
                level = int(m.group(1))
            elif outline is not None and outline < 9:
                level = outline + 1
            if lk and level is None:
                blocks = self.paragraph_blocks(child)
                if not blocks:
                    continue
                if cur_list is None or cur_key != lk:
                    cur_list = el(lk[0])
                    cur_key = lk
                    out.append(cur_list)
                li = sub(cur_list, "li")
                for b in blocks:
                    if b.tag == "p" and b.get("class") is None:
                        add_text(li, b.text)
                        for ch in list(b):
                            li.append(ch)
                    else:
                        li.append(b)
                continue
            cur_list = None
            if level is not None:
                blocks = self.paragraph_blocks(child, tag=f"h{min(level, 6)}")
                out.extend(blocks)
            elif name == "title":
                blocks = self.paragraph_blocks(child, cls="subtitle")
                if blocks and not self.title:
                    self.title = "".join(blocks[0].itertext()).strip()
                out.extend(blocks)
            elif name == "subtitle":
                out.extend(self.paragraph_blocks(child, cls="subtitle"))
            else:
                jc = child.find(f"{W}pPr/{W}jc")
                center = jc is not None and jc.get(W + "val") == "center"
                out.extend(self.paragraph_blocks(child, cls="sep" if center else None))
        return out

    def flat_children(self, body):
        """Paragraphs and tables in document order, looking inside content controls and revisions."""
        for c in body:
            if c.tag in (W + "sdt",):
                content = c.find(W + "sdtContent")
                if content is not None:
                    yield from self.flat_children(content)
            elif c.tag in (W + "ins", W + "customXml", W + "smartTag"):
                yield from self.flat_children(c)
            else:
                yield c


def read(book: Book, src: Source) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(src.data))
    except zipfile.BadZipFile as e:
        raise ConvertError("Файл повреждён или это не .docx") from e
    doc = _parse(z, "word/document.xml")
    if doc is None:
        raise ConvertError("В файле нет word/document.xml — это не документ Word (.docx)")
    d = _Docx(book, z)
    body = doc.find(W + "body")
    blocks = d.body_blocks(body) if body is not None else []

    core = _parse(z, "docProps/core.xml")
    if core is not None:
        for e in core.iter():
            if isinstance(e.tag, str) and e.text:
                if e.tag.endswith("}title"):
                    book.title = e.text.strip()
                elif e.tag.endswith("}creator"):
                    book.author = e.text.strip()
                elif e.tag.endswith("}language"):
                    book.language = e.text.strip().split("-")[0].lower()
    if not book.title and d.title:
        book.title = d.title
    book.chapters = chapterize(blocks, book.options.split_chapters)
