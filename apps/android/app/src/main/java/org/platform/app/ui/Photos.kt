package org.platform.app.ui

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Download
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.DownloadLink
import org.platform.app.api.FileNode
import org.platform.app.api.Listing
import org.platform.app.api.PreviewOut
import org.platform.app.api.PreviewRequest

/** Een bestand dat de fotoviewer toont: een afbeelding, behalve svg (die kan scripts bevatten). */
fun isPhoto(mime: String?): Boolean = mime != null && mime.startsWith("image/") && !mime.startsWith("image/svg")

/**
 * Foto's bekijken (0.2.35): alle afbeeldingen van de map, vegen naar de volgende, knijpen of
 * dubbeltikken om te zoomen. Het beeld is de grote preview van het platform; is die er (nog)
 * niet, dan het bestand zelf via een kortlevende downloadlink.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun PhotoScreen(app: PlatformApp, folderId: String, nodeId: String) {
    Loaded(folderId, {
        val photos = app.api.get("/api/v1/files/$folderId/children", Listing.serializer()).children
            .filter { it.kind == "file" && isPhoto(it.mime) }
        val previews = if (photos.isEmpty()) emptyMap() else app.api.send(
            "POST", "/api/v1/previews", PreviewRequest.serializer(),
            PreviewRequest(photos.take(500).map { it.id }),
            MapSerializer(String.serializer(), PreviewOut.serializer()),
        ).orEmpty()
        photos to previews
    }) { (photos, previews), _ ->
        if (photos.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { Text(stringResource(R.string.photos_none)) }
            return@Loaded
        }
        val first = photos.indexOfFirst { it.id == nodeId }.coerceAtLeast(0)
        val pager = rememberPagerState(initialPage = first) { photos.size }
        var zoomed by remember { mutableStateOf(false) }
        val context = LocalContext.current
        val scope = rememberCoroutineScope()
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            HorizontalPager(state = pager, userScrollEnabled = !zoomed, modifier = Modifier.fillMaxSize()) { page ->
                Photo(app, photos[page], previews[photos[page].id]?.large, active = page == pager.currentPage) { zoomed = it }
            }
            val current = photos[pager.currentPage]
            Box(
                Modifier.fillMaxWidth().background(Color.Black.copy(alpha = 0.5f)).padding(horizontal = 16.dp, vertical = 8.dp).align(Alignment.TopCenter),
            ) {
                Text(
                    "${pager.currentPage + 1}/${photos.size}  ${current.name}",
                    color = Color.White,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.align(Alignment.CenterStart).padding(end = 48.dp),
                )
                IconButton(onClick = { scope.launch { download(app, context, current) } }, modifier = Modifier.align(Alignment.CenterEnd)) {
                    Icon(Icons.Filled.Download, contentDescription = stringResource(R.string.files_download), tint = Color.White)
                }
            }
        }
    }
}

@Composable
private fun Photo(app: PlatformApp, node: FileNode, large: String?, active: Boolean, onZoom: (Boolean) -> Unit) {
    var url by remember(node.id) { mutableStateOf(large?.let(app.api::url)) }
    var failed by remember(node.id) { mutableStateOf(false) }
    LaunchedEffect(node.id) {
        if (url == null) {
            url = runCatching {
                val link = app.api.send("POST", "/api/v1/files/${node.id}/download-link", Unit.serializer(), Unit, DownloadLink.serializer())!!
                app.api.url(link.url)
            }.getOrNull()
            failed = url == null
        }
    }
    var scale by remember(node.id) { mutableFloatStateOf(1f) }
    var offset by remember(node.id) { mutableStateOf(Offset.Zero) }
    // Weg van deze foto: weer op ware grootte
    LaunchedEffect(active) {
        if (!active) {
            scale = 1f
            offset = Offset.Zero
        }
    }
    fun set(s: Float, o: Offset) {
        scale = s.coerceIn(1f, 5f)
        offset = if (scale == 1f) Offset.Zero else o
        onZoom(scale > 1f)
    }
    Box(
        Modifier
            .fillMaxSize()
            .pointerInput(node.id) {
                detectTapGestures(onDoubleTap = { if (scale > 1f) set(1f, Offset.Zero) else set(2.5f, Offset.Zero) })
            }
            .pointerInput(node.id) {
                // Knijpen zoomt; met één vinger alleen schuiven als er ingezoomd is, anders veegt de pager
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    do {
                        val event = awaitPointerEvent()
                        if (event.changes.size > 1 || scale > 1f) {
                            set(scale * event.calculateZoom(), offset + event.calculatePan())
                            event.changes.forEach { if (it.positionChanged()) it.consume() }
                        }
                    } while (event.changes.any { it.pressed })
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        val target = url
        when {
            target != null -> AsyncImage(
                model = imageRequest(LocalContext.current, target),
                contentDescription = node.name,
                contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxSize().graphicsLayer {
                    scaleX = scale
                    scaleY = scale
                    translationX = offset.x
                    translationY = offset.y
                },
            )
            failed -> Text(stringResource(R.string.photos_failed), color = Color.White)
            else -> CircularProgressIndicator()
        }
    }
}
