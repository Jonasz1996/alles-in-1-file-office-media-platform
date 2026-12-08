package org.platform.app.meldingen

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.Serializable
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Api
import org.platform.app.api.ApiException
import java.util.concurrent.TimeUnit

// Meldingscentrum (0.5.0, plugin meldingen van het platform, docs/meldingen.md): de problemen van
// het centrale meldingsysteem als meldingen op de telefoon. Urgent (5) en verstoord (4) met geluid,
// waarschuwing en info (3, 2) stil, gelukt (1) geen melding. Een probleem dat opgelost is, haalt
// zijn melding weg. Eén melding per probleem (herhalingen vervangen ze).

@Serializable
data class MKanaal(
    val topic: String,
    val name: String = "",
    val state: String = "unknown",
    val open: Int = 0,
    val unread: Int = 0,
)

@Serializable
data class MBoard(val kanalen: List<MKanaal> = emptyList(), val unread: Int = 0)

@Serializable
data class MProbleem(
    val id: String,
    val kanaal: String = "",
    val kanaal_naam: String = "",
    val title: String = "",
    val message: String = "",
    val priority: Int = 3,
    val last_at: String = "",
    val count: Int = 1,
    val open: Boolean = true,
    val unread: Boolean = false,
)

@Serializable
data class MProblemen(val items: List<MProbleem> = emptyList())

@Serializable
data class MGelezen(val ids: List<String> = emptyList(), val read: Boolean = true, val all: Boolean = false)

/** Wat de telefoon met een probleem doet (puur, getest in PureTest). */
sealed class Actie {
    data class Melden(val channel: String) : Actie()
    object Weghalen : Actie()
    object Niets : Actie()
}

object Meldingen {
    const val BASE = "/api/v1/meldingen"
    const val URGENT = "meldingen_urgent"
    const val HOOG = "meldingen_hoog"
    const val LAAG = "meldingen_laag"
    private const val PREFS = "platform.meldingen"
    private const val AFTER = "after"

    /** Het kanaal van Android voor deze prioriteit, of null (1 = gelukt/ruis: geen melding). */
    fun channelFor(priority: Int): String? = when {
        priority >= 5 -> URGENT
        priority == 4 -> HOOG
        priority >= 2 -> LAAG
        else -> null
    }

    fun actie(p: MProbleem): Actie = when {
        !p.open && p.priority >= 3 -> Actie.Weghalen
        !p.unread -> Actie.Niets
        else -> channelFor(p.priority)?.let { Actie.Melden(it) } ?: Actie.Niets
    }

    fun noteId(id: String): Int = 0x4D000000 or (id.hashCode() and 0x00FFFFFF)

    /** Nieuwe problemen ophalen en melden. De eerste keer alleen onthouden tot waar (geen stortvloed). */
    suspend fun check(app: PlatformApp) {
        if (!app.session.loggedIn) return
        val prefs = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val after = prefs.getString(AFTER, null)
        val path = "$BASE/problemen" + (after?.let { "?after=" + Api.q(it) } ?: "")
        val items = try {
            app.api.get(path, MProblemen.serializer()).items
        } catch (e: ApiException) {
            // Geen beheerder, of de plugin staat uit: niets te doen
            if (e.status == 403 || e.status == 404) return
            throw e
        }
        if (after != null) {
            for (p in items.reversed()) show(app, p)
        }
        val newest = items.maxOfOrNull { it.last_at }
        if (newest != null && (after == null || newest > after)) {
            prefs.edit().putString(AFTER, newest).apply()
        } else if (after == null) {
            prefs.edit().putString(AFTER, java.time.OffsetDateTime.now(java.time.ZoneOffset.UTC).toString()).apply()
        }
    }

    suspend fun markRead(app: PlatformApp, ids: List<String>, read: Boolean = true) {
        app.api.send<MGelezen, Unit>("POST", "$BASE/gelezen", MGelezen.serializer(), MGelezen(ids = ids, read = read), null)
        if (read) ids.forEach { cancel(app, it) }
    }

