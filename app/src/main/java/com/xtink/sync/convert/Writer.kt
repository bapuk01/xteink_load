package com.xtink.sync.convert

import java.io.File
import java.io.FileOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Builds the EPUB package (EPUB 3 with an EPUB 2 compatible NCX table of contents). */
object Writer {

    /** Bytes of XHTML per file; keeps small readers fast. */
    private const val PART_LIMIT = 100_000
    private val VOID = setOf("br", "hr", "img")
    private val MEDIA = mapOf("jpg" to "image/jpeg", "png" to "image/png", "gif" to "image/gif")

    private val CSS = """
        body { margin: 0; padding: 0; line-height: 1.3; }
        p { margin: 0; text-indent: 1.2em; }
        h1, h2, h3, h4, h5, h6 { text-align: center; text-indent: 0; font-weight: bold;
          margin: 1.4em 0 0.8em 0; page-break-after: avoid; break-after: avoid; }
        h1 { font-size: 1.4em; } h2 { font-size: 1.25em; } h3 { font-size: 1.12em; }
        h4, h5, h6 { font-size: 1em; }
        blockquote { margin: 0.8em 1.5em; }
        blockquote p, li p, td p { text-indent: 0; }
        ul, ol { margin: 0.5em 0; padding-left: 1.6em; }
        li { margin: 0.2em 0; }
        pre { white-space: pre-wrap; font-family: monospace; font-size: 0.85em; margin: 0.8em 0; text-indent: 0; }
        code { font-family: monospace; }
        hr { margin: 1em 20%; border: 0; border-top: 1px solid #888; }
        img { max-width: 100%; height: auto; }
        table { border-collapse: collapse; margin: 0.8em 0; }
        td, th { border: 1px solid #888; padding: 0.2em 0.4em; text-indent: 0; }
        p.img { text-indent: 0; text-align: center; margin: 0.8em 0; }
        p.sep, p.empty, p.subtitle { text-indent: 0; text-align: center; margin: 0.8em 0; }
        p.subtitle { font-weight: bold; }
        p.author { text-indent: 0; text-align: right; font-style: italic; }
        p.poem-title { text-indent: 0; text-align: center; font-weight: bold; margin: 0.8em 0; }
        .poem { margin: 0.8em 1em; }
        .poem p { text-indent: 0; }
        .stanza { margin: 0.7em 0; }
        .epigraph { margin: 1em 1em 1em 20%; font-style: italic; }
        .cite { margin: 0.8em 1.5em; }
    """.trimIndent() + "\n"

    // ------------------------------------------------------------ XML output

    private fun esc(s: String): String {
        if (s.none { it == '&' || it == '<' || it == '>' }) return s
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    }

    private fun escAttr(s: String): String = esc(s).replace("\"", "&quot;")

    private fun serialize(e: El, sb: StringBuilder) {
        sb.append('<').append(e.tag)
        for ((k, v) in e.attrs) sb.append(' ').append(k).append("=\"").append(escAttr(v)).append('"')
        if (e.tag in VOID) {
            sb.append("/>")
            return
        }
        sb.append('>')
        e.text?.let { sb.append(esc(it)) }
        for (k in e.kids) {
            serialize(k, sb)
            k.tail?.let { sb.append(esc(it)) }
        }
        sb.append("</").append(e.tag).append('>')
    }

    private fun serialize(e: El): String = StringBuilder().also { serialize(e, it) }.toString()

    private fun size(e: El): Int = serialize(e).toByteArray(Charsets.UTF_8).size

    /** Splits a chapter into parts of about [limit] bytes without orphaning a heading. */
    fun splitBlocks(blocks: List<El>, limit: Int = PART_LIMIT): List<List<El>> {
        val parts = ArrayList<MutableList<El>>().apply { add(ArrayList()) }
        var total = 0
        for (b in blocks) {
            val s = size(b)
            if (parts.last().isNotEmpty() && total + s > limit) {
                val carry = ArrayList<El>()
                if (parts.last().size > 1 && parts.last().last().tag in HEADINGS) carry.add(parts.last().removeAt(parts.last().size - 1))
                parts.add(carry)
                total = carry.sumOf { size(it) }
            }
            parts.last().add(b)
            total += s
        }
        return parts.filter { it.isNotEmpty() }
    }

    private fun page(title: String, lang: String, body: String, css: String = "../styles.css"): String =
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<!DOCTYPE html>\n" +
            "<html xmlns=\"http://www.w3.org/1999/xhtml\" xmlns:epub=\"http://www.idpf.org/2007/ops\" " +
            "lang=\"${escAttr(lang)}\" xml:lang=\"${escAttr(lang)}\">\n<head>\n<meta charset=\"utf-8\"/>\n" +
            "<title>${esc(title)}</title>\n" +
            "<link rel=\"stylesheet\" type=\"text/css\" href=\"$css\"/>\n" +
            "</head>\n<body>\n$body\n</body>\n</html>\n"

