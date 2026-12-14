package org.platform.app.music

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed as listItemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.RepeatOne
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import coil.compose.AsyncImage
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.AlbumCard
import org.platform.app.api.AlbumDetail
import org.platform.app.api.AlbumPage
import org.platform.app.api.Api
import org.platform.app.api.MediaHome
import org.platform.app.api.MusicTrack
import org.platform.app.ui.Loaded
import org.platform.app.ui.imageRequest
import org.platform.app.ui.tvFocus

/** De verbinding met MusicService (één per app). */
object Music {
    private var future: ListenableFuture<MediaController>? = null

    fun controller(context: Context): ListenableFuture<MediaController> {
        future?.let { f ->
            val broken = f.isCancelled || (f.isDone && runCatching { f.get() }.isFailure)
            if (!broken) return f
        }
        val token = SessionToken(context.applicationContext, ComponentName(context.applicationContext, MusicService::class.java))
        return MediaController.Builder(context.applicationContext, token).buildAsync().also { future = it }
    }

    private fun items(app: PlatformApp, tracks: List<MusicTrack>, album: AlbumCard?): List<MediaItem> = tracks.map { t ->
        MediaItem.Builder()
            .setMediaId(t.node_id)
            .setUri(musicUri(t.node_id))
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(t.title)
                    .setArtist(t.artist ?: album?.album_artist)
                    .setAlbumTitle(album?.title)
                    .setArtworkUri(album?.cover?.let { Uri.parse(app.api.url(it)) })
                    .build(),
            )
            .build()
    }

    /**
     * Nummers aan de wachtrij toevoegen (0.2.28): `next` net na het huidige nummer, anders
     * achteraan. Is de wachtrij leeg, dan begint het gewoon te spelen.
     */
    fun enqueue(app: PlatformApp, context: Context, tracks: List<MusicTrack>, album: AlbumCard?, next: Boolean) {
        val items = items(app, tracks, album)
        val f = controller(context)
        f.addListener({
            val c = runCatching { f.get() }.getOrNull() ?: return@addListener
            if (c.mediaItemCount == 0) {
                c.setMediaItems(items)
                c.prepare()
                c.play()
            } else {
                c.addMediaItems(queueIndex(c.currentMediaItemIndex, c.mediaItemCount, next), items)
            }
        }, ContextCompat.getMainExecutor(context))
    }

    /** Een rij nummers afspelen vanaf `start` (shuffle: in willekeurige volgorde). */
    fun play(app: PlatformApp, context: Context, tracks: List<MusicTrack>, start: Int, album: AlbumCard?, shuffle: Boolean = false) {
        val items = items(app, tracks, album)
        val f = controller(context)
        f.addListener({
            val c = runCatching { f.get() }.getOrNull() ?: return@addListener
            c.shuffleModeEnabled = shuffle
            c.setMediaItems(items, start.coerceIn(0, (items.size - 1).coerceAtLeast(0)), 0)
            c.prepare()
            c.play()
        }, ContextCompat.getMainExecutor(context))
    }
}

/** De muziekbalk onderaan (boven de tabs) zolang er iets in de wachtrij staat. Tik erop voor de wachtrij. */
@Composable
fun MusicBar() {
    val context = LocalContext.current
    var controller by remember { mutableStateOf<MediaController?>(null) }
    var title by remember { mutableStateOf<String?>(null) }
    var artist by remember { mutableStateOf<String?>(null) }
    var playing by remember { mutableStateOf(false) }
    var hasNext by remember { mutableStateOf(false) }
    var visible by remember { mutableStateOf(false) }
    var showQueue by remember { mutableStateOf(false) }
    // Telt bij elke gebeurtenis van de speler: de wachtrij tekent dan opnieuw
    var tick by remember { mutableStateOf(0) }
    DisposableEffect(Unit) {
        val f = Music.controller(context)
        fun sync(player: Player) {
            val m = player.mediaMetadata
            title = m.title?.toString()
            artist = m.artist?.toString()
            playing = player.isPlaying
            hasNext = player.hasNextMediaItem()
            visible = player.mediaItemCount > 0
            tick++
        }
        val listener = object : Player.Listener {
            override fun onEvents(player: Player, events: Player.Events) = sync(player)
        }
        f.addListener({
            val c = runCatching { f.get() }.getOrNull() ?: return@addListener
            controller = c
            c.addListener(listener)
            sync(c)
        }, ContextCompat.getMainExecutor(context))
        onDispose { controller?.removeListener(listener) }
    }
    val c = controller
    if (!visible || c == null) return
    Surface(tonalElevation = 3.dp, modifier = Modifier.fillMaxWidth().clickable { showQueue = true }) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(title.orEmpty(), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
                artist?.let { Text(it, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall) }
            }
            IconButton(onClick = { if (c.isPlaying) c.pause() else c.play() }) {
                Icon(
                    if (playing) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                    contentDescription = stringResource(if (playing) R.string.music_pause else R.string.music_play),
                )
            }
            IconButton(onClick = { c.seekToNextMediaItem() }, enabled = hasNext) {
                Icon(Icons.Filled.SkipNext, contentDescription = stringResource(R.string.music_next))
            }
        }
    }
    if (showQueue) QueueDialog(c, tick) { showQueue = false }
}