    suspend fun markAll(app: PlatformApp) {
        app.api.send<MGelezen, Unit>("POST", "$BASE/gelezen", MGelezen.serializer(), MGelezen(all = true), null)
        app.getSystemService(NotificationManager::class.java)?.let { nm ->
            nm.activeNotifications.filter { it.notification.channelId in setOf(URGENT, HOOG, LAAG) }.forEach { nm.cancel(it.id) }
        }
    }

    fun cancel(context: Context, id: String) {
        context.getSystemService(NotificationManager::class.java)?.cancel(noteId(id))
    }

    /** Bij uitloggen: de meldingen en het onthouden punt weg (ze waren van dit account). */
    fun reset(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().apply()
        context.getSystemService(NotificationManager::class.java)?.let { nm ->
            nm.activeNotifications.filter { it.notification.channelId in setOf(URGENT, HOOG, LAAG) }.forEach { nm.cancel(it.id) }
        }
    }

    private fun show(context: Context, p: MProbleem) {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        when (val a = actie(p)) {
            Actie.Weghalen -> nm.cancel(noteId(p.id))
            Actie.Niets -> {}
            is Actie.Melden -> {
                channels(context, nm)
                val open = PendingIntent.getActivity(
                    context,
                    1,
                    Intent(context, MainActivity::class.java)
                        .setAction("org.platform.app.OPEN")
                        .putExtra("route", "meldingen")
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
                val title = p.title.ifBlank { p.kanaal_naam }
                val text = (if (p.count > 1) "${p.count}× · " else "") + p.message.ifBlank { p.kanaal_naam }
                val n = Notification.Builder(context, a.channel)
                    .setSmallIcon(if (p.priority >= 4) android.R.drawable.stat_notify_error else android.R.drawable.ic_dialog_info)
                    .setContentTitle(title)
                    .setContentText(text)
                    .setSubText(p.kanaal_naam)
                    .setStyle(Notification.BigTextStyle().bigText(text))
                    .setAutoCancel(true)
                    .setContentIntent(open)
                    .setCategory(if (p.priority >= 4) Notification.CATEGORY_ERROR else Notification.CATEGORY_STATUS)
                    .build()
                runCatching { nm.notify(noteId(p.id), n) }
            }
        }
    }

    private fun channels(context: Context, nm: NotificationManager) {
        if (nm.getNotificationChannel(URGENT) != null) return
        nm.createNotificationChannel(
            NotificationChannel(URGENT, context.getString(R.string.meld_channel_urgent), NotificationManager.IMPORTANCE_HIGH)
                .apply { enableVibration(true) },
        )
        nm.createNotificationChannel(
            NotificationChannel(HOOG, context.getString(R.string.meld_channel_high), NotificationManager.IMPORTANCE_DEFAULT),
        )
        nm.createNotificationChannel(
            NotificationChannel(LAAG, context.getString(R.string.meld_channel_low), NotificationManager.IMPORTANCE_LOW)
                .apply { setSound(null, null) },
        )
    }
}

/** Om de 15 minuten (het minimum van WorkManager), en meteen bij de start van de app. */
class MeldingenWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as PlatformApp
        return try {
            Meldingen.check(app)
            Result.success()
        } catch (e: CancellationException) {
            throw e
        } catch (e: java.io.IOException) {
            Result.retry()
        } catch (e: Exception) {
            Result.success()
        }
    }

    companion object {
        private const val PERIODIC = "meldingen.periodic"
        private const val NOW = "meldingen.now"
        private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedule(context: Context) {
            val wm = WorkManager.getInstance(context)
            val req = PeriodicWorkRequestBuilder<MeldingenWorker>(15, TimeUnit.MINUTES).setConstraints(online).build()
            wm.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP, req)
            val now = OneTimeWorkRequestBuilder<MeldingenWorker>().setConstraints(online).build()
            wm.enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, now)
        }
    }
}
