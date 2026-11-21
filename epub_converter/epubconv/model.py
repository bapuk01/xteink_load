"""Intermediate representation shared by all readers and the EPUB writer."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import images


class ConvertError(Exception):
    """A problem that should be shown to the user as is."""


@dataclass
class Source:
    """An input document held in memory."""

    name: str  # file name with extension
    data: bytes
    base_dir: Optional[Path] = None  # where relative image links are resolved from


@dataclass
class Options:
    split_chapters: bool = True
    keep_images: bool = True
    image_limit: Optional[tuple[int, int]] = (800, 1200)
    encoding: Optional[str] = None  # None = detect automatically


@dataclass
class Meta:
    """Values entered by the user; empty means 'work it out automatically'."""

    title: str = ""
    author: str = ""
    language: str = ""
    cover_path: str = ""


@dataclass
class Chapter:
    title: Optional[str]  # None = use the book title
    blocks: list  # lxml block-level elements (no namespace)
    level: int = 1
    in_toc: bool = True


class Book:
    def __init__(self, options: Optional[Options] = None):
        self.options = options or Options()
        self.title = ""
        self.author = ""
        self.language = ""
        self.description = ""
        self.chapters: list[Chapter] = []
        self.images: dict[str, bytes] = {}
        self.cover: Optional[tuple[str, bytes]] = None
        self.uid_seed = ""
        self._names: dict[str, str] = {}

    def add_image(self, data: bytes) -> Optional[str]:
        """Store an image and return its file name inside the package."""
        if not self.options.keep_images or not data:
            return None
        key = hashlib.sha1(data).hexdigest()
        if key in self._names:
            return self._names[key]
        res = images.prepare(data, self.options.image_limit)
        if res is None:
            return None
        blob, ext = res
        name = f"img{len(self.images) + 1:04d}.{ext}"
        self.images[name] = blob
        self._names[key] = name
        return name

    def set_cover(self, data: bytes) -> bool:
        res = images.prepare(data, self.options.image_limit)
        if res is None:
            return False
        self.cover = (f"cover.{res[1]}", res[0])
        return True
