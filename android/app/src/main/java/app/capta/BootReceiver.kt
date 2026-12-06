package app.capta

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat

/**
 * Celular ligou (ou o app foi atualizado) com downloads pela metade: avisa e, ao tocar,
 * o Capta abre e continua de onde parou. (O Android não deixa iniciar o download sozinho
 * em segundo plano logo após ligar.)
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val n = Jobs.list.value.count { it.status == "queued" || it.status == "running" }
        if (n == 0) return
        if (Build.VERSION.SDK_INT >= 33 &&
            ctx.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        val open = PendingIntent.getActivity(
            ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE
        )
        val notif = NotificationCompat.Builder(ctx, CaptaApp.CH_DONE)
            .setSmallIcon(R.drawable.ic_stat_capta)
            .setContentTitle(if (n == 1) "1 download pela metade" else "$n downloads pela metade")
            .setContentText("Toque para continuar de onde parou")
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        ctx.getSystemService(NotificationManager::class.java).notify(NOTIF_ID, notif)
    }

    companion object {
        const val NOTIF_ID = 2
    }
}