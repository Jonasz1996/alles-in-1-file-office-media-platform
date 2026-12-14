package org.platform.app.ui

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.SHARE_FOLDER
import org.platform.app.sync.Remote

/** Nog vragen om meldingen? Alleen op Android 13+, als ze uit staan en de app het nog niet vroeg. */
fun needsNotifyAsk(context: Context): Boolean =
    Build.VERSION.SDK_INT >= 33 &&
        ContextCompat.checkSelfPermission(context, android.Manifest.permission.POST_NOTIFICATIONS) !=
        android.content.pm.PackageManager.PERMISSION_GRANTED &&
        !context.getSharedPreferences("upload", Context.MODE_PRIVATE).getBoolean("notify_asked", false)

fun markNotifyAsked(context: Context) =
    context.getSharedPreferences("upload", Context.MODE_PRIVATE).edit().putBoolean("notify_asked", true).apply()

/** Hoe een rij uploads afliep: geüpload, gestopt, of de fout die de rij afbrak. */
data class UploadResult(val done: Int, val stopped: Int, val error: String?)

/** Wat de melding achteraf zegt (puur, getest in PureTest). */
sealed interface UploadNote {
    data class Failed(val error: String) : UploadNote

    /** `folder`: de map "Gedeeld vanaf Android" bij delen, anders null */
    data class Done(val count: Int, val folder: String?) : UploadNote
}

/** null als er niets te melden is (alles gestopt); een fout gaat voor, ook na een paar gelukte. */
fun uploadNote(r: UploadResult, folder: String?): UploadNote? = when {
    r.error != null -> UploadNote.Failed(r.error)
    r.done == 0 -> null
    else -> UploadNote.Done(r.done, folder)
}

/** De tekst van de melding achteraf */
fun uploadSummary(context: Context, r: UploadResult, folder: String?): String? = when (val n = uploadNote(r, folder)) {
    null -> null
    is UploadNote.Failed -> context.getString(R.string.upload_failed, n.error)
    is UploadNote.Done -> if (n.folder != null) {
        context.resources.getQuantityString(R.plurals.share_done, n.count, n.count, n.folder)
    } else {
        context.resources.getQuantityString(R.plurals.upload_done, n.count, n.count)
    }
}

/**
 * Uploaden buiten het scherm (0.2.48): een foreground service met een melding, zodat een upload
 * doorloopt als je naar een ander scherm gaat, de app wegveegt of het delen-venster sluit. De
 * opdrachten gaan in een rij, één tegelijk; de voortgang staat ook bovenaan Bestanden (Uploads).
 * De leestoegang tot de bestanden komt mee in de intent (ClipData met FLAG_GRANT_READ_URI_PERMISSION).
 */
class UploadService : Service() {
    private class Job(val folder: String?, val uris: List<Uri>, val startId: Int)

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val queue = Channel<Job>(Channel.UNLIMITED)
    private var pending = 0 // alleen op de main thread

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        scope.launch { for (job in queue) run(job) }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Elke startForegroundService moet binnen 5 s een startForeground hebben
        foreground(getString(R.string.upload_running))
        val clip = intent?.clipData
        val uris = (0 until (clip?.itemCount ?: 0)).mapNotNull { clip!!.getItemAt(it).uri }
        if (uris.isEmpty()) {
            if (pending == 0) stopSelf(startId)
            return START_NOT_STICKY
        }
        pending++
        queue.trySend(Job(intent!!.getStringExtra(FOLDER), uris, startId))
        return START_NOT_STICKY
    }

    private suspend fun run(job: Job) {
        val app = application as PlatformApp
        var done = 0
        var stopped = 0
        val error = runCatching {
            val folder = job.folder ?: Remote.folder(app, Remote.root(app).folder.id, SHARE_FOLDER).id
            job.uris.forEachIndexed { i, uri ->
                foreground(getString(R.string.upload_progress, i + 1, job.uris.size))
                try {
                    upload(app, this, folder, uri)
                    done++
                } catch (e: UploadStopped) {
                    stopped++
                }
            }
        }.exceptionOrNull()?.let { it.message ?: it.toString() }
        val text = uploadSummary(this, UploadResult(done, stopped, error), if (job.folder == null) SHARE_FOLDER else null)
        withContext(Dispatchers.Main) {
            if (text != null) finished(text)
            Uploads.finished.intValue++
            pending--
            if (pending == 0) {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf(job.startId)
            }
        }
    }

    override fun onDestroy() {
        queue.close()
        scope.cancel()
        super.onDestroy()
    }

    private fun channel() {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26 && manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, getString(R.string.upload_channel), NotificationManager.IMPORTANCE_LOW),
            )
        }
    }

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE,
    )

    private fun foreground(text: String) {
        channel()
        val n = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle(getString(R.string.upload_running))
            .setContentText(text)
            .setProgress(0, 0, true)
            .setContentIntent(openApp())
            .setOngoing(true)
            .setSilent(true)
            .build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else startForeground(NOTE, n)
    }

    private fun finished(text: String) {
        channel()
        val n = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_upload_done)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(openApp())
            .setAutoCancel(true)
            .build()
        runCatching { getSystemService(NotificationManager::class.java).notify(DONE, n) }
    }

    companion object {
        private const val CHANNEL = "uploads"
        private const val NOTE = 8
        private const val DONE = 9
        private const val FOLDER = "folder"

        /** Deze bestanden uploaden naar map `folderId`; null: de map "Gedeeld vanaf Android". */
        fun start(context: Context, folderId: String?, uris: List<Uri>) {
            if (uris.isEmpty()) return
            val clip = ClipData.newRawUri("upload", uris.first())
            uris.drop(1).forEach { clip.addItem(ClipData.Item(it)) }
            val intent = Intent(context, UploadService::class.java)
                .putExtra(FOLDER, folderId)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.clipData = clip
            ContextCompat.startForegroundService(context, intent)
        }
    }
}
