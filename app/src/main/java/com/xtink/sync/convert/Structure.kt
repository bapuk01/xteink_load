package com.xtink.sync.convert

/** Turns a flat list of blocks (with h1..h6 headings) into chapters. */
object Structure {

    /** The heading level at which the document is cut into chapters, or null if there are no repeated headings. */
    fun splitLevel(blocks: List<El>): Int? {
        val counts = HashMap<Int, Int>()
        for (b in blocks) if (b.tag in HEADINGS) counts.merge(b.tag[1] - '0', 1, Int::plus)
        val repeated = counts.filterValues { it >= 2 }.keys.sorted()
        if (repeated.isEmpty()) return null
        return maxOf(repeated.first(), minOf(2, repeated.last()))
    }

    /** Documents without real headings: turn 'Глава N' style paragraphs into <h1>. */
    private fun promoteTextHeadings(blocks: List<El>) {
        val texts = blocks.map { if (it.tag == "p" && it["class"] != "img") textOf(it) else "" }
        for (i in TextUtil.findHeadings(texts)) {
            blocks[i].tag = "h1"
            blocks[i].attrs.remove("class")
        }
    }

    fun chapterize(blocks: MutableList<El>, split: Boolean = true): MutableList<Chapter> {
        if (split && splitLevel(blocks) == null) promoteTextHeadings(blocks)
        val level = if (split) splitLevel(blocks) else null
        if (level == null) return if (blocks.isNotEmpty()) mutableListOf(Chapter(null, blocks)) else ArrayList()

        val chapters = ArrayList<Chapter>()
        var cur: Chapter? = null
        for (b in blocks) {
            if (b.tag in HEADINGS && (b.tag[1] - '0') <= level) {
                cur = Chapter(textOf(b), mutableListOf(b), level = b.tag[1] - '0')
                chapters.add(cur)
                continue
            }
            if (cur == null) {
                cur = Chapter(null, ArrayList(), level = 1)
                chapters.add(cur)
            }
            cur.blocks.add(b)
        }
        // text before the first heading is kept only if it shows something
        if (chapters.isNotEmpty() && chapters[0].title == null && chapters[0].blocks.none { hasContent(it) }) {
            chapters.removeAt(0)
        }
        return chapters
    }
}
