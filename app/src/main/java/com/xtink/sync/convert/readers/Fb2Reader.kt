package com.xtink.sync.convert.readers

import com.xtink.sync.convert.Book
import com.xtink.sync.convert.Chapter
import com.xtink.sync.convert.ConvertException
import com.xtink.sync.convert.El
import com.xtink.sync.convert.Source
import com.xtink.sync.convert.TextUtil
import com.xtink.sync.convert.addText
import com.xtink.sync.convert.clean
import com.xtink.sync.convert.el
import com.xtink.sync.convert.safeId
import com.xtink.sync.convert.sub
import org.jsoup.nodes.Element
import org.jsoup.nodes.TextNode
import java.util.Base64

/** FictionBook 2 (.fb2). */
object Fb2Reader {

    private val XML_DECL = Regex("^\\s*<\\?xml[^>]*\\?>", RegexOption.IGNORE_CASE)
    private val DECLARED = Regex("^\\s*<\\?xml[^>]*encoding=[\"']([\\w.-]+)[\"']", RegexOption.IGNORE_CASE)

    /** Tag name without a namespace prefix. */
    private fun Element.local(): String = tagName().substringAfter(':')

    private fun Element.kid(name: String): Element? = children().firstOrNull { it.local() == name }
    private fun Element.kidsNamed(name: String): List<Element> = children().filter { it.local() == name }
    private fun Element.all(name: String): List<Element> = getAllElements().filter { it !== this && it.local() == name }

    private fun href(e: Element): String = e.attributes().firstOrNull { it.key.endsWith("href") }?.value.orEmpty()

    private fun text(e: Element?): String {
        if (e == null) return ""
        return XmlUtil.allText(e).replace(Regex("\\s+"), " ").trim()
    }

    private class Conv(val book: Book, val root: Element) {
        val binaries = HashMap<String, ByteArray>()
        val refs = HashSet<String>()
        val chapters = ArrayList<Chapter>()

        init {
            for (b in root.all("binary")) {
                try {
                    binaries[b.attr("id")] = Base64.getMimeDecoder().decode(XmlUtil.allText(b).filter { !it.isWhitespace() })
                } catch (e: Exception) {
                    // a broken picture is simply dropped
                }
            }
            for (a in root.all("a")) {
                val h = href(a)
                if (h.startsWith("#")) refs.add(h.substring(1))
            }
        }

        // ---- inline content
        fun imageEl(e: Element): El? {
            val data = binaries[href(e).trimStart('#')]
            val name = if (data != null) book.addImage(data) else null
            if (name == null) return null
            return el("img", attrs = arrayOf("src" to "../images/$name", "alt" to clean(e.attr("alt"))))
        }

        fun inline(src: Element, dst: El) {
            for (node in src.childNodes()) {
                if (node is TextNode) {
                    addText(dst, node.wholeText)
                    continue
                }
                val ch = node as? Element ?: continue
                when (val t = ch.local()) {
                    "strong", "emphasis", "sub", "sup", "code", "strikethrough" -> {
                        val tag = when (t) {
                            "emphasis" -> "em"
                            "strikethrough" -> "s"
                            else -> t
                        }
                        inline(ch, dst.sub(tag))
                    }
                    "a" -> {
                        val h = href(ch)
                        if (h.startsWith("#") && h.length > 1) {
                            inline(ch, dst.sub("a", attrs = arrayOf("href" to "#" + safeId(h.substring(1)))))
                        } else {
                            inline(ch, dst)
                        }
                    }
                    "image" -> imageEl(ch)?.let { dst.append(it) }
                    else -> inline(ch, dst) // style, unknown: keep the text
                }
            }
        }

        fun mark(src: Element, dst: El) {
            val i = src.attr("id")
            if (i.isNotEmpty() && i in refs) dst["id"] = safeId(i)
        }

        // ---- blocks
        fun blocks(e: Element, parent: El) {
            when (val t = e.local()) {
                "p" -> {
                    val p = parent.sub("p")
                    mark(e, p)
                    inline(e, p)
                }
                "empty-line" -> parent.sub("p", " ", cls = "empty")
                "subtitle" -> {
                    val p = parent.sub("p", cls = "subtitle")
                    mark(e, p)
                    inline(e, p)
                }
                "text-author" -> inline(e, parent.sub("p", cls = "author"))
                "epigraph", "cite", "annotation" -> {
                    val bq = parent.sub("blockquote", cls = if (t == "epigraph") "epigraph" else if (t == "cite") "cite" else null)
                    for (c in e.children()) blocks(c, bq)
                }
                "poem" -> {
                    val poem = parent.sub("div", cls = "poem")
                    for (c in e.children()) {
                        when (c.local()) {
                            "title" -> poem.sub("p", cls = "poem-title").text = clean(text(c))
                            "stanza" -> {
                                val st = poem.sub("div", cls = "stanza")
                                for (v in c.children()) {
                                    when (v.local()) {
                                        "v" -> inline(v, st.sub("p"))
                                        "title", "subtitle" -> st.sub("p", clean(text(v)), cls = "subtitle")
                                    }
                                }
                            }
                            else -> blocks(c, poem)
                        }
                    }
                }
                "table" -> {
                    val table = parent.sub("table")
                    for (tr in e.all("tr")) {
                        val row = table.sub("tr")
                        for (td in tr.children()) {
                            val name = td.local()
                            if (name == "td" || name == "th") {
                                val attrs = ArrayList<Pair<String, String?>>()
                                for (k in listOf("colspan", "rowspan")) {
                                    val v = td.attr(k)
                                    if (v.isNotEmpty() && v.all { it.isDigit() }) attrs.add(k to v)
                                }
                                inline(td, row.sub(name, attrs = attrs.toTypedArray()))
                            }
                        }
                    }
                }
                "image" -> imageEl(e)?.let { parent.sub("p", cls = "img").append(it) }
                "section" -> for (c in e.children()) if (c.local() != "title") blocks(c, parent) // nested in a cite
            }
        }

