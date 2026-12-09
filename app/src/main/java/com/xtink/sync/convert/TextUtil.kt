package com.xtink.sync.convert

import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.Charset
import java.nio.charset.CodingErrorAction
import java.util.regex.Pattern

/** Text helpers: encoding detection, language guess, paragraph and chapter detection. */
object TextUtil {

    // ------------------------------------------------------------ encodings

    // the 15 most frequent Russian letters, about three quarters of all letters in real text
    private val COMMON_RU = "оеаинтсрвлкмдпуя".toSet()

    /** How much [text] looks like correctly decoded Russian (0..1): mis-decoded Cyrillic uses rare letters. */
    private fun ruScore(text: String): Double {
        val s = text.lowercase()
        var letters = 0
        var cyr = 0
        var common = 0
        for (c in s) {
            if (c.isLetter()) letters++
            if (c in 'Ѐ'..'ӿ') cyr++
            if (c in COMMON_RU) common++
        }
        if (letters == 0 || cyr < 0.3 * letters) return 0.0
        return common.toDouble() / cyr
    }

    private fun charset(name: String): Charset? = try {
        Charset.forName(name)
    } catch (e: Exception) {
        null
    }

    private fun decodeWith(data: ByteArray, offset: Int, name: String): String {
        val cs = charset(name) ?: Charsets.ISO_8859_1
        return String(data, offset, data.size - offset, cs).removePrefix("﻿")
    }

    private fun startsWith(data: ByteArray, vararg prefix: Int): Boolean {
        if (data.size < prefix.size) return false
        for (i in prefix.indices) if ((data[i].toInt() and 0xff) != prefix[i]) return false
        return true
    }

    private fun strictUtf8(data: ByteArray): String? = try {
        Charsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
            .decode(ByteBuffer.wrap(data)).toString()
    } catch (e: CharacterCodingException) {
        null
    }

    /**
     * Decodes bytes to text. Returns (text, encoding name).
     * [forced] is the user's choice and wins over everything but a BOM,
     * [hint] is an encoding declared inside the file (used when UTF-8 fails).
     */
    fun decodeText(data: ByteArray, forced: String? = null, hint: String? = null): Pair<String, String> {
        if (startsWith(data, 0xEF, 0xBB, 0xBF)) return decodeWith(data, 3, "UTF-8") to "utf-8"
        if (startsWith(data, 0xFF, 0xFE, 0x00, 0x00)) return decodeWith(data, 4, "UTF-32LE") to "utf-32"
        if (startsWith(data, 0x00, 0x00, 0xFE, 0xFF)) return decodeWith(data, 4, "UTF-32BE") to "utf-32"
        if (startsWith(data, 0xFF, 0xFE)) return decodeWith(data, 2, "UTF-16LE") to "utf-16"
        if (startsWith(data, 0xFE, 0xFF)) return decodeWith(data, 2, "UTF-16BE") to "utf-16"
        if (!forced.isNullOrBlank()) {
            charset(forced)?.let { return String(data, it) to forced }
        }
        strictUtf8(data)?.let { return it to "utf-8" }

        // mostly UTF-8 with a few broken bytes: plenty of valid multi-byte text, very few errors
        val loose = String(data, Charsets.UTF_8)
        val bad = loose.count { it == '�' }
        val good = loose.count { it > '\u007f' && it != '�' }
        if (bad <= maxOf(3, data.size / 2000) && good >= 20 * bad) return loose to "utf-8"
        if (!hint.isNullOrBlank()) {
            charset(hint)?.let { return String(data, it) to hint }
        }

        val sample = if (data.size > 200_000) data.copyOf(200_000) else data
        var bestEnc = "windows-1251"
        var best = 0.0
        for (enc in listOf("windows-1251", "KOI8-R", "IBM866")) {
            val cs = charset(enc) ?: continue
            val score = ruScore(String(sample, cs))
            if (score > best) {
                bestEnc = enc
                best = score
            }
        }
        if (best >= 0.6) return String(data, charset(bestEnc)!!) to bestEnc
        return String(data, charset("windows-1252") ?: Charsets.ISO_8859_1) to "windows-1252"
    }

