package com.xtink.sync.convert

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import java.io.ByteArrayOutputStream
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/** Picture preparation: e-readers want small, baseline JPEGs. */
interface ImageCodec {
    /** Returns (bytes, extension) of a JPEG scaled to fit [limit], or null if the data is not a usable picture. */
    fun prepare(data: ByteArray, limit: Pair<Int, Int>?): Pair<ByteArray, String>?
}

object ImageCodecs {
    /** Replaceable so that unit tests can run on a plain JVM. */
    @Volatile
    var current: ImageCodec = AndroidImageCodec
}

object AndroidImageCodec : ImageCodec {
    override fun prepare(data: ByteArray, limit: Pair<Int, Int>?): Pair<ByteArray, String>? {
        if (data.isEmpty()) return null
        return try {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(data, 0, data.size, bounds)
            val w = bounds.outWidth
            val h = bounds.outHeight
            if (w <= 0 || h <= 0) return null

            // decode at a reduced size first so that huge pictures do not exhaust memory
            var sample = 1
            if (limit != null) {
                while (w / (sample * 2) >= limit.first && h / (sample * 2) >= limit.second) sample *= 2
            }
            val opts = BitmapFactory.Options().apply {
                inSampleSize = sample
                inPreferredConfig = Bitmap.Config.ARGB_8888
            }
            var bmp = BitmapFactory.decodeByteArray(data, 0, data.size, opts) ?: return null

            if (limit != null) {
                val scale = min(min(limit.first.toDouble() / bmp.width, limit.second.toDouble() / bmp.height), 1.0)
                if (scale < 1.0) {
                    val nw = max(1, (bmp.width * scale).roundToInt())
                    val nh = max(1, (bmp.height * scale).roundToInt())
                    bmp = Bitmap.createScaledBitmap(bmp, nw, nh, true)
                }
            }
            // JPEG has no transparency: flatten on white
            val flat = Bitmap.createBitmap(bmp.width, bmp.height, Bitmap.Config.ARGB_8888)
            Canvas(flat).apply {
                drawColor(Color.WHITE)
                drawBitmap(bmp, 0f, 0f, null)
            }
            val out = ByteArrayOutputStream()
            flat.compress(Bitmap.CompressFormat.JPEG, 85, out)
            out.toByteArray() to "jpg"
        } catch (e: Exception) {
            null
        } catch (e: OutOfMemoryError) {
            null
        }
    }
}
