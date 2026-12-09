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
import org.jsoup.nodes.TextNode
import java.util.zip.ZipException

/** OpenDocument text (.odt). */
object OdtReader {

    private class Odt(val book: Book, val files: Map<String, ByteArray>, root: Element) {
        val bold = HashSet<String>()
        val italic = HashSet<String>()
        val ordered = HashSet<String>()

        init {
            for (s in XmlUtil.descendants(root, "style:style")) {
                val tp = XmlUtil.kid(s, "style:text-properties") ?: continue
                val name = s.attr("style:name")
                if (tp.attr("fo:font-weight") == "bold") bold.add(name)
                if (tp.attr("fo:font-style") == "italic") italic.add(name)
            }
            for (s in XmlUtil.descendants(root, "text:list-style")) {
                if (XmlUtil.kid(s, "text:list-level-style-number") != null) ordered.add(s.attr("style:name"))
            }
        }

        fun inline(src: Element, dst: El) {
            for (node in src.childNodes()) {
                if (node is TextNode) {
                    addText(dst, node.wholeText)
                    continue
                }
                val ch = node as? Element ?: continue
                when (ch.tagName()) {
                    "text:span" -> {
                        val name = ch.attr("text:style-name")
                        var target = dst
                        if (name in bold) target = target.sub("strong")
                        if (name in italic) target = target.sub("em")
                        inline(ch, target)
                    }
                    "text:s" -> addText(dst, " ".repeat(ch.attr("text:c").toIntOrNull() ?: 1))
                    "text:tab" -> addText(dst, "    ")
                    "text:line-break" -> dst.sub("br")
                    "text:a", "text:bookmark-ref" -> inline(ch, dst)
                    "text:note" -> {} // footnotes are not carried over
                    "draw:frame", "draw:image" -> {} // pictures are handled at paragraph level
                    "text:bookmark", "text:bookmark-start", "text:bookmark-end" -> {}
                    else -> inline(ch, dst)
                }
            }
        }

        fun images(p: Element): List<El> {
            val out = ArrayList<El>()
            for (im in XmlUtil.descendants(p, "draw:image")) {
                val href = im.attr("xlink:href")
                val name = book.addImage(files[normalize(href)]) ?: continue
                val holder = el("p", cls = "img")
                holder.sub("img", attrs = arrayOf("src" to "../images/$name", "alt" to ""))
                out.add(holder)
            }
            return out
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

        fun paragraph(p: Element, tag: String, out: MutableList<El>) {
            val blk = El(tag)
            inline(p, blk)
            if (hasContent(blk)) out.add(blk)
            out.addAll(images(p))
        }

        fun blocks(parent: Element, out: MutableList<El>) {
            for (c in parent.children()) {
                when (c.tagName()) {
                    "text:p" -> paragraph(c, "p", out)
                    "text:h" -> {
                        val level = c.attr("text:outline-level").ifEmpty { "1" }
                        paragraph(c, if (level.all(Char::isDigit)) "h${minOf(level.toInt(), 6)}" else "h1", out)
                    }
                    "text:list" -> out.add(list(c, if (c.attr("text:style-name") in ordered) "ol" else "ul"))
                    "table:table" -> out.add(table(c))
                    "text:section", "text:index-body" -> blocks(c, out)
                    else -> {} // including text:table-of-content: the contents page is rebuilt by the writer
                }
            }
        }

        fun list(lst: Element, kind: String): El {
            val ul = El(kind)
            for (item in lst.children()) {
                if (item.tagName() != "text:list-item" && item.tagName() != "text:list-header") continue
                val li = ul.sub("li")
                val inner = ArrayList<El>()
                blocks(item, inner)
                for (b in inner) {
                    if (b.tag == "p" && b["class"] == null) {
                        if (li.kids.isNotEmpty() || !li.text.isNullOrEmpty()) li.sub("br")
                        addText(li, b.text)
                        for (ch in b.kids.toList()) li.append(ch)
                    } else {
                        li.append(b)
                    }
                }
            }
            return ul
        }

        fun table(tbl: Element): El {
            val t = El("table")
            for (row in XmlUtil.descendants(tbl, "table:table-row")) {
                val tr = t.sub("tr")
                for (cell in XmlUtil.kids(row, "table:table-cell")) {
                    val td = tr.sub("td")
                    val span = cell.attr("table:number-columns-spanned")
                    if (span.isNotEmpty() && span.all(Char::isDigit) && span != "1") td["colspan"] = span
                    val inner = ArrayList<El>()
                    blocks(cell, inner)
                    for (b in inner) {
                        if (td.kids.isNotEmpty() || !td.text.isNullOrEmpty()) td.sub("br")
                        addText(td, b.text)
                        for (ch in b.kids.toList()) td.append(ch)
                    }
                }
            }
            return t
        }
    }

    fun read(book: Book, src: Source) {
        val files = try {
            XmlUtil.unzip(src.data)
        } catch (e: ZipException) {
            throw ConvertException("Файл повреждён или это не .odt", e)
        }
        val contentBytes = files["content.xml"] ?: throw ConvertException("Файл повреждён или это не .odt")
        val content = XmlUtil.parse(contentBytes)
        val root = content.children().firstOrNull() ?: throw ConvertException("Файл повреждён или это не .odt")
        val body = XmlUtil.kid(XmlUtil.kid(root, "office:body"), "office:text")
            ?: throw ConvertException("В файле нет текста документа (это не .odt)")
        val od = Odt(book, files, root)
        val blocks = ArrayList<El>()
        od.blocks(body, blocks)

        files["meta.xml"]?.let { bytes ->
            val meta = XmlUtil.parse(bytes)
            for (e in meta.getAllElements()) {
                val text = XmlUtil.ownText(e).trim()
                if (text.isEmpty()) continue
                when (e.tagName()) {
                    "dc:title" -> book.title = text
                    "dc:creator" -> if (book.author.isEmpty()) book.author = text
                    "dc:language" -> book.language = text.split('-')[0].lowercase()
                }
            }
        }
        book.chapters = Structure.chapterize(blocks, book.options.splitChapters)
    }
}
