package com.xtink.sync.convert.readers

import com.xtink.sync.convert.Book
import com.xtink.sync.convert.Source
import com.xtink.sync.convert.Structure
import com.xtink.sync.convert.TextUtil
import org.commonmark.ext.footnotes.FootnotesExtension
import org.commonmark.ext.gfm.tables.TablesExtension
import org.commonmark.parser.Parser
import org.commonmark.renderer.html.HtmlRenderer

/** Markdown -> HTML (commonmark) -> blocks. */
object MdReader {

    private val FRONT = Regex("\\A---[ \\t]*\\n(.*?)\\n(?:---|\\.\\.\\.)[ \\t]*(?:\\n|\\z)", RegexOption.DOT_MATCHES_ALL)

    private fun frontMatter(text: String): Pair<Map<String, String>, String> {
        val m = FRONT.find(text) ?: return emptyMap<String, String>() to text
        val meta = HashMap<String, String>()
        for (line in m.groupValues[1].lines()) {
            val i = line.indexOf(':')
            if (i > 0 && line[0] != ' ' && line[0] != '\t') {
                val k = line.substring(0, i).trim().lowercase()
                if (k.isNotEmpty()) meta[k] = line.substring(i + 1).trim().trim('"', '\'')
            }
        }
        return meta to text.substring(m.range.last + 1)
    }

    fun read(book: Book, src: Source) {
        var (text, _) = TextUtil.decodeText(src.data, forced = book.options.encoding)
        text = text.trimStart('﻿').replace("\r\n", "\n").replace("\r", "\n")
        val (meta, body) = frontMatter(text)

        val extensions = listOf(TablesExtension.create(), FootnotesExtension.create())
        val doc = Parser.builder().extensions(extensions).build().parse(body)
        val html = HtmlRenderer.builder().extensions(extensions).build().render(doc)
        val (blocks, _) = HtmlReader.htmlToBlocks(book, "<html><body>$html</body></html>")

        book.title = meta["title"].orEmpty()
        book.author = meta["author"] ?: meta["authors"] ?: ""
        book.language = meta["lang"] ?: meta["language"] ?: ""
        book.description = meta["description"] ?: meta["summary"] ?: ""
        book.chapters = Structure.chapterize(blocks, book.options.splitChapters)
    }
}
