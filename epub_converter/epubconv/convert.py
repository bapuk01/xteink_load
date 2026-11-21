"""Public entry points: detect the input format, read it, write the EPUB."""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lxml import etree

from .model import Book, ConvertError, Meta, Options, Source
from .readers import docx, fb2, html, md, odt, pdf, rtf, txt
from .textutil import detect_language
from .writer import build_epub
from .xb import has_content

READERS = {
    "txt": txt.read, "md": md.read, "html": html.read, "fb2": fb2.read,
    "docx": docx.read, "odt": odt.read, "rtf": rtf.read, "pdf": pdf.read,
}
FORMAT_NAMES = {
    "txt": "Текст", "md": "Markdown", "html": "HTML", "fb2": "FB2", "docx": "Word", "odt": "ODT",
    "rtf": "RTF", "pdf": "PDF", "zip": "Архив",
}
EXT_FORMAT = {
    ".txt": "txt", ".text": "txt", ".md": "md", ".markdown": "md", ".mkd": "md",
    ".html": "html", ".htm": "html", ".xhtml": "html", ".xht": "html", ".shtml": "html",
    ".fb2": "fb2", ".docx": "docx", ".odt": "odt", ".rtf": "rtf", ".pdf": "pdf", ".zip": "zip",
}
SUPPORTED_EXTENSIONS = tuple(sorted(EXT_FORMAT))

_UNICODE_BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")


@dataclass
class Result:
    path: Path
    title: str
    fmt: str
    chapters: int
    images: int
    size: int


