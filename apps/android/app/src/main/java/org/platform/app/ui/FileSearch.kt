package org.platform.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Api
import org.platform.app.api.FileHit
import org.platform.app.api.FileSearchPage

const val FILE_SEARCH_PAGE = 30
private const val MAX_OFFSET = 1000

/**
 * De zoekvraag voor bestanden (puur, getest in PureTest): de eerste pagina (last null) of de
 * volgende na `last` (verder na after, anders de volgende offset, zoals de website). null: niets
 * meer, of voorbij 1.000 (maak de vraag preciezer). `inFolder`: alleen in die map.
 */
fun fileSearchPath(q: String, inFolder: String?, last: FileSearchPage? = null): String? {
    val base = buildString {
        append("/api/v1/search?limit=").append(FILE_SEARCH_PAGE).append("&q=").append(Api.q(q.trim()))
        if (inFolder != null) append("&in=").append(inFolder)
    }
    if (last == null) return base
    if (!last.more) return null
    last.after?.let { return "$base&after=$it" }
    val offset = last.offset + FILE_SEARCH_PAGE
    return if (offset > MAX_OFFSET) null else "$base&offset=$offset"
}

/** Waar het staat: "Documenten / Werk" (puur). */
fun hitWhere(hit: FileHit): String = hit.path.joinToString(" / ") { it.name }

/**
 * Bestanden zoeken (0.2.53) met de zoekfunctie van het platform: op naam en (als de index het
 * heeft) in de tekst. Vanuit de hoofdmap overal, vanuit een map alleen daarin. Een map opent in
 * Bestanden, een foto in de fotoviewer, pdf of tekst in de app, de rest downloadt.
 */
@Composable
fun FileSearchScreen(app: PlatformApp, inFolder: String?, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var text by rememberSaveable { mutableStateOf("") }
    var applied by remember { mutableStateOf("") }
    val hits = remember(applied) { mutableStateListOf<FileHit>() }
    var last by remember(applied) { mutableStateOf<FileSearchPage?>(null) }
    var busy by remember { mutableStateOf(false) }
    var failed by remember(applied) { mutableStateOf<String?>(null) }
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
    LaunchedEffect(text) {
        delay(400)
        applied = text.trim()
    }
    fun load() {
        // De eerste pagina van een nieuwe vraag gaat altijd; "Meer laden" niet twee keer tegelijk
        if (applied.isEmpty() || (busy && last != null)) return
        val path = fileSearchPath(applied, inFolder, last) ?: return
        val asked = applied
        busy = true
        scope.launch {
            try {
                val page = app.api.get(path, FileSearchPage.serializer())
                if (asked == applied) {
                    hits.addAll(page.results)
                    last = page
                }
            } catch (e: Exception) {
                failed = e.message ?: e.toString()
            } finally {
                busy = false
            }
        }
    }
    LaunchedEffect(applied) { load() }
    Column(Modifier.fillMaxSize()) {
        OutlinedTextField(
            value = text,
            onValueChange = { text = it.take(200) },
            singleLine = true,
            placeholder = { Text(stringResource(if (inFolder == null) R.string.files_search_all else R.string.files_search_here)) },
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
        failed?.let { Text(it, modifier = Modifier.padding(16.dp)) }
        if (applied.isNotEmpty() && last != null && hits.isEmpty() && !busy) {
            Text(stringResource(R.string.media_search_none, applied), modifier = Modifier.padding(16.dp))
        }
        LazyColumn(Modifier.fillMaxSize()) {
            items(hits, key = { it.node.id }) { h ->
                val n = h.node
                ListItem(
                    leadingContent = {
                        Icon(if (n.kind == "dir") Icons.Filled.Folder else Icons.AutoMirrored.Filled.InsertDriveFile, contentDescription = null)
                    },
                    headlineContent = { Text(n.name, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    supportingContent = {
                        val snippet = h.snippet?.joinToString("") { it.t }?.trim().orEmpty()
                        Text(
                            if (snippet.isNotEmpty()) "${hitWhere(h)}\n…$snippet…" else hitWhere(h),
                            maxLines = 3,
                            overflow = TextOverflow.Ellipsis,
                        )
                    },
                    modifier = Modifier.clickable {
                        val parent = h.path.lastOrNull()?.id ?: n.parent_id
                        when {
                            n.kind == "dir" -> open("files/${n.id}")
                            isPhoto(n.mime) && parent != null -> open("photo/$parent/${n.id}")
                            viewKind(n) != null -> open("view/${viewKind(n)}/${n.id}/${android.net.Uri.encode(n.name)}")
                            else -> scope.launch { openWith(app, context, n) }
                        }
                    },
                )
            }
            if (last?.more == true && fileSearchPath(applied, inFolder, last) != null) {
                item(key = "more") {
                    TextButton(onClick = { load() }, modifier = Modifier.padding(8.dp)) {
                        Text(stringResource(R.string.files_search_more))
                    }
                }
            }
        }
    }
}
