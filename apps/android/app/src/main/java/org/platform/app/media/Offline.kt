package org.platform.app.media

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.builtins.serializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Card
import org.platform.app.api.DownloadLink
import org.platform.app.api.PlayIn
import org.platform.app.api.PlayOut
import org.platform.app.ui.size
import java.io.File

/**
 * Offline kijken: een film of aflevering als bestand op dit toestel (de map Movies van de app;
 * weg als de app weg is). Afspelen gaat dan zonder het platform.
 *
 * 0.2: de ondertitels gaan mee (elk als "<naam>.<taal>.vtt" naast de film, via een sessie van
 * het platform: ook ingebedde tekstondertitels), de lijst toont wat nog binnenkomt (met procent
 * en stoppen), en de speler onthoudt per film waar je was. De voortgang op het platform telt
 * offline niet mee.
 */
object Offline {
    private val SIDE = setOf("vtt", "part", "json")

    fun dir(context: Context): File =
        (context.getExternalFilesDir(Environment.DIRECTORY_MOVIES) ?: File(context.filesDir, "movies")).also { it.mkdirs() }

    fun files(context: Context): List<File> =
        dir(context).listFiles()
            ?.filter { it.isFile && it.extension.lowercase() !in SIDE && !it.name.startsWith(".") }
            ?.sortedBy { it.name.lowercase() } ?: emptyList()

    /** De ondertitels naast een film: (bestand, taal of null). */
    fun subtitles(video: File): List<Pair<File, String?>> {
        val base = video.nameWithoutExtension + "."
        return video.parentFile?.listFiles()
            ?.filter { it.isFile && it.name.startsWith(base) && it.extension == "vtt" }
            ?.map { it to it.name.removePrefix(base).removeSuffix(".vtt").substringBefore('.').takeIf { l -> l.length in 2..3 } }
            ?: emptyList()
    }

    fun delete(video: File) {
        subtitles(video).forEach { it.first.delete() }
        video.delete()
    }

    private fun safe(name: String) = name.replace(Regex("""[\\/:*?"<>|]"""), "_").take(120)

    private fun positions(context: Context) = context.getSharedPreferences("offline_pos", Context.MODE_PRIVATE)

    fun position(context: Context, name: String): Long = positions(context).getLong(name, 0)

    fun savePosition(context: Context, name: String, ms: Long, duration: Long) {
        // Bijna aan het einde: de volgende keer van voren
        val keep = if (duration > 0 && ms > duration - 60_000) 0 else ms
        positions(context).edit().putLong(name, keep).apply()
    }

