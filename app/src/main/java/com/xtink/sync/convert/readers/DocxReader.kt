package com.xtink.sync.convert.readers

import com.xtink.sync.convert.Book
import com.xtink.sync.convert.ConvertException
import com.xtink.sync.convert.El
import com.xtink.sync.convert.Source
import com.xtink.sync.convert.Structure
import com.xtink.sync.convert.addText
import com.xtink.sync.convert.el
import com.xtink.sync.convert.hasContent
import com.xtink.sync.convert.sub
import org.jsoup.nodes.Element
import java.util.zip.ZipException

/** Word .docx: paragraphs, headings, bold/italic, lists, tables, pictures. */
object DocxReader {

    private fun parse(files: Map<String, ByteArray>, name: String): Element? =
        files[name]?.let { XmlUtil.parse(it).children().firstOrNull() }

    /** Is a boolean property such as <w:b/> switched on? */
    private fun on(parent: Element?, tag: String): Boolean {
        val e = XmlUtil.kid(parent, tag) ?: return false
        val v = if (e.hasAttr("w:val")) e.attr("w:val") else "true"
        return v.lowercase() !in setOf("0", "false", "off", "none")
    }

    private sealed class Item {
        class Text(val text: String, val bold: Boolean, val italic: Boolean, val vert: String) : Item()
        object Br : Item()
        class Image(val name: String) : Item()
    }

    private class Docx(val book: Book, val files: Map<String, ByteArray>) {
        val rels = HashMap<String, String>()
        val styles = HashMap<String, Pair<String, Int?>>() // id -> (lower name, outline level)
        val numbering = HashMap<Pair<String, String>, Boolean>() // (numId, ilvl) -> is ordered
        var title = ""

        init {
            parse(files, "word/_rels/document.xml.rels")?.let { r ->
                for (rel in XmlUtil.descendants(r, "Relationship")) rels[rel.attr("Id")] = rel.attr("Target")
            }
            parse(files, "word/styles.xml")?.let { st ->
                for (s in XmlUtil.descendants(st, "w:style")) {
                    val name = XmlUtil.kid(s, "w:name")?.attr("w:val").orEmpty().lowercase()
                    val ol = XmlUtil.kid(XmlUtil.kid(s, "w:pPr"), "w:outlineLvl")?.attr("w:val")
                    styles[s.attr("w:styleId")] = name to (ol?.takeIf { it.isNotEmpty() && it.all(Char::isDigit) }?.toInt())
                }
            }
            parse(files, "word/numbering.xml")?.let { nm ->
                val abstract = HashMap<Pair<String, String>, Boolean>()
                for (an in XmlUtil.descendants(nm, "w:abstractNum")) {
                    for (lvl in XmlUtil.descendants(an, "w:lvl")) {
                        val fmt = XmlUtil.kid(lvl, "w:numFmt")?.attr("w:val") ?: "decimal"
                        abstract[an.attr("w:abstractNumId") to lvl.attr("w:ilvl")] = fmt != "bullet"
                    }
                }
                for (num in XmlUtil.descendants(nm, "w:num")) {
                    val aid = XmlUtil.kid(num, "w:abstractNumId") ?: continue
                    for ((key, ordered) in abstract) {
                        if (key.first == aid.attr("w:val")) numbering[num.attr("w:numId") to key.second] = ordered
                    }
                }
            }
        }

        fun imageFor(rid: String): String? {
            val target = rels[rid] ?: return null
            val path = if (target.startsWith("/")) target.substring(1) else normalize("word/$target")
            return book.addImage(files[path])
        }

        private fun normalize(path: String): String {
            val out = ArrayList<String>()
            for (part in path.split('/')) {
                when (part) {
                    "", "." -> {}
                    ".." -> if (out.isNotEmpty()) out.removeAt(out.size - 1)
                    else -> out.add(part)
                }
            }
            return out.joinToString("/")
        }

        fun styleInfo(p: Element): Pair<String, Int?> {
            val ppr = XmlUtil.kid(p, "w:pPr") ?: return "" to null
            val sid = XmlUtil.kid(ppr, "w:pStyle")?.attr("w:val").orEmpty()
            var (name, outline) = styles[sid] ?: ("" to null)
            val ol = XmlUtil.kid(ppr, "w:outlineLvl")?.attr("w:val")
            if (!ol.isNullOrEmpty() && ol.all(Char::isDigit)) outline = ol.toInt()
            return name to outline
        }

