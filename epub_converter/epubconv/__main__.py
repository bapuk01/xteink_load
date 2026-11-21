"""Command line: python -m epubconv book.txt [more files] [-o OUTDIR]"""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .convert import convert_file
from .model import ConvertError, Meta, Options


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="epubconv", description="Convert text documents to EPUB")
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", "--out", help="output folder (default: next to each source file)")
    ap.add_argument("--title")
    ap.add_argument("--author")
    ap.add_argument("--lang")
    ap.add_argument("--cover", help="cover image file")
    ap.add_argument("--encoding", help="source encoding, e.g. cp1251 (default: detect)")
    ap.add_argument("--no-split", action="store_true", help="do not split into chapters")
    ap.add_argument("--no-images", action="store_true", help="drop pictures")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    opts = Options(split_chapters=not a.no_split, keep_images=not a.no_images, encoding=a.encoding)
    meta = Meta(a.title or "", a.author or "", a.lang or "", a.cover or "")
    failed = 0
    reserved: set[str] = set()
    for f in a.files:
        try:
            r = convert_file(f, a.out, opts, meta, reserved)
            print(f"OK   {f} -> {r.path}  ({r.chapters} гл., {r.images} карт., {r.size // 1024} КБ)")
        except ConvertError as e:
            failed += 1
            print(f"FAIL {f}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
