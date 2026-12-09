package com.xtink.sync.convert.readers

import com.xtink.sync.convert.Book
import com.xtink.sync.convert.El
import com.xtink.sync.convert.Source
import com.xtink.sync.convert.Structure
import com.xtink.sync.convert.TextUtil
import com.xtink.sync.convert.addText
import com.xtink.sync.convert.clean
import com.xtink.sync.convert.hasContent
import com.xtink.sync.convert.safeId
import com.xtink.sync.convert.sub
import org.jsoup.Jsoup
import org.jsoup.nodes.Element
import org.jsoup.nodes.Node
import org.jsoup.nodes.TextNode
import java.net.URLDecoder
import java.util.Base64

/** HTML (and Markdown, via HTML) -> clean block list. */
object HtmlReader {

    private val SKIP = setOf(
        "script", "style", "head", "title", "meta", "link", "noscript", "iframe", "object", "embed", "svg",
        "math", "form", "button", "select", "textarea", "input", "template", "audio", "video", "canvas",
        "map", "nav",
    )
    private val HEADING_TAGS = setOf("h1", "h2", "h3", "h4", "h5", "h6")
    private val PARAGRAPHS = setOf("p", "dt", "dd", "caption", "figcaption", "address", "summary", "legend")
    private val CONTAINERS = setOf(
        "html", "body", "div", "section", "article", "main", "header", "footer", "aside", "figure",
        "center", "dl", "details", "fieldset", "thead", "tbody", "tfoot", "colgroup", "hgroup",
    )
    private val INLINE = mapOf(
        "em" to "em", "i" to "em", "cite" to "em", "dfn" to "em", "var" to "em",
        "strong" to "strong", "b" to "strong",
        "code" to "code", "tt" to "code", "kbd" to "code", "samp" to "code",
        "sup" to "sup", "sub" to "sub", "s" to "s", "strike" to "s", "del" to "s",
    )
    private val WS = Regex("[ \\t\\r\\n\\u000c\\u000b]+")
    private const val WS_CHARS = " \t\r\n\u000c\u000b"

    class Info(var title: String = "", var author: String = "", var lang: String = "")

    /** Strip trailing whitespace at the very end of an element. */
    private fun rstrip(start: El) {
        var e = start
        while (true) {
            if (e.kids.isNotEmpty()) {
                val last = e.kids.last()
                if (!last.tail.isNullOrEmpty()) {
                    val t = last.tail!!.trimEnd(*WS_CHARS.toCharArray())
                    last.tail = t.ifEmpty { null }
                    if (t.isNotEmpty()) return
                }
                if (last.tag == "br" || last.tag == "img") return
                e = last
            } else {
                e.text = e.text?.trimEnd(*WS_CHARS.toCharArray())?.ifEmpty { null }
                return
            }
        }
    }

    /** <li><p>text</p></li> -> <li>text</li> */
    private fun unwrapSingleP(e: El) {
        if (e.kids.size == 1 && e.kids[0].tag == "p" && e.text.orEmpty().isBlank() && e.kids[0].tail.orEmpty().isBlank()) {
            val p = e.kids[0]
            e.text = p.text
            for (ch in p.kids.toList()) e.append(ch)
            e.remove(p)
        }
    }

    fun loadDataUri(src: String): ByteArray? {
        val m = Regex("^data:[^,]*?(;base64)?,(.*)$", RegexOption.DOT_MATCHES_ALL).find(src.trim()) ?: return null
        return try {
            if (m.groupValues[1].isNotEmpty()) Base64.getMimeDecoder().decode(m.groupValues[2])
            else URLDecoder.decode(m.groupValues[2].replace("+", "%2B"), "ISO-8859-1").toByteArray(Charsets.ISO_8859_1)
        } catch (e: Exception) {
            null
        }
    }

    private class Walker(val book: Book, val refs: Set<String>) {
        val root = El("div")
        var container = root
        var cur: El? = null // open paragraph-like element
        var inline: El? = null // element receiving inline content
        var started = false
        var pre = false

        fun flush() {
            val c = cur ?: return
            cur = null
            inline = null
            if (c.tag != "pre") rstrip(c)
            if (!hasContent(c)) c.parent?.remove(c)
        }

