package com.xtink.sync.convert

import com.xtink.sync.convert.readers.DocxReader
import com.xtink.sync.convert.readers.Fb2Reader
import com.xtink.sync.convert.readers.HtmlReader
import com.xtink.sync.convert.readers.MdReader
import com.xtink.sync.convert.readers.OdtReader
import com.xtink.sync.convert.readers.RtfReader
import com.xtink.sync.convert.readers.TxtReader
import com.xtink.sync.convert.readers.XmlUtil
import java.io.File
import java.util.zip.ZipException

/** Public entry points: detect the input format, read it, write the EPUB. */
object Converter {

    private val EXT_FORMAT = mapOf(
        "txt" to "txt", "text" to "txt", "md" to "md", "markdown" to "md", "mkd" to "md",
        "html" to "html", "htm" to "html", "xhtml" to "html", "xht" to "html", "shtml" to "html",
        "fb2" to "fb2", "docx" to "docx", "odt" to "odt", "rtf" to "rtf", "zip" to "zip",
    )

    /** File extensions (lower case, no dot) that [convert] understands. EPUB itself is not among them. */
    val SUPPORTED_EXTENSIONS: Set<String> = EXT_FORMAT.keys

    class Result(val title: String, val format: String, val chapters: Int, val images: Int, val size: Long)

    fun extensionOf(name: String): String = name.substringAfterLast('.', "").lowercase()

    private fun startsWith(data: ByteArray, prefix: String): Boolean {
        val p = prefix.toByteArray(Charsets.ISO_8859_1)
        if (data.size < p.size) return false
        for (i in p.indices) if (data[i] != p[i]) return false
        return true
    }

    private fun startsWith(data: ByteArray, vararg prefix: Int): Boolean {
        if (data.size < prefix.size) return false
        for (i in prefix.indices) if ((data[i].toInt() and 0xff) != prefix[i]) return false
        return true
    }

    /** Looks at the content (and the file name) and returns txt, md, html, fb2, docx, odt, rtf or zip. */
    fun detectFormat(name: String, data: ByteArray): String {
        val head = data.copyOf(minOf(data.size, 4096))
        if (startsWith(head, "%PDF-")) throw ConvertException("PDF не поддерживается: в приложении нет распознавания текста")
        if (startsWith(head, "{\\rtf")) return "rtf"
        if (startsWith(head, 0xD0, 0xCF, 0x11, 0xE0)) {
            throw ConvertException("Это старый бинарный формат (.doc). Откройте файл в Word и сохраните как .docx")
        }
        if (head.size >= 68) {
            val sig = String(head, 60, 8, Charsets.ISO_8859_1)
            if (sig == "BOOKMOBI" || sig == "TEXtREAd") {
                throw ConvertException("MOBI/AZW — это уже книга для читалки, а не текст")
            }
        }
        if (startsWith(head, 0x50, 0x4B, 0x03, 0x04)) {
            val names = try {
                XmlUtil.unzip(data).keys
            } catch (e: Exception) {
                throw ConvertException("Файл-архив повреждён", e)
            }
            if ("word/document.xml" in names) return "docx"
            if ("content.xml" in names && "mimetype" in names) return "odt"
            if ("META-INF/container.xml" in names) throw ConvertException("Файл уже в формате EPUB")
            return "zip"
        }
        val ext = extensionOf(name)
        EXT_FORMAT[ext]?.let { if (it != "zip") return it }
        val lowered = String(head, Charsets.ISO_8859_1).lowercase()
        if ("<fictionbook" in lowered) return "fb2"
        val trimmed = lowered.trimStart('ï', '»', '¿', ' ', '\t', '\r', '\n')
        if (trimmed.startsWith("<!doctype html") || trimmed.startsWith("<html")) return "html"
        val bom = startsWith(head, 0xEF, 0xBB, 0xBF) || startsWith(head, 0xFF, 0xFE) || startsWith(head, 0xFE, 0xFF)
        if (head.any { it == 0.toByte() } && !bom) throw ConvertException("Неизвестный двоичный формат — это не текстовый файл")
        return "txt" // anything else is treated as plain text
    }

