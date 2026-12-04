package app.capta

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow

/** Ajustes do app (SharedPreferences) com estado observável pela interface. */
object Prefs {
    private lateinit var sp: SharedPreferences

    val videoQuality = MutableStateFlow("1080")    // best, 2160, 1440, 1080, 720, 480, 360
    val audioKbps = MutableStateFlow("320")        // 320, 256, 192, 128
    val checkUpdates = MutableStateFlow(true)
    val termsAccepted = MutableStateFlow(false)
    var skipVersion: String
        get() = sp.getString("skip_version", "") ?: ""
        set(v) = sp.edit().putString("skip_version", v).apply()

    fun init(ctx: Context) {
        sp = ctx.getSharedPreferences("capta", Context.MODE_PRIVATE)
        videoQuality.value = sp.getString("video_quality", "1080")!!
        audioKbps.value = sp.getString("audio_kbps", "320")!!
        checkUpdates.value = sp.getBoolean("check_updates", true)
        termsAccepted.value = sp.getBoolean("terms_accepted", false)
    }

    fun setVideoQuality(v: String) { videoQuality.value = v; sp.edit().putString("video_quality", v).apply() }
    fun setAudioKbps(v: String) { audioKbps.value = v; sp.edit().putString("audio_kbps", v).apply() }
    fun setCheckUpdates(v: Boolean) { checkUpdates.value = v; sp.edit().putBoolean("check_updates", v).apply() }
    fun acceptTerms() { termsAccepted.value = true; sp.edit().putBoolean("terms_accepted", true).apply() }
}