        fun start(tag: String): El {
            flush()
            var parent = container
            if (parent.tag == "ul" || parent.tag == "ol") parent = parent.sub("li") // stray content inside a list
            val e = parent.sub(tag)
            cur = e
            inline = e
            started = pre
            return e
        }

        fun text(raw: String?) {
            if (raw.isNullOrEmpty()) return
            var s = clean(raw)!!
            if (!pre) s = WS.replace(s, " ")
            if (cur == null) {
                if (s.isBlank()) return
                start("p")
            }
            if (!started) {
                s = s.trimStart(*WS_CHARS.toCharArray())
                if (s.isEmpty()) return
                started = true
            }
            addText(inline!!, s)
        }

        fun anchor(rawId: String?): String? = if (!rawId.isNullOrEmpty() && rawId in refs) safeId(rawId) else null

        fun dropAnchor(a: String?) {
            if (a == null) return
            if (cur == null) start("p")
            started = true
            inline!!.sub("span")["id"] = a
        }

        fun children(n: Element) {
            for (node: Node in n.childNodes()) {
                when (node) {
                    is TextNode -> text(node.wholeText)
                    is Element -> node(node)
                    else -> {}
                }
            }
        }

        /** Opens a nested structural container (blockquote, ul, li, table...). */
        fun switch(tag: String, vararg attrs: Pair<String, String>): Pair<El, El> {
            flush()
            var parent = container
            if ((parent.tag == "ul" || parent.tag == "ol") && tag != "li") parent = parent.sub("li")
            val e = parent.sub(tag)
            for ((k, v) in attrs) e[k] = v
            val saved = container
            container = e
            return e to saved
        }

        fun node(n: Element) {
            val tag = n.tagName().lowercase()
            if (tag in SKIP) return
            val anchor = anchor(n.attr("id").ifEmpty { if (tag == "a") n.attr("name") else "" })

            when {
                tag in HEADING_TAGS -> {
                    val e = start(tag)
                    if (anchor != null) e["id"] = anchor
                    children(n)
                    flush()
                }
                tag in PARAGRAPHS -> {
                    val e = start("p")
                    if (anchor != null) e["id"] = anchor
                    children(n)
                    flush()
                }
                tag in CONTAINERS -> {
                    flush()
                    dropAnchor(anchor)
                    flush()
                    children(n)
                    flush()
                }
                tag == "blockquote" -> {
                    val (e, saved) = switch("blockquote")
                    children(n)
                    flush()
                    container = saved
                    if (!hasContent(e)) e.parent?.remove(e)
                }
                tag == "ul" || tag == "ol" -> {
                    val (e, saved) = switch(tag)
                    children(n)
                    flush()
                    container = saved
                    if (e.kids.isEmpty()) e.parent?.remove(e)
                }
                tag == "li" -> {
                    val (e, saved) = switch("li")
                    if (anchor != null) e["id"] = anchor
                    children(n)
                    flush()
                    container = saved
                    unwrapSingleP(e)
                    if (!hasContent(e)) e.parent?.remove(e)
                }
                tag == "table" -> {
                    val (e, saved) = switch("table")
                    children(n)
                    flush()
                    container = saved
                    if (e.kids.isEmpty()) e.parent?.remove(e)
                }
                tag == "tr" -> {
                    val (_, saved) = switch("tr")
                    children(n)
                    container = saved
                }
                tag == "td" || tag == "th" -> {
                    if (container.tag != "tr") { // cell outside of a row: make a row
                        val (_, savedRow) = switch("tr")
                        cell(n, tag)
                        container = savedRow
                    } else {
                        cell(n, tag)
                    }
                }
                tag == "pre" -> {
                    val e = start("pre")
                    pre = true
                    started = true
                    children(n)
                    pre = false
                    if (e.text?.startsWith("\n") == true) e.text = e.text!!.substring(1)
                    flush()
                }
                tag == "hr" -> {
                    flush()
                    container.sub("hr")
                }
                tag == "br" -> lineBreak()
                tag == "img" -> image(n)
                tag == "a" -> {
                    val href = n.attr("href").trim()
                    dropAnchor(if (!href.startsWith("#")) anchor else null)
                    if (href.startsWith("#") && href.length > 1) {
                        if (cur == null) start("p")
                        started = true
                        val a = inline!!.sub("a")
                        a["href"] = "#" + safeId(href.substring(1))
                        if (anchor != null) a["id"] = anchor
                        val savedInline = inline
                        inline = a
                        children(n)
                        inline = savedInline
                    } else {
                        children(n)
                    }
                }
                tag in INLINE -> {
                    dropAnchor(anchor)
                    if (cur == null) {
                        if (n.text().isBlank() && n.childrenSize() == 0) return
                        start("p")
                    }
                    val e = inline!!.sub(INLINE.getValue(tag))
                    val savedInline = inline
                    inline = e
                    children(n)
                    inline = savedInline
                }
                else -> { // span, font, u, small, unknown tags: keep the text only
                    dropAnchor(anchor)
                    children(n)
                }
            }
        }

