package org.platform.app.ui

import android.graphics.Bitmap
import android.graphics.Color as AndroidColor
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.builtins.serializer
import okhttp3.Request
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.DownloadLink
import org.platform.app.api.FileNode
import java.io.File

/** Tekst tot zoveel bytes toont de app zelf; groter: downloaden. */
const val TEXT_MAX = 2L * 1024 * 1024

/** Pdf's tot zoveel bytes toont de app zelf. */
const val PDF_MAX = 100L * 1024 * 1024

/**
 * Wat de app zelf kan tonen (0.2.39): "pdf", "text" of null (downloaden). Tekst: text/… en een
 * paar tekstformaten (json, xml, yaml), ook op extensie als de server geen type weet.
 */
fun viewKind(mime: String?, name: String, size: Long): String? {
    val ext = name.substringAfterLast('.', "").lowercase()
    return when {
        (mime == "application/pdf" || ext == "pdf") && size <= PDF_MAX -> "pdf"
        size > TEXT_MAX -> null
        mime != null && mime.startsWith("text/") -> "text"
        mime in setOf("application/json", "application/xml", "application/x-yaml", "application/yaml") -> "text"
        ext in setOf("txt", "md", "csv", "log", "json", "xml", "yml", "yaml", "ini", "conf", "srt", "vtt") -> "text"
        else -> null
    }
}

fun viewKind(n: FileNode): String? = if (n.kind == "dir") null else viewKind(n.mime, n.name, n.size)

/** Het bestand van het platform naar `target` (via een kortlevende downloadlink). */
internal suspend fun fetch(app: PlatformApp, node: String, target: File) {
    val link = app.api.send("POST", "/api/v1/files/$node/download-link", Unit.serializer(), Unit, DownloadLink.serializer())!!
    withContext(Dispatchers.IO) {
        app.api.http.newCall(Request.Builder().url(app.api.url(link.url)).build()).execute().use { res ->
            check(res.isSuccessful) { "HTTP ${res.code}" }
            target.outputStream().use { out -> res.body!!.byteStream().copyTo(out) }
        }
    }
}

/** Een pdf of tekstbestand in de app (0.2.39), uit Bestanden. */
@Composable
fun ViewerScreen(app: PlatformApp, kind: String, node: String, name: String) {
    val context = LocalContext.current
    // In de cache van de app; weg bij het sluiten van dit scherm
    val file = remember(node) { File(context.cacheDir, "bekijken-${node.filter { it.isLetterOrDigit() || it == '-' }}") }
    DisposableEffect(node) { onDispose { file.delete() } }
    Loaded(node, { fetch(app, node, file); file }) { f, _ ->
        Column(Modifier.fillMaxSize()) {
            Text(name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(16.dp))
            if (kind == "pdf") PdfPages(f) else TextView(f)
        }
    }
}

@Composable
private fun TextView(file: File) {
    val text = remember(file) { runCatching { file.readText() }.getOrDefault("") }
    SelectionContainer {
        Text(
            text,
            fontFamily = FontFamily.Monospace,
            style = MaterialTheme.typography.bodySmall,
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .horizontalScroll(rememberScrollState())
                .padding(16.dp),
        )
    }
}

@Composable
private fun PdfPages(file: File) {
    // PdfRenderer: één pagina tegelijk open, dus één slot voor alle pagina's
    val state = remember(file) {
        runCatching {
            val fd = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
            PdfRenderer(fd) to fd
        }.getOrNull()
    }
    val lock = remember { Mutex() }
    DisposableEffect(state) {
        onDispose {
            state?.let { (renderer, fd) ->
                runCatching { renderer.close() }
                runCatching { fd.close() }
            }
        }
    }
    if (state == null) {
        Text(stringResource(R.string.view_failed), modifier = Modifier.padding(16.dp))
        return
    }
    val renderer = state.first
    LazyColumn(Modifier.fillMaxSize().background(Color(0xFF303030))) {
        items(renderer.pageCount) { index ->
            var page by remember(index) { mutableStateOf<Bitmap?>(null) }
            var ratio by remember(index) { mutableStateOf(1 / 1.414f) }
            LaunchedEffect(index) {
                page = withContext(Dispatchers.IO) {
                    lock.withLock {
                        runCatching {
                            renderer.openPage(index).use { p ->
                                ratio = p.width.toFloat() / p.height
                                val width = 1080
                                val bmp = Bitmap.createBitmap(width, (width / ratio).toInt(), Bitmap.Config.ARGB_8888)
                                bmp.eraseColor(AndroidColor.WHITE)
                                p.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                                bmp
                            }
                        }.getOrNull()
                    }
                }
            }
            Box(Modifier.fillMaxWidth().padding(8.dp).aspectRatio(ratio).background(Color.White), contentAlignment = Alignment.Center) {
                val bmp = page
                if (bmp != null) Image(bmp.asImageBitmap(), contentDescription = stringResource(R.string.view_page, index + 1), modifier = Modifier.fillMaxSize())
                else CircularProgressIndicator()
            }
        }
    }
}
