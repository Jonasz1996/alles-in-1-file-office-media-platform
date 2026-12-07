package org.platform.app.find

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.media.ToneGenerator
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import kotlinx.coroutines.CompletableDeferred
import org.platform.app.R

/**
 * Laten rinkelen (Toestel zoeken): het alarmgeluid op vol volume (ook op stil: het geluid van een
 * wekker), trillen, en een melding met het bericht en "Stoppen" (ook op het vergrendelscherm).
 * Stopt na MAX_MS vanzelf, met "Stoppen" in de melding of met de opdracht stop van het platform.
 * Alleen op de hoofdthread aanroepen.
 */
object Ringer {
    const val MAX_MS = 5 * 60_000L
    const val STOP_ACTION = "org.platform.app.find.STOP"
    private const val CHANNEL = "find.ring"
    private const val NOTE = 41

    private val main = Handler(Looper.getMainLooper())
    private var context: Context? = null
    private var player: MediaPlayer? = null
    private var tone: ToneGenerator? = null
    private var vibrator: Vibrator? = null
    private var oldVolume = -1

    @Volatile
    private var ending: CompletableDeferred<String>? = null

    /** Rinkelt het nu? */
    val ringing: Boolean get() = ending?.isActive == true

    private val timeout = Runnable { context?.let { stop(it, "timeout") } }

    /**
     * Beginnen met rinkelen. Geeft de wachter op het einde, met waarom: device (gestopt op het
     * toestel), remote (stop van het platform), timeout, replaced (een nieuwe opdracht), off
     * (Toestel zoeken uitgezet) of error (geen geluid). Een rinkel die nog liep, stopt (replaced).
     */
    fun start(context: Context, message: String): CompletableDeferred<String> {
        val app = context.applicationContext
        stop(app, "replaced")
        val done = CompletableDeferred<String>()
        this.context = app
        val am = app.getSystemService(AudioManager::class.java)
        if (am != null) {
            runCatching {
                oldVolume = am.getStreamVolume(AudioManager.STREAM_ALARM)
                am.setStreamVolume(AudioManager.STREAM_ALARM, am.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0)
            }
        }
        player = play(app)
        if (player == null) {
            tone = runCatching {
                ToneGenerator(AudioManager.STREAM_ALARM, ToneGenerator.MAX_VOLUME).also {
                    it.startTone(ToneGenerator.TONE_CDMA_EMERGENCY_RINGBACK)
                }
            }.getOrNull()
        }
        if (player == null && tone == null) {
            restoreVolume(app)
            done.complete("error")
            return done
        }
        vibrate(app)
        notify(app, message)
        ending = done
        main.postDelayed(timeout, MAX_MS)
        return done
    }

    /** Stoppen met rinkelen (niets als het niet rinkelt). */
    fun stop(context: Context, reason: String) {
        main.removeCallbacks(timeout)
        player?.let {
            runCatching { it.stop() }
            it.release()
        }
        player = null
        tone?.let {
            runCatching { it.stopTone() }
            it.release()
        }
        tone = null
        vibrator?.cancel()
        vibrator = null
        restoreVolume(context)
        runCatching { context.getSystemService(NotificationManager::class.java)?.cancel(NOTE) }
        ending?.complete(reason)
        ending = null
    }

    private fun restoreVolume(context: Context) {
        if (oldVolume < 0) return
        val am = context.getSystemService(AudioManager::class.java)
        runCatching { am?.setStreamVolume(AudioManager.STREAM_ALARM, oldVolume, 0) }
        oldVolume = -1
    }

    private fun play(context: Context): MediaPlayer? {
        val sounds = listOf(RingtoneManager.TYPE_ALARM, RingtoneManager.TYPE_RINGTONE, RingtoneManager.TYPE_NOTIFICATION)
            .mapNotNull { RingtoneManager.getDefaultUri(it) }
        for (uri in sounds) {
            val p = MediaPlayer()
            try {
                p.setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build(),
                )
                p.setDataSource(context, uri)
                p.isLooping = true
                p.prepare()
                p.start()
                return p
            } catch (e: Exception) {
                p.release()
            }
        }
        return null
    }

    private fun vibrate(context: Context) {
        val v: Vibrator? = if (Build.VERSION.SDK_INT >= 31) {
            context.getSystemService(VibratorManager::class.java)?.defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
        }
        if (v == null || !v.hasVibrator()) return
        val alarm = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build()
        @Suppress("DEPRECATION")
        runCatching { v.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 700, 500), 0), alarm) }
        vibrator = v
    }

    private fun notify(context: Context, message: String) {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        if (nm.getNotificationChannel(CHANNEL) == null) {
            val channel = NotificationChannel(
                CHANNEL,
                context.getString(R.string.find_channel_ring),
                NotificationManager.IMPORTANCE_HIGH,
            )
            // Het geluid en het trillen doet Ringer zelf
            channel.setSound(null, null)
            channel.enableVibration(false)
            channel.lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            nm.createNotificationChannel(channel)
        }
        val stop = PendingIntent.getBroadcast(
            context,
            0,
            Intent(context, RingStopReceiver::class.java).setAction(STOP_ACTION),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val text = message.ifBlank { context.getString(R.string.find_ring_text) }
        val n = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(context.getString(R.string.find_ring_title))
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setCategory(Notification.CATEGORY_ALARM)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setContentIntent(stop)
            .setDeleteIntent(stop)
            .addAction(
                Notification.Action.Builder(
                    Icon.createWithResource(context, android.R.drawable.ic_lock_idle_alarm),
                    context.getString(R.string.find_ring_stop),
                    stop,
                ).build(),
            )
            .build()
        runCatching { nm.notify(NOTE, n) }
    }
}

/** "Stoppen" in de melding (of de melding wegvegen of erop tikken). */
class RingStopReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Ringer.STOP_ACTION) Ringer.stop(context, "device")
    }
}