    private fun unzipSingle(data: ByteArray): Source {
        val files = XmlUtil.unzip(data)
        val cands = files.keys.filter {
            !it.startsWith("__MACOSX/") && !it.substringAfterLast('/').startsWith("._") &&
                EXT_FORMAT[extensionOf(it)].let { f -> f != null && f != "zip" }
        }
        if (cands.isEmpty()) throw ConvertException("В архиве нет поддерживаемых файлов")
        if (cands.size > 1) throw ConvertException("В архиве несколько документов (${cands.size}), нужен один")
        val name = cands[0]
        return Source(name.substringAfterLast('/'), files.getValue(name))
    }

    /** 'Автор - Название' -> (автор, название); otherwise ("", stem). */
    fun parseFilename(stem: String): Pair<String, String> {
        val s = stem.replace("_", " ").replace(Regex("\\s+"), " ").trim()
        val parts = s.split(Regex("\\s+[-–—]\\s+"))
        if (parts.size == 2 && parts.all { it.isNotBlank() }) return parts[0].trim() to parts[1].trim()
        return "" to s
    }

    private fun sampleText(book: Book, limit: Int = 60_000): String {
        val sb = StringBuilder()
        for (ch in book.chapters) for (b in ch.blocks) {
            sb.append(b.itertext()).append(' ')
            if (sb.length >= limit) return sb.toString()
        }
        return sb.toString()
    }

    private fun stemOf(name: String): String {
        val dot = name.lastIndexOf('.')
        var stem = if (dot > 0) name.substring(0, dot) else name
        if (stem.lowercase().endsWith(".fb2")) stem = stem.dropLast(4)
        return stem
    }

    fun buildBook(srcIn: Source, options: Options = Options()): Pair<Book, String> {
        var src = srcIn
        val corrupt = "Файл повреждён или устроен необычно"
        var fmt = "zip"
        val book = Book(options)
        try {
            fmt = detectFormat(src.name, src.data)
            if (fmt == "zip") {
                src = unzipSingle(src.data)
                fmt = detectFormat(src.name, src.data)
                if (fmt == "zip") throw ConvertException("Вложенные архивы не поддерживаются")
            }
            book.uidSeed = sha1(src.data)
            when (fmt) {
                "txt" -> TxtReader.read(book, src)
                "md" -> MdReader.read(book, src)
                "html" -> HtmlReader.read(book, src)
                "fb2" -> Fb2Reader.read(book, src)
                "docx" -> DocxReader.read(book, src)
                "odt" -> OdtReader.read(book, src)
                "rtf" -> RtfReader.read(book, src)
                else -> throw ConvertException("Неизвестный формат")
            }
        } catch (e: ConvertException) {
            throw e
        } catch (e: ZipException) {
            throw ConvertException("$corrupt (${e.javaClass.simpleName})", e)
        } catch (e: OutOfMemoryError) {
            throw ConvertException("Файл слишком большой для телефона", e)
        } catch (e: Exception) {
            throw ConvertException("$corrupt (${e.javaClass.simpleName})", e)
        }

        if (book.chapters.none { ch -> ch.blocks.any { hasContent(it) } }) throw ConvertException("В файле не найден текст")

        val (fnAuthor, fnTitle) = parseFilename(stemOf(src.name))
        val readerTitle = book.title.trim()
        book.title = readerTitle.ifEmpty { fnTitle }.ifEmpty { "Без названия" }
        book.author = book.author.trim().ifEmpty { if (readerTitle.isNotEmpty()) "" else fnAuthor }
        var lang = book.language.trim()
        if (!Regex("[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*").matches(lang)) lang = TextUtil.detectLanguage(sampleText(book))
        book.language = lang
        return book to fmt
    }

    /** File name of the EPUB made from [srcName] ("Книга.fb2.zip" -> "Книга.epub"). */
    fun outputName(srcName: String): String {
        val stem = stemOf(srcName).replace(Regex("[<>:\"/\\\\|?*\\u0000-\\u001f]"), "_").trim(' ', '.')
        return (stem.take(150).ifEmpty { "book" }) + ".epub"
    }

    /** Converts one document and writes the EPUB to [out]. */
    fun convert(src: Source, out: File, options: Options = Options()): Result {
        val (book, fmt) = buildBook(src, options)
        val stats = try {
            Writer.buildEpub(book, out)
        } catch (e: ConvertException) {
            throw e
        } catch (e: java.io.IOException) {
            throw ConvertException("Не удалось сохранить файл: ${e.message}", e)
        }
        return Result(book.title, fmt, stats.toc, stats.images, stats.size)
    }
}
