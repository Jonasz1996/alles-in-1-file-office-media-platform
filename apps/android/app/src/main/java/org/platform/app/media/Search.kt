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
            modifier = Modifier.fillMaxWidth().padding(16.dp).focusRequester(focus),
        )
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth().padding(horizontal = 16.dp))
        val found = results
        if (found != null && found.isEmpty() && !busy) {
            Text(stringResource(R.string.media_search_none, applied), modifier = Modifier.padding(16.dp))
        }
        LazyColumn(Modifier.fillMaxSize()) {
            (found ?: emptyList()).forEach { f ->
                if (f.cards.isNotEmpty()) {
                    item(key = "c${f.library.id}") { CardRow(app, f.library.name, f.cards, open) }
                }
                if (f.albums.isNotEmpty()) {
                    item(key = "h${f.library.id}") {
                        Text(f.library.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
                    }
                    items(f.albums, key = { "a${it.id}" }) { a ->
                        ListItem(
                            headlineContent = { Text(a.title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                            supportingContent = { Text(a.album_artist, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                            modifier = Modifier.clickable { open("music/album/${a.id}") },
                        )
                    }
                }
            }
        }
    }
}
