package app.capta

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/** Roda a fila em primeiro plano, para os downloads continuarem com a tela desligada. */
class DownloadService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var running = false
    private var lastNotify = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ServiceCompat.startForeground(
            this, NOTIF_ID, progressNotification("Preparando…", 0f),
            if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0
        )
        if (!running) {
            running = true
            scope.launch { loop() }
        }
        return START_NOT_STICKY
    }

    private suspend fun loop() {
        while (!Engine.ready.value || Engine.updating.value) {
            if (Engine.error.value != null) break
            kotlinx.coroutines.delay(300)
        }
        while (true) {
            val job = Jobs.nextQueued() ?: break
            Jobs.update(job.id, persist = true) { it.copy(status = "running", stage = "Conectando…", progress = 0f, error = null) }
            try {
                val done = Ytdl.download(this, job) { p, stage ->
                    Jobs.update(job.id) { it.copy(progress = (p / 100f).coerceIn(0f, 1f), stage = stage) }
                    val now = System.currentTimeMillis()
                    if (now - lastNotify > 700) {
                        lastNotify = now
                        notify(NOTIF_ID, progressNotification(job.title, p / 100f))
                    }
                }
                Jobs.update(job.id, persist = true) { done }
                notify(job.id.hashCode(), doneNotification(done))
            } catch (e: Throwable) {
                val canceled = Jobs.get(job.id)?.status == "canceled"
                if (!canceled) {
                    val full = e.message ?: e.toString()
                    val msg = full.lines().lastOrNull { it.contains("ERROR") } ?: full.lines().lastOrNull { it.isNotBlank() } ?: full
                    Jobs.update(job.id, persist = true) {
                        it.copy(status = "error", stage = "Falhou", error = msg.replace("ERROR: ", "").take(500),
                            detail = full.takeLast(6000))
                    }
                }
            }
        }
        running = false
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun notify(id: Int, n: Notification) {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED
        ) return
        getSystemService(NotificationManager::class.java).notify(id, n)
    }

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE
    )

    private fun progressNotification(title: String, p: Float): Notification =
        NotificationCompat.Builder(this, CaptaApp.CH_PROGRESS)
            .setSmallIcon(R.drawable.ic_stat_capta)
            .setContentTitle("Baixando")
            .setContentText(title)
            .setProgress(100, (p * 100).toInt(), p <= 0f)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openApp())
            .build()

    private fun doneNotification(job: Job): Notification =
        NotificationCompat.Builder(this, CaptaApp.CH_DONE)
            .setSmallIcon(R.drawable.ic_stat_capta)
            .setContentTitle("Download concluído")
            .setContentText(job.title)
            .setAutoCancel(true)
            .setContentIntent(openApp())
            .build()

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val NOTIF_ID = 1

        fun start(ctx: Context) {
            ContextCompat.startForegroundService(ctx, Intent(ctx, DownloadService::class.java))
        }

        fun cancel(ctx: Context, id: String) {
            Jobs.update(id, persist = true) { it.copy(status = "canceled", stage = "Cancelado") }
            YoutubeDL.getInstance().destroyProcessById(id)
            Ytdl.workDir(ctx, id).deleteRecursively()
        }
    }
}
