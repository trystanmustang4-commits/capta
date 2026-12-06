package app.capta

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.webkit.MimeTypeMap
import androidx.core.content.FileProvider
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

data class Job(
    val id: String = UUID.randomUUID().toString(),
    val url: String,
    val title: String,
    val thumb: String? = null,
    val mode: String,               // video | audio
    val quality: String,            // video: best/2160/.../360 · audio: kbps
    val status: String = "queued",  // queued, running, done, error, canceled
    val progress: Float = 0f,
    val stage: String = "Na fila",
    val error: String? = null,
    val detail: String? = null,     // saída completa do yt-dlp quando dá erro (para copiar)
    val fileUri: String? = null,
    val fileName: String? = null,
    val mime: String? = null,
    val createdAt: Long = System.currentTimeMillis(),
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("id", id); put("url", url); put("title", title); put("thumb", thumb); put("mode", mode)
        put("quality", quality); put("status", status); put("error", error); put("detail", detail); put("fileUri", fileUri)
        put("fileName", fileName); put("mime", mime); put("createdAt", createdAt)
    }

    companion object {
        fun fromJson(o: JSONObject): Job {
            val st = o.optString("status", "queued")
            return Job(
                id = o.getString("id"), url = o.getString("url"), title = o.optString("title"),
                thumb = o.optString("thumb").ifEmpty { null }.takeIf { it != "null" },
                mode = o.optString("mode", "video"), quality = o.optString("quality", "best"),
                // app fechado ou celular desligado no meio: volta para a fila e continua do .part
                status = if (st == "running") "queued" else st,
                stage = when (st) { "done" -> "Concluído"; "running" -> "Retomando…"; "queued" -> "Na fila"; else -> "" },
                error = o.optString("error").takeIf { it.isNotEmpty() && it != "null" },
                detail = o.optString("detail").takeIf { it.isNotEmpty() && it != "null" },
                fileUri = o.optString("fileUri").takeIf { it.isNotEmpty() && it != "null" },
                fileName = o.optString("fileName").takeIf { it.isNotEmpty() && it != "null" },
                mime = o.optString("mime").takeIf { it.isNotEmpty() && it != "null" },
                createdAt = o.optLong("createdAt"),
            )
        }
    }
}

/** Lista de downloads (fila + histórico), salva em jobs.json. */
object Jobs {
    val list = MutableStateFlow<List<Job>>(emptyList())
    private lateinit var file: File

    fun load(ctx: Context) {
        file = File(ctx.filesDir, "jobs.json")
        list.value = runCatching {
            val a = JSONArray(file.readText())
            (0 until a.length()).map { Job.fromJson(a.getJSONObject(it)) }
        }.getOrDefault(emptyList())
    }

    @Synchronized
    private fun save() {
        val a = JSONArray()
        list.value.take(500).forEach { a.put(it.toJson()) }
        runCatching { file.writeText(a.toString()) }
    }

    fun add(job: Job) { list.value = listOf(job) + list.value; save() }

    fun update(id: String, persist: Boolean = false, f: (Job) -> Job) {
        synchronized(this) { list.value = list.value.map { if (it.id == id) f(it) else it } }
        if (persist) save()
    }

    fun remove(id: String) { list.value = list.value.filterNot { it.id == id }; save() }
    fun hasPending() = list.value.any { it.status == "queued" || it.status == "running" }
    fun clearFinished() { list.value = list.value.filter { it.status == "queued" || it.status == "running" }; save() }
    fun get(id: String) = list.value.firstOrNull { it.id == id }
    fun nextQueued() = list.value.lastOrNull { it.status == "queued" }   // a mais antiga primeiro
}

data class Info(
    val title: String,
    val thumb: String?,
    val uploader: String?,
    val duration: Long?,
    val heights: List<Int>,
    val entries: List<Pair<String, String>>,   // playlist: (url, título)
)

/** Conversa com o yt-dlp embutido. */
object Ytdl {
    private fun baseRequest(ctx: Context, url: String) = YoutubeDLRequest(url).apply {
        addOption("--no-warnings")
        addOption("--cache-dir", File(ctx.cacheDir, "yt-dlp").absolutePath)
        // QuickJS que vem junto com o motor: necessário para o YouTube
        val qjs = File(ctx.applicationInfo.nativeLibraryDir, "libqjs.so")
        if (qjs.exists()) addOption("--js-runtimes", "quickjs:${qjs.absolutePath}")
    }

