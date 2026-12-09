package com.xtink.sync.convert.readers

import com.xtink.sync.convert.Book
import com.xtink.sync.convert.Source
import com.xtink.sync.convert.TextUtil

/** Plain text (any encoding). */
object TxtReader {
    fun read(book: Book, src: Source) {
        val (text, _) = TextUtil.decodeText(src.data, forced = book.options.encoding)
        val paras = TextUtil.splitParagraphs(text)
        book.chapters = TextUtil.chaptersFromParagraphs(paras, book.options.splitChapters)
    }
}
