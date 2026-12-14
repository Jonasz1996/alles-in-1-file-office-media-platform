package org.platform.app.music

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.builtins.serializer
import org.platform.app.PlatformApp
import org.platform.app.api.AlbumDetail
import kotlinx.serialization.json.Json
import org.platform.app.api.DownloadLink
import org.platform.app.media.Offline
import java.io.File

/**
 * Muziek offline (0.2.36): een album als bestanden op dit toestel, in de map Music van de app
 * (weg als de app weg is). Per album een map `<album-id>` met `album.json` (het album zoals de
 * server het gaf, voor zonder verbinding) en per nummer `<node-id>.audio` (ExoPlayer herkent het
 * formaat zelf). MusicService speelt een nummer van hier als het er helemaal is; anders van het
 * platform. De voortgang van muziek telt niet mee, dus er is geen wachtrij zoals bij films.
 */
object MusicOffline {
    private const val META = "album.json"
    private const val EXT = "audio"
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }

    fun dir(context: Context): File =
        (context.getExternalFilesDir(Environment.DIRECTORY_MUSIC) ?: File(context.filesDir, "music")).also { it.mkdirs() }

    private fun albumDir(context: Context, id: String) = File(dir(context), safeId(id))

    /** Alleen een id als mapnaam (een uuid), nooit een pad. */
    fun safeId(id: String): String = id.filter { it.isLetterOrDigit() || it == '-' }.take(64)

    /** De albums die (deels) offline staan, op titel. */
    fun albums(context: Context): List<AlbumDetail> =
        dir(context).listFiles()?.filter { it.isDirectory }?.mapNotNull { read(it) }
            ?.sortedBy { it.album.title.lowercase() } ?: emptyList()

    fun album(context: Context, id: String): AlbumDetail? = read(albumDir(context, id))

    private fun read(folder: File): AlbumDetail? = runCatching {
        json.decodeFromString(AlbumDetail.serializer(), File(folder, META).readText())
    }.getOrNull()

    fun isOffline(context: Context, id: String): Boolean = File(albumDir(context, id), META).isFile

    /** Wat DownloadManager nog binnenhaalt in de map van de muziek (paden). */
    private fun busy(context: Context): Set<String> {
        val dm = context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
        val folder = dir(context).absolutePath
        val q = DownloadManager.Query().setFilterByStatus(
            DownloadManager.STATUS_RUNNING or DownloadManager.STATUS_PENDING or DownloadManager.STATUS_PAUSED,
        )
        val out = mutableSetOf<String>()
        runCatching {
            dm.query(q)?.use { c ->
                val iUri = c.getColumnIndex(DownloadManager.COLUMN_LOCAL_URI)
                while (c.moveToNext()) {
                    val path = c.getString(iUri)?.let { Uri.parse(it).path } ?: continue
                    if (path.startsWith(folder)) out += path
                }
            }
        }
        return out
    }

    /** Het bestand van een nummer als het er helemaal is (niet meer bezig), anders null. */
    fun local(context: Context, node: String): File? {
        val name = "${safeId(node)}.$EXT"
        val file = dir(context).listFiles()?.asSequence()
            ?.filter { it.isDirectory }
            ?.map { File(it, name) }
            ?.firstOrNull { it.isFile && it.length() > 0 } ?: return null
        return file.takeIf { it.absolutePath !in busy(context) }
    }

    /** Hoeveel nummers van een album er al zijn (klaar). */
    fun ready(context: Context, detail: AlbumDetail): Int {
        val folder = albumDir(context, detail.album.id)
        val running = busy(context)
        return detail.tracks.count { t ->
            val f = File(folder, "${safeId(t.node_id)}.$EXT")
            f.isFile && f.length() > 0 && f.absolutePath !in running
        }
    }

    /** Alle nummers van het album naar DownloadManager (alleen via wifi als dat aan staat, zoals films). */
    suspend fun download(app: PlatformApp, context: Context, detail: AlbumDetail): Int {
        val folder = albumDir(context, detail.album.id).also { it.mkdirs() }
        withContext(Dispatchers.IO) {
            File(folder, META).writeText(json.encodeToString(AlbumDetail.serializer(), detail))
        }
        val dm = context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
        val wifiOnly = Offline.wifiOnly(context)
        var started = 0
        for (t in detail.tracks) {
            val target = File(folder, "${safeId(t.node_id)}.$EXT")
            if (target.isFile && target.length() > 0) continue
            val link = app.api.send("POST", "/api/v1/files/${t.node_id}/download-link", Unit.serializer(), Unit, DownloadLink.serializer())!!
            dm.enqueue(
                DownloadManager.Request(Uri.parse(app.api.url(link.url)))
                    .setTitle(t.title)
                    .setDescription(detail.album.title)
                    .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE)
                    .setDestinationUri(Uri.fromFile(target))
                    .setAllowedOverMetered(!wifiOnly)
                    .setAllowedOverRoaming(!wifiOnly),
            )
            started++
        }
        return started
    }

    fun delete(context: Context, id: String) {
        albumDir(context, id).deleteRecursively()
    }

    fun used(context: Context): Long = dir(context).walkTopDown().filter { it.isFile }.sumOf { it.length() }
}
