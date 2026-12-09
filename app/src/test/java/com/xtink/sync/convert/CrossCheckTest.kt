package com.xtink.sync.convert

import org.junit.Test
import java.io.File

/**
 * Converts every file of the folder named by EPUB_SAMPLES_IN into EPUB_SAMPLES_OUT.
 * Used to compare this converter with the reference (Python) converter; does nothing when the variables are unset.
 */
class CrossCheckTest {
    @Test
    fun convertSampleFolder() {
        val inDir = System.getenv("EPUB_SAMPLES_IN") ?: return
        val outDir = File(System.getenv("EPUB_SAMPLES_OUT") ?: return).apply { mkdirs() }
        ImageCodecs.current = JvmImageCodec
        for (f in File(inDir).listFiles()!!.sortedBy { it.name }) {
            val out = File(outDir, Converter.outputName(f.name))
            try {
                Converter.convert(Source(f.name, f.readBytes()), out)
            } catch (e: ConvertException) {
                File(outDir, f.name + ".error").writeText(e.message ?: "")
            }
        }
    }
}
