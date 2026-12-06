package app.capta

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlin.concurrent.thread

class CaptaApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Prefs.init(this)
        Jobs.load(this)
        createChannels()
        Engine.init(this)
    }

    private fun createChannels() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CH_PROGRESS, "Downloads em andamento", NotificationManager.IMPORTANCE_LOW)
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_DONE, "Downloads concluídos", NotificationManager.IMPORTANCE_DEFAULT)
        )
    }

    companion object {
        const val CH_PROGRESS = "progress"
        const val CH_DONE = "done"
    }
}

/** Motor (yt-dlp + Python + ffmpeg embutidos). A preparação leva alguns segundos na primeira vez. */
object Engine {
    val ready = MutableStateFlow(false)
    val error = MutableStateFlow<String?>(null)
    val version: StateFlow<String> get() = _version
    private val _version = MutableStateFlow("")

    /** true enquanto o yt-dlp se atualiza (a fila espera terminar). */
    val updating = MutableStateFlow(false)

    fun init(ctx: Context) {
        thread(name = "engine-init") {
            try {
                YoutubeDL.getInstance().init(ctx)
                FFmpeg.getInstance().init(ctx)
                _version.value = YoutubeDL.getInstance().version(ctx) ?: ""
                updating.value = updateDue(ctx)   // antes do ready: a fila não começa no meio da troca
                ready.value = true
            } catch (e: Throwable) {
                error.value = e.message ?: e.toString()
                return@thread
            }
            if (updating.value) update(ctx, YoutubeDL.UpdateChannel._STABLE)
        }
    }

    /** Os sites (YouTube principalmente) mudam toda semana; o yt-dlp embutido envelhece.
     *  Atualiza sozinho uma vez por dia, quando nada está baixando. */
    private fun updateDue(ctx: Context): Boolean {
        val last = ctx.getSharedPreferences("capta", Context.MODE_PRIVATE).getLong("ytdlp_checked", 0)
        return System.currentTimeMillis() - last > 20 * 3600 * 1000L
    }

    private fun update(ctx: Context, channel: YoutubeDL.UpdateChannel) {
        updating.value = true
        try {
            YoutubeDL.getInstance().updateYoutubeDL(ctx, channel)
            refreshVersion(ctx)
            ctx.getSharedPreferences("capta", Context.MODE_PRIVATE).edit()
                .putLong("ytdlp_checked", System.currentTimeMillis()).apply()
        } catch (e: Throwable) {
            // sem internet etc.: tenta de novo na próxima abertura
            android.util.Log.w("Capta", "yt-dlp não atualizou", e)
        } finally {
            updating.value = false
        }
    }

    fun refreshVersion(ctx: Context) {
        _version.value = YoutubeDL.getInstance().version(ctx) ?: ""
    }
}
