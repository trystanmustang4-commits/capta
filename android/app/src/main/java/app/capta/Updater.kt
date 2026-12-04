package app.capta

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

data class Release(
    val version: String,
    val notes: String,
    val page: String,
    val apkUrl: String?,
    val apkName: String?,
    val apkDigest: String?,
)

/** Procura versão nova nas Releases do GitHub e instala o APK (o Android pede confirmação). */
object Updater {
    private val repo = BuildConfig.UPDATE_REPO
    val enabled get() = repo.isNotEmpty()

    private fun ver(v: String): List<Int> =
        Regex("\\d+").findAll(v).map { it.value.toInt() }.take(3).toList().let { it + List(3 - it.size) { 0 } }

    fun isNewer(latest: String, current: String = BuildConfig.VERSION_NAME): Boolean {
        val a = ver(latest); val b = ver(current)
        for (i in 0..2) if (a[i] != b[i]) return a[i] > b[i]
        return false
    }

    suspend fun latest(): Release? = withContext(Dispatchers.IO) {
        if (!enabled) return@withContext null
        val c = URL("https://api.github.com/repos/$repo/releases/latest").openConnection() as HttpURLConnection
        c.setRequestProperty("Accept", "application/vnd.github+json")
        c.setRequestProperty("User-Agent", "Capta-Android/${BuildConfig.VERSION_NAME}")
        c.connectTimeout = 15000; c.readTimeout = 15000
        val o = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
        val tag = o.optString("tag_name").trimStart('v', 'V')
        val assets = o.optJSONArray("assets")
        val apks = (0 until (assets?.length() ?: 0)).map { assets!!.getJSONObject(it) }
            .filter { it.optString("name").endsWith(".apk", true) }
        // APK da arquitetura do aparelho; se não houver, o universal
        val pick = Build.SUPPORTED_ABIS.firstNotNullOfOrNull { abi -> apks.firstOrNull { it.optString("name").contains("-$abi.apk") } }
            ?: apks.firstOrNull { it.optString("name").contains("universal") }
        Release(
            version = tag,
            notes = o.optString("body").take(3000),
            page = o.optString("html_url", "https://github.com/$repo/releases"),
            apkUrl = pick?.optString("browser_download_url"),
            apkName = pick?.optString("name"),
            apkDigest = pick?.optString("digest")?.takeIf { it.startsWith("sha256:") },
        )
    }

    suspend fun download(ctx: Context, r: Release, onProgress: (Float) -> Unit): File = withContext(Dispatchers.IO) {
        val dir = File(ctx.cacheDir, "updates").apply { deleteRecursively(); mkdirs() }
        val dest = File(dir, r.apkName ?: "Capta.apk")
        val c = URL(r.apkUrl).openConnection() as HttpURLConnection
        c.setRequestProperty("User-Agent", "Capta-Android/${BuildConfig.VERSION_NAME}")
        c.instanceFollowRedirects = true
        val total = c.contentLengthLong.coerceAtLeast(1)
        val md = MessageDigest.getInstance("SHA-256")
        c.inputStream.use { inp ->
            dest.outputStream().use { out ->
                val buf = ByteArray(1 shl 16); var done = 0L
                while (true) {
                    val n = inp.read(buf); if (n < 0) break
                    out.write(buf, 0, n); md.update(buf, 0, n); done += n
                    onProgress(done.toFloat() / total)
                }
            }
        }
        r.apkDigest?.let { want ->
            val got = md.digest().joinToString("") { "%02x".format(it) }
            if (!want.removePrefix("sha256:").equals(got, true)) {
                dest.delete()
                throw IllegalStateException("O arquivo baixado não confere com a versão publicada (SHA-256).")
            }
        }
        dest
    }

    /** true = abriu o instalador; false = precisa liberar "instalar apps desconhecidos" primeiro. */
    fun install(ctx: Context, apk: File): Boolean {
        if (!ctx.packageManager.canRequestPackageInstalls()) {
            ctx.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            return false
        }
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", apk)
        ctx.startActivity(
            Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        return true
    }
}
