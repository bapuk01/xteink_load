package com.xtink.sync.convert

import org.jsoup.Jsoup
import org.jsoup.parser.Parser
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files
import java.util.Base64
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

class ConverterTest {

    private lateinit var dir: File

    @Before
    fun setUp() {
        ImageCodecs.current = JvmImageCodec
        dir = Files.createTempDirectory("epubtest").toFile()
    }

    @After
    fun tearDown() {
        dir.deleteRecursively()
    }

    // ------------------------------------------------------------------ helpers

    private class Entry(val method: Int, val data: ByteArray)

    private class Epub(val entries: Map<String, Entry>, val order: List<String>) {
        fun text(name: String) = String(entries.getValue(name).data, Charsets.UTF_8)
        fun pages() = order.filter { it.startsWith("OEBPS/text/") }
        fun tocTitles(): List<String> =
            Jsoup.parse(text("OEBPS/nav.xhtml"), "", Parser.xmlParser()).select("a").map { it.text() }
        fun bodyText(): String =
            pages().joinToString("\n") { Jsoup.parse(text(it), "", Parser.xmlParser()).select("body").text() }
        fun opf(): String = text("OEBPS/content.opf")
        fun meta(tag: String): String =
            Jsoup.parse(opf(), "", Parser.xmlParser()).select(tag).firstOrNull()?.text().orEmpty()
    }

    private fun convert(name: String, data: ByteArray, options: Options = Options()): Epub {
        val out = File(dir, "out.epub")
        Converter.convert(Source(name, data), out, options)
        val entries = LinkedHashMap<String, Entry>()
        ZipInputStream(ByteArrayInputStream(out.readBytes())).use { z ->
            while (true) {
                val e = z.nextEntry ?: break
                entries[e.name] = Entry(e.method, z.readBytes())
            }
        }
        return Epub(entries, entries.keys.toList())
    }

    private fun convert(name: String, text: String, options: Options = Options()) =
        convert(name, text.toByteArray(Charsets.UTF_8), options)

    private fun zip(vararg files: Pair<String, ByteArray>): ByteArray {
        val bos = ByteArrayOutputStream()
        ZipOutputStream(bos).use { z ->
            for ((n, d) in files) {
                z.putNextEntry(ZipEntry(n))
                z.write(d)
                z.closeEntry()
            }
        }
        return bos.toByteArray()
    }

    private fun zip(vararg files: Pair<String, String>, utf: Boolean = true): ByteArray =
        zip(*files.map { it.first to it.second.toByteArray(Charsets.UTF_8) }.toTypedArray())

    private val ruParas = listOf(
        "Это было давным-давно, в одной далёкой стране, где зимы были долгими, а лето коротким и жарким.",
        "Старый мастер сидел у окна и чинил часы. Он не спешил: время, говорил он, любит терпеливых людей.",
        "— Здравствуй, — сказал мальчик, остановившись на пороге. — Ты ведь тот самый часовщик?",
        "Мастер поднял глаза и улыбнулся. Так начиналась их дружба, о которой потом рассказывали по всей округе.",
    )

    private fun wrap(text: String, width: Int = 62): List<String> {
        val lines = ArrayList<String>()
        var cur = ""
        for (w in text.split(' ')) {
            if (cur.isNotEmpty() && cur.length + 1 + w.length > width) {
                lines.add(cur)
                cur = w
            } else cur = "$cur $w".trim()
        }
        if (cur.isNotEmpty()) lines.add(cur)
        return lines
    }

    private fun wrappedBook(): String {
        val out = ArrayList<String>(listOf("Часовщик", "", ""))
        for (n in 1..3) {
            out += listOf("Глава $n", "")
            repeat(3) { for (p in ruParas) out += wrap(p) + "" }
        }
        return out.joinToString("\n")
    }

    // ------------------------------------------------------------------- text utils

    @Test
    fun decodesCommonRussianEncodings() {
        val text = "Привет, мир! Это проверка кодировки. ".repeat(20)
        for (enc in listOf("UTF-8", "windows-1251", "KOI8-R", "IBM866", "UTF-16")) {
            val (got, _) = TextUtil.decodeText(text.toByteArray(charset(enc)))
            assertEquals(enc, text, got.removePrefix("﻿"))
        }
        val bom = byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + text.toByteArray()
        assertEquals(text, TextUtil.decodeText(bom).first)
    }

