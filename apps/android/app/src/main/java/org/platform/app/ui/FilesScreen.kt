package org.platform.app.ui

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.provider.OpenableColumns
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderShared
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Upload
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.builtins.serializer
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.RequestBody
import okio.BufferedSink
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Api
import org.platform.app.api.DownloadLink
import org.platform.app.api.FileNode
import org.platform.app.api.Listing
import org.platform.app.api.NewFolder
import org.platform.app.api.MoveTo
import org.platform.app.api.Rename
import org.platform.app.sync.Remote

/** Zoveel bestanden per keer (0.2.38). */
const val FILES_PAGE = 200

/**
 * Kan dit bestand in de editor van de website (puur, getest in PureTest)? Zoals canEdit op de
 * website: office aan, een formaat dat bewerkt kan worden, schrijfrecht en niet te groot.
 */
fun canEditOnWeb(n: FileNode, office: org.platform.app.api.OfficeStatus?): Boolean =
    office != null && office.enabled && n.kind == "file" && n.permission != "read" &&
        n.name.substringAfterLast('.', "").lowercase() in office.edit_formats && n.size <= office.max_bytes

/** De foto's waarvan de miniatuur nog niet gevraagd is, hooguit 500 per keer (puur, getest in PureTest). */
fun photosToAsk(children: List<FileNode>, asked: Set<String>): List<String> =
    children.filter { it.kind == "file" && isPhoto(it.mime) && it.id !in asked }.map { it.id }.take(500)

/** Sorteren in Bestanden (0.2.46): naam (de volgorde van de server), datum of grootte. */
val FILE_SORTS = listOf("name", "date", "size")

/**
 * De volgorde op het scherm (puur, getest in PureTest). Mappen altijd eerst; "name" laat de
 * volgorde van de server staan. Datum en grootte: nieuwste of grootste eerst, gelijk op naam.
 */
fun sortFiles(list: List<FileNode>, sort: String): List<FileNode> {
    if (sort == "name") return list
    val (dirs, files) = list.partition { it.kind == "dir" }
    val byName = compareBy<FileNode> { it.name.lowercase() }
    val order = when (sort) {
        "date" -> compareByDescending<FileNode> { it.modified_at.orEmpty() }.then(byName)
        else -> compareByDescending<FileNode> { it.size }.then(byName)
    }
    return (if (sort == "date") dirs.sortedWith(order) else dirs) + files.sortedWith(order)
}

/** Wat je met een bestand of map kunt doen (lang drukken, 0.2.34). */
private enum class FileAction { Menu, Rename, Trash, Links, Move, Copy, Versions }

