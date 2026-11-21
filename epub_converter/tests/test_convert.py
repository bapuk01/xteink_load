from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import epubcheck_lite as chk  # noqa: E402
import samples  # noqa: E402
from epubconv.convert import convert_file, detect_format, parse_filename  # noqa: E402
from epubconv.model import ConvertError, Meta, Options  # noqa: E402
from epubconv.textutil import decode_text, detect_language, split_paragraphs  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, name: str, data) -> Path:
        p = self.dir / name
        p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return p

    def run_convert(self, name: str, data, options=None, meta=None):
        src = self.put(name, data)
        res = convert_file(src, self.dir / "out", options, meta)
        return res, chk.check(res.path)


class TextUtil(unittest.TestCase):
    def test_decode_encodings(self):
        text = "Привет, мир! Это проверка кодировки. " * 20
        for enc in ("utf-8", "cp1251", "koi8-r", "cp866", "utf-16", "utf-8-sig"):
            got, _ = decode_text(text.encode(enc))
            self.assertEqual(got.lstrip("﻿"), text, enc)

    def test_decode_forced_and_latin(self):
        got, _ = decode_text("naïve café".encode("cp1252"))
        self.assertEqual(got, "naïve café")
        got, enc = decode_text("Привет".encode("cp1251"), forced="cp1251")
        self.assertEqual((got, enc), ("Привет", "cp1251"))

    def test_language(self):
        self.assertEqual(detect_language("Привет, как дела? " * 10), "ru")
        self.assertEqual(detect_language("Привіт, як справи? Їжак і єнот. " * 10), "uk")
        self.assertEqual(detect_language("Hello world, how are you? " * 10), "en")

    def test_unwrap_hard_wrapped(self):
        paras = split_paragraphs(samples.txt_wrapped_ru())
        self.assertIn(samples.RU_PARAS[0], paras)
        self.assertTrue(all(len(p) > 20 or p.startswith(("Глава", "Часовщик")) for p in paras), paras[:5])

    def test_one_line_paragraphs_stay(self):
        paras = split_paragraphs(samples.txt_one_line_paragraphs_ru())
        self.assertIn(samples.RU_PARAS[2], paras)

    def test_dehyphenate(self):
        block = [
            "Это очень длинная строка текста, которая обрывается по-",
            "стоянно на одном и том же месте, потому что так нужно",
            "для проверки склейки слов с переносом в конце строки.",
            "Короткий конец абзаца.",
            "",
        ]
        paras = split_paragraphs("\n".join(block * 6))
        self.assertEqual(len(paras), 6)
        self.assertIn("которая обрывается постоянно на одном", paras[0])

    def test_filename(self):
        self.assertEqual(parse_filename("Толстой - Война и мир"), ("Толстой", "Война и мир"))
        self.assertEqual(parse_filename("Просто_название"), ("", "Просто название"))
        self.assertEqual(parse_filename("a - b - c"), ("", "a - b - c"))