    suspend fun download(app: PlatformApp, context: Context, card: Card) {
        val node = card.node_id ?: return
        try {
            val link = app.api.send("POST", "/api/v1/files/$node/download-link", Unit.serializer(), Unit, DownloadLink.serializer())!!
            val title = buildString {
                append(card.title)
                if (card.season != null && card.episode != null) append(" S%02dE%02d".format(card.season, card.episode))
                else if (card.year != null) append(" (${card.year})")
            }
            val ext = Uri.parse(link.url).lastPathSegment?.substringAfterLast('.', "")?.takeIf { it.length in 2..4 } ?: "mkv"
            val target = File(dir(context), "${safe(title)}.$ext")
            val request = DownloadManager.Request(Uri.parse(app.api.url(link.url)))
                .setTitle(title)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationUri(Uri.fromFile(target))
            (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
            Toast.makeText(context, context.getString(R.string.offline_started), Toast.LENGTH_SHORT).show()
            runCatching { fetchSubtitles(app, node, target) }
        } catch (e: Exception) {
            Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
        }
    }

    /** De ondertitels die klaar zijn, als WebVTT naast de film; daarna de sessie dicht. */
    private suspend fun fetchSubtitles(app: PlatformApp, node: String, target: File) {
        val out = app.api.send("POST", "/api/v1/media/$node/play", PlayIn.serializer(), PlayIn(), PlayOut.serializer())!!
        try {
            val used = mutableSetOf<String>()
            for (t in out.tracks.subtitles.filter { it.state == "ready" }) {
                var tag = (t.lang ?: "und").lowercase().take(3)
                if (t.forced) tag += ".forced"
                var n = 2
                val first = tag
                while (!used.add(tag)) tag = "$first.${n++}"
                val text = app.api.call("GET", "/api/v1/stream/${out.sid}/subs/${t.id}.vtt").use { it.body?.bytes() } ?: continue
                withContext(Dispatchers.IO) { File(target.parentFile, "${target.nameWithoutExtension}.$tag.vtt").writeBytes(text) }
            }
        } finally {
            runCatching { app.api.call("DELETE", "/api/v1/stream/${out.sid}").close() }
        }
    }

    /** Wat er nu binnenkomt in de map: (id, naam, binnen, totaal). */
    data class Running(val id: Long, val name: String, val done: Long, val total: Long)

    fun running(context: Context): List<Running> {
        val dm = context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
        val folder = dir(context).absolutePath
        val q = DownloadManager.Query().setFilterByStatus(
            DownloadManager.STATUS_RUNNING or DownloadManager.STATUS_PENDING or DownloadManager.STATUS_PAUSED,
        )
        val out = mutableListOf<Running>()
        runCatching {
            dm.query(q)?.use { c ->
                val iId = c.getColumnIndex(DownloadManager.COLUMN_ID)
                val iUri = c.getColumnIndex(DownloadManager.COLUMN_LOCAL_URI)
                val iDone = c.getColumnIndex(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR)
                val iTotal = c.getColumnIndex(DownloadManager.COLUMN_TOTAL_SIZE_BYTES)
                while (c.moveToNext()) {
                    val path = c.getString(iUri)?.let { Uri.parse(it).path } ?: continue
                    if (!path.startsWith(folder)) continue
                    out += Running(c.getLong(iId), File(path).name, c.getLong(iDone), c.getLong(iTotal))
                }
            }
        }
        return out
    }

    fun cancel(context: Context, id: Long) {
        (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).remove(id)
    }
}

@Composable
fun OfflineScreen(open: (String) -> Unit) {
    val context = LocalContext.current
    var files by remember { mutableStateOf(Offline.files(context)) }
    var running by remember { mutableStateOf(Offline.running(context)) }
    LaunchedEffect(Unit) {
        while (isActive) {
            delay(2000)
            running = Offline.running(context)
            files = Offline.files(context)
        }
    }
    val busy = running.map { it.name }.toSet()
    val ready = files.filter { it.name !in busy }
    if (ready.isEmpty() && running.isEmpty()) {
        Text(stringResource(R.string.offline_empty), modifier = Modifier.padding(16.dp))
        return
    }
    LazyColumn(Modifier.fillMaxSize()) {
        items(running, key = { "r${it.id}" }) { r ->
            ListItem(
                headlineContent = { Text(r.name.substringBeforeLast('.')) },
                supportingContent = {
                    Column {
                        val pct = if (r.total > 0) (r.done * 100 / r.total).toInt() else 0
                        Text(stringResource(R.string.offline_busy, pct) + if (r.total > 0) " · ${size(r.total)}" else "")
                        LinearProgressIndicator(
                            progress = { if (r.total > 0) r.done.toFloat() / r.total else 0f },
                            modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
                        )
                    }
                },
                trailingContent = {
                    IconButton(onClick = { Offline.cancel(context, r.id); running = Offline.running(context) }) {
                        Icon(Icons.Filled.Close, contentDescription = stringResource(R.string.offline_cancel))
                    }
                },
            )
        }
        items(ready, key = { it.name }) { f ->
            val subs = Offline.subtitles(f).mapNotNull { it.second }.distinct()
            ListItem(
                headlineContent = { Text(f.nameWithoutExtension) },
                supportingContent = {
                    Text(size(f.length()) + if (subs.isNotEmpty()) " · " + subs.joinToString(", ") { it.uppercase() } else "")
                },
                trailingContent = {
                    IconButton(onClick = { Offline.delete(f); files = Offline.files(context) }) {
                        Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.offline_delete))
                    }
                },
                modifier = Modifier.clickable { open("offline/${Uri.encode(f.name)}") },
            )
        }
    }
}

@Composable
fun OfflinePlayer(name: String) {
    val context = LocalContext.current
    val player = remember { ExoPlayer.Builder(context).build() }
    val prefs = remember { PlayerPrefs(context) }
    DisposableEffect(name) {
        val file = File(Offline.dir(context), name)
        val subs = Offline.subtitles(file).map { (f, lang) ->
            MediaItem.SubtitleConfiguration.Builder(Uri.fromFile(f))
                .setMimeType(MimeTypes.TEXT_VTT)
                .setLanguage(lang)
                .setLabel(f.name.removePrefix(file.nameWithoutExtension + ".").removeSuffix(".vtt").uppercase())
                .build()
        }
        val b = player.trackSelectionParameters.buildUpon()
        prefs.audioLang?.let { b.setPreferredAudioLanguage(it) }
        when (val s = prefs.subLang) {
            null -> {}
            "off" -> b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
            else -> b.setPreferredTextLanguage(s)
        }
        player.trackSelectionParameters = b.build()
        player.setMediaItem(MediaItem.Builder().setUri(Uri.fromFile(file)).setSubtitleConfigurations(subs).build(), Offline.position(context, name))
        player.prepare()
        player.playWhenReady = true
        onDispose {
            Offline.savePosition(context, name, player.currentPosition, player.duration)
            player.release()
        }
    }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView(
            factory = { PlayerView(it).apply { this.player = player; setShowSubtitleButton(true) } },
            modifier = Modifier.fillMaxSize(),
        )
    }
}