        /** Text, line breaks and pictures of a paragraph, in order. */
        fun runs(p: Element): List<Item> {
            val out = ArrayList<Item>()
            for (node in p.getAllElements()) {
                if (node.tagName() != "w:r") continue
                if (node.parents().any { it.tagName() == "w:del" }) continue
                val rpr = XmlUtil.kid(node, "w:rPr")
                val bold = on(rpr, "w:b")
                val italic = on(rpr, "w:i")
                val vert = XmlUtil.kid(rpr, "w:vertAlign")?.attr("w:val").orEmpty()
                for (c in node.children()) {
                    when (c.tagName()) {
                        "w:t" -> out.add(Item.Text(XmlUtil.ownText(c), bold, italic, vert))
                        "w:tab" -> out.add(Item.Text("    ", bold, italic, vert))
                        "w:br", "w:cr" -> if (c.attr("w:type") != "page") out.add(Item.Br)
                        "w:noBreakHyphen" -> out.add(Item.Text("‑", bold, italic, vert))
                        "w:drawing", "w:pict" -> {
                            if (c.parents().any { it.tagName() == "mc:Fallback" }) continue // duplicate of mc:Choice
                            for (blip in XmlUtil.descendants(c, "a:blip")) {
                                imageFor(blip.attr("r:embed"))?.let { out.add(Item.Image(it)) }
                            }
                            for (im in XmlUtil.descendants(c, "v:imagedata")) {
                                imageFor(im.attr("r:id"))?.let { out.add(Item.Image(it)) }
                            }
                        }
                    }
                }
            }
            return out
        }

        /** Converts one <w:p> into 0..n blocks (pictures split the paragraph). */
        fun paragraphBlocks(p: Element, tag: String = "p", cls: String? = null): List<El> {
            val blocks = ArrayList<El>()
            var cur: El? = null // the block being filled
            var target: El? = null // the element receiving text: `cur` or a formatting wrapper inside it
            var lastFmt: Triple<Boolean, Boolean, String>? = null
            for (item in runs(p)) {
                when (item) {
                    is Item.Text -> {
                        if (item.text.isEmpty()) continue
                        if (cur == null) {
                            cur = el(tag, cls = cls)
                            target = null
                        }
                        val fmt = Triple(item.bold, item.italic, item.vert)
                        if (target == null || fmt != lastFmt) {
                            var t: El = cur
                            if (item.vert == "superscript") t = t.sub("sup") else if (item.vert == "subscript") t = t.sub("sub")
                            if (item.bold) t = t.sub("strong")
                            if (item.italic) t = t.sub("em")
                            target = t
                            lastFmt = fmt
                        }
                        addText(target, item.text)
                    }
                    is Item.Br -> if (cur != null) {
                        cur.sub("br")
                        target = null
                    }
                    is Item.Image -> { // a picture ends the current block and stands on its own
                        if (cur != null && hasContent(cur)) blocks.add(cur)
                        cur = null
                        target = null
                        val holder = el("p", cls = "img")
                        holder.sub("img", attrs = arrayOf("src" to "../images/${item.name}", "alt" to ""))
                        blocks.add(holder)
                    }
                }
            }
            if (cur != null && hasContent(cur)) blocks.add(cur)
            return blocks
        }

        fun listKind(p: Element): Pair<String, String>? {
            val num = XmlUtil.kid(XmlUtil.kid(p, "w:pPr"), "w:numPr") ?: return null
            val nid = XmlUtil.kid(num, "w:numId")?.attr("w:val")
            if (nid.isNullOrEmpty() || nid == "0") return null
            val ilvl = XmlUtil.kid(num, "w:ilvl")?.attr("w:val") ?: "0"
            val ordered = numbering[nid to ilvl] ?: false
            return (if (ordered) "ol" else "ul") to nid
        }

