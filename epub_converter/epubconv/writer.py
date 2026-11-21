"""Build the EPUB package (EPUB 3 with an EPUB 2 compatible NCX table of contents)."""
from __future__ import annotations

import hashlib
import os
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from lxml import etree

from .model import Book, ConvertError
from .xb import HEADINGS, clean

PART_LIMIT = 100_000  # bytes of XHTML per file; keeps small readers fast
_VOID = {"br", "hr", "img"}
_MEDIA = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif"}

CSS = """\
body { margin: 0; padding: 0; line-height: 1.3; }
p { margin: 0; text-indent: 1.2em; }
h1, h2, h3, h4, h5, h6 { text-align: center; text-indent: 0; font-weight: bold;
  margin: 1.4em 0 0.8em 0; page-break-after: avoid; break-after: avoid; }
h1 { font-size: 1.4em; } h2 { font-size: 1.25em; } h3 { font-size: 1.12em; }
h4, h5, h6 { font-size: 1em; }
blockquote { margin: 0.8em 1.5em; }
blockquote p, li p, td p { text-indent: 0; }
ul, ol { margin: 0.5em 0; padding-left: 1.6em; }
li { margin: 0.2em 0; }
pre { white-space: pre-wrap; font-family: monospace; font-size: 0.85em; margin: 0.8em 0; text-indent: 0; }
code { font-family: monospace; }
hr { margin: 1em 20%; border: 0; border-top: 1px solid #888; }
img { max-width: 100%; height: auto; }
table { border-collapse: collapse; margin: 0.8em 0; }
td, th { border: 1px solid #888; padding: 0.2em 0.4em; text-indent: 0; }
p.img { text-indent: 0; text-align: center; margin: 0.8em 0; }
p.sep, p.empty, p.subtitle { text-indent: 0; text-align: center; margin: 0.8em 0; }
p.subtitle { font-weight: bold; }
p.author { text-indent: 0; text-align: right; font-style: italic; }
p.poem-title { text-indent: 0; text-align: center; font-weight: bold; margin: 0.8em 0; }
.poem { margin: 0.8em 1em; }
.poem p { text-indent: 0; }
.stanza { margin: 0.7em 0; }
.epigraph { margin: 1em 1em 1em 20%; font-style: italic; }
.cite { margin: 0.8em 1.5em; }
"""


def _size(e) -> int:
    return len(etree.tostring(e, encoding="utf-8", with_tail=False))


def split_blocks(blocks: list, limit: int = PART_LIMIT) -> list[list]:
    """Split a chapter into parts of about `limit` bytes without orphaning a heading."""
    parts: list[list] = [[]]
    size = 0
    for b in blocks:
        s = _size(b)
        if parts[-1] and size + s > limit:
            carry = []
            if len(parts[-1]) > 1 and parts[-1][-1].tag in HEADINGS:
                carry = [parts[-1].pop()]
            parts.append(carry)
            size = sum(_size(c) for c in carry)
        parts[-1].append(b)
        size += s
    return [p for p in parts if p]


def _serialize(blocks: list) -> str:
    out = []
    for b in blocks:
        for e in b.iter():
            if isinstance(e.tag, str) and e.tag not in _VOID and len(e) == 0 and not e.text:
                e.text = ""  # force <p></p> instead of <p/>, friendlier to old readers
        out.append(etree.tostring(b, encoding="unicode", with_tail=False))
    return "\n".join(out)


def _page(title: str, lang: str, body: str, css: str = "../styles.css") -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'lang="{escape(lang)}" xml:lang="{escape(lang)}">\n<head>\n<meta charset="utf-8"/>\n'
        f"<title>{escape(title)}</title>\n"
        f'<link rel="stylesheet" type="text/css" href="{css}"/>\n'
        f"</head>\n<body>\n{body}\n</body>\n</html>\n"
    )


def _toc_tree(entries: list[tuple[int, str, str]]) -> list[dict]:
    root: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for level, title, href in entries:
        node = {"t": title, "h": href, "c": []}
        while stack and stack[-1][0] >= level:
            stack.pop()
        (stack[-1][1]["c"] if stack else root).append(node)
        stack.append((level, node))
    return root


def _depth(nodes: list[dict]) -> int:
    return 1 + max((_depth(n["c"]) for n in nodes), default=0) if nodes else 0


def _nav_ol(nodes: list[dict]) -> str:
    items = []
    for n in nodes:
        sub = _nav_ol(n["c"]) if n["c"] else ""
        items.append(f'<li><a href={quoteattr(n["h"])}>{escape(n["t"])}</a>{sub}</li>')
    return "<ol>" + "".join(items) + "</ol>"


def _ncx_points(nodes: list[dict], counter: list[int]) -> str:
    out = []
    for n in nodes:
        counter[0] += 1
        n_id = counter[0]
        out.append(
            f'<navPoint id="np{n_id}" playOrder="{n_id}"><navLabel><text>{escape(n["t"])}</text></navLabel>'
            f'<content src={quoteattr(n["h"])}/>{_ncx_points(n["c"], counter)}</navPoint>'
        )
    return "".join(out)