        fun cell(n: Element, tag: String) {
            val attrs = ArrayList<Pair<String, String>>()
            for (k in listOf("colspan", "rowspan")) {
                val v = n.attr(k).trim()
                if (v.isNotEmpty() && v.all { it.isDigit() } && v != "1") attrs.add(k to v)
            }
            val (e, saved) = switch(tag, *attrs.toTypedArray())
            children(n)
            flush()
            container = saved
            unwrapSingleP(e)
        }

        fun lineBreak() {
            val ins = inline
            if (cur == null || ins == null) return
            // two <br> in a row = paragraph break, as old-school HTML uses them
            val last = ins.kids.lastOrNull()
            if (last != null && last.tag == "br" && last.tail.orEmpty().isBlank()) {
                ins.remove(last)
                val tag = cur!!.tag
                flush()
                if (tag == "p") start("p")
                return
            }
            ins.sub("br")
        }

        fun image(n: Element) {
            val src = n.attr("src").trim()
            val data = if (src.startsWith("data:")) loadDataUri(src) else null // never touch the network or other files
            val name = if (data != null) book.addImage(data) else null
            if (name == null) return
            flush()
            var parent = container
            if (parent.tag == "ul" || parent.tag == "ol") parent = parent.sub("li")
            val p = parent.sub("p", cls = "img")
            val img = p.sub("img")
            img["src"] = "../images/$name"
            img["alt"] = clean(n.attr("alt")).orEmpty()
        }
    }

    private val XML_DECL = Regex("^\\s*<\\?xml[^>]*\\?>", RegexOption.IGNORE_CASE)

    /** Converts an HTML string to blocks. Also returns the title, author and language found in <head>. */
    fun htmlToBlocks(book: Book, html: String): Pair<MutableList<El>, Info> {
        val info = Info()
        val doc = try {
            Jsoup.parse(XML_DECL.replace(html.trimStart('\uFEFF'), ""))
        } catch (e: Exception) {
            return ArrayList<El>() to info
        }
        info.title = doc.title().replace(Regex("\\s+"), " ").trim()
        for (m in doc.select("meta[name]")) {
            if (m.attr("name").equals("author", true) && m.attr("content").isNotBlank()) info.author = m.attr("content").trim()
        }
        info.lang = (doc.selectFirst("html")?.attr("lang") ?: "").trim()

        val refs = HashSet<String>()
        for (a in doc.select("a[href]")) {
            val h = a.attr("href")
            if (h.startsWith("#") && h.length > 1) refs.add(h.substring(1))
        }
        val w = Walker(book, refs)
        w.children(doc.body())
        w.flush()
        val blocks = ArrayList(w.root.kids)
        for (b in blocks) b.tail = null
        return blocks to info
    }

    private val CHARSET = Regex("charset\\s*=\\s*[\"']?\\s*([\\w.:-]+)", RegexOption.IGNORE_CASE)

    fun read(book: Book, src: Source) {
        val head = String(src.data, 0, minOf(src.data.size, 4096), Charsets.ISO_8859_1)
        val hint = CHARSET.find(head)?.groupValues?.get(1)
        val (text, _) = TextUtil.decodeText(src.data, forced = book.options.encoding, hint = hint)
        val (blocks, info) = htmlToBlocks(book, text)
        book.title = info.title
        book.author = info.author
        if (Regex("^[a-zA-Z]{2,3}(-[A-Za-z0-9]+)*$").matches(info.lang)) book.language = info.lang
        book.chapters = Structure.chapterize(blocks, book.options.splitChapters)
    }
}
