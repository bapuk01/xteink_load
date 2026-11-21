"""A small structural validator for the EPUBs we produce (not a replacement for epubcheck)."""
from __future__ import annotations

import io
import posixpath
import zipfile
from urllib.parse import unquote

from lxml import etree

NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "o": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "x": "http://www.w3.org/1999/xhtml",
    "n": "http://www.daisy.org/z3986/2005/ncx/",
}


def check(path) -> dict:
    """Raise AssertionError on a structural problem, else return a summary."""
    with open(path, "rb") as f:  # read into memory so the file is not locked on Windows
        z = zipfile.ZipFile(io.BytesIO(f.read()))
    infos = z.infolist()
    assert infos[0].filename == "mimetype", "mimetype must be the first entry"
    assert infos[0].compress_type == zipfile.ZIP_STORED, "mimetype must be stored"
    assert z.read("mimetype") == b"application/epub+zip"
    assert z.testzip() is None
    names = {i.filename for i in infos}
    assert len(names) == len(infos), "duplicate zip entries"

    container = etree.fromstring(z.read("META-INF/container.xml"))
    opf_path = container.find(".//c:rootfile", NS).get("full-path")
    opf = etree.fromstring(z.read(opf_path))
    base = posixpath.dirname(opf_path)

    manifest = {}
    for item in opf.findall(".//o:manifest/o:item", NS):
        assert item.get("id") not in manifest, "duplicate manifest id " + item.get("id")
        href = posixpath.normpath(posixpath.join(base, unquote(item.get("href"))))
        assert href in names, "manifest item missing from zip: " + href
        manifest[item.get("id")] = (href, item.get("media-type"), item.get("properties") or "")
    for iid, (href, mt, _p) in manifest.items():
        if mt == "application/xhtml+xml":
            etree.fromstring(z.read(href))  # must be well-formed XML

    spine = [r.get("idref") for r in opf.findall(".//o:spine/o:itemref", NS)]
    assert spine, "empty spine"
    for idref in spine:
        assert idref in manifest, "spine references unknown id " + idref
    assert opf.find(".//o:spine", NS).get("toc") in manifest, "spine toc= must point to the ncx item"

    meta = {
        "title": opf.findtext(".//dc:title", namespaces=NS),
        "author": opf.findtext(".//dc:creator", namespaces=NS),
        "language": opf.findtext(".//dc:language", namespaces=NS),
        "identifier": opf.findtext(".//dc:identifier", namespaces=NS),
    }
    assert meta["title"] and meta["language"] and meta["identifier"]

    # every internal link and image must resolve
    ids_in: dict[str, set[str]] = {}
    pages = [h for h, mt, _ in manifest.values() if mt == "application/xhtml+xml"]
    for href in pages:
        doc = etree.fromstring(z.read(href))
        ids = [e.get("id") for e in doc.iter() if isinstance(e.tag, str) and e.get("id")]
        assert len(ids) == len(set(ids)), f"duplicate ids inside {href}"
        ids_in[href] = set(ids)
    all_ids = {}
    for href, ids in ids_in.items():
        for i in ids:
            assert i not in all_ids, f"id {i} is used in {href} and {all_ids[i]}"
            all_ids[i] = href
    for href in pages:
        doc = etree.fromstring(z.read(href))
        for a in doc.iter("{%s}a" % NS["x"]):
            h = a.get("href")
            if not h:
                continue
            target, _, frag = h.partition("#")
            tpath = posixpath.normpath(posixpath.join(posixpath.dirname(href), target)) if target else href
            assert tpath in names, f"{href}: link to missing file {h}"
            if frag:
                assert frag in ids_in.get(tpath, set()), f"{href}: dangling fragment {h}"
        for img in doc.iter("{%s}img" % NS["x"]):
            ipath = posixpath.normpath(posixpath.join(posixpath.dirname(href), img.get("src")))
            assert ipath in names, f"{href}: missing image {img.get('src')}"

    # table of contents (nav + ncx) must point to real files
    nav_href = [h for h, _m, p in manifest.values() if "nav" in p.split()][0]
    nav = etree.fromstring(z.read(nav_href))
    nav_links = [a.get("href") for a in nav.iter("{%s}a" % NS["x"])]
    ncx_href = manifest[opf.find(".//o:spine", NS).get("toc")][0]
    ncx = etree.fromstring(z.read(ncx_href))
    ncx_links = [c.get("src") for c in ncx.iter("{%s}content" % NS["n"])]
    assert nav_links == ncx_links and nav_links, "nav and ncx disagree"
    for l in nav_links:
        t = posixpath.normpath(posixpath.join(posixpath.dirname(nav_href), l.partition("#")[0]))
        assert t in names, "toc points to missing file " + l

    cover = [h for h, _m, p in manifest.values() if "cover-image" in p.split()]
    return {
        "meta": meta,
        "pages": len(pages),
        "toc": nav_links,
        "toc_titles": [a.text for a in nav.iter("{%s}a" % NS["x"])],
        "images": sorted(n for n in names if "/images/" in n),
        "cover": cover[0] if cover else None,
        "zip": z,
        "pages_list": [manifest[i][0] for i in spine],  # reading order, without nav.xhtml
    }


def page_text(summary: dict, index: int) -> str:
    z = summary["zip"]
    doc = etree.fromstring(z.read(summary["pages_list"][index]))
    return "".join(doc.find("{%s}body" % NS["x"]).itertext())


def all_text(summary: dict) -> str:
    return "\n".join(page_text(summary, i) for i in range(len(summary["pages_list"])))
