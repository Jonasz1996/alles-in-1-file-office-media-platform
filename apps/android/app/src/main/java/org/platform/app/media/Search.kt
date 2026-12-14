package org.platform.app.media

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.AlbumCard
import org.platform.app.api.AlbumPage
import org.platform.app.api.Api
import org.platform.app.api.Card
import org.platform.app.api.CardPage
import org.platform.app.api.Library
import org.platform.app.api.MediaHome

/** De laatste zoekopdrachten (0.2.47): alleen op dit toestel, gewist bij uitloggen. */
object RecentSearches {
    const val MAX = 5
    private const val KEY = "recent"
    private fun prefs(context: android.content.Context) =
        context.getSharedPreferences("search_recent", android.content.Context.MODE_PRIVATE)

    fun load(context: android.content.Context): List<String> =
        prefs(context).getString(KEY, null)?.split('\n')?.filter { it.isNotBlank() }.orEmpty()

    fun add(context: android.content.Context, q: String): List<String> {
        val list = addRecent(load(context), q)
        prefs(context).edit().putString(KEY, list.joinToString("\n")).apply()
        return list
    }

    fun clear(context: android.content.Context) = prefs(context).edit().clear().apply()
}

/** Nieuwste eerst, zonder dubbele (hoofdletters tellen niet), hooguit MAX (puur, getest in PureTest). */
fun addRecent(list: List<String>, q: String, max: Int = RecentSearches.MAX): List<String> {
    val t = q.trim().replace('\n', ' ')
    if (t.isEmpty()) return list
    return (listOf(t) + list.filter { !it.equals(t, ignoreCase = true) }).take(max)
}

/** Wat één bibliotheek vond: kaarten (films, series, video's) of albums (muziek). */
data class SearchHit(val library: Library, val cards: List<Card> = emptyList(), val albums: List<AlbumCard> = emptyList()) {
    val empty: Boolean get() = cards.isEmpty() && albums.isEmpty()
}

/** Het adres van de zoekvraag voor één bibliotheek (puur, getest in PureTest). */
fun searchPath(library: Library, q: String): String =
    if (library.kind == "music") "/api/v1/media/libraries/${library.id}/albums?q=${Api.q(q)}"
    else "/api/v1/media/libraries/${library.id}/items?limit=20&q=${Api.q(q)}"

/**
 * Zoeken over alles (0.2.37): één zoekveld dat alle bibliotheken tegelijk doorzoekt (films,
 * series, video's op de titel; muziek op album en artiest), met per bibliotheek een rij. Het
 * zijn dezelfde zoekvragen als in een bibliotheek (?q=), dus met het kinderslot van het profiel.
 */
@Composable
fun SearchScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = androidx.compose.ui.platform.LocalContext.current
    var recent by remember { mutableStateOf(RecentSearches.load(context)) }
    var text by rememberSaveable { mutableStateOf("") }
    var applied by remember { mutableStateOf("") }
    var results by remember { mutableStateOf<List<SearchHit>?>(null) }
    var busy by remember { mutableStateOf(false) }
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
    LaunchedEffect(text) {
        delay(400)
        applied = text.trim()
    }
    LaunchedEffect(applied) {
        if (applied.isEmpty()) {
            results = null
            return@LaunchedEffect
        }
        busy = true
        results = runCatching {
            val libraries = app.api.get("/api/v1/media/home", MediaHome.serializer()).libraries
            coroutineScope {
                libraries.map { lib ->
                    async {
                        runCatching {
                            if (lib.kind == "music") SearchHit(lib, albums = app.api.get(searchPath(lib, applied), AlbumPage.serializer()).items.take(20))
                            else SearchHit(lib, cards = app.api.get(searchPath(lib, applied), CardPage.serializer()).items)
                        }.getOrNull()
                    }
                }.awaitAll().filterNotNull().filter { !it.empty }
            }
        }.getOrDefault(emptyList())
        busy = false
    }
    // Een zoekopdracht onthouden als je er iets mee doet: een resultaat openen of "zoeken" op
    // het toetsenbord (niet bij elke pauze tijdens het typen, dan staan er halve woorden in)
    fun keep() {
        if (applied.isNotEmpty()) recent = RecentSearches.add(context, applied)
    }
    val go: (String) -> Unit = { route ->
        keep()
        open(route)
    }
    Column(Modifier.fillMaxSize()) {
        OutlinedTextField(
            value = text,
            onValueChange = { text = it.take(100) },
            singleLine = true,
            placeholder = { Text(stringResource(R.string.search_all)) },
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
            trailingIcon = {
                if (text.isNotEmpty()) {
                    IconButton(onClick = { text = "" }) {
                        Icon(Icons.Filled.Clear, contentDescription = stringResource(R.string.media_search_clear))
                    }
                }
            },
            keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(imeAction = androidx.compose.ui.text.input.ImeAction.Search),
            keyboardActions = androidx.compose.foundation.text.KeyboardActions(onSearch = {
                applied = text.trim()
                keep()
            }),
            modifier = Modifier.fillMaxWidth().padding(16.dp).focusRequester(focus),
        )
        if (text.isEmpty() && recent.isNotEmpty()) {
            Text(
                stringResource(R.string.search_recent),
                style = MaterialTheme.typography.titleSmall,
                modifier = Modifier.padding(horizontal = 16.dp),
            )
            recent.forEach { q ->
                ListItem(
                    leadingContent = { Icon(Icons.Filled.History, contentDescription = null) },
                    headlineContent = { Text(q, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    modifier = Modifier.clickable { text = q },
                )
            }
            androidx.compose.material3.TextButton(
                onClick = {
                    RecentSearches.clear(context)
                    recent = emptyList()
                },
                modifier = Modifier.padding(horizontal = 8.dp),
            ) { Text(stringResource(R.string.search_recent_clear)) }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth().padding(horizontal = 16.dp))
        val found = results
        if (found != null && found.isEmpty() && !busy) {
            Text(stringResource(R.string.media_search_none, applied), modifier = Modifier.padding(16.dp))
        }
        LazyColumn(Modifier.fillMaxSize()) {
            (found ?: emptyList()).forEach { f ->
                if (f.cards.isNotEmpty()) {
                    item(key = "c${f.library.id}") { CardRow(app, f.library.name, f.cards, go) }
                }
                if (f.albums.isNotEmpty()) {
                    item(key = "h${f.library.id}") {
                        Text(f.library.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
                    }
                    items(f.albums, key = { "a${it.id}" }) { a ->
                        ListItem(
                            headlineContent = { Text(a.title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                            supportingContent = { Text(a.album_artist, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                            modifier = Modifier.clickable { go("music/album/${a.id}") },
                        )
                    }
                }
            }
        }
    }
}
