package org.platform.app.media

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Navigation
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Api
import org.platform.app.api.Card
import org.platform.app.api.CardPage
import org.platform.app.api.MediaHome
import org.platform.app.api.ShowDetail
import org.platform.app.ui.Loaded
import org.platform.app.ui.imageRequest
import org.platform.app.ui.tvFocus

/** Waar een kaart heen gaat: een serie naar haar pagina, de rest meteen afspelen. */
fun target(card: Card): String? = when {
    card.kind == "show" && card.show_id != null -> "media/show/${card.show_id}"
    card.node_id != null -> "play/${card.node_id}"
    else -> null
}

/** Wat TalkBack over een poster zegt naast de titel: (gezien, procent gekeken), of null. */
fun posterState(card: Card): Pair<Boolean, Int>? {
    if (card.watched) return true to 100
    val p = card.progress ?: return null
    if (p.duration_ms <= 0 || p.position_ms <= 0) return null
    return false to (p.position_ms * 100 / p.duration_ms).toInt().coerceIn(1, 99)
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Poster(app: PlatformApp, card: Card, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    // Lang drukken: downloaden om offline te kijken (films, afleveringen, video's)
    val offline = card.node_id != null && card.kind in setOf("movie", "episode", "video", "extra")
    // TalkBack (0.2.24): de poster is één element met titel, gezien/voortgang en de actie "offline"
    val longLabel = if (offline) stringResource(R.string.offline_download) else null
    val state = posterState(card)?.let { (watched, percent) ->
        if (watched) stringResource(R.string.a11y_watched) else stringResource(R.string.a11y_progress, percent)
    }
    Column(
        modifier.tvFocus().combinedClickable(
            onClick = onClick,
            onLongClickLabel = longLabel,
            onLongClick = if (offline) ({ scope.launch { Offline.download(app, context, card) }; Unit }) else null,
        ).semantics(mergeDescendants = true) { if (state != null) stateDescription = state },
    ) {
        Box(Modifier.fillMaxWidth().aspectRatio(2f / 3f).clip(RoundedCornerShape(8.dp))) {
            Surface(color = MaterialTheme.colorScheme.surfaceVariant, modifier = Modifier.fillMaxSize()) {}
            card.poster?.let {
                AsyncImage(
                    model = imageRequest(LocalContext.current, app.api.url(it)),
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            }
            card.progress?.let { p ->
                if (p.duration_ms > 0) {
                    LinearProgressIndicator(
                        progress = { (p.position_ms.toFloat() / p.duration_ms).coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth().height(4.dp).align(androidx.compose.ui.Alignment.BottomCenter),
                    )
                }
            }
        }
        Text(
            card.title,
            style = MaterialTheme.typography.bodyMedium,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(top = 4.dp),
        )
        val sub = when {
            card.season != null && card.episode != null -> "S%02dE%02d".format(card.season, card.episode)
            card.year != null -> card.year.toString()
            else -> null
        }
        sub?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

@Composable
fun CardRow(app: PlatformApp, title: String, cards: List<Card>, open: (String) -> Unit) {
    if (cards.isEmpty()) return
    Column(Modifier.padding(vertical = 8.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp))
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            items(cards, key = { "${it.kind}-${it.node_id}-${it.show_id}" }) { c ->
                Poster(app, c, Modifier.width(120.dp)) { target(c)?.let(open) }
            }
        }
    }
}

@Composable
fun MediaHomeScreen(app: PlatformApp, open: (String) -> Unit, onLoggedOut: () -> Unit) {
    val scope = rememberCoroutineScope()
    var round by remember { mutableStateOf(0) }
    val reloadHome = { round++ }
    Loaded(round, { app.api.get("/api/v1/media/home", MediaHome.serializer()) }) { home, _ ->
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.media), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
                    // Zoeken over alles (0.2.37)
                    IconButton(onClick = { open("media/search") }) {
                        Icon(Icons.Filled.Search, contentDescription = stringResource(R.string.search_all))
                    }
                    // Meldingscentrum (0.5.0): alleen nuttig voor de beheerder; anders zegt het scherm het
                    IconButton(onClick = { open("meldingen") }) {
                        Icon(Icons.Filled.Notifications, contentDescription = stringResource(R.string.meld_title))
                    }
                    // Navigatie (0.6.0)
                    IconButton(onClick = { open("navigatie") }) {
                        Icon(Icons.Filled.Navigation, contentDescription = stringResource(R.string.nav_title))
                    }
                    ProfileButton(app) { reloadHome() }
                    TextButton(onClick = { open("live") }) { Text(stringResource(R.string.live)) }
                    TextButton(onClick = { open("media/offline") }) { Text(stringResource(R.string.offline)) }
                    TextButton(onClick = { scope.launch { app.signOut(); onLoggedOut() } }) {
                        Text(stringResource(R.string.logout))
                    }
                }
            }
            item {
                LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(home.libraries.filter { it.kind != "music" }, key = { it.id }) { l ->
                        AssistChip(onClick = { open("media/library/${l.id}") }, label = { Text(l.name) })
                    }
                }
            }
            item { CardRow(app, stringResource(R.string.row_continue), home.continue_, open) }
            item { CardRow(app, stringResource(R.string.row_next), home.next_up, open) }
            item { CardRow(app, stringResource(R.string.row_recent), home.recent, open) }
            item { CardRow(app, stringResource(R.string.row_released), home.released, open) }
            items(home.library_rows, key = { it.library_id }) { r -> CardRow(app, r.name, r.cards, open) }
        }
    }
}

