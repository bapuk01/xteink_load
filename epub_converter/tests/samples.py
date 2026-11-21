"""Builders for small sample documents in every supported format."""
from __future__ import annotations

import base64
import io
import zipfile

from PIL import Image

RU_PARAS = [
    "Это было давным-давно, в одной далёкой стране, где зимы были долгими, а лето коротким и жарким.",
    "Старый мастер сидел у окна и чинил часы. Он не спешил: время, говорил он, любит терпеливых людей.",
    "— Здравствуй, — сказал мальчик, остановившись на пороге. — Ты ведь тот самый часовщик?",
    "Мастер поднял глаза и улыбнулся. Так начиналась их дружба, о которой потом рассказывали по всей округе.",
]


def png_bytes(size=(1600, 2400), color=(200, 30, 30), alpha=False) -> bytes:
    mode = "RGBA" if alpha else "RGB"
    im = Image.new(mode, size, color + ((128,) if alpha else ()))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def wrap(text: str, width: int = 62) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def txt_wrapped_ru() -> str:
    """Hard-wrapped Russian text with 'Глава N' headings, blank lines between paragraphs."""
    out = ["Часовщик", "", ""]
    for n in range(1, 4):
        out += [f"Глава {n}", ""]
        for p in RU_PARAS * 3:
            out += wrap(p) + [""]
    return "\n".join(out)


def txt_one_line_paragraphs_ru() -> str:
    """Every paragraph is a single (long or short) line, indented, no blank lines."""
    long_par = " ".join(RU_PARAS) + " " + " ".join(RU_PARAS)
    out = []
    for n in range(1, 4):
        out.append(f"Глава {n}. Название {n}")
        out += ["    " + p for p in (RU_PARAS[0], long_par, RU_PARAS[2], "— Да.", long_par, RU_PARAS[3])]
    return "\n".join(out)


def html_doc() -> str:
    return """<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>Тестовая книга</title>
<meta name="author" content="Иван Петров"><style>p{color:red}</style><script>alert(1)</script></head>
<body><h1>Тестовая книга</h1>
<h2 id="c1">Первая глава</h2>
<p>Первый абзац с <b>жирным</b> и <i>курсивом</i> и ссылкой <a href="#c2">на вторую главу</a>.</p>
<p>Строка один<br>строка два<br><br>новый абзац после двух br</p>
<ul><li>пункт один</li><li>пункт <em>два</em></li></ul>
<blockquote>Цитата из книги.</blockquote>
<h2 id="c2">Вторая глава</h2>
<p>Текст второй главы.&nbsp;</p><p>&nbsp;</p>
<table><tr><th>Имя</th><th>Возраст</th></tr><tr><td>Аня</td><td>7</td></tr></table>
<pre>код
  с отступом</pre>
<p><img src="data:image/png;base64,%s" alt="рисунок"></p>
<p><a href="http://example.com">внешняя ссылка</a></p>
</body></html>""" % base64.b64encode(png_bytes((300, 200))).decode()


def md_doc() -> str:
    return """---
title: Заметки
author: Анна
lang: ru
---

# Заметки

## Раздел один

Абзац с **жирным** и *курсивом* и `кодом`.

- пункт 1
- пункт 2

1. раз
2. два

## Раздел два

> цитата

| a | b |
|---|---|
| 1 | 2 |

```
print("hi")
```

Сноска[^1].

[^1]: Текст сноски.
"""


def fb2_doc(encoding="utf-8") -> bytes:
    cover = base64.b64encode(png_bytes((600, 900), (30, 30, 200))).decode()
    pic = base64.b64encode(png_bytes((400, 300), (30, 200, 30))).decode()
    xml = f"""<?xml version="1.0" encoding="{encoding}"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info><genre>prose</genre>
<author><first-name>Лев</first-name><middle-name>Николаевич</middle-name><last-name>Толстой</last-name></author>
<book-title>Тестовый роман</book-title><annotation><p>Короткая аннотация.</p></annotation>
<coverpage><image l:href="#cover.png"/></coverpage><lang>ru</lang></title-info></description>
<body><title><p>Тестовый роман</p></title>
<section id="part1"><title><p>Часть первая</p></title>
<section><title><p>Глава 1</p></title><epigraph><p>Эпиграф.</p><text-author>Автор</text-author></epigraph>
<p>Первый абзац<a l:href="#n1" type="note">[1]</a> с <strong>жирным</strong> и <emphasis>курсивом</emphasis>.</p>
<empty-line/><p>Второй абзац.</p>
<poem><stanza><v>Строка первая</v><v>Строка вторая</v></stanza></poem>
<image l:href="#pic.png"/>
</section>
<section><title><p>Глава 2</p></title><p>Текст главы два.</p><cite><p>Цитата</p><text-author>Кто-то</text-author></cite></section>
</section>
<section><title><p>Часть вторая</p></title><p>Короткая часть.</p></section>
</body>
<body name="notes"><title><p>Примечания</p></title><section id="n1"><title><p>1</p></title><p>Текст примечания.</p></section></body>
<binary id="cover.png" content-type="image/png">{cover}</binary>
<binary id="pic.png" content-type="image/png">{pic}</binary>
</FictionBook>"""
    return xml.encode(encoding)


