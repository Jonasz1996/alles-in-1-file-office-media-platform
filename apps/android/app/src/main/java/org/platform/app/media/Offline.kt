package org.platform.app.media

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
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
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import kotlinx.serialization.json.put
import org.platform.app.api.ApiException
import org.platform.app.api.ProgressIn
import org.platform.app.music.MusicOffline
import java.time.Instant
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
import org.platform.app.ui.Pip
import org.platform.app.ui.PipVideo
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
 *
 * 0.2.1: de voortgang van offline kijken gaat wél naar het platform, zodra er weer verbinding is
 * (verder kijken op een ander toestel). Elke film krijgt bij het downloaden "<naam>.json" met de
 * node-id; bij het sluiten van de speler komt de plek in een wachtrij (SharedPreferences
 * "offline_sync"), die bij de start van de app en op de offline-pagina wordt weggewerkt. De
 * origin is "<toestel>-offline", seq de tijd in ms: zo telt een latere stand altijd.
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
        meta(video).delete()
        video.delete()
    }

    private fun meta(video: File) = File(video.parentFile, video.nameWithoutExtension + ".json")

    /** De node-id van een offline film (null: gedownload met 0.2.0 of eerder). */
    fun nodeOf(video: File): String? = runCatching {
        Json.parseToJsonElement(meta(video).readText()).jsonObject["node_id"]?.jsonPrimitive?.content
    }.getOrNull()

    private fun pending(context: Context) = context.getSharedPreferences("offline_sync", Context.MODE_PRIVATE)

    /** De plek van een offline film in de wachtrij voor het platform (de laatste telt). */
    fun queue(context: Context, node: String, position: Long, duration: Long, startedAt: Instant) {
        val item = entry(position, duration, startedAt, System.currentTimeMillis()) ?: return
        pending(context).edit().putString(node, item).apply()
    }

    /**
     * Wat er in de wachtrij komt (puur, getest in PureTest): de plek, of "end" in de laatste
     * minuut; seq = het tijdstip, zodat de server een latere plek van een ander toestel niet
     * overschrijft. Null zonder duur.
     */
    fun entry(position: Long, duration: Long, startedAt: Instant, now: Long): String? {
        if (duration <= 0) return null
        val end = position > duration - 60_000
        return buildJsonObject {
            put("position_ms", if (end) duration else position.coerceAtLeast(0))
            put("duration_ms", duration)
            put("event", if (end) "end" else "stop")
            put("started_at", startedAt.toString())
            put("seq", now)
        }.toString()
    }

    /** Een regel uit de wachtrij als ProgressIn (null: kapot, die gaat weg). */
    fun progressOf(raw: String, origin: String): ProgressIn? = runCatching {
        val o = Json.parseToJsonElement(raw).jsonObject
        ProgressIn(
            position_ms = o["position_ms"]!!.jsonPrimitive.long,
            duration_ms = o["duration_ms"]!!.jsonPrimitive.long,
            event = o["event"]!!.jsonPrimitive.content,
            origin = origin.take(64),
            seq = o["seq"]!!.jsonPrimitive.long,
            started_at = o["started_at"]!!.jsonPrimitive.content,
        )
    }.getOrNull()

    /** Na deze fout van de server niet blijven proberen (weg, geen toegang, ongeldig). */
    fun dropAfter(status: Int): Boolean = status in setOf(404, 410, 422)

    /** De wachtrij naar het platform; wat lukt (of niet meer bestaat: 404) gaat eruit. */
    suspend fun sync(app: PlatformApp, context: Context) {
        val prefs = pending(context)
        for ((node, raw) in prefs.all) {
            val body = (raw as? String)?.let { progressOf(it, app.session.deviceId + "-offline") }
            if (body == null) {
                prefs.edit().remove(node).apply()
                continue
            }
            try {
                app.api.send<ProgressIn, Unit>("PUT", "/api/v1/media/progress/$node", ProgressIn.serializer(), body, null)
                prefs.edit().remove(node).apply()
            } catch (e: ApiException) {
                // 404: weg of geen toegang meer; 422: ongeldig. Niet blijven proberen.
                if (dropAfter(e.status)) prefs.edit().remove(node).apply()
            } catch (_: Exception) {
                return // geen verbinding: later opnieuw
            }
        }
    }

    private fun safe(name: String) = name.replace(Regex("""[\\/:*?"<>|]"""), "_").take(120)

    private fun settings(context: Context) = context.getSharedPreferences("offline", Context.MODE_PRIVATE)

    /** Alleen via wifi downloaden (0.2.3; standaard aan: een film is gauw een paar GB). */
    fun wifiOnly(context: Context): Boolean = settings(context).getBoolean("wifi_only", true)

    fun setWifiOnly(context: Context, on: Boolean) {
        settings(context).edit().putBoolean("wifi_only", on).apply()
    }

    /** Vrije ruimte op de plek van de downloads. */
    fun free(context: Context): Long = runCatching { dir(context).usableSpace }.getOrDefault(0)

    private fun positions(context: Context) = context.getSharedPreferences("offline_pos", Context.MODE_PRIVATE)

    fun position(context: Context, name: String): Long = positions(context).getLong(name, 0)

    fun savePosition(context: Context, name: String, ms: Long, duration: Long) {
        // Bijna aan het einde: de volgende keer van voren
        val keep = if (duration > 0 && ms > duration - 60_000) 0 else ms
        positions(context).edit().putLong(name, keep).apply()
    }

    suspend fun download(app: PlatformApp, context: Context, card: Card, quiet: Boolean = false) {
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
                .setAllowedOverMetered(!wifiOnly(context))
                .setAllowedOverRoaming(!wifiOnly(context))
            (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
            if (!quiet) Toast.makeText(context, context.getString(R.string.offline_started), Toast.LENGTH_SHORT).show()
            runCatching {
                withContext(Dispatchers.IO) {
                    meta(target).writeText(buildJsonObject { put("node_id", node); put("title", title) }.toString())
                }
            }
            runCatching { fetchSubtitles(app, node, target) }
        } catch (e: Exception) {
            Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
        }
    }

    /**
     * Welke afleveringen van een seizoen downloaden (0.2.23): wat je nog niet zag; heb je alles al
     * gezien, dan het hele seizoen. Alleen afleveringen met een bestand.
     */
    fun seasonToDownload(episodes: List<Card>): List<Card> {
        val files = episodes.filter { it.node_id != null }
        return files.filter { !it.watched }.ifEmpty { files }
    }

    /** Een heel seizoen in de wachtrij van DownloadManager, met één melding. */
    suspend fun downloadSeason(app: PlatformApp, context: Context, episodes: List<Card>) {
        val todo = seasonToDownload(episodes)
        todo.forEach { download(app, context, it, quiet = true) }
        Toast.makeText(
            context,
            context.resources.getQuantityString(R.plurals.offline_season_started, todo.size, todo.size),
            Toast.LENGTH_SHORT,
        ).show()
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
fun OfflineScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    LaunchedEffect(Unit) { Offline.sync(app, context) }
    var files by remember { mutableStateOf(Offline.files(context)) }
    var running by remember { mutableStateOf(Offline.running(context)) }
    LaunchedEffect(Unit) {
        while (isActive) {
            delay(2000)
            running = Offline.running(context)
            files = Offline.files(context)
        }
    }
    var albums by remember { mutableStateOf(MusicOffline.albums(context)) }
    var wifi by remember { mutableStateOf(Offline.wifiOnly(context)) }
    var confirmClear by remember { mutableStateOf(false) }
    val busy = running.map { it.name }.toSet()
    val ready = files.filter { it.name !in busy }
    if (confirmClear) {
        // Alles wissen (0.2.31): eerst vragen, dit kan niet ongedaan
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { confirmClear = false },
            title = { Text(stringResource(R.string.offline_clear_title)) },
            text = { Text(stringResource(R.string.offline_clear_text, ready.size, size(ready.sumOf { it.length() }))) },
            confirmButton = {
                androidx.compose.material3.TextButton(onClick = {
                    ready.forEach { Offline.delete(it) }
                    files = Offline.files(context)
                    confirmClear = false
                }) { Text(stringResource(R.string.offline_clear_go)) }
            },
            dismissButton = {
                androidx.compose.material3.TextButton(onClick = { confirmClear = false }) { Text(stringResource(R.string.cancel)) }
            },
        )
    }
    LazyColumn(Modifier.fillMaxSize()) {
        item(key = "settings") {
            Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.offline_wifi_only), modifier = Modifier.weight(1f))
                    Spacer(Modifier.width(8.dp))
                    Switch(checked = wifi, onCheckedChange = { wifi = it; Offline.setWifiOnly(context, it) })
                }
                Text(
                    stringResource(R.string.offline_free, size(Offline.free(context))),
                    style = MaterialTheme.typography.bodySmall,
                )
                if (ready.isNotEmpty()) {
                    // In gebruik door offline films, en alles in één keer wissen (0.2.31)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            stringResource(R.string.offline_used, size(ready.sumOf { it.length() }), ready.size),
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.weight(1f),
                        )
                        androidx.compose.material3.TextButton(onClick = { confirmClear = true }) {
                            Text(stringResource(R.string.offline_clear))
                        }
                    }
                }
            }
        }
        if (ready.isEmpty() && running.isEmpty() && albums.isEmpty()) {
            item(key = "empty") { Text(stringResource(R.string.offline_empty), modifier = Modifier.padding(16.dp)) }
        }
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
        // Muziek offline (0.2.36): de albums, tik om te spelen
        if (albums.isNotEmpty()) {
            item(key = "music") {
                Text(stringResource(R.string.offline_music), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 16.dp, top = 16.dp, end = 16.dp))
            }
            items(albums, key = { "m${it.album.id}" }) { a ->
                ListItem(
                    headlineContent = { Text(a.album.title) },
                    supportingContent = { Text(stringResource(R.string.offline_music_album, a.album.album_artist, a.tracks.size)) },
                    trailingContent = {
                        IconButton(onClick = { MusicOffline.delete(context, a.album.id); albums = MusicOffline.albums(context) }) {
                            Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.offline_delete))
                        }
                    },
                    modifier = Modifier.clickable { open("music/album/${a.album.id}") },
                )
            }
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
fun OfflinePlayer(app: PlatformApp, name: String) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val started = remember { Instant.now() }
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
            Offline.nodeOf(file)?.let { node ->
                Offline.queue(context, node, player.currentPosition, player.duration, started)
                // Meteen proberen; lukt het niet (offline), dan bij de volgende start
                scope.launch(Dispatchers.IO + NonCancellable) { Offline.sync(app, context.applicationContext) }
            }
            player.release()
        }
    }
    PipVideo(active = true) { player.pause() }
    val pip = Pip.inPip
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView(
            factory = {
                PlayerView(it).apply {
                    this.player = player
                    setShowSubtitleButton(true)
                    doubleTapSeek()
                    // Dezelfde stijl als bij streamen (gekozen in de speler, 0.2.9)
                    val prefs = PlayerPrefs(it)
                    styleSubtitles(this, prefs.subSize, prefs.subBox)
                    isFocusable = true
                    requestFocus()
                }
            },
            update = { it.useController = !pip },
            modifier = Modifier.fillMaxSize(),
        )
    }
}