    // ------------------------------------------------------------------ TOC

    private class Node(val title: String, val href: String, val kids: MutableList<Node> = ArrayList())

    private fun tocTree(entries: List<Triple<Int, String, String>>): List<Node> {
        val root = ArrayList<Node>()
        val stack = ArrayList<Pair<Int, Node>>()
        for ((level, title, href) in entries) {
            val node = Node(title, href)
            while (stack.isNotEmpty() && stack.last().first >= level) stack.removeAt(stack.size - 1)
            (if (stack.isNotEmpty()) stack.last().second.kids else root).add(node)
            stack.add(level to node)
        }
        return root
    }

    private fun depth(nodes: List<Node>): Int = if (nodes.isEmpty()) 0 else 1 + nodes.maxOf { depth(it.kids) }

    private fun navOl(nodes: List<Node>): String = buildString {
        append("<ol>")
        for (n in nodes) {
            append("<li><a href=\"${escAttr(n.href)}\">${esc(n.title)}</a>")
            if (n.kids.isNotEmpty()) append(navOl(n.kids))
            append("</li>")
        }
        append("</ol>")
    }

    private fun ncxPoints(nodes: List<Node>, counter: IntArray): String = buildString {
        for (n in nodes) {
            counter[0]++
            val id = counter[0]
            append("<navPoint id=\"np$id\" playOrder=\"$id\"><navLabel><text>${esc(n.title)}</text></navLabel>")
            append("<content src=\"${escAttr(n.href)}\"/>")
            append(ncxPoints(n.kids, counter))
            append("</navPoint>")
        }
    }

    // ----------------------------------------------------------------- build

    class Stats(val files: Int, val toc: Int, val images: Int, val size: Long)

    private class PartFile(val name: String, val title: String, val blocks: List<El>)

    /** Writes [book] to [out]. */
    fun buildEpub(book: Book, out: File): Stats {
        val title = clean(book.title).orEmpty().ifBlank { "Без названия" }
        val lang = book.language.ifBlank { "en" }

        // 1. split chapters into files
        val files = ArrayList<PartFile>()
        val toc = ArrayList<Triple<Int, String, String>>()
        for (ch in book.chapters) {
            if (ch.blocks.isEmpty()) continue
            val chTitle = if (ch.title != null) clean(ch.title).orEmpty() else title
            for ((i, part) in splitBlocks(ch.blocks).withIndex()) {
                val name = "ch%04d.xhtml".format(files.size + 1)
                files.add(PartFile(name, chTitle.ifEmpty { title }, part))
                if (i == 0 && ch.inToc && chTitle.isNotEmpty()) toc.add(Triple(ch.level, chTitle, "text/$name"))
            }
        }
        if (files.isEmpty()) throw ConvertException("В документе не найден текст")
        if (toc.isEmpty()) toc.add(Triple(1, title, "text/${files[0].name}"))

        // 2. resolve internal links: collect ids, then point every '#id' at its file
        val idFile = HashMap<String, String>()
        for (f in files) for (b in f.blocks) for (e in b.iter()) {
            val id = e["id"]
            if (id.isNullOrEmpty()) continue
            if (id in idFile) e.attrs.remove("id") else idFile[id] = f.name // ids must be unique in the whole book
        }
        for (f in files) for (b in f.blocks) for (a in b.iter()) {
            if (a.tag != "a") continue
            val href = a["href"] ?: continue
            val target = if (href.startsWith("#")) idFile[href.substring(1)] else null
            if (target != null) a["href"] = "$target$href" else a.attrs.remove("href")
        }

        // 3. package parts
        val uidSrc = "$title|${book.author}|${book.uidSeed}"
        val uid = UUID.nameUUIDFromBytes(("epubconv:" + sha1(uidSrc.toByteArray(Charsets.UTF_8))).toByteArray(Charsets.UTF_8))
        val modified = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.ROOT)
            .apply { timeZone = TimeZone.getTimeZone("UTC") }.format(Date())

        val manifest = ArrayList<String>()
        manifest.add("<item id=\"ncx\" href=\"toc.ncx\" media-type=\"application/x-dtbncx+xml\"/>")
        manifest.add("<item id=\"nav\" href=\"nav.xhtml\" media-type=\"application/xhtml+xml\" properties=\"nav\"/>")
        manifest.add("<item id=\"css\" href=\"styles.css\" media-type=\"text/css\"/>")
        val spine = ArrayList<String>()
        for (f in files) {
            val item = f.name.substringBeforeLast('.')
            manifest.add("<item id=\"$item\" href=\"text/${f.name}\" media-type=\"application/xhtml+xml\"/>")
            spine.add("<itemref idref=\"$item\"/>")
        }
        for (name in book.images.keys) {
            val ext = name.substringAfterLast('.')
            manifest.add("<item id=\"${name.substringBeforeLast('.')}\" href=\"images/$name\" media-type=\"${MEDIA[ext]}\"/>")
        }
        var metaCover = ""
        book.cover?.let { (cname, _) ->
            manifest.add(
                "<item id=\"cover-image\" href=\"images/$cname\" media-type=\"${MEDIA[cname.substringAfterLast('.')]}\" " +
                    "properties=\"cover-image\"/>"
            )
            metaCover = "<meta name=\"cover\" content=\"cover-image\"/>"
        }

