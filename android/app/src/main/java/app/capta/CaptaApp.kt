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

    fun init(ctx: Context) {
        thread(name = "engine-init") {
            try {
                YoutubeDL.getInstance().init(ctx)
                FFmpeg.getInstance().init(ctx)
                _version.value = YoutubeDL.getInstance().version(ctx) ?: ""
                ready.value = true
            } catch (e: Throwable) {
                error.value = e.message ?: e.toString()
            }
        }
    }

    fun refreshVersion(ctx: Context) {
        _version.value = YoutubeDL.getInstance().version(ctx) ?: ""
    }
}