    suspend fun info(ctx: Context, url: String): Info = withContext(Dispatchers.IO) {
        val req = baseRequest(ctx, url).apply {
            addOption("--dump-single-json")
            addOption("--flat-playlist")
        }
        val out = YoutubeDL.getInstance().execute(req, null, null).out
        val o = JSONObject(out.lines().last { it.trimStart().startsWith("{") })
        val entries = o.optJSONArray("entries")?.let { a ->
            (0 until a.length()).mapNotNull { i ->
                val e = a.optJSONObject(i) ?: return@mapNotNull null
                val u = e.optString("url").ifEmpty { e.optString("webpage_url") }
                if (u.isEmpty()) null else u to e.optString("title", "Item ${i + 1}")
            }
        } ?: emptyList()
        val heights = o.optJSONArray("formats")?.let { a ->
            (0 until a.length()).mapNotNull { a.optJSONObject(it)?.optInt("height", 0)?.takeIf { h -> h > 0 } }
        }?.distinct()?.sortedDescending() ?: emptyList()
        Info(
            title = o.optString("title", url),
            thumb = o.optString("thumbnail").ifEmpty { null }
                ?: o.optJSONArray("thumbnails")?.let { t -> t.optJSONObject(t.length() - 1)?.optString("url") },
            uploader = o.optString("uploader").ifEmpty { o.optString("channel") }.ifEmpty { null },
            duration = o.optDouble("duration").takeIf { !it.isNaN() }?.toLong(),
            heights = heights,
            entries = entries,
        )
    }

    /** Baixa para a pasta de trabalho e depois copia para Download/Capta. */
    fun download(ctx: Context, job: Job, onProgress: (Float, String) -> Unit): Job {
        // pasta fixa por download: se o app/celular desligar, o yt-dlp continua o .part daqui
        val work = workDir(ctx, job.id).apply { mkdirs() }
        val req = baseRequest(ctx, job.url).apply {
            addOption("--no-playlist")
            addOption("--newline")
            addOption("--continue")
            addOption("--no-mtime")
            addOption("--windows-filenames")
            addOption("--embed-metadata")
            addOption("-o", File(work, "%(title).150B [%(id)s].%(ext)s").absolutePath)
            addOption("--print", "after_move:filepath")
            // --print liga o modo silencioso; sem isto a tela fica parada em 0%
            addOption("--no-quiet")
            addOption("--progress")
            if (job.mode == "audio") {
                addOption("-f", "ba/b")
                addOption("-x")
                addOption("--audio-format", "mp3")
                addOption("--audio-quality", "${job.quality}K")
                addOption("--embed-thumbnail")
            } else {
                addOption("-f", "bv*+ba/b")
                // prefere H.264 + AAC (toca em qualquer celular) sem passar da resolução escolhida
                val res = if (job.quality == "best") "res" else "res:${job.quality}"
                addOption("-S", "$res,vcodec:h264,acodec:aac")
                addOption("--merge-output-format", "mp4")
            }
        }
        val resp = YoutubeDL.getInstance().execute(req, job.id) { p, _, line ->
            val stage = when {
                line.contains("[Merger]") -> "Juntando áudio e vídeo…"
                line.contains("[ExtractAudio]") -> "Convertendo para MP3…"
                line.contains("[EmbedThumbnail]") || line.contains("[Metadata]") -> "Finalizando…"
                else -> "Baixando"
            }
            onProgress(p, stage)
        }
        val path = resp.out.lines().map { it.trim() }.lastOrNull { it.isNotEmpty() && File(it).exists() }
            ?: work.listFiles()?.filter { it.isFile && !it.name.endsWith(".part") }?.maxByOrNull { it.length() }?.absolutePath
            ?: throw IllegalStateException("O yt-dlp terminou sem gerar arquivo")
        val src = File(path)
        val (uri, mime) = publish(ctx, src)
        work.deleteRecursively()
        return job.copy(status = "done", progress = 1f, stage = "Concluído", fileUri = uri.toString(),
            fileName = src.name, mime = mime)
    }

    fun workDir(ctx: Context, id: String) = File(ctx.filesDir, "work/$id")

    /** Copia para a pasta pública Download/Capta e devolve a Uri para abrir. */
    private fun publish(ctx: Context, src: File): Pair<Uri, String> {
        val ext = src.extension.lowercase()
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext)
            ?: if (ext == "mp3") "audio/mpeg" else "video/mp4"
        if (Build.VERSION.SDK_INT >= 29) {
            val cr = ctx.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, src.name)
                put(MediaStore.Downloads.MIME_TYPE, mime)
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Capta")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = cr.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("Não foi possível criar o arquivo em Download/Capta")
            cr.openOutputStream(uri)!!.use { out -> src.inputStream().use { it.copyTo(out, 1 shl 20) } }
            values.clear(); values.put(MediaStore.Downloads.IS_PENDING, 0)
            cr.update(uri, values, null, null)
            return uri to mime
        }
        @Suppress("DEPRECATION")
        val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "Capta").apply { mkdirs() }
        val dest = File(dir, src.name)
        src.copyTo(dest, overwrite = true)
        MediaScannerConnection.scanFile(ctx, arrayOf(dest.absolutePath), arrayOf(mime), null)
        return FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", dest) to mime
    }
}