def build_epub(book: Book, out_path: Path) -> dict:
    """Write `book` to `out_path`. Returns a few statistics."""
    title = clean(book.title) or "Без названия"
    lang = book.language or "en"

    # 1. split chapters into files
    files: list[tuple[str, str, list]] = []  # (file name, page title, blocks)
    toc: list[tuple[int, str, str]] = []
    for ch in book.chapters:
        if not ch.blocks:
            continue
        ch_title = clean(ch.title) if ch.title is not None else title
        for i, part in enumerate(split_blocks(ch.blocks)):
            name = f"ch{len(files) + 1:04d}.xhtml"
            files.append((name, ch_title or title, part))
            if i == 0 and ch.in_toc and ch_title:
                toc.append((ch.level, ch_title, f"text/{name}"))
    if not files:
        raise ConvertError("В документе не найден текст")
    if not toc:
        toc.append((1, title, f"text/{files[0][0]}"))

    # 2. resolve internal links: collect ids, then point every '#id' at its file
    id_file: dict[str, str] = {}
    for name, _t, blocks in files:
        for b in blocks:
            for e in b.iter():
                i = e.get("id") if isinstance(e.tag, str) else None
                if not i:
                    continue
                if i in id_file:
                    del e.attrib["id"]  # ids must be unique in the whole book
                else:
                    id_file[i] = name
    for _name, _t, blocks in files:
        for b in blocks:
            for a in b.iter("a"):
                href = a.get("href")
                if href is None:
                    continue
                target = id_file.get(href[1:]) if href.startswith("#") else None
                if target:
                    a.set("href", f"{target}{href}")
                else:
                    del a.attrib["href"]

    # 3. package parts
    uid_src = f"{title}|{book.author}|{book.uid_seed}"
    uid = uuid.uuid5(uuid.NAMESPACE_URL, "epubconv:" + hashlib.sha1(uid_src.encode("utf-8")).hexdigest())
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    manifest = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="css" href="styles.css" media-type="text/css"/>',
    ]
    spine = []
    for name, _t, _b in files:
        item = Path(name).stem
        manifest.append(f'<item id="{item}" href="text/{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="{item}"/>')
    for name in book.images:
        ext = name.rsplit(".", 1)[-1]
        manifest.append(f'<item id="{Path(name).stem}" href="images/{name}" media-type="{_MEDIA[ext]}"/>')
    meta_cover = ""
    if book.cover:
        cname, _ = book.cover
        manifest.append(
            f'<item id="cover-image" href="images/{cname}" media-type="{_MEDIA[cname.rsplit(".", 1)[-1]]}" '
            'properties="cover-image"/>'
        )
        meta_cover = '<meta name="cover" content="cover-image"/>'

    creator = f'<dc:creator id="creator">{escape(clean(book.author))}</dc:creator>' if book.author else ""
    descr = f"<dc:description>{escape(clean(book.description))}</dc:description>" if book.description else ""
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{escape(lang)}">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="bookid">urn:uuid:{uid}</dc:identifier>\n'
        f"<dc:title>{escape(title)}</dc:title>\n{creator}\n"
        f"<dc:language>{escape(lang)}</dc:language>\n{descr}\n"
        f'<meta property="dcterms:modified">{modified}</meta>\n{meta_cover}\n'
        "</metadata>\n<manifest>\n" + "\n".join(manifest) + "\n</manifest>\n"
        '<spine toc="ncx">\n' + "\n".join(spine) + "\n</spine>\n</package>\n"
    )

    tree = _toc_tree(toc)
    nav = _page(
        title,
        lang,
        f'<nav epub:type="toc" id="toc"><h1>{"Содержание" if lang.startswith(("ru", "uk", "be")) else "Contents"}</h1>'
        f"{_nav_ol(tree)}</nav>",
        css="styles.css",
    )
    ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n<head>\n'
        f'<meta name="dtb:uid" content="urn:uuid:{uid}"/>\n<meta name="dtb:depth" content="{_depth(tree)}"/>\n'
        '<meta name="dtb:totalPageCount" content="0"/>\n<meta name="dtb:maxPageNumber" content="0"/>\n</head>\n'
        f"<docTitle><text>{escape(title)}</text></docTitle>\n"
        + (f"<docAuthor><text>{escape(clean(book.author))}</text></docAuthor>\n" if book.author else "")
        + f"<navMap>{_ncx_points(tree, [0])}</navMap>\n</ncx>\n"
    )
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>\n'
        "</container>\n"
    )

    # 4. zip (mimetype first and stored, as the spec demands)
    out_path = Path(out_path)
    tmp = out_path.with_name(out_path.name + ".part")
    now = time.localtime()[:6]
    try:
        with zipfile.ZipFile(tmp, "w") as z:
            zi = zipfile.ZipInfo("mimetype", date_time=now)
            zi.compress_type = zipfile.ZIP_STORED
            z.writestr(zi, "application/epub+zip")

            def add(name: str, data) -> None:
                info = zipfile.ZipInfo(name, date_time=now)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                z.writestr(info, data.encode("utf-8") if isinstance(data, str) else data)

            add("META-INF/container.xml", container)
            add("OEBPS/content.opf", opf)
            add("OEBPS/nav.xhtml", nav)
            add("OEBPS/toc.ncx", ncx)
            add("OEBPS/styles.css", CSS)
            for name, page_title, blocks in files:
                add(f"OEBPS/text/{name}", _page(page_title, lang, _serialize(blocks)))
            for name, data in book.images.items():
                add(f"OEBPS/images/{name}", data)
            if book.cover:
                add(f"OEBPS/images/{book.cover[0]}", book.cover[1])
        os.replace(tmp, out_path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return {"files": len(files), "toc": len(toc), "images": len(book.images), "size": out_path.stat().st_size}