/** Waar nummers in de wachtrij komen: net na het huidige (`next`) of achteraan. */
fun queueIndex(current: Int, count: Int, next: Boolean): Int =
    if (next && current in 0 until count) current + 1 else count

/** De volgende stand van herhalen: uit → alles → dit nummer → uit. */
fun nextRepeat(mode: Int): Int = when (mode) {
    Player.REPEAT_MODE_OFF -> Player.REPEAT_MODE_ALL
    Player.REPEAT_MODE_ALL -> Player.REPEAT_MODE_ONE
    else -> Player.REPEAT_MODE_OFF
}

/** De wachtrij (0.2.8): vorige/volgende, herhalen, willekeurig, en een nummer kiezen. */
@Composable
private fun QueueDialog(c: MediaController, tick: Int, onClose: () -> Unit) {
    // tick: opnieuw lezen na elke gebeurtenis van de speler
    val current = remember(tick) { c.currentMediaItemIndex }
    val items = remember(tick) {
        (0 until c.mediaItemCount).map { i ->
            val m = c.getMediaItemAt(i).mediaMetadata
            Triple(i, m.title?.toString().orEmpty(), m.artist?.toString())
        }
    }
    val repeat = remember(tick) { c.repeatMode }
    val shuffle = remember(tick) { c.shuffleModeEnabled }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.music_queue)) },
        text = {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { c.seekToPrevious() }) {
                        Icon(Icons.Filled.SkipPrevious, contentDescription = stringResource(R.string.music_previous))
                    }
                    IconButton(onClick = { c.seekToNextMediaItem() }, enabled = c.hasNextMediaItem()) {
                        Icon(Icons.Filled.SkipNext, contentDescription = stringResource(R.string.music_next))
                    }
                    IconButton(onClick = { c.repeatMode = nextRepeat(c.repeatMode) }) {
                        Icon(
                            if (repeat == Player.REPEAT_MODE_ONE) Icons.Filled.RepeatOne else Icons.Filled.Repeat,
                            contentDescription = stringResource(R.string.music_repeat),
                            tint = if (repeat == Player.REPEAT_MODE_OFF) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.primary,
                        )
                    }
                    IconButton(onClick = { c.shuffleModeEnabled = !c.shuffleModeEnabled }) {
                        Icon(
                            Icons.Filled.Shuffle,
                            contentDescription = stringResource(R.string.music_shuffle),
                            tint = if (shuffle) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
                SleepRow(c, tick)
                LazyColumn(Modifier.heightIn(max = 420.dp)) {
                    items(items, key = { it.first }) { (i, t, a) ->
                        ListItem(
                            headlineContent = {
                                Text(
                                    t,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    color = if (i == current) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                                )
                            },
                            supportingContent = if (a != null) { { Text(a, maxLines = 1, overflow = TextOverflow.Ellipsis) } } else null,
                            modifier = Modifier.clickable { c.seekTo(i, 0); c.play() },
                        )
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.close)) } },
    )
}

