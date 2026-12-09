package com.xtink.sync.convert

import java.security.MessageDigest

data class Options(
    val splitChapters: Boolean = true,
    val keepImages: Boolean = true,
    /** Largest picture size; the Xteink X4 screen is 480 x 800. */
    val imageLimit: Pair<Int, Int>? = 480 to 800,
    /** null = detect the text encoding automatically */
    val encoding: String? = null,
)

/** An input document held in memory. */
class Source(val name: String, val data: ByteArray)

class Chapter(
    var title: String?, // null = use the book title
    val blocks: MutableList<El>,
    var level: Int = 1,
    var inToc: Boolean = true,
)

class Book(val options: Options = Options()) {
    var title = ""
    var author = ""
    var language = ""
    var description = ""
    var chapters: MutableList<Chapter> = ArrayList()
    val images = LinkedHashMap<String, ByteArray>()
    var cover: Pair<String, ByteArray>? = null
    var uidSeed = ""
    private val names = HashMap<String, String>()

    /** Stores an image and returns its file name inside the package, or null if it cannot be used. */
    fun addImage(data: ByteArray?): String? {
        if (!options.keepImages || data == null || data.isEmpty()) return null
        val key = sha1(data)
        names[key]?.let { return it }
        val (blob, ext) = ImageCodecs.current.prepare(data, options.imageLimit) ?: return null
        val name = "img%04d.%s".format(images.size + 1, ext)
        images[name] = blob
        names[key] = name
        return name
    }

    fun setCover(data: ByteArray): Boolean {
        val (blob, ext) = ImageCodecs.current.prepare(data, options.imageLimit) ?: return false
        cover = "cover.$ext" to blob
        return true
    }
}

fun sha1(data: ByteArray): String =
    MessageDigest.getInstance("SHA-1").digest(data).joinToString("") { "%02x".format(it) }