/**
 * De bestanden van het platform: mappen openen, een bestand downloaden, iets uploaden, en sinds
 * 0.2.34 een nieuwe map, hernoemen en naar de prullenbak (lang drukken op een bestand of map).
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FilesScreen(app: PlatformApp, folderId: String?, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val path = if (folderId == null) "/api/v1/files/root" else "/api/v1/files/$folderId/children"
    // In pagina's (0.2.38): een map met duizenden bestanden opent meteen, de rest komt bij het scrollen
    Loaded(folderId, { app.api.get("$path?limit=$FILES_PAGE", Listing.serializer()) }) { listing, reload ->
        val more = remember(listing) { mutableStateListOf<FileNode>() }
        var next by remember(listing) { mutableStateOf(listing.next) }
        var loadingMore by remember(listing) { mutableStateOf(false) }
        // Sorteren (0.2.46): één keuze voor alle mappen. Op datum of grootte haalt de app eerst
        // alle pagina's van de map op (de server sorteert alleen op naam), dan sorteert ze zelf.
        val sortPrefs = remember { context.getSharedPreferences("files_sort", android.content.Context.MODE_PRIVATE) }
        var sort by remember { mutableStateOf(sortPrefs.getString("sort", null)?.takeIf { it in FILE_SORTS } ?: "name") }
        val children = sortFiles(listing.children + more, sort)
        // Bewerken in de browser (0.2.58): staat office aan, en welke formaten
        var office by remember { mutableStateOf<org.platform.app.api.OfficeStatus?>(null) }
        LaunchedEffect(Unit) {
            office = runCatching { app.api.get("/api/v1/office/status", org.platform.app.api.OfficeStatus.serializer()) }.getOrNull()
        }
        // Miniaturen (0.2.56): de previews van de foto's die geladen zijn, per pagina gevraagd
        val thumbs = remember(listing) { androidx.compose.runtime.mutableStateMapOf<String, String>() }
        val asked = remember(listing) { mutableSetOf<String>() }
        LaunchedEffect(listing, children.size) {
            val want = photosToAsk(children, asked)
            if (want.isEmpty()) return@LaunchedEffect
            asked += want
            runCatching {
                app.api.send(
                    "POST", "/api/v1/previews", org.platform.app.api.PreviewRequest.serializer(),
                    org.platform.app.api.PreviewRequest(want),
                    kotlinx.serialization.builtins.MapSerializer(String.serializer(), org.platform.app.api.PreviewOut.serializer()),
                ).orEmpty()
            }.getOrNull()?.forEach { (id, p) -> p.thumb?.let { thumbs[id] = app.api.url(it) } }
        }
        fun loadMore() {
            val cursor = next ?: return
            if (loadingMore) return
            loadingMore = true
            scope.launch {
                try {
                    val page = app.api.get("$path?limit=$FILES_PAGE&after=${Api.q(cursor)}", Listing.serializer())
                    more.addAll(page.children)
                    next = page.next
                } catch (e: Exception) {
                    Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
                } finally {
                    loadingMore = false
                }
            }
        }
        LaunchedEffect(sort, next, loadingMore) {
            if (sort != "name" && next != null && !loadingMore) loadMore()
        }
        // Uploaden in UploadService (0.2.48): gaat door buiten dit scherm; daarna opnieuw laden
        val started = stringResource(R.string.upload_started)
        val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
            if (uris.isEmpty()) return@rememberLauncherForActivityResult
            UploadService.start(context, listing.folder.id, uris)
            Toast.makeText(context, started, Toast.LENGTH_SHORT).show()
        }
        // Meldingen (0.2.49): op Android 13+ eenmalig vragen voor de eerste upload, anders zie je de
        // voortgang en het resultaat niet. Nee is ook goed: de upload gaat gewoon.
        val askNotify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            pick.launch(arrayOf("*/*"))
        }
        fun startUpload() {
            if (needsNotifyAsk(context)) {
                markNotifyAsked(context)
                askNotify.launch(android.Manifest.permission.POST_NOTIFICATIONS)
            } else {
                pick.launch(arrayOf("*/*"))
            }
        }
        val seen = remember { Uploads.finished.intValue }
        val finished = Uploads.finished.intValue
        LaunchedEffect(finished) { if (finished != seen) reload() }
        val writable = listing.folder.permission != "read"
        // Lang drukken: eerst de keuze, dan het venster van die keuze
        var target by remember(folderId) { mutableStateOf<FileNode?>(null) }
        var action by remember(folderId) { mutableStateOf<FileAction?>(null) }
        var creating by remember(folderId) { mutableStateOf(false) }
        fun close() {
            target = null
            action = null
            creating = false
        }
        fun act(block: suspend () -> Unit) {
            scope.launch {
                try {
                    block()
                    close()
                    reload()
                } catch (e: Exception) {
                    Toast.makeText(context, fileError(context, e), Toast.LENGTH_LONG).show()
                }
            }
        }
        val node = target
        when {
            creating -> NameDialog(R.string.files_new_folder, "", { close() }) { name ->
                act { app.api.send("POST", "/api/v1/files/${listing.folder.id}/folders", NewFolder.serializer(), NewFolder(name), FileNode.serializer()) }
            }
            node != null && action == FileAction.Menu -> AlertDialog(
                onDismissRequest = { close() },
                title = { Text(node.name) },
                text = {
                    Column {
                        if (node.permission == "owner") {
                            // Link delen (0.2.44), links beheren en vervaldatum (0.2.52)
                            TextButton(onClick = { action = FileAction.Links }) { Text(stringResource(R.string.files_share)) }
                        }
                        if (node.kind != "dir") {
                            // Opslaan op telefoon (0.2.45): ook een pdf, tekst of foto, die openen anders in de app
                            TextButton(onClick = {
                                close()
                                scope.launch { download(app, context, node) }
                            }) { Text(stringResource(R.string.files_save)) }
                        }
                        TextButton(onClick = { action = FileAction.Rename }) { Text(stringResource(R.string.files_rename)) }
                        // Verplaatsen en kopiëren (0.2.54): een map kiezen
                        if (node.permission == "owner") {
                            TextButton(onClick = { action = FileAction.Move }) { Text(stringResource(R.string.files_move)) }
                        }
                        TextButton(onClick = { action = FileAction.Copy }) { Text(stringResource(R.string.files_copy)) }
                        if (canEditOnWeb(node, office)) {
                            TextButton(onClick = {
                                close()
                                val url = app.api.url("/bewerken/${node.id}")
                                runCatching {
                                    context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, Uri.parse(url)))
                                }
                            }) { Text(stringResource(R.string.files_edit_web)) }
                        }
                        // Versies (0.2.57): eerdere inhoud terugzetten
                        if (node.kind != "dir") {
                            TextButton(onClick = { action = FileAction.Versions }) { Text(stringResource(R.string.files_versions)) }
                        }
                        TextButton(onClick = { action = FileAction.Trash }) { Text(stringResource(R.string.files_trash)) }
                    }
                },
                confirmButton = { TextButton(onClick = { close() }) { Text(stringResource(R.string.cancel)) } },
            )
            node != null && action == FileAction.Links -> LinksDialog(app, node) { close() }
            node != null && action == FileAction.Versions -> VersionsDialog(app, node) {
                close()
                reload()
            }
            node != null && action == FileAction.Move -> FolderPicker(app, R.string.files_move, node.id, { close() }) { to ->
                act { app.api.send("PATCH", "/api/v1/files/${node.id}", MoveTo.serializer(), MoveTo(to), FileNode.serializer()) }
            }
            node != null && action == FileAction.Copy -> FolderPicker(app, R.string.files_copy, node.id, { close() }) { to ->
                act { app.api.send("POST", "/api/v1/files/${node.id}/copy", MoveTo.serializer(), MoveTo(to), FileNode.serializer()) }
            }
            node != null && action == FileAction.Rename -> NameDialog(R.string.files_rename, node.name, { close() }) { name ->
                act { app.api.send("PATCH", "/api/v1/files/${node.id}", Rename.serializer(), Rename(name), FileNode.serializer()) }
            }
            node != null && action == FileAction.Trash -> AlertDialog(
                onDismissRequest = { close() },
                title = { Text(stringResource(R.string.files_trash_title, node.name)) },
                text = { Text(stringResource(R.string.files_trash_text)) },
                confirmButton = { TextButton(onClick = { act { Remote.trash(app, node.id) } }) { Text(stringResource(R.string.files_trash)) } },
                dismissButton = { TextButton(onClick = { close() }) { Text(stringResource(R.string.cancel)) } },
            )
        }
        Scaffold(
            floatingActionButton = {
                if (writable) {
                    ExtendedFloatingActionButton(
                        onClick = { startUpload() },
                        icon = { Icon(Icons.Filled.Upload, contentDescription = null) },
                        text = { Text(stringResource(R.string.upload)) },
                    )
                }
            },
        ) { padding ->
            LazyColumn(Modifier.fillMaxSize().padding(padding)) {
                item(key = "uploads") { UploadList() }
                item {
                    Row(
                        Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            listing.path.joinToString(" / ") { it.name }.ifEmpty { listing.folder.name },
                            style = MaterialTheme.typography.titleMedium,
                            modifier = Modifier.weight(1f).padding(vertical = 16.dp),
                        )
                        // Zoeken (0.2.53): vanuit de hoofdmap overal, anders in deze map
                        IconButton(onClick = { open("files_search/${folderId ?: "all"}") }) {
                            Icon(Icons.Filled.Search, contentDescription = stringResource(R.string.files_search))
                        }
                        if (writable) {
                            IconButton(onClick = { creating = true }) {
                                Icon(Icons.Filled.CreateNewFolder, contentDescription = stringResource(R.string.files_new_folder))
                            }
                        }
                    }
                }
                if (folderId == null) {
                    // Gedeeld met mij (0.2.50): alleen in de hoofdmap
                    item(key = "shared") {
                        ListItem(
                            leadingContent = { Icon(Icons.Filled.FolderShared, contentDescription = null) },
                            headlineContent = { Text(stringResource(R.string.files_shared)) },
                            modifier = Modifier.clickable { open("files_shared") },
                        )
                    }
                    // Prullenbak (0.2.51): terugzetten in de app
                    item(key = "trash") {
                        ListItem(
                            leadingContent = { Icon(Icons.Filled.Delete, contentDescription = null) },
                            headlineContent = { Text(stringResource(R.string.trash_title)) },
                            modifier = Modifier.clickable { open("files_trash") },
                        )
                    }
                }
                if (children.size > 1 || next != null) {
                    item(key = "sort") {
                        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            FILE_SORTS.forEach { key ->
                                androidx.compose.material3.FilterChip(
                                    selected = sort == key,
                                    onClick = {
                                        sort = key
                                        sortPrefs.edit().putString("sort", key).apply()
                                    },
                                    label = {
                                        Text(
                                            stringResource(
                                                when (key) {
                                                    "date" -> R.string.files_sort_date
                                                    "size" -> R.string.files_sort_size
                                                    else -> R.string.files_sort_name
                                                },
                                            ),
                                        )
                                    },
                                )
                            }
                        }
                    }
                }
                if (sort != "name" && next != null) {
                    item(key = "sorting") { Text(stringResource(R.string.files_sorting), modifier = Modifier.padding(16.dp)) }
                }
                if (children.isEmpty()) {
                    item { Text(stringResource(R.string.empty_folder), modifier = Modifier.padding(16.dp)) }
                }
                itemsIndexed(children, key = { _, n -> n.id }) { i, n ->
                    if (i >= children.size - 30 && next != null) LaunchedEffect(children.size) { loadMore() }
                    ListItem(
                        leadingContent = {
                            val thumb = thumbs[n.id]
                            if (thumb != null) {
                                coil.compose.AsyncImage(
                                    model = imageRequest(context, thumb),
                                    contentDescription = null,
                                    contentScale = androidx.compose.ui.layout.ContentScale.Crop,
                                    modifier = Modifier.size(40.dp).clip(androidx.compose.foundation.shape.RoundedCornerShape(4.dp)),
                                )
                            } else {
                                Icon(
                                    if (n.kind == "dir") Icons.Filled.Folder else Icons.AutoMirrored.Filled.InsertDriveFile,
                                    contentDescription = null,
                                )
                            }
                        },
                        headlineContent = { Text(n.name) },
                        supportingContent = { if (n.kind != "dir") Text(size(n.size)) },
                        modifier = Modifier.combinedClickable(
                            onClickLabel = stringResource(R.string.files_open),
                            onLongClickLabel = if (n.permission != "read") stringResource(R.string.files_actions) else null,
                            onLongClick = if (n.permission != "read") ({
                                target = n
                                action = FileAction.Menu
                            }) else null,
                        ) {
                            when {
                                n.kind == "dir" -> open("files/${n.id}")
                                isPhoto(n.mime) -> open("photo/${listing.folder.id}/${n.id}")
                                viewKind(n) != null -> open("view/${viewKind(n)}/${n.id}/${Uri.encode(n.name)}")
                                else -> scope.launch { openWith(app, context, n) }
                            }
                        },
                    )
                }
            }
        }
    }
}

