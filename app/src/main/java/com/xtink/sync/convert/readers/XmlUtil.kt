package com.xtink.sync.convert.readers

import org.jsoup.Jsoup
import org.jsoup.nodes.Document
import org.jsoup.nodes.Element
import org.jsoup.nodes.TextNode
import org.jsoup.parser.Parser
import java.io.ByteArrayInputStream
import java.util.zip.ZipInputStream

/** Helpers shared by the XML-based readers (FB2, DOCX, ODT). jsoup's lenient XML parser keeps prefixes in names ("w:p"). */
internal object XmlUtil {

    fun parse(text: String): Document = Jsoup.parse(text, "", Parser.xmlParser())

    fun parse(data: ByteArray): Document = Jsoup.parse(ByteArrayInputStream(data), "UTF-8", "", Parser.xmlParser())

    /** Text of the text nodes directly inside [e], exactly as written (whitespace is significant). */
    fun ownText(e: Element): String = e.textNodes().joinToString("") { it.wholeText }

    /** All text inside [e], whitespace untouched. */
    fun allText(e: Element): String {
        val sb = StringBuilder()
        for (n in e.childNodes()) {
            when (n) {
                is TextNode -> sb.append(n.wholeText)
                is Element -> sb.append(allText(n))
                else -> {}
            }
        }
        return sb.toString()
    }

    /** First direct child with the given (prefixed) tag name. */
    fun kid(e: Element?, name: String): Element? = e?.children()?.firstOrNull { it.tagName() == name }

    fun kids(e: Element?, name: String): List<Element> = e?.children()?.filter { it.tagName() == name }.orEmpty()

    /** All descendants (not [e] itself) with the given tag name. */
    fun descendants(e: Element, name: String): List<Element> = e.getAllElements().filter { it !== e && it.tagName() == name }

    /** Reads every entry of a zip archive into memory (entries above [maxEntry] bytes are skipped). */
    fun unzip(data: ByteArray, maxEntry: Int = 60_000_000): Map<String, ByteArray> {
        val out = LinkedHashMap<String, ByteArray>()
        // names that are not flagged as UTF-8 come from Windows archivers and are in the DOS Cyrillic code page
        val cs = try {
            java.nio.charset.Charset.forName("IBM866")
        } catch (e: Exception) {
            Charsets.UTF_8
        }
        ZipInputStream(ByteArrayInputStream(data), cs).use { z ->
            while (true) {
                val entry = z.nextEntry ?: break
                if (entry.isDirectory) continue
                val buf = java.io.ByteArrayOutputStream()
                val chunk = ByteArray(16 * 1024)
                var total = 0
                var skip = false
                while (true) {
                    val n = z.read(chunk)
                    if (n < 0) break
                    total += n
                    if (total > maxEntry) {
                        skip = true
                        break
                    }
                    buf.write(chunk, 0, n)
                }
                if (!skip) out[entry.name] = buf.toByteArray()
            }
        }
        return out
    }
}
