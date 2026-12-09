package com.xtink.sync

import android.content.Context
import androidx.documentfile.provider.DocumentFile
import com.xtink.sync.convert.ConvertException
import com.xtink.sync.convert.Converter
import com.xtink.sync.convert.Options
import com.xtink.sync.convert.Source
import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class SyncOutcome(val ok: Boolean, val message: String)

/**
 * Looks at the chosen phone folder and sends every book that has not been sent yet.
 * A book is identified by "name|size", so a file that is replaced with a different size is sent again.
 * Books that are already on the reader (same name) are marked as sent and not uploaded again.
 *
 * With conversion switched on, documents the reader cannot open (fb2, docx, ...) and plain text are
 * converted to EPUB first and sent under the name "<book>.epub".
 */
object Syncer {

    private val lock = Any()

    /** Formats CrossPoint opens as they are. */
    private val NATIVE_EXTENSIONS = setOf("epub", "txt", "md", "xtc")

    /** Formats that are never converted (already in the reader's own format). */
    private val AS_IS_EXTENSIONS = setOf("epub", "xtc")

    private const val MAX_SOURCE_BYTES = 80L * 1024 * 1024

    /** Runs one sync. Safe to call from a background thread; concurrent calls wait for each other. */
    fun run(context: Context): SyncOutcome = synchronized(lock) { doSync(context) }

    private fun doSync(context: Context): SyncOutcome {
        val prefs = Prefs(context)
        val readerUrl = prefs.readerUrl
        val folderUri = prefs.localFolder
        if (readerUrl.isBlank()) return finish(prefs, false, "Укажите адрес читалки")
        if (folderUri == null) return finish(prefs, false, "Выберите папку с книгами")

        val folder = DocumentFile.fromTreeUri(context, folderUri)
        if (folder == null || !folder.isDirectory) {
            return finish(prefs, false, "Папка недоступна, выберите её заново")
        }

        val client = ReaderClient(readerUrl)
        val remoteFolder = prefs.remoteFolder

        val remoteNames = try {
            client.listFileNames(remoteFolder)
        } catch (e: IOException) {
            return finish(
                prefs, false,
                "Читалка не отвечает (${e.message}). На ней откройте File Transfer → Join Network и проверьте адрес."
            )
        }

        val convertOn = prefs.convertToEpub
        val options = Options(keepImages = prefs.keepImages)
        val books = folder.listFiles().filter { it.isFile && isBook(it.name, convertOn) }
        val known = prefs.uploaded.toMutableSet()
        var sent = 0
        var converted = 0
        var alreadyThere = 0
        var failed = 0
        var lastError = ""
        var folderReady = false
        val tmpDir = File(context.cacheDir, "convert").apply { mkdirs() }

        for (file in books) {
            val name = file.name ?: continue
            val key = "$name|${file.length()}"
            if (key in known) continue

            val convert = needsConversion(name, convertOn)
            val remoteName = if (convert) Converter.outputName(name) else name

            if (remoteName in remoteNames) {
                known += key
                alreadyThere++
                prefs.uploaded = known
                continue
            }

            var epub: File? = null
            try {
                if (convert) {
                    epub = File(tmpDir, "book.epub")
                    try {
                        convertToFile(context, file, name, epub, options)
                    } catch (e: ConvertException) {
                        // the file itself is the problem: do not retry it on every run
                        known += key
                        prefs.uploaded = known
                        failed++
                        lastError = "$name: ${e.message}"
                        continue
                    }
                }
                if (!folderReady) {
                    client.ensureFolder(remoteFolder)
                    folderReady = true
                }
                val ready = epub
                if (ready != null) {
                    client.upload(remoteFolder, remoteName, ready.length()) { ready.inputStream() }
                } else {
                    client.upload(remoteFolder, remoteName, file.length()) {
                        context.contentResolver.openInputStream(file.uri)
                            ?: throw IOException("нет доступа к файлу $name")
                    }
                }
                known += key
                remoteNames += remoteName
                sent++
                if (convert) converted++
            } catch (e: IOException) {
                failed++
                lastError = "$name: ${e.message}"
            } finally {
                epub?.delete()
            }
            prefs.uploaded = known
        }

        if (books.isEmpty()) {
            val kinds = if (convertOn) "epub, fb2, docx, txt, ..." else "epub, txt, md, xtc"
            return finish(prefs, true, "В папке нет книг ($kinds)")
        }
        val message = buildString {
            append("Отправлено: $sent")
            if (converted > 0) append(" (сконвертировано в EPUB: $converted)")
            append(", уже были на читалке: $alreadyThere")
            if (failed > 0) append(", ошибок: $failed ($lastError)")
        }
        return finish(prefs, failed == 0, message)
    }

    /** Reads [file] from the phone and writes it as an EPUB to [out]. Throws ConvertException if it cannot be converted. */
    private fun convertToFile(context: Context, file: DocumentFile, name: String, out: File, options: Options) {
        if (file.length() > MAX_SOURCE_BYTES) throw ConvertException("файл слишком большой для конвертации")
        val data = try {
            context.contentResolver.openInputStream(file.uri)?.use { it.readBytes() }
        } catch (e: IOException) {
            throw IOException("не удалось прочитать файл: ${e.message}", e)
        } ?: throw IOException("нет доступа к файлу")
        Converter.convert(Source(name, data), out, options)
    }

    private fun extension(name: String): String = name.substringAfterLast('.', "").lowercase(Locale.ROOT)

    /** True if [name] must be turned into an EPUB before sending. */
    private fun needsConversion(name: String, convertOn: Boolean): Boolean {
        if (!convertOn) return false
        val ext = extension(name)
        return ext !in AS_IS_EXTENSIONS && ext in Converter.SUPPORTED_EXTENSIONS
    }

    private fun isBook(name: String?, convertOn: Boolean): Boolean {
        if (name == null || name.startsWith(".")) return false
        val ext = extension(name)
        return ext in NATIVE_EXTENSIONS || (convertOn && ext in Converter.SUPPORTED_EXTENSIONS)
    }

    private fun finish(prefs: Prefs, ok: Boolean, message: String): SyncOutcome {
        val time = SimpleDateFormat("dd.MM HH:mm", Locale.getDefault()).format(Date())
        val text = "$time: $message"
        prefs.lastStatus = text
        return SyncOutcome(ok, text)
    }
}