/** De volgordes van een bibliotheek die de server kent (sort=). */
val LIBRARY_SORTS = listOf("title", "added", "year")

@Composable
fun LibraryScreen(app: PlatformApp, id: String, open: (String) -> Unit) {
    // Zoeken in de bibliotheek (0.2.6): de server filtert op een stuk van de titel (?q=)
    var text by rememberSaveable(id) { mutableStateOf("") }
    var applied by remember(id) { mutableStateOf("") }
    LaunchedEffect(text) {
        delay(350) // pas zoeken als je even stopt met typen
        applied = text.trim()
    }
    // Sorteren (0.2.29): titel, laatst toegevoegd of jaar; onthouden per bibliotheek
    val context = LocalContext.current
    val sortPrefs = remember { context.getSharedPreferences("library_sort", android.content.Context.MODE_PRIVATE) }
    var sort by remember(id) { mutableStateOf(sortPrefs.getString(id, null)?.takeIf { it in LIBRARY_SORTS } ?: "title") }
    val cards = remember(id, applied, sort) { mutableStateListOf<Card>() }
    var next by remember(id, applied, sort) { mutableStateOf<String?>("") }
    var loading by remember(id, applied, sort) { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    fun more() {
        val cursor = next ?: return
        if (loading) return
        loading = true
        scope.launch {
            try {
                val q = buildString {
                    if (cursor.isNotEmpty()) append("&cursor=${Api.q(cursor)}")
                    if (applied.isNotEmpty()) append("&q=${Api.q(applied)}")
                    if (sort != "title") append("&sort=$sort")
                }
                val page = app.api.get("/api/v1/media/libraries/$id/items?limit=60$q", CardPage.serializer())
                cards.addAll(page.items)
                next = page.next
            } catch (_: Exception) {
                next = null
            } finally {
                loading = false
            }
        }
    }
    LaunchedEffect(id, applied, sort) { more() }
    Column(Modifier.fillMaxSize()) {
        OutlinedTextField(
            value = text,
            onValueChange = { text = it.take(100) },
            singleLine = true,
            placeholder = { Text(stringResource(R.string.media_search)) },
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
        androidx.compose.foundation.layout.Row(
            Modifier.padding(horizontal = 16.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            LIBRARY_SORTS.forEach { key ->
                androidx.compose.material3.FilterChip(
                    selected = sort == key,
                    onClick = {
                        sort = key
                        sortPrefs.edit().putString(id, key).apply()
                    },
                    label = {
                        Text(
                            stringResource(
                                when (key) {
                                    "added" -> R.string.sort_added
                                    "year" -> R.string.sort_year
                                    else -> R.string.sort_title
                                },
                            ),
                        )
                    },
                )
            }
        }
        if (applied.isNotEmpty() && cards.isEmpty() && next == null && !loading) {
            Text(stringResource(R.string.media_search_none, applied), modifier = Modifier.padding(16.dp))
        }
        LazyVerticalGrid(
            columns = GridCells.Adaptive(110.dp),
            contentPadding = PaddingValues(16.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
            modifier = Modifier.fillMaxSize(),
        ) {
            itemsIndexed(cards) { i, c ->
                if (i >= cards.size - 12) LaunchedEffect(cards.size) { more() }
                Poster(app, c) { target(c)?.let(open) }
            }
        }
    }
}

@Composable
fun ShowScreen(app: PlatformApp, id: String, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    Loaded(id, { app.api.get("/api/v1/media/shows/$id", ShowDetail.serializer()) }) { detail, _ ->
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Column(Modifier.padding(16.dp)) {
                    Text(detail.show.title, style = MaterialTheme.typography.headlineSmall)
                    detail.show.overview?.let { Text(it, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp)) }
                }
            }
            detail.seasons.forEach { s ->
                item {
                    Row(Modifier.padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(
                            s.season?.let { stringResource(R.string.season, it) } ?: stringResource(R.string.season_none),
                            style = MaterialTheme.typography.titleMedium,
                            modifier = Modifier.weight(1f),
                        )
                        // Het hele seizoen offline (0.2.23): wat je nog niet zag
                        if (s.episodes.any { it.node_id != null }) {
                            TextButton(onClick = { scope.launch { Offline.downloadSeason(app, context, s.episodes) } }) {
                                Icon(Icons.Filled.Download, contentDescription = null)
                                Text(stringResource(R.string.offline_season), modifier = Modifier.padding(start = 4.dp))
                            }
                        }
                    }
                }
                items(s.episodes, key = { "ep-${it.node_id}" }) { e ->
                    ListItem(
                        headlineContent = { Text(e.title) },
                        supportingContent = {
                            e.episode?.let { n -> Text("E%02d".format(n) + if (e.watched) " ✓" else "") }
                        },
                        trailingContent = {
                            if (e.node_id != null) {
                                IconButton(onClick = { scope.launch { Offline.download(app, context, e) } }) {
                                    Icon(Icons.Filled.Download, contentDescription = stringResource(R.string.offline_download))
                                }
                            }
                        },
                        modifier = Modifier.clickable { target(e)?.let(open) },
                    )
                }
            }
        }
    }
}