/** Muziek: de bibliotheken met muziek en hun albums. */
@Composable
fun MusicScreen(app: PlatformApp, open: (String) -> Unit) {
    Loaded(Unit, { app.api.get("/api/v1/media/home", MediaHome.serializer()).libraries.filter { it.kind == "music" } }) { libs, _ ->
        if (libs.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                Text(stringResource(R.string.music_none))
            }
            return@Loaded
        }
        var chosen by remember { mutableStateOf(libs.first().id) }
        Column(Modifier.fillMaxSize()) {
            Text(stringResource(R.string.music), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(16.dp))
            if (libs.size > 1) {
                LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(libs, key = { it.id }) { l ->
                        FilterChip(selected = l.id == chosen, onClick = { chosen = l.id }, label = { Text(l.name) })
                    }
                }
            }
            Albums(app, chosen, open)
        }
    }
}

@Composable
private fun Albums(app: PlatformApp, library: String, open: (String) -> Unit) {
    // Zoeken (0.2.33): de server filtert op titel en albumartiest (?q=), zoals bij films
    var text by rememberSaveable(library) { mutableStateOf("") }
    var applied by remember(library) { mutableStateOf("") }
    LaunchedEffect(text) {
        delay(350) // pas zoeken als je even stopt met typen
        applied = text.trim()
    }
    val albums = remember(library, applied) { mutableStateListOf<AlbumCard>() }
    var next by remember(library, applied) { mutableStateOf<String?>("") }
    var loading by remember(library, applied) { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    fun more() {
        val cursor = next ?: return
        if (loading) return
        loading = true
        scope.launch {
            try {
                val q = buildList {
                    if (cursor.isNotEmpty()) add("cursor=${Api.q(cursor)}")
                    if (applied.isNotEmpty()) add("q=${Api.q(applied)}")
                }.joinToString("&", prefix = "?").takeIf { it != "?" }.orEmpty()
                val page = app.api.get("/api/v1/media/libraries/$library/albums$q", AlbumPage.serializer())
                albums.addAll(page.items)
                next = page.next
            } catch (_: Exception) {
                next = null
            } finally {
                loading = false
            }
        }
    }
    LaunchedEffect(library, applied) { more() }
    Column(Modifier.fillMaxSize()) {
        OutlinedTextField(
            value = text,
            onValueChange = { text = it.take(100) },
            singleLine = true,
            placeholder = { Text(stringResource(R.string.music_search)) },
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
            trailingIcon = {
                if (text.isNotEmpty()) {
                    IconButton(onClick = { text = "" }) {
                        Icon(Icons.Filled.Clear, contentDescription = stringResource(R.string.media_search_clear))
                    }
                }
            },
            modifier = Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 8.dp),
        )
        if (applied.isNotEmpty() && albums.isEmpty() && next == null && !loading) {
            Text(stringResource(R.string.media_search_none, applied), modifier = Modifier.padding(16.dp))
        }
        LazyVerticalGrid(
            columns = GridCells.Adaptive(140.dp),
            contentPadding = PaddingValues(16.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
            modifier = Modifier.fillMaxSize(),
        ) {
            itemsIndexed(albums, key = { _, a -> a.id }) { i, a ->
                if (i >= albums.size - 12) LaunchedEffect(albums.size) { more() }
                Column(Modifier.tvFocus().clickable { open("music/album/${a.id}") }) {
                    Cover(app, a.cover, Modifier.fillMaxWidth())
                    Text(a.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp))
                    Text(a.album_artist, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable
private fun Cover(app: PlatformApp, cover: String?, modifier: Modifier) {
    Box(modifier.aspectRatio(1f).clip(RoundedCornerShape(8.dp))) {
        Surface(color = MaterialTheme.colorScheme.surfaceVariant, modifier = Modifier.fillMaxSize()) {}
        cover?.let {
            AsyncImage(model = imageRequest(LocalContext.current, app.api.url(it)), contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        }
    }
}

private fun duration(ms: Long?): String {
    if (ms == null || ms <= 0) return ""
    val s = ms / 1000
    return "%d:%02d".format(s / 60, s % 60)
}

@Composable
fun AlbumScreen(app: PlatformApp, id: String) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    // Zonder verbinding: het album zoals het offline staat (0.2.36)
    Loaded(id, {
        try {
            app.api.get("/api/v1/media/albums/$id", AlbumDetail.serializer())
        } catch (e: Exception) {
            MusicOffline.album(context, id) ?: throw e
        }
    }) { d, _ ->
        var offline by remember(id) { mutableStateOf(MusicOffline.isOffline(context, id)) }
        var ready by remember(id) { mutableStateOf(MusicOffline.ready(context, d)) }
        LaunchedEffect(id, offline) {
            while (offline && ready < d.tracks.size) {
                delay(3000)
                ready = MusicOffline.ready(context, d)
            }
        }
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    Cover(app, d.album.cover, Modifier.size(120.dp))
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(d.album.title, style = MaterialTheme.typography.titleLarge)
                        Text(d.album.album_artist, style = MaterialTheme.typography.bodyMedium)
                        d.album.year?.let { Text(it.toString(), style = MaterialTheme.typography.bodySmall) }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(onClick = { Music.play(app, context, d.tracks, 0, d.album) }, enabled = d.tracks.isNotEmpty()) {
                                Icon(Icons.Filled.PlayArrow, contentDescription = null)
                                Text(stringResource(R.string.music_play))
                            }
                            OutlinedButton(onClick = { Music.play(app, context, d.tracks, (d.tracks.indices).random(), d.album, shuffle = true) }, enabled = d.tracks.isNotEmpty()) {
                                Icon(Icons.Filled.Shuffle, contentDescription = stringResource(R.string.music_shuffle))
                            }
                        }
                        // Aan de wachtrij (0.2.28): hierna of achteraan
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            val added = stringResource(R.string.music_added)
                            TextButton(onClick = {
                                Music.enqueue(app, context, d.tracks, d.album, next = true)
                                android.widget.Toast.makeText(context, added, android.widget.Toast.LENGTH_SHORT).show()
                            }, enabled = d.tracks.isNotEmpty()) { Text(stringResource(R.string.music_play_next)) }
                            TextButton(onClick = {
                                Music.enqueue(app, context, d.tracks, d.album, next = false)
                                android.widget.Toast.makeText(context, added, android.widget.Toast.LENGTH_SHORT).show()
                            }, enabled = d.tracks.isNotEmpty()) { Text(stringResource(R.string.music_add_end)) }
                        }
                        // Offline (0.2.36): het hele album op het toestel, of weer weg
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (offline) {
                                Text(
                                    stringResource(R.string.music_offline_ready, ready, d.tracks.size),
                                    style = MaterialTheme.typography.bodySmall,
                                )
                                TextButton(onClick = {
                                    MusicOffline.delete(context, id)
                                    offline = false
                                    ready = 0
                                }) { Text(stringResource(R.string.music_offline_delete)) }
                            } else {
                                TextButton(onClick = {
                                    scope.launch {
                                        try {
                                            MusicOffline.download(app, context, d)
                                            offline = true
                                            ready = MusicOffline.ready(context, d)
                                            android.widget.Toast.makeText(context, context.getString(R.string.offline_started), android.widget.Toast.LENGTH_SHORT).show()
                                        } catch (e: Exception) {
                                            android.widget.Toast.makeText(context, e.message ?: e.toString(), android.widget.Toast.LENGTH_LONG).show()
                                        }
                                    }
                                }, enabled = d.tracks.isNotEmpty()) {
                                    Icon(Icons.Filled.Download, contentDescription = null)
                                    Text(stringResource(R.string.music_offline))
                                }
                            }
                        }
                    }
                }
            }
            listItemsIndexed(d.tracks, key = { _, t -> t.node_id }) { i, t ->
                ListItem(
                    leadingContent = { Text((t.track ?: (i + 1)).toString(), style = MaterialTheme.typography.bodySmall) },
                    headlineContent = { Text(t.title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    supportingContent = {
                        val who = t.artist?.takeIf { it != d.album.album_artist }
                        if (who != null) Text(who, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    },
                    trailingContent = { Text(duration(t.duration_ms), style = MaterialTheme.typography.bodySmall) },
                    modifier = Modifier.clickable { Music.play(app, context, d.tracks, i, d.album) },
                )
            }
        }
    }
}