def _zip(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def docx_doc() -> bytes:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ' \
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" ' \
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
    body = """
<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Документ Word</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Первая глава</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Обычный текст, </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>жирный</w:t></w:r>
<w:r><w:t xml:space="preserve"> и </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>курсив</w:t></w:r><w:r><w:t>.</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>маркер один</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>маркер два</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>номер один</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Вторая глава</w:t></w:r></w:p>
<w:p><w:r><w:t>Текст второй главы.</w:t></w:r></w:p>
<w:p><w:r><w:drawing><wp:inline><a:graphic><a:graphicData><a:blip r:embed="rId5"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>яч1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>яч2</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr><w:r><w:t>Оглавление 1</w:t></w:r></w:p>
"""
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document {w}><w:body>{body}</w:body></w:document>'
    styles = f"""<?xml version="1.0" encoding="UTF-8"?><w:styles {w}>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>
<w:style w:type="paragraph" w:styleId="TOC1"><w:name w:val="toc 1"/></w:style></w:styles>"""
    numbering = f"""<?xml version="1.0" encoding="UTF-8"?><w:numbering {w}>
<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>
<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>"""
    rels = """<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>"""
    core = """<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Заголовок из свойств</dc:title><dc:creator>Мария</dc:creator></cp:coreProperties>"""
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "word/document.xml": document, "word/styles.xml": styles, "word/numbering.xml": numbering,
        "word/_rels/document.xml.rels": rels, "word/media/image1.png": png_bytes((500, 400)),
        "docProps/core.xml": core,
    })


def odt_doc() -> bytes:
    ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
          'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
          'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
          'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
          'xmlns:xlink="http://www.w3.org/1999/xlink"')
    content = f"""<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}>
<office:automatic-styles><style:style style:name="B"><style:text-properties fo:font-weight="bold"/></style:style>
<style:style style:name="I"><style:text-properties fo:font-style="italic"/></style:style></office:automatic-styles>
<office:body><office:text>
<text:h text:outline-level="1">Глава первая</text:h>
<text:p>Текст с <text:span text:style-name="B">жирным</text:span> и <text:span text:style-name="I">курсивом</text:span>.</text:p>
<text:list><text:list-item><text:p>пункт</text:p></text:list-item></text:list>
<text:h text:outline-level="1">Глава вторая</text:h>
<text:p>Ещё текст.<text:line-break/>Новая строка.</text:p>
<table:table><table:table-row><table:table-cell><text:p>a</text:p></table:table-cell><table:table-cell><text:p>b</text:p></table:table-cell></table:table-row></table:table>
</office:text></office:body></office:document-content>"""
    meta = """<?xml version="1.0"?><office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta><dc:title>ODT книга</dc:title><dc:creator>Олег</dc:creator></office:meta></office:document-meta>"""
    return _zip({"mimetype": "application/vnd.oasis.opendocument.text", "content.xml": content, "meta.xml": meta})


def rtf_doc() -> bytes:
    # cp1251 text written with \'xx escapes plus one \u-escaped paragraph
    def esc(s: str) -> str:
        return "".join(f"\\'{b:02x}" if b > 127 else ch for ch, b in ((c, c.encode("cp1251")[0]) for c in s))

    parts = ["{\\rtf1\\ansi\\ansicpg1251\\deff0{\\fonttbl{\\f0\\fcharset204 Arial;}}{\\colortbl;\\red0\\green0\\blue0;}",
             "\\pard " + esc("Глава 1") + "\\par ", esc("Привет, мир!") + "\\par ",
             "\\pard Unicode: \\u1055?\\u1088?\\u1080?\\u1074?\\u1077?\\u1090? \\par ",
             esc("Глава 2") + "\\par ", esc("Второй абзац.") + "\\par }"]
    return "".join(parts).encode("ascii")


def pdf_doc(pages: list[list[str]]) -> bytes:
    """A tiny hand-made PDF (Latin text only, Helvetica) - enough to exercise pypdf."""
    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    add(b"<< /Type /Catalog /Pages 2 0 R >>")
    add(b"PLACEHOLDER")  # pages object, patched below
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for lines in pages:
        stream = "BT /F1 12 Tf 14 TL 50 750 Td " + " ".join(f"({l}) Tj T*" for l in lines) + " ET"
        s = stream.encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(s) + s + b"\nendstream")
        page = add(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
            b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (content, font)
        )
        kids.append(page)
    objs[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()
