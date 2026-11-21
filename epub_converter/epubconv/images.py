"""Image preparation: e-readers want small, baseline JPEGs."""
from __future__ import annotations

import io
from typing import Optional


def sniff(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:2] == b"BM":
        return "bmp"
    return ""


def prepare(data: bytes, limit: Optional[tuple[int, int]]) -> Optional[tuple[bytes, str]]:
    """Return (bytes, extension) of a baseline JPEG scaled to `limit`, or None."""
    if not data:
        return None
    try:
        from PIL import Image, ImageOps
    except ImportError:  # Pillow is optional: pass through the formats every reader knows
        kind = sniff(data)
        return (data, kind) if kind in ("jpg", "png", "gif") else None

    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        try:
            im = ImageOps.exif_transpose(im)
        except Exception:
            pass
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        elif im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        if limit:
            w, h = im.size
            scale = min(limit[0] / w, limit[1] / h, 1.0)
            if scale < 1.0:
                im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85, optimize=True, progressive=False)
        return buf.getvalue(), "jpg"
    except Exception:
        return None