class Formats(Base):
    def test_txt_wrapped_cp1251(self):
        res, s = self.run_convert("Автор Книги - Часовщик.txt", samples.txt_wrapped_ru().encode("cp1251"))
        self.assertEqual(s["meta"]["title"], "Часовщик")
        self.assertEqual(s["meta"]["author"], "Автор Книги")
        self.assertEqual(s["meta"]["language"], "ru")
        self.assertEqual(s["toc_titles"], ["Часовщик", "Глава 1", "Глава 2", "Глава 3"])
        text = chk.all_text(s)
        self.assertIn("Старый мастер сидел у окна", text)
        self.assertNotIn("�", text)

    def test_txt_no_split(self):
        _res, s = self.run_convert("b.txt", samples.txt_wrapped_ru(), Options(split_chapters=False))
        self.assertEqual(len(s["toc"]), 1)

    def test_txt_bare_numbers_and_title_merge(self):
        text = "\n".join(f"{n}\n\nНазвание {n}\n\n" + samples.RU_PARAS[n % 4] + "\n" for n in range(1, 5))
        _res, s = self.run_convert("n.txt", text)
        self.assertEqual(s["toc_titles"][:2], ["1. Название 1", "2. Название 2"])

    def test_txt_large_is_split_into_files(self):
        big = "\n\n".join(samples.RU_PARAS[i % 4] + " " + "слово " * 60 for i in range(900))
        _res, s = self.run_convert("big.txt", big)
        self.assertGreater(s["pages"], 3)
        self.assertEqual(len(s["toc"]), 1)

    def test_html(self):
        res, s = self.run_convert("page.html", samples.html_doc())
        self.assertEqual(s["meta"]["title"], "Тестовая книга")
        self.assertEqual(s["meta"]["author"], "Иван Петров")
        self.assertEqual(s["toc_titles"], ["Тестовая книга", "Первая глава", "Вторая глава"])
        text = chk.all_text(s)
        self.assertNotIn("alert", text)
        self.assertNotIn("color:red", text)
        self.assertIn("внешняя ссылка", text)
        self.assertEqual(len(s["images"]), 1)
        z = s["zip"]
        page = z.read(s["pages_list"][1]).decode()
        self.assertIn('<a href="ch0003.xhtml#c2">', page)  # link rewritten to the chapter file
        self.assertIn("<ul>", page)
        self.assertIn("<pre>", z.read(s["pages_list"][2]).decode())

    def test_html_double_br_makes_paragraph(self):
        _res, s = self.run_convert("br.html", "<html><body><p>один<br><br>два</p></body></html>")
        page = s["zip"].read(s["pages_list"][0]).decode()
        self.assertIn("<p>один</p>", page)
        self.assertIn("<p>два</p>", page)

    def test_markdown(self):
        res, s = self.run_convert("notes.md", samples.md_doc())
        self.assertEqual(s["meta"]["title"], "Заметки")
        self.assertEqual(s["meta"]["author"], "Анна")
        self.assertEqual(s["toc_titles"], ["Заметки", "Раздел один", "Раздел два"])
        page = chk.all_text(s)
        self.assertIn("Текст сноски", page)

    def test_fb2(self):
        res, s = self.run_convert("roman.fb2", samples.fb2_doc())
        self.assertEqual(s["meta"]["title"], "Тестовый роман")
        self.assertEqual(s["meta"]["author"], "Лев Николаевич Толстой")
        self.assertEqual(s["toc_titles"], ["Часть первая", "Глава 1", "Глава 2", "Часть вторая", "Примечания"])
        self.assertTrue(s["cover"])
        self.assertEqual(len(s["images"]), 2)  # picture + cover file
        text = chk.all_text(s)
        self.assertIn("Текст примечания", text)
        self.assertIn("Строка вторая", text)
        # nested TOC: chapters are children of the part
        nav = s["zip"].read("OEBPS/nav.xhtml").decode()
        self.assertIn('<li><a href="text/ch0002.xhtml">Часть первая</a><ol>', nav)
        self.assertIn('<a href="text/ch0003.xhtml">Глава 1</a></li><li><a href="text/ch0004.xhtml">Глава 2</a>', nav)

    def test_fb2_wrong_declared_encoding(self):
        data = samples.fb2_doc("utf-8").replace(b'encoding="utf-8"', b'encoding="windows-1251"')
        _res, s = self.run_convert("x.fb2", data)
        self.assertEqual(s["meta"]["title"], "Тестовый роман")

    def test_fb2_cp1251(self):
        _res, s = self.run_convert("x.fb2", samples.fb2_doc("windows-1251"))
        self.assertEqual(s["meta"]["author"], "Лев Николаевич Толстой")

    def test_fb2_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Толстой - Роман.fb2", samples.fb2_doc())
        res, s = self.run_convert("Толстой - Роман.fb2.zip", buf.getvalue())
        self.assertEqual(res.path.name, "Толстой - Роман.epub")
        self.assertEqual(s["meta"]["title"], "Тестовый роман")

    def test_docx(self):
        res, s = self.run_convert("doc.docx", samples.docx_doc())
        self.assertEqual(s["meta"]["title"], "Заголовок из свойств")
        self.assertEqual(s["meta"]["author"], "Мария")
        # text before the first heading (the "Title" paragraph) becomes a title page entry
        self.assertEqual(s["toc_titles"], ["Заголовок из свойств", "Первая глава", "Вторая глава"])
        z = s["zip"]
        page = z.read(s["pages_list"][1]).decode()
        self.assertIn("<strong>жирный</strong>", page)
        self.assertIn("<em>курсив</em>", page)
        self.assertIn("<ul><li>маркер один</li><li>маркер два</li></ul>", page)
        self.assertIn("<ol><li>номер один</li></ol>", page)
        self.assertNotIn("Оглавление 1", chk.all_text(s))
        self.assertEqual(len(s["images"]), 1)
        self.assertIn("<td>яч1</td>", z.read(s["pages_list"][2]).decode())

    def test_odt(self):
        _res, s = self.run_convert("doc.odt", samples.odt_doc())
        self.assertEqual(s["meta"]["title"], "ODT книга")
        self.assertEqual(s["toc_titles"], ["Глава первая", "Глава вторая"])
        page = s["zip"].read(s["pages_list"][0]).decode()
        self.assertIn("<strong>жирным</strong>", page)
        self.assertIn("<ul><li>пункт</li></ul>", page)

    def test_rtf(self):
        _res, s = self.run_convert("doc.rtf", samples.rtf_doc())
        text = chk.all_text(s)
        self.assertIn("Привет, мир!", text)
        self.assertIn("Unicode: Привет", text)
        self.assertEqual(s["toc_titles"], ["Глава 1", "Глава 2"])
        self.assertNotIn("Arial", text)

    def test_pdf(self):
        def page(n):
            return [
                "Running Title",  # header repeated on every page
                f"Paragraph {n} starts here and it is long enough to wrap around the page edge of",
                "the printed page, and this is its continuation, ending here.",
                f"Second paragraph {n} begins here and runs on and on and on until the end of the",
                "line of this page.",
                str(n),  # page number
            ]

        _res, s = self.run_convert("doc.pdf", samples.pdf_doc([page(1), page(2), page(3)]))
        text = chk.all_text(s)
        self.assertIn("Paragraph 1 starts here", text)
        self.assertIn("of the printed page, and this is its continuation", text.replace("\n", " "))
        self.assertNotIn("Running Title", text)

    def test_pdf_without_text(self):
        data = samples.pdf_doc([[""]])
        with self.assertRaises(ConvertError):
            self.run_convert("scan.pdf", data)

    def test_unknown_extension_is_text(self):
        res, s = self.run_convert("notes.log", "Просто строка лога.\nВторая строка.\n")
        self.assertIn("Просто строка лога.", chk.all_text(s))

    def test_errors(self):
        for name, data, frag in [
            ("a.doc", b"\xd0\xcf\x11\xe0" + b"\0" * 100, ".docx"),
            ("a.bin", b"\x00\x01\x02\x03" * 100, "двоичный"),
            ("a.txt", b"", "не найден текст"),
            ("a.txt", b"   \n\n  \n", "не найден текст"),
        ]:
            with self.assertRaises(ConvertError) as cm:
                self.run_convert(name, data)
            self.assertIn(frag, str(cm.exception))

    def test_corrupted_files_never_crash(self):
        """Damaged docx/odt/pdf/fb2/html must end in a ConvertError or a valid epub, never a traceback."""
        import random

        rnd = random.Random(7)
        seeds = {
            ".docx": samples.docx_doc(), ".odt": samples.odt_doc(), ".fb2": samples.fb2_doc(),
            ".html": samples.html_doc().encode(), ".rtf": samples.rtf_doc(), ".md": samples.md_doc().encode(),
            ".pdf": samples.pdf_doc([["Hello world, this text is long enough to count", "second line of text"]]),
        }
        for ext, data in seeds.items():
            for i in range(25):
                b = bytearray(data)
                for _ in range(rnd.randint(1, 12)):
                    pos = rnd.randrange(len(b))
                    kind = rnd.random()
                    if kind < 0.4:
                        b[pos] = rnd.randrange(256)
                    elif kind < 0.7:
                        del b[pos:pos + rnd.randint(1, 50)]
                    else:
                        b[pos:pos] = bytes(rnd.randrange(256) for _ in range(rnd.randint(1, 20)))
                if rnd.random() < 0.15:
                    b = b[:rnd.randrange(len(b))]
                p = self.put(f"f{i}{ext}", bytes(b))
                try:
                    res = convert_file(p, self.dir / "out")
                except ConvertError:
                    continue
                chk.check(res.path)  # whatever came out must be a sound epub

    def test_detect_format(self):
        self.assertEqual(detect_format("x.txt", samples.docx_doc()), "docx")
        self.assertEqual(detect_format("x", b"%PDF-1.4"), "pdf")
        self.assertEqual(detect_format("x.dat", b"<html><body>hi</body></html>"), "html")