        val author = clean(book.author).orEmpty()
        val creator = if (author.isNotEmpty()) "<dc:creator id=\"creator\">${esc(author)}</dc:creator>" else ""
        val descr = clean(book.description).orEmpty().let { if (it.isNotEmpty()) "<dc:description>${esc(it)}</dc:description>" else "" }
        val opf = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" +
            "<package xmlns=\"http://www.idpf.org/2007/opf\" version=\"3.0\" unique-identifier=\"bookid\" xml:lang=\"${escAttr(lang)}\">\n" +
            "<metadata xmlns:dc=\"http://purl.org/dc/elements/1.1/\">\n" +
            "<dc:identifier id=\"bookid\">urn:uuid:$uid</dc:identifier>\n" +
            "<dc:title>${esc(title)}</dc:title>\n$creator\n" +
            "<dc:language>${esc(lang)}</dc:language>\n$descr\n" +
            "<meta property=\"dcterms:modified\">$modified</meta>\n$metaCover\n" +
            "</metadata>\n<manifest>\n" + manifest.joinToString("\n") + "\n</manifest>\n" +
            "<spine toc=\"ncx\">\n" + spine.joinToString("\n") + "\n</spine>\n</package>\n"

        val tree = tocTree(toc)
        val contents = if (lang.startsWith("ru") || lang.startsWith("uk") || lang.startsWith("be")) "Содержание" else "Contents"
        val nav = page(
            title, lang,
            "<nav epub:type=\"toc\" id=\"toc\"><h1>$contents</h1>${navOl(tree)}</nav>",
            css = "styles.css",
        )
        val ncx = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" +
            "<ncx xmlns=\"http://www.daisy.org/z3986/2005/ncx/\" version=\"2005-1\">\n<head>\n" +
            "<meta name=\"dtb:uid\" content=\"urn:uuid:$uid\"/>\n<meta name=\"dtb:depth\" content=\"${depth(tree)}\"/>\n" +
            "<meta name=\"dtb:totalPageCount\" content=\"0\"/>\n<meta name=\"dtb:maxPageNumber\" content=\"0\"/>\n</head>\n" +
            "<docTitle><text>${esc(title)}</text></docTitle>\n" +
            (if (author.isNotEmpty()) "<docAuthor><text>${esc(author)}</text></docAuthor>\n" else "") +
            "<navMap>${ncxPoints(tree, intArrayOf(0))}</navMap>\n</ncx>\n"
        val container = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" +
            "<container version=\"1.0\" xmlns=\"urn:oasis:names:tc:opendocument:xmlns:container\">\n" +
            "<rootfiles><rootfile full-path=\"OEBPS/content.opf\" media-type=\"application/oebps-package+xml\"/></rootfiles>\n" +
            "</container>\n"

        // 4. zip (mimetype first and stored, as the spec demands)
        val tmp = File(out.parentFile, out.name + ".part")
        try {
            ZipOutputStream(FileOutputStream(tmp)).use { z ->
                val mime = "application/epub+zip".toByteArray(Charsets.US_ASCII)
                val mimeCrc = CRC32().apply { update(mime) }.value
                z.putNextEntry(ZipEntry("mimetype").apply {
                    method = ZipEntry.STORED
                    size = mime.size.toLong()
                    compressedSize = mime.size.toLong()
                    crc = mimeCrc
                })
                z.write(mime)
                z.closeEntry()

                fun add(name: String, data: ByteArray) {
                    z.putNextEntry(ZipEntry(name).apply { method = ZipEntry.DEFLATED })
                    z.write(data)
                    z.closeEntry()
                }
                fun add(name: String, data: String) = add(name, data.toByteArray(Charsets.UTF_8))

                add("META-INF/container.xml", container)
                add("OEBPS/content.opf", opf)
                add("OEBPS/nav.xhtml", nav)
                add("OEBPS/toc.ncx", ncx)
                add("OEBPS/styles.css", CSS)
                for (f in files) {
                    val body = f.blocks.joinToString("\n") { serialize(it) }
                    add("OEBPS/text/${f.name}", page(f.title, lang, body))
                }
                for ((name, data) in book.images) add("OEBPS/images/$name", data)
                book.cover?.let { (name, data) -> add("OEBPS/images/$name", data) }
            }
            if (out.exists()) out.delete()
            if (!tmp.renameTo(out)) throw ConvertException("Не удалось сохранить файл")
        } finally {
            if (tmp.exists()) tmp.delete()
        }
        return Stats(files.size, toc.size, book.images.size, out.length())
    }
}