/** Een venster met één naam (nieuwe map, hernoemen). */
@Composable
private fun NameDialog(title: Int, start: String, onDismiss: () -> Unit, onDone: (String) -> Unit) {
    var name by remember { mutableStateOf(start) }
    val valid = validName(name)
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(title)) },
        text = {
            OutlinedTextField(
                value = name,
                onValueChange = { name = it.take(255) },
                singleLine = true,
                label = { Text(stringResource(R.string.files_name)) },
                isError = name.isNotEmpty() && !valid,
            )
        },
        confirmButton = { TextButton(enabled = valid && name.trim() != start, onClick = { onDone(name.trim()) }) { Text(stringResource(R.string.save)) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel)) } },
    )
}

/** Een naam die het platform aanneemt: niet leeg, geen / of \\, niet . of .. (zie clean_name). */
fun validName(name: String): Boolean {
    val t = name.trim()
    return t.isNotEmpty() && t.length <= 255 && t != "." && t != ".." && '/' !in t && '\\' !in t && t.none { it.code < 32 || it.code == 127 }
}

private fun fileError(context: Context, e: Exception): String =
    if (e is org.platform.app.api.ApiException && e.code == "name_taken") context.getString(R.string.files_name_taken)
    else e.message ?: e.toString()

fun size(bytes: Long): String = when {
    bytes >= 1L shl 30 -> "%.1f GB".format(bytes / (1L shl 30).toDouble())
    bytes >= 1L shl 20 -> "%.1f MB".format(bytes / (1L shl 20).toDouble())
    bytes >= 1L shl 10 -> "%.0f kB".format(bytes / (1L shl 10).toDouble())
    else -> "$bytes B"
}