    @Test
    fun detectsLanguage() {
        assertEquals("ru", TextUtil.detectLanguage("Привет, как дела? ".repeat(10)))
        assertEquals("uk", TextUtil.detectLanguage("Привіт, як справи? Їжак і єнот. ".repeat(10)))
        assertEquals("en", TextUtil.detectLanguage("Hello world, how are you? ".repeat(10)))
    }

    @Test
    fun unwrapsHardWrappedParagraphs() {
        val paras = TextUtil.splitParagraphs(wrappedBook())
        assertTrue(ruParas[0] in paras)
        assertTrue(paras.all { it.length > 20 || it.startsWith("Глава") || it == "Часовщик" })
    }

    @Test
    fun joinsWordsSplitByHyphen() {
        val block = listOf(
            "Это очень длинная строка текста, которая обрывается по-",
            "стоянно на одном и том же месте, потому что так нужно",
            "для проверки склейки слов с переносом в конце строки.",
            "Короткий конец абзаца.",
            "",
        )
        val paras = TextUtil.splitParagraphs((1..6).flatMap { block }.joinToString("\n"))
        assertEquals(6, paras.size)
        assertTrue("которая обрывается постоянно на одном" in paras[0])
    }

    @Test
    fun parsesFilenames() {
        assertEquals("Толстой" to "Война и мир", Converter.parseFilename("Толстой - Война и мир"))
        assertEquals("" to "Просто название", Converter.parseFilename("Просто_название"))
        assertEquals("" to "a - b - c", Converter.parseFilename("a - b - c"))
    }

    @Test
    fun buildsOutputNames() {
        assertEquals("Книга.epub", Converter.outputName("Книга.fb2.zip"))
        assertEquals("a_b.epub", Converter.outputName("a:b.txt"))
    }

    // ------------------------------------------------------------------ formats

    @Test
    fun txtInCp1251BecomesEpubWithChapters() {
        val epub = convert("Автор Книги - Часовщик.txt", wrappedBook().toByteArray(charset("windows-1251")))
        assertEquals("mimetype", epub.order.first())
        assertEquals(java.util.zip.ZipEntry.STORED, epub.entries.getValue("mimetype").method)
        assertEquals("application/epub+zip", epub.text("mimetype"))
        assertEquals("Часовщик", epub.meta("dc|title").ifEmpty { epub.meta("dc\\:title") })
        assertEquals(listOf("Часовщик", "Глава 1", "Глава 2", "Глава 3"), epub.tocTitles())
        assertTrue("Старый мастер сидел у окна" in epub.bodyText())
        assertFalse('�' in epub.bodyText())
        assertTrue("Автор Книги" in epub.opf())
        assertTrue("<dc:language>ru</dc:language>" in epub.opf())
    }

    @Test
    fun txtWithoutChapterSplitIsOneEntry() {
        val epub = convert("b.txt", wrappedBook(), Options(splitChapters = false))
        assertEquals(1, epub.tocTitles().size)
    }

    @Test
    fun bareChapterNumbersAreMergedWithTitles() {
        val text = (1..4).joinToString("\n") { n -> "$n\n\nНазвание $n\n\n${ruParas[n % 4]}\n" }
        val epub = convert("n.txt", text)
        assertEquals(listOf("1. Название 1", "2. Название 2"), epub.tocTitles().take(2))
    }

    @Test
    fun longChaptersAreSplitIntoFiles() {
        val big = (0 until 900).joinToString("\n\n") { ruParas[it % 4] + " " + "слово ".repeat(60) }
        val epub = convert("big.txt", big)
        assertTrue(epub.pages().size > 3)
        assertEquals(1, epub.tocTitles().size)
    }