    // ------------------------------------------------------------- language

    fun detectLanguage(text: String, default: String = "en"): String {
        val sample = if (text.length > 60_000) text.substring(0, 60_000) else text
        var cyr = 0
        var lat = 0
        var uk = 0
        var be = 0
        for (c in sample) {
            if (c in 'Ѐ'..'ӿ') cyr++
            if (c.code < 128 && c.isLetter()) lat++
            if (c in "іїєґІЇЄҐ") uk++
            if (c in "ўЎ") be++
        }
        if (cyr > lat && cyr > 0) {
            if (uk >= 5 && uk.toDouble() / cyr > 0.005) return "uk"
            if (be >= 5 && be.toDouble() / cyr > 0.005) return "be"
            return "ru"
        }
        return default
    }

    // ----------------------------------------------------------- paragraphs

    private const val SENTENCE_END = ".!?…»\"”):;"
    private val DASH_START = Pattern.compile("^[—–-][\\s  -  ]")

    private fun percentile(sorted: List<Int>, q: Double): Int =
        sorted[minOf(sorted.size - 1, (q * (sorted.size - 1) + 0.5).toInt())]

    /** The line width if the text looks hard-wrapped, else null. */
    private fun hardWrapWidth(blocks: List<List<String>>): Int? {
        val lens = blocks.flatMap { b -> b.map { it.trim().length } }.sorted()
        val inner = blocks.flatMap { b -> b.dropLast(1).map { it.trim().length } }
        if (inner.size < 5 || lens.isEmpty()) return null
        val width = percentile(lens, 0.9)
        if (width !in 30..250) return null
        val near = inner.count { it >= 0.8 * width }.toDouble() / inner.size
        return if (near >= 0.6) width else null
    }

    private fun joinLines(lines: List<String>): String {
        var out = ""
        for (ln in lines) {
            out = when {
                out.isEmpty() -> ln
                out.endsWith("­") -> out.dropLast(1) + ln
                out.length >= 2 && out.last() == '-' && out[out.length - 2].isLetter() &&
                    ln.isNotEmpty() && ln[0].isLowerCase() -> out.dropLast(1) + ln // word split by a hyphen
                else -> "$out $ln"
            }
        }
        return out
    }

    private fun leadingSpaces(s: String): Int = s.length - s.trimStart(' ').length

    /** Splits plain text into paragraphs, un-wrapping hard-wrapped lines. */
    fun splitParagraphs(raw: String, wrapped: Boolean? = null): List<String> {
        val text = raw.replace("\r\n", "\n").replace("\r", "\n").replace(" ", "\n").replace(" ", "\n")
            .replace("\u000c", "\n").replace("\t", "    ")
        val blocks = ArrayList<List<String>>()
        var cur = ArrayList<String>()
        for (line in text.split("\n")) {
            val ln = line.trimEnd()
            if (ln.isNotBlank()) {
                cur.add(ln)
            } else if (cur.isNotEmpty()) {
                blocks.add(cur)
                cur = ArrayList()
            }
        }
        if (cur.isNotEmpty()) blocks.add(cur)

        val width = if (wrapped == null) hardWrapWidth(blocks) else (hardWrapWidth(blocks) ?: 60)
        if (wrapped == false || width == null) return blocks.flatMap { b -> b.map { it.trim() } }

        val indents = LinkedHashMap<Int, Int>()
        for (b in blocks) for (l in b) indents.merge(leadingSpaces(l), 1, Int::plus)
        val base = indents.entries.maxByOrNull { it.value }!!.key
        val paras = ArrayList<String>()
        for (block in blocks) {
            var curLines = ArrayList<String>()
            var prevShort = false
            for (ln in block) {
                val s = ln.trim()
                val indented = leadingSpaces(ln) >= base + 2
                val dialogue = DASH_START.matcher(s).find() && curLines.isNotEmpty() &&
                    curLines.last().isNotEmpty() && curLines.last().last() in SENTENCE_END
                if (curLines.isNotEmpty() && (prevShort || indented || dialogue)) {
                    paras.add(joinLines(curLines))
                    curLines = ArrayList()
                }
                curLines.add(s)
                prevShort = s.length < 0.75 * width
            }
            if (curLines.isNotEmpty()) paras.add(joinLines(curLines))
        }
        return paras
    }