/** Downloaden met de DownloadManager van Android, naar Downloads (een kortlevende link). */
suspend fun download(app: PlatformApp, context: Context, node: FileNode) {
    try {
        val link = app.api.send(
            "POST", "/api/v1/files/${node.id}/download-link",
            Unit.serializer(), Unit, DownloadLink.serializer(),
        )!!
        val request = DownloadManager.Request(Uri.parse(app.api.url(link.url)))
            .setTitle(node.name)
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, node.name)
        (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
        Toast.makeText(context, context.getString(R.string.downloaded), Toast.LENGTH_SHORT).show()
    } catch (e: Exception) {
        Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
    }
}

/** Een bestand (content://) uploaden in map `folderId`; dezelfde naam: de server hernoemt. */
suspend fun upload(
    app: PlatformApp,
    context: Context,
    folderId: String,
    uri: Uri,
    conflict: String = "rename",
    name: String? = null,
    mtime: Long? = null,
): FileNode = withContext(Dispatchers.IO) {
    val resolver = context.contentResolver
    var display = name
    var length = -1L
    resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
        if (c.moveToFirst()) {
            if (display == null) display = c.getString(0)
            if (!c.isNull(1)) length = c.getLong(1)
        }
    }
    val type = resolver.getType(uri)?.toMediaTypeOrNull()
    // Voortgang (0.2.40): in stukken schrijven en bijhouden; stoppen breekt de upload af
    val track = Uploads.start(display ?: "upload", length)
    val body = object : RequestBody() {
        override fun contentType() = type
        override fun contentLength() = length
        override fun writeTo(sink: BufferedSink) {
            track.done.longValue = 0
            resolver.openInputStream(uri)!!.use { input ->
                val buffer = ByteArray(64 * 1024)
                var sent = 0L
                while (true) {
                    if (track.stopped) throw UploadStopped()
                    val n = input.read(buffer)
                    if (n < 0) break
                    sink.write(buffer, 0, n)
                    sent += n
                    track.done.longValue = sent
                }
            }
        }
    }
    val q = buildString {
        append("?name=").append(Api.q(display ?: "upload"))
        append("&conflict=").append(conflict)
        if (mtime != null) append("&mtime=").append(mtime)
    }
    try {
        app.api.call("PUT", "/api/v1/files/$folderId/upload$q", body).use {
            app.api.json.decodeFromString(FileNode.serializer(), it.body!!.string())
        }
    } finally {
        Uploads.end(track)
    }
}