        fun titleHeading(titleEl: Element, level: Int): El? {
            val h = el("h${minOf(level, 6)}")
            var lines = 0
            for (p in titleEl.children()) {
                if (p.local() != "p") continue
                if (lines > 0) h.sub("br")
                inline(p, h)
                lines++
            }
            return if (h.itertext().isNotBlank()) h else null
        }

        // ---- sections
        fun section(sec: Element, depth: Int) {
            val titleEl = sec.kid("title")
            val h = if (titleEl != null) titleHeading(titleEl, depth) else null
            val title = if (h != null) text(titleEl) else ""
            val holder = El("div")
            val secId = sec.attr("id")
            if (secId.isNotEmpty() && secId in refs) holder.sub("p", attrs = arrayOf("id" to safeId(secId)))
            if (h != null) holder.append(h)
            var cur = Chapter(title, holder.kids.toMutableList(), level = depth, inToc = title.isNotEmpty())
            chapters.add(cur)
            var started = true
            for (c in sec.children()) {
                val t = c.local()
                if (t == "title") continue
                if (t == "section") {
                    section(c, depth + 1)
                    started = false
                    continue
                }
                if (!started) { // content that follows a nested section
                    cur = Chapter("", ArrayList(), level = depth, inToc = false)
                    chapters.add(cur)
                    started = true
                }
                val hold = El("div")
                blocks(c, hold)
                cur.blocks.addAll(hold.kids)
            }
        }

        fun body(body: Element) {
            val titleEl = body.kid("title")
            val h = if (titleEl != null) titleHeading(titleEl, 1) else null
            val holder = El("div")
            if (h != null) holder.append(h)
            for (c in body.children()) {
                val t = c.local()
                if (t == "epigraph" || t == "image") blocks(c, holder)
            }
            if (holder.kids.isNotEmpty()) chapters.add(Chapter("", holder.kids.toMutableList(), level = 1, inToc = false))
            for (c in body.children()) if (c.local() == "section") section(c, 1)
        }

        fun notes(body: Element): Chapter {
            val ru = book.language.ifEmpty { "ru" }.let { it.startsWith("ru") || it.startsWith("uk") || it.startsWith("be") }
            val title = text(body.kid("title")).ifEmpty { if (ru) "Примечания" else "Notes" }
            val blocks = mutableListOf(el("h1", title))
            for (sec in body.all("section")) {
                val holder = El("div")
                for (c in sec.children()) if (c.local() != "title" && c.local() != "section") blocks(c, holder)
                val label = text(sec.kid("title"))
                val first = holder.kids.firstOrNull() ?: holder.sub("p")
                if (sec.attr("id").isNotEmpty()) first["id"] = safeId(sec.attr("id"))
                if (label.isNotEmpty()) {
                    val strong = el("strong", "$label. ")
                    strong.tail = first.text
                    first.text = null
                    first.insert(0, strong)
                }
                blocks.addAll(holder.kids)
            }
            return Chapter(title, blocks, level = 1)
        }
    }

    fun read(book: Book, src: Source) {
        val head = String(src.data, 0, minOf(src.data.size, 300), Charsets.ISO_8859_1)
        val hint = DECLARED.find(head)?.groupValues?.get(1)
        var (text, _) = TextUtil.decodeText(src.data, forced = book.options.encoding, hint = hint)
        text = XML_DECL.replace(text.trimStart('﻿'), "")
        val doc = XmlUtil.parse(text)
        val root = doc.children().firstOrNull() ?: throw ConvertException("Файл не похож на FB2")
        if (root.local().lowercase() != "fictionbook") throw ConvertException("Файл не похож на FB2")

        var coverId = ""
        val info = root.kid("description")?.kid("title-info")
        if (info != null) {
            book.title = text(info.kid("book-title"))
            val authors = ArrayList<String>()
            for (a in info.kidsNamed("author")) {
                val parts = listOf("first-name", "middle-name", "last-name").map { text(a.kid(it)) }
                val name = parts.filter { it.isNotEmpty() }.joinToString(" ").ifEmpty { text(a.kid("nickname")) }
                if (name.isNotEmpty()) authors.add(name)
            }
            book.author = authors.joinToString(", ")
            book.language = text(info.kid("lang")).lowercase()
            book.description = text(info.kid("annotation"))
            val cp = info.kid("coverpage")?.kid("image")
            if (cp != null) coverId = href(cp).trimStart('#')
        }

        val conv = Conv(book, root)
        val notesBodies = ArrayList<Element>()
        for (body in root.kidsNamed("body")) {
            if (body.attr("name").lowercase() in listOf("notes", "comments")) notesBodies.add(body) else conv.body(body)
        }
        book.chapters = conv.chapters
        for (nb in notesBodies) book.chapters.add(conv.notes(nb))

        conv.binaries[coverId]?.let { book.setCover(it) }
    }
}