    // ------------------------------------------------------------- chapters

    private const val NUM_RU =
        "перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|одиннадцат|двенадцат|" +
            "тринадцат|четырнадцат|пятнадцат|шестнадцат|семнадцат|восемнадцат|девятнадцат|двадцат|тридцат"
    private const val NUM_EN = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|first|second|third|fourth|fifth"
    private const val NUMBER = "(?:\\d{1,4}|(?-i:[IVXLCDM]{1,8})|(?:$NUM_RU)[\\p{L}\\p{N}_]*|(?:$NUM_EN))"
    // Spelled out because Android's regex engine rejects UNICODE_CHARACTER_CLASS (and \s is not Unicode-aware on the JVM).
    private const val WS_CHARS = "\\s\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
    private const val WS = "[$WS_CHARS]"
    private const val KEYWORD = "(?:глава|часть|книга|раздел|том|chapter|part|book|section|volume)"
    private const val CI = Pattern.CASE_INSENSITIVE or Pattern.UNICODE_CASE

    private val STRONG = Pattern.compile(
        "^(?:$KEYWORD$WS+$NUMBER(?:[$WS_CHARS.:–—)-].{0,80})?" +
            "|(?:пролог|эпилог|предисловие|введение|вступление|заключение|послесловие|от автора|" +
            "prologue|epilogue|preface|foreword|introduction|afterword|conclusion))\\.?$",
        CI,
    )
    private val WEAK = Pattern.compile("^(?:\\d{1,3}|[IVXLCDM]{1,8})[.)]?$")
    private val BARE = Pattern.compile("^(?:$KEYWORD$WS+)?$NUMBER[.)]?$", CI)
    private val SEPARATOR = Pattern.compile("^[$WS_CHARS*•·~=_#-]{3,}$")

    /** Indexes of paragraphs that look like chapter headings ('Глава 1', 'Пролог', ...). */
    fun findHeadings(paras: List<String>): Set<Int> {
        val strong = LinkedHashSet<Int>()
        val weak = LinkedHashSet<Int>()
        for ((i, p) in paras.withIndex()) {
            if (p.length > 100) continue
            if (STRONG.matcher(p).find()) strong.add(i) else if (WEAK.matcher(p).find()) weak.add(i)
        }
        val found = LinkedHashSet(strong)
        if (weak.size >= 3) found.addAll(weak)
        return if (found.size >= 2) found else emptySet()
    }

    /** Builds chapters from plain paragraphs, detecting 'Глава N' style headings. */
    fun chaptersFromParagraphs(paras: List<String>, split: Boolean = true): MutableList<Chapter> {
        val heads = if (split) findHeadings(paras) else emptySet()
        val chapters = ArrayList<Chapter>()
        var cur: Chapter? = null

        fun addPara(ch: Chapter, raw: String) {
            val text = raw.replace("­", "")
            if (SEPARATOR.matcher(text).find()) ch.blocks.add(el("p", text.trim(), cls = "sep"))
            else ch.blocks.add(el("p", text))
        }

        var i = 0
        while (i < paras.size) {
            val p = paras[i]
            if (i in heads) {
                var title = p
                val nxt = if (i + 1 < paras.size) paras[i + 1] else ""
                if (BARE.matcher(p).find() && nxt.isNotEmpty() && (i + 1) !in heads && nxt.length <= 70 &&
                    !(nxt.last() in ".!?…,;:") && !DASH_START.matcher(nxt).find()
                ) {
                    title = p.trimEnd('.', ')') + ". " + nxt
                    i++
                }
                title = clean(title.replace("­", ""))!!
                cur = Chapter(title, mutableListOf(el("h1", title)), level = 1)
                chapters.add(cur)
            } else {
                if (cur == null) {
                    cur = Chapter(null, ArrayList(), level = 1)
                    chapters.add(cur)
                }
                addPara(cur, p)
            }
            i++
        }
        return chapters
    }
}
