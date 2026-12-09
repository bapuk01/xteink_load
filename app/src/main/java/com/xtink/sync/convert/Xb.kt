package com.xtink.sync.convert

/** A problem that should be shown to the user as is. */
class ConvertException(message: String, cause: Throwable? = null) : Exception(message, cause)

/**
 * A tiny XML element tree with the same text/tail model as lxml, which the readers rely on:
 * `text` is the text before the first child, `tail` is the text after this element inside its parent.
 */
class El(var tag: String) {
    val attrs = LinkedHashMap<String, String>()
    var text: String? = null
    var tail: String? = null
    val kids = ArrayList<El>()
    var parent: El? = null

    operator fun get(key: String): String? = attrs[key]
    operator fun set(key: String, value: String) {
        attrs[key] = value
    }

    /** Appends [c] (moving it away from its old parent, tail included). */
    fun append(c: El): El {
        c.parent?.kids?.remove(c)
        c.parent = this
        kids.add(c)
        return c
    }

    fun insert(index: Int, c: El) {
        c.parent?.kids?.remove(c)
        c.parent = this
        kids.add(index.coerceIn(0, kids.size), c)
    }

    fun remove(c: El) {
        if (kids.remove(c)) c.parent = null
    }

    /** This element and all its descendants, in document order. */
    fun iter(): Sequence<El> = sequence {
        yield(this@El)
        for (k in kids.toList()) yieldAll(k.iter())
    }

    /** All text inside this element (not its own tail). */
    fun itertext(): String {
        val sb = StringBuilder()
        collect(sb, false)
        return sb.toString()
    }

    private fun collect(sb: StringBuilder, withTail: Boolean) {
        text?.let { sb.append(it) }
        for (k in kids) k.collect(sb, true)
        if (withTail) tail?.let { sb.append(it) }
    }
}

val HEADINGS = setOf("h1", "h2", "h3", "h4", "h5", "h6")

private fun isBadChar(c: Char): Boolean =
    (c < ' ' && c != '\t' && c != '\n' && c != '\r') || c == '￾' || c == '￿'

/** Removes characters that cannot be stored in an XML 1.0 document (keeps valid surrogate pairs). */
fun clean(s: String?): String? {
    if (s.isNullOrEmpty()) return s
    var dirty = false
    for (i in s.indices) {
        val c = s[i]
        val lone = (Character.isHighSurrogate(c) && !(i + 1 < s.length && Character.isLowSurrogate(s[i + 1]))) ||
            (Character.isLowSurrogate(c) && !(i > 0 && Character.isHighSurrogate(s[i - 1])))
        if (isBadChar(c) || lone) {
            dirty = true
            break
        }
    }
    if (!dirty) return s
    val sb = StringBuilder(s.length)
    for (i in s.indices) {
        val c = s[i]
        val lone = (Character.isHighSurrogate(c) && !(i + 1 < s.length && Character.isLowSurrogate(s[i + 1]))) ||
            (Character.isLowSurrogate(c) && !(i > 0 && Character.isHighSurrogate(s[i - 1])))
        if (!isBadChar(c) && !lone) sb.append(c)
    }
    return sb.toString()
}

/** Turns an arbitrary string into a valid, ASCII-only XML id. */
fun safeId(raw: String): String {
    val src = raw.trim()
    val sb = StringBuilder()
    var i = 0
    while (i < src.length) {
        val cp = src.codePointAt(i)
        i += Character.charCount(cp)
        val ok = cp < 128 && (cp.toChar().isLetterOrDigit() || cp == '_'.code || cp == '.'.code || cp == '-'.code)
        if (ok) sb.append(cp.toChar()) else sb.append('_').append(Integer.toHexString(cp)).append('_')
    }
    var s = sb.toString()
    if (s.isEmpty() || !(s[0].isLetter() || s[0] == '_')) s = "i_$s"
    return s
}

fun el(tag: String, text: String? = null, cls: String? = null, vararg attrs: Pair<String, String?>): El {
    val e = El(tag)
    if (!text.isNullOrEmpty()) e.text = clean(text)
    if (cls != null) e["class"] = cls
    for ((k, v) in attrs) if (v != null) e[k] = v
    return e
}

fun El.sub(tag: String, text: String? = null, cls: String? = null, vararg attrs: Pair<String, String?>): El =
    append(el(tag, text, cls, *attrs))

/** Appends text after the last child of [parent] (or into parent.text). */
fun addText(parent: El, s: String?) {
    val t = clean(s)
    if (t.isNullOrEmpty()) return
    val last = parent.kids.lastOrNull()
    if (last != null) last.tail = (last.tail ?: "") + t else parent.text = (parent.text ?: "") + t
}

private val WS_RUN = Regex("\\s+")

/** Whitespace-normalised text content of an element. */
fun textOf(e: El?): String = if (e == null) "" else WS_RUN.replace(e.itertext(), " ").trim()

/** True if the element shows something: text, an image or an anchor. */
fun hasContent(e: El): Boolean {
    if (e.itertext().isNotBlank()) return true
    return e.iter().any { it.tag == "img" || it["id"] != null && it["id"]!!.isNotEmpty() }
}
