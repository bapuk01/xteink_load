package com.xtink.sync.convert

/**
 * Stand-in for the Android bitmap codec so that converter tests run on a plain JVM:
 * pictures that are already JPEG/PNG/GIF are passed through unchanged (no scaling).
 */
object JvmImageCodec : ImageCodec {
    override fun prepare(data: ByteArray, limit: Pair<Int, Int>?): Pair<ByteArray, String>? {
        fun starts(vararg b: Int) = data.size >= b.size && b.indices.all { (data[it].toInt() and 0xff) == b[it] }
        return when {
            starts(0xFF, 0xD8, 0xFF) -> data to "jpg"
            starts(0x89, 0x50, 0x4E, 0x47) -> data to "png"
            starts(0x47, 0x49, 0x46, 0x38) -> data to "gif"
            else -> null
        }
    }
}
