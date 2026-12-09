package com.xtink.sync.convert.readers

import com.xtink.sync.convert.Book
import com.xtink.sync.convert.Source
import com.xtink.sync.convert.TextUtil
import java.nio.charset.Charset
import java.util.regex.Pattern

/** RTF -> plain paragraphs (formatting is dropped, text and encodings are kept). */
object RtfReader {

    private val TOKEN = Pattern.compile("\\\\([a-zA-Z]+)(-?\\d+)? ?|\\\\'([0-9a-fA-F]{2})|\\\\([^a-zA-Z])|([{}])|([^\\\\{}]+)")

    /** Destinations whose content is never shown as body text. */
    private val SKIP_DEST = setOf(
        "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "headerl",
        "headerr", "footerl", "footerr", "footnote", "themedata", "colorschememapping", "latentstyles",
        "datastore", "listtable", "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "fldinst",
        "private", "bkmkstart", "bkmkend", "shpinst", "operator", "title", "author",
    )
    private val SYMBOLS = mapOf(
        "par" to "\n", "line" to "\n", "sect" to "\n", "page" to "\n", "tab" to "\t", "emdash" to "—",
        "endash" to "–", "emspace" to " ", "enspace" to " ", "bullet" to "•", "lquote" to "‘", "rquote" to "’",
        "ldblquote" to "“", "rdblquote" to "”",
    )

    private fun charsetFor(codePage: String): Charset {
        val candidates = listOf("windows-$codePage", "cp$codePage", "IBM$codePage")
        for (c in candidates) {
            try {
                return Charset.forName(c)
            } catch (e: Exception) {
                // try the next name
            }
        }
        return Charset.forName("windows-1252")
    }

    fun rtfToText(data: ByteArray): String {
        val s = String(data, Charsets.ISO_8859_1)
        val out = StringBuilder()
        val stack = ArrayList<Pair<Boolean, Int>>()
        var skip = false
        var uc = 1
        var cp = "1252"
        var cyrillicCharset = false
        var pendingSkip = 0 // characters to ignore after \uN
        var firstGroupWord = true

        val m = TOKEN.matcher(s)
        while (m.find()) {
            val word = m.group(1)
            val num = m.group(2)
            val hexval = m.group(3)
            val sym = m.group(4)
            val brace = m.group(5)
            var text = m.group(6)
            if (brace == "{") {
                stack.add(skip to uc)
                firstGroupWord = true
                continue
            }
            if (brace == "}") {
                if (stack.isNotEmpty()) {
                    val top = stack.removeAt(stack.size - 1)
                    skip = top.first
                    uc = top.second
                }
                continue
            }
            if (text != null) {
                if (pendingSkip > 0) {
                    text = if (pendingSkip >= text.length) "" else text.substring(pendingSkip)
                    pendingSkip = 0
                }
                if (!skip) out.append(text.replace("\r", "").replace("\n", ""))
                continue
            }
            if (word != null) {
                when {
                    word in SKIP_DEST && firstGroupWord -> skip = true
                    word == "ansicpg" && !num.isNullOrEmpty() -> cp = num
                    word == "fcharset" && num == "204" -> cyrillicCharset = true
                    word == "uc" && !num.isNullOrEmpty() -> uc = num.toInt()
                    word == "u" && !num.isNullOrEmpty() -> {
                        if (!skip) {
                            val n = num.toInt()
                            out.appendCodePoint(if (n < 0) n + 65536 else n)
                        }
                        pendingSkip = uc
                    }
                    word in SYMBOLS && !skip -> out.append(SYMBOLS.getValue(word))
                }
                firstGroupWord = false
                continue
            }
            if (hexval != null) {
                if (pendingSkip > 0) {
                    pendingSkip--
                } else if (!skip) {
                    val enc = if (cyrillicCharset && cp == "1252") "1251" else cp
                    out.append(String(byteArrayOf(hexval.toInt(16).toByte()), charsetFor(enc)))
                }
                continue
            }
            if (sym != null) {
                when {
                    sym == "*" -> skip = true // \* marks an ignorable destination
                    sym == "~" && !skip -> out.append(' ')
                    sym == "-" && !skip -> out.append('­')
                    sym == "_" && !skip -> out.append('‑')
                    (sym == "{" || sym == "}" || sym == "\\") && !skip -> out.append(sym)
                    (sym == "\n" || sym == "\r") && !skip -> out.append('\n')
                }
                firstGroupWord = false
            }
        }
        return out.toString()
    }

    fun read(book: Book, src: Source) {
        val text = rtfToText(src.data)
        val paras = TextUtil.splitParagraphs(text, wrapped = false)
        book.chapters = TextUtil.chaptersFromParagraphs(paras, book.options.splitChapters)
    }
}