        fun table(tbl: Element): El {
            val t = El("table")
            for (tr in XmlUtil.kids(tbl, "w:tr")) {
                val row = t.sub("tr")
                for (tc in XmlUtil.kids(tr, "w:tc")) {
                    val cell = row.sub("td")
                    val span = XmlUtil.kid(XmlUtil.kid(tc, "w:tcPr"), "w:gridSpan")?.attr("w:val").orEmpty()
                    if (span.isNotEmpty() && span.all(Char::isDigit) && span != "1") cell["colspan"] = span
                    for (p in XmlUtil.kids(tc, "w:p")) {
                        for (b in paragraphBlocks(p)) {
                            if (cell.kids.isNotEmpty() || !cell.text.isNullOrEmpty()) cell.sub("br")
                            addText(cell, b.text) // paragraphs are inlined, separated by <br/>
                            for (ch in b.kids.toList()) cell.append(ch)
                        }
                    }
                }
            }
            return t
        }

        fun bodyBlocks(body: Element): MutableList<El> {
            val out = ArrayList<El>()
            var curList: El? = null
            var curKey: Pair<String, String>? = null
            for (child in flatChildren(body)) {
                if (child.tagName() == "w:tbl") {
                    curList = null
                    out.add(table(child))
                    continue
                }
                if (child.tagName() != "w:p") continue
                val (name, outline) = styleInfo(child)
                if (name.startsWith("toc") || name.startsWith("table of contents") || name == "оглавление") continue
                val lk = listKind(child)
                var level: Int? = null
                val m = Regex("^(?:heading|заголовок)\\s*(\\d)$").find(name)
                if (m != null) level = m.groupValues[1].toInt() else if (outline != null && outline < 9) level = outline + 1
                if (lk != null && level == null) {
                    val blocks = paragraphBlocks(child)
                    if (blocks.isEmpty()) continue
                    if (curList == null || curKey != lk) {
                        curList = El(lk.first)
                        curKey = lk
                        out.add(curList)
                    }
                    val li = curList.sub("li")
                    for (b in blocks) {
                        if (b.tag == "p" && b["class"] == null) {
                            addText(li, b.text)
                            for (ch in b.kids.toList()) li.append(ch)
                        } else {
                            li.append(b)
                        }
                    }
                    continue
                }
                curList = null
                when {
                    level != null -> out.addAll(paragraphBlocks(child, tag = "h${minOf(level, 6)}"))
                    name == "title" -> {
                        val blocks = paragraphBlocks(child, cls = "subtitle")
                        if (blocks.isNotEmpty() && title.isEmpty()) title = blocks[0].itertext().trim()
                        out.addAll(blocks)
                    }
                    name == "subtitle" -> out.addAll(paragraphBlocks(child, cls = "subtitle"))
                    else -> {
                        val jc = XmlUtil.kid(XmlUtil.kid(child, "w:pPr"), "w:jc")
                        val center = jc != null && jc.attr("w:val") == "center"
                        out.addAll(paragraphBlocks(child, cls = if (center) "sep" else null))
                    }
                }
            }
            return out
        }

        /** Paragraphs and tables in document order, looking inside content controls and revisions. */
        fun flatChildren(body: Element): List<Element> {
            val out = ArrayList<Element>()
            for (c in body.children()) {
                when (c.tagName()) {
                    "w:sdt" -> XmlUtil.kid(c, "w:sdtContent")?.let { out.addAll(flatChildren(it)) }
                    "w:ins", "w:customXml", "w:smartTag" -> out.addAll(flatChildren(c))
                    else -> out.add(c)
                }
            }
            return out
        }
    }

    fun read(book: Book, src: Source) {
        val files = try {
            XmlUtil.unzip(src.data)
        } catch (e: ZipException) {
            throw ConvertException("Файл повреждён или это не .docx", e)
        }
        val doc = parse(files, "word/document.xml")
            ?: throw ConvertException("В файле нет word/document.xml — это не документ Word (.docx)")
        val d = Docx(book, files)
        val body = XmlUtil.kid(doc, "w:body")
        val blocks = if (body != null) d.bodyBlocks(body) else ArrayList()

        parse(files, "docProps/core.xml")?.let { core ->
            for (e in core.getAllElements()) {
                val text = XmlUtil.ownText(e).trim()
                if (text.isEmpty()) continue
                when {
                    e.tagName().endsWith(":title") -> book.title = text
                    e.tagName().endsWith(":creator") -> book.author = text
                    e.tagName().endsWith(":language") -> book.language = text.split('-')[0].lowercase()
                }
            }
        }
        if (book.title.isEmpty() && d.title.isNotEmpty()) book.title = d.title
        book.chapters = Structure.chapterize(blocks, book.options.splitChapters)
    }
}