class Meta_and_images(Base):
    def test_overrides_and_cover(self):
        cover = self.put("cover.png", samples.png_bytes((1000, 1500), alpha=True))
        _res, s = self.run_convert(
            "a.txt", samples.txt_wrapped_ru(), meta=Meta("Мой заголовок", "Я Автор", "uk", str(cover))
        )
        self.assertEqual(s["meta"]["title"], "Мой заголовок")
        self.assertEqual(s["meta"]["author"], "Я Автор")
        self.assertEqual(s["meta"]["language"], "uk")
        self.assertEqual(s["cover"], "OEBPS/images/cover.jpg")
        opf = s["zip"].read("OEBPS/content.opf").decode()
        self.assertIn('<meta name="cover" content="cover-image"/>', opf)

    def test_images_are_scaled_baseline_jpeg(self):
        from PIL import Image

        _res, s = self.run_convert("page.html", samples.html_doc().replace("300", "300"))
        data = s["zip"].read(s["images"][0])
        im = Image.open(io.BytesIO(data))
        self.assertEqual(im.format, "JPEG")
        self.assertFalse(im.info.get("progressive") or im.info.get("progression"))

        big = samples.html_doc()
        _r, s2 = self.run_convert("p2.html", big, Options(image_limit=(100, 100)))
        im2 = Image.open(io.BytesIO(s2["zip"].read(s2["images"][0])))
        self.assertLessEqual(max(im2.size), 100)

    def test_no_images_option(self):
        _res, s = self.run_convert("page.html", samples.html_doc(), Options(keep_images=False))
        self.assertEqual(s["images"], [])

    def test_stable_identifier(self):
        _a, s1 = self.run_convert("x.txt", samples.txt_wrapped_ru())
        _b, s2 = self.run_convert("x.txt", samples.txt_wrapped_ru())
        self.assertEqual(s1["meta"]["identifier"], s2["meta"]["identifier"])

    def test_same_name_in_one_batch_does_not_overwrite(self):
        a = self.put("book.txt", "Первая книга. Текст один.\n")
        b = self.put("book.html", "<html><body><p>Вторая книга. Текст два.</p></body></html>")
        reserved: set[str] = set()
        r1 = convert_file(a, self.dir / "out", reserved=reserved)
        r2 = convert_file(b, self.dir / "out", reserved=reserved)
        self.assertEqual((r1.path.name, r2.path.name), ("book.epub", "book (2).epub"))
        self.assertIn("Текст один", chk.all_text(chk.check(r1.path)))
        self.assertIn("Текст два", chk.all_text(chk.check(r2.path)))

    def test_forced_encoding(self):
        data = "Привет, это проверка. Ещё строка.".encode("cp1251")
        _res, s = self.run_convert("x.txt", data, Options(encoding="cp1251"))
        self.assertIn("Привет, это проверка.", chk.all_text(s))


if __name__ == "__main__":
    unittest.main()