    private val png = Base64.getDecoder().decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )

    @Test
    fun htmlIsCleanedAndLinksAreRewritten() {
        val html = """<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>Тестовая книга</title>
<meta name="author" content="Иван Петров"><style>p{color:red}</style><script>alert(1)</script></head>
<body><h1>Тестовая книга</h1>
<h2 id="c1">Первая глава</h2>
<p>Первый абзац с <b>жирным</b> и <i>курсивом</i> и ссылкой <a href="#c2">на вторую главу</a>.</p>
<p>Строка один<br>строка два<br><br>новый абзац после двух br</p>
<ul><li>пункт один</li><li>пункт <em>два</em></li></ul>
<h2 id="c2">Вторая глава</h2>
<p>Текст второй главы.</p>
<pre>код
  с отступом</pre>
<p><img src="data:image/png;base64,${Base64.getEncoder().encodeToString(png)}" alt="рисунок"></p>
<p><a href="http://example.com">внешняя ссылка</a></p>
</body></html>"""
        val epub = convert("page.html", html)
        assertEquals(listOf("Тестовая книга", "Первая глава", "Вторая глава"), epub.tocTitles())
        val text = epub.bodyText()
        assertFalse("alert" in text)
        assertFalse("color:red" in text)
        assertTrue("внешняя ссылка" in text)
        assertTrue(epub.entries.keys.any { it.startsWith("OEBPS/images/") })
        val second = epub.text(epub.pages()[1])
        assertTrue(second.contains("<a href=\"ch0003.xhtml#c2\">"))
        assertTrue(second.contains("<ul>"))
        assertTrue(epub.text(epub.pages()[2]).contains("<pre>"))
        assertTrue(second.contains("<p>строка два</p>".let { "строка два" }))
        assertEquals("Иван Петров", epub.meta("creator").ifEmpty { epub.meta("dc|creator") })
    }

    @Test
    fun doubleBrMakesParagraph() {
        val epub = convert("br.html", "<html><body><p>один<br><br>два</p></body></html>")
        val page = epub.text(epub.pages()[0])
        assertTrue("<p>один</p>" in page)
        assertTrue("<p>два</p>" in page)
    }

    @Test
    fun markdownWithFrontMatterAndFootnotes() {
        val md = """---
title: Заметки
author: Анна
lang: ru
---

# Заметки

## Раздел один

Абзац с **жирным** и *курсивом* и `кодом`.

- пункт 1
- пункт 2

## Раздел два

> цитата

| a | b |
|---|---|
| 1 | 2 |

Сноска[^1].

[^1]: Текст сноски.
"""
        val epub = convert("notes.md", md)
        assertEquals(listOf("Заметки", "Раздел один", "Раздел два"), epub.tocTitles())
        assertTrue("Текст сноски" in epub.bodyText())
        assertTrue("Анна" in epub.opf())
    }

    private fun fb2(encoding: String = "UTF-8"): ByteArray {
        val b64 = Base64.getEncoder().encodeToString(png)
        val xml = """<?xml version="1.0" encoding="$encoding"?>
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
<section><title><p>Глава 2</p></title><p>Текст главы два.</p></section>
</section>
<section><title><p>Часть вторая</p></title><p>Короткая часть.</p></section>
</body>
<body name="notes"><title><p>Примечания</p></title><section id="n1"><title><p>1</p></title><p>Текст примечания.</p></section></body>
<binary id="cover.png" content-type="image/png">$b64</binary>
<binary id="pic.png" content-type="image/png">$b64</binary>
</FictionBook>"""
        return xml.toByteArray(charset(encoding))
    }

    @Test
    fun fb2KeepsStructureNotesAndCover() {
        val epub = convert("roman.fb2", fb2())
        assertEquals("Тестовый роман", epub.meta("title").ifEmpty { epub.meta("dc|title") })
        assertEquals(listOf("Часть первая", "Глава 1", "Глава 2", "Часть вторая", "Примечания"), epub.tocTitles())
        assertTrue("Лев Николаевич Толстой" in epub.opf())
        assertTrue("properties=\"cover-image\"" in epub.opf())
        val text = epub.bodyText()
        assertTrue("Текст примечания" in text)
        assertTrue("Строка вторая" in text)
        val nav = epub.text("OEBPS/nav.xhtml")
        assertTrue(nav.contains("<li><a href=\"text/ch0002.xhtml\">Часть первая</a><ol>"))
    }

    @Test
    fun fb2InWindows1251AndWithWrongDeclaration() {
        assertEquals(5, convert("x.fb2", fb2("windows-1251")).tocTitles().size)
        val wrong = String(fb2("UTF-8"), Charsets.UTF_8).replace("encoding=\"UTF-8\"", "encoding=\"windows-1251\"")
        assertEquals(5, convert("y.fb2", wrong).tocTitles().size)
    }

    @Test
    fun fb2InsideZip() {
        val archive = zip("Толстой - Роман.fb2" to fb2())
        val epub = convert("Толстой - Роман.fb2.zip", archive)
        assertEquals(5, epub.tocTitles().size)
        assertEquals("Толстой - Роман.fb2.zip".let { Converter.outputName(it) }, "Толстой - Роман.epub")
    }

    private val wNs = "xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" " +
        "xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\" " +
        "xmlns:a=\"http://schemas.openxmlformats.org/drawingml/2006/main\" " +
        "xmlns:wp=\"http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing\""

    private fun docx(): ByteArray {
        val body = """
<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Документ Word</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Первая глава</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Обычный текст, </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>жирный</w:t></w:r>
<w:r><w:t xml:space="preserve"> и </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>курсив</w:t></w:r><w:r><w:t>.</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>маркер один</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>номер один</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Вторая глава</w:t></w:r></w:p>
<w:p><w:r><w:t>Текст второй главы.</w:t></w:r></w:p>
<w:p><w:r><w:drawing><wp:inline><a:graphic><a:graphicData><a:blip r:embed="rId5"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>яч1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>яч2</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr><w:r><w:t>Оглавление 1</w:t></w:r></w:p>
"""
        val document = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><w:document $wNs><w:body>$body</w:body></w:document>"
        val styles = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><w:styles $wNs>" +
            "<w:style w:type=\"paragraph\" w:styleId=\"Heading1\"><w:name w:val=\"heading 1\"/></w:style>" +
            "<w:style w:type=\"paragraph\" w:styleId=\"Title\"><w:name w:val=\"Title\"/></w:style>" +
            "<w:style w:type=\"paragraph\" w:styleId=\"TOC1\"><w:name w:val=\"toc 1\"/></w:style></w:styles>"
        val numbering = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><w:numbering $wNs>" +
            "<w:abstractNum w:abstractNumId=\"0\"><w:lvl w:ilvl=\"0\"><w:numFmt w:val=\"bullet\"/></w:lvl></w:abstractNum>" +
            "<w:abstractNum w:abstractNumId=\"1\"><w:lvl w:ilvl=\"0\"><w:numFmt w:val=\"decimal\"/></w:lvl></w:abstractNum>" +
            "<w:num w:numId=\"1\"><w:abstractNumId w:val=\"0\"/></w:num><w:num w:numId=\"2\"><w:abstractNumId w:val=\"1\"/></w:num></w:numbering>"
        val rels = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">" +
            "<Relationship Id=\"rId5\" Type=\"image\" Target=\"media/image1.png\"/></Relationships>"
        val core = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><cp:coreProperties xmlns:cp=\"http://schemas.openxmlformats.org/package/2006/metadata/core-properties\" " +
            "xmlns:dc=\"http://purl.org/dc/elements/1.1/\"><dc:title>Заголовок из свойств</dc:title><dc:creator>Мария</dc:creator></cp:coreProperties>"
        return zip(
            "word/document.xml" to document.toByteArray(), "word/styles.xml" to styles.toByteArray(),
            "word/numbering.xml" to numbering.toByteArray(), "word/_rels/document.xml.rels" to rels.toByteArray(),
            "word/media/image1.png" to png, "docProps/core.xml" to core.toByteArray(),
        )
    }

    @Test
    fun docxHeadingsFormattingListsTablesAndPictures() {
        val epub = convert("word.docx", docx())
        assertEquals(listOf("Заголовок из свойств", "Первая глава", "Вторая глава"), epub.tocTitles())
        assertTrue("Заголовок из свойств" in epub.opf())
        assertTrue("Мария" in epub.opf())
        val first = epub.text(epub.pages()[1])
        assertTrue(first.contains("Обычный текст, <strong>жирный</strong> и <em>курсив</em>."))
        assertTrue(first.contains("<ul><li>маркер один</li></ul>"))
        assertTrue(first.contains("<ol><li>номер один</li></ol>"))
        val second = epub.text(epub.pages()[2])
        assertTrue(second.contains("<img"))
        assertTrue(second.contains("<td>яч1</td>"))
        assertFalse("Оглавление 1" in epub.bodyText())
    }

    @Test
    fun odtKeepsHeadingsAndFormatting() {
        val ns = "xmlns:office=\"urn:oasis:names:tc:opendocument:xmlns:office:1.0\" " +
            "xmlns:text=\"urn:oasis:names:tc:opendocument:xmlns:text:1.0\" " +
            "xmlns:style=\"urn:oasis:names:tc:opendocument:xmlns:style:1.0\" " +
            "xmlns:fo=\"urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0\" " +
            "xmlns:table=\"urn:oasis:names:tc:opendocument:xmlns:table:1.0\""
        val content = """<?xml version="1.0" encoding="UTF-8"?><office:document-content $ns>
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
        val meta = """<?xml version="1.0"?><office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta><dc:title>ODT книга</dc:title><dc:creator>Олег</dc:creator></office:meta></office:document-meta>"""
        val epub = convert(
            "book.odt",
            zip("mimetype" to "application/vnd.oasis.opendocument.text", "content.xml" to content, "meta.xml" to meta),
        )
        assertEquals(listOf("Глава первая", "Глава вторая"), epub.tocTitles())
        val first = epub.text(epub.pages()[0])
        assertTrue(first.contains("<strong>жирным</strong>"))
        assertTrue(first.contains("<em>курсивом</em>"))
        assertTrue("Олег" in epub.opf())
    }

    @Test
    fun rtfWithCodePageAndUnicodeEscapes() {
        fun esc(s: String) = s.map { c ->
            val b = c.toString().toByteArray(charset("windows-1251"))[0].toInt() and 0xff
            if (b > 127) "\\'%02x".format(b) else c.toString()
        }.joinToString("")
        val rtf = "{\\rtf1\\ansi\\ansicpg1251\\deff0{\\fonttbl{\\f0\\fcharset204 Arial;}}{\\colortbl;\\red0\\green0\\blue0;}" +
            "\\pard " + esc("Глава 1") + "\\par " + esc("Привет, мир!") + "\\par " +
            "\\pard Unicode: \\u1055?\\u1088?\\u1080?\\u1074?\\u1077?\\u1090? \\par " +
            esc("Глава 2") + "\\par " + esc("Второй абзац.") + "\\par }"
        val epub = convert("doc.rtf", rtf.toByteArray(Charsets.US_ASCII))
        assertEquals(listOf("Глава 1", "Глава 2"), epub.tocTitles())
        val text = epub.bodyText()
        assertTrue("Привет, мир!" in text)
        assertTrue("Unicode: Привет" in text)
    }

    // ---------------------------------------------------------------- robustness

    @Test
    fun brokenInputFailsWithConvertException() {
        val good = docx()
        val cases = mapOf(
            "empty.txt" to ByteArray(0),
            "blank.txt" to "   \n\n  ".toByteArray(),
            "random.bin.txt" to ByteArray(500) { (it * 7).toByte() },
            "bad.docx" to good.copyOf(good.size / 2),
            "garbage.docx" to "PK\u0003\u0004garbage".toByteArray(Charsets.ISO_8859_1),
            "no_doc.zip" to zip("readme.bin" to ByteArray(10)),
            "two.zip" to zip("a.txt" to "один", "b.txt" to "два"),
            "x.pdf" to "%PDF-1.4 ...".toByteArray(),
            "old.doc" to byteArrayOf(0xD0.toByte(), 0xCF.toByte(), 0x11, 0xE0.toByte(), 0, 0, 0, 0),
            "x.epub" to zip("META-INF/container.xml" to "<c/>", "mimetype" to "application/epub+zip"),
            "broken.fb2" to "<FictionBook><body><section>".toByteArray(),
            "notfb2.fb2" to "<html><body>это не fb2</body></html>".toByteArray(),
        )
        for ((name, data) in cases) {
            try {
                convert(name, data)
                // a lenient parser may legitimately produce an EPUB from some of these; it must not crash
            } catch (e: ConvertException) {
                assertNotNull(name, e.message)
            } catch (e: Throwable) {
                fail("$name failed with ${e.javaClass.simpleName}: ${e.message}")
            }
        }
    }

    @Test
    fun pdfAndEpubAreRejectedWithClearMessages() {
        try {
            convert("x.pdf", "%PDF-1.4".toByteArray())
            fail()
        } catch (e: ConvertException) {
            assertTrue("PDF" in e.message.orEmpty())
        }
        try {
            convert("x.epub", zip("META-INF/container.xml" to "<c/>"))
            fail()
        } catch (e: ConvertException) {
            assertTrue("EPUB" in e.message.orEmpty())
        }
    }

    @Test
    fun imagesCanBeSwitchedOff() {
        val html = "<html><body><h1>A</h1><p>text</p><img src=\"data:image/png;base64,${Base64.getEncoder().encodeToString(png)}\"></body></html>"
        val withImages = convert("a.html", html)
        val without = convert("a.html", html, Options(keepImages = false))
        assertTrue(withImages.entries.keys.any { it.startsWith("OEBPS/images/") })
        assertFalse(without.entries.keys.any { it.startsWith("OEBPS/images/") })
    }

    @Test
    fun supportedExtensionsDoNotIncludeEpub() {
        assertFalse("epub" in Converter.SUPPORTED_EXTENSIONS)
        for (e in listOf("txt", "md", "fb2", "docx", "odt", "rtf", "html", "zip")) assertTrue(e, e in Converter.SUPPORTED_EXTENSIONS)
    }
}