def detect_format(name: str, data: bytes) -> str:
    head = data[:4096]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        raise ConvertError("Это старый бинарный формат (.doc). Откройте файл в Word и сохраните как .docx")
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        raise ConvertError("MOBI/AZW — это уже книга для читалки, а не текст. Конвертируйте из исходного текста")
    if head.startswith(b"PK\x03\x04"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except Exception as e:
            raise ConvertError("Файл-архив повреждён") from e
        if "word/document.xml" in names:
            return "docx"
        if "content.xml" in names and "mimetype" in names:
            return "odt"
        if "META-INF/container.xml" in names:
            raise ConvertError("Файл уже в формате EPUB")
        return "zip"
    ext = Path(name).suffix.lower()
    if ext in EXT_FORMAT and EXT_FORMAT[ext] != "zip":
        return EXT_FORMAT[ext]
    lowered = head.lower()
    if b"<fictionbook" in lowered:
        return "fb2"
    if lowered.lstrip(b"\xef\xbb\xbf \t\r\n").startswith((b"<!doctype html", b"<html")):
        return "html"
    if b"\x00" in head and not head.startswith(_UNICODE_BOMS):
        raise ConvertError("Неизвестный двоичный формат — это не текстовый файл")
    return "txt"  # anything else is treated as plain text


def _fix_zip_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not info.flag_bits & 0x800:  # not flagged as UTF-8: Windows archivers store cp866
        try:
            alt = name.encode("cp437").decode("cp866")
            if re.search("[а-яА-ЯёЁ]", alt):
                return alt
        except UnicodeError:
            pass
    return name


def _unzip_single(data: bytes) -> tuple[str, bytes]:
    z = zipfile.ZipFile(io.BytesIO(data))
    cands = [
        i for i in z.infolist()
        if not i.is_dir() and EXT_FORMAT.get(Path(i.filename).suffix.lower(), "zip") != "zip"
    ]
    if not cands:
        raise ConvertError("В архиве нет поддерживаемых файлов")
    if len(cands) > 1:
        raise ConvertError(f"В архиве несколько документов ({len(cands)}). Распакуйте его и добавьте файлы по одному")
    info = cands[0]
    if info.file_size > 300_000_000:
        raise ConvertError("Файл в архиве слишком большой")
    return Path(_fix_zip_name(info)).name, z.read(info)


def parse_filename(stem: str) -> tuple[str, str]:
    """'Автор - Название' -> (автор, название); otherwise ('', stem)."""
    s = re.sub(r"\s+", " ", stem.replace("_", " ")).strip()
    parts = re.split(r"\s+[-–—]\s+", s)
    if len(parts) == 2 and all(p.strip() for p in parts):
        return parts[0].strip(), parts[1].strip()
    return "", s


def _sample_text(book: Book, limit: int = 60_000) -> str:
    out, n = [], 0
    for ch in book.chapters:
        for b in ch.blocks:
            t = "".join(b.itertext())
            out.append(t)
            n += len(t)
            if n >= limit:
                return " ".join(out)
    return " ".join(out)


def build_book(src: Source, options: Optional[Options] = None, meta: Optional[Meta] = None) -> tuple[Book, str]:
    options = options or Options()
    meta = meta or Meta()
    corrupt = "Файл повреждён или устроен необычно"
    fmt = "zip"
    try:
        fmt = detect_format(src.name, src.data)
        if fmt == "zip":
            name, data = _unzip_single(src.data)
            src = Source(name, data, None)
            fmt = detect_format(name, data)
            if fmt == "zip":
                raise ConvertError("Вложенные архивы не поддерживаются")

        book = Book(options)
        book.uid_seed = hashlib.sha1(src.data).hexdigest()
        READERS[fmt](book, src)
    except ConvertError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, etree.XMLSyntaxError) as e:
        raise ConvertError(f"{corrupt} ({type(e).__name__})") from e
    except Exception as e:
        if fmt in ("docx", "odt", "pdf", "zip"):  # binary containers: garbage in, any error out
            raise ConvertError(f"{corrupt} ({type(e).__name__})") from e
        raise  # text formats: this would be a bug, let it be logged

    if not any(has_content(b) for ch in book.chapters for b in ch.blocks):
        raise ConvertError("В файле не найден текст")

    stem = Path(src.name).stem
    if stem.lower().endswith(".fb2"):
        stem = stem[:-4]
    fn_author, fn_title = parse_filename(stem)
    reader_title = (book.title or "").strip()
    book.title = meta.title.strip() or reader_title or fn_title or "Без названия"
    book.author = meta.author.strip() or (book.author or "").strip() or ("" if reader_title else fn_author)
    lang = (meta.language or book.language or "").strip()
    if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", lang):
        lang = detect_language(_sample_text(book))
    book.language = lang

    if meta.cover_path:
        try:
            data = Path(meta.cover_path).read_bytes()
        except OSError as e:
            raise ConvertError(f"Не удалось открыть обложку: {e.strerror or e}") from e
        if not book.set_cover(data):
            raise ConvertError("Не удалось прочитать картинку обложки")
    return book, fmt


def output_name(src_name: str) -> str:
    stem = Path(src_name).stem
    if stem.lower().endswith(".fb2"):
        stem = stem[:-4]
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip(" .")
    return (stem[:150] or "book") + ".epub"


def _unique(out_path: Path, reserved: set[str]) -> Path:
    """Within one batch two sources may share a name (book.docx + book.pdf): never overwrite each other."""
    cand, n = out_path, 1
    while str(cand).lower() in reserved:
        n += 1
        cand = out_path.with_name(f"{out_path.stem} ({n}){out_path.suffix}")
    reserved.add(str(cand).lower())
    return cand


def convert_file(
    path: str | Path,
    out_dir: Optional[str | Path] = None,
    options: Optional[Options] = None,
    meta: Optional[Meta] = None,
    reserved: Optional[set[str]] = None,
) -> Result:
    """Convert one file. `reserved` collects output paths written during a batch (see _unique)."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ConvertError(f"Не удалось открыть файл: {e.strerror or e}") from e
    src = Source(path.name, data, path.parent)
    book, fmt = build_book(src, options, meta)

    out_dir = Path(out_dir) if out_dir else path.parent
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / output_name(path.name)
        if reserved is not None:
            out_path = _unique(out_path, reserved)
        stats = build_epub(book, out_path)
    except OSError as e:
        raise ConvertError(f"Не удалось сохранить файл: {e.strerror or e}") from e
    return Result(out_path, book.title, fmt, stats["toc"], stats["images"], stats["size"])
