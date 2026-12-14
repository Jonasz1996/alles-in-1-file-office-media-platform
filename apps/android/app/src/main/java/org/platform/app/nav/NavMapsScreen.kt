package org.platform.app.nav

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.platform.app.PlatformApp
import org.platform.app.R

/**
 * Kaarten voor offline (0.6.0): de regio's die op het platform geïnstalleerd zijn, met hun
 * grootte, om naar dit toestel te halen (verder na een onderbreking, standaard alleen via wifi),
 * bij te werken als het platform een nieuwere heeft, of te verwijderen.
 */
@Composable
fun NavMapsScreen(app: PlatformApp) {
    val context = LocalContext.current
    var info by remember { mutableStateOf<NavInfo?>(null) }
    var infoError by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var local by remember { mutableStateOf(NavStore.local(context)) }
    var running by remember { mutableStateOf<Set<String>>(emptySet()) }
    var wifi by remember { mutableStateOf(NavStore.wifiOnly(context)) }
    var speak by remember { mutableStateOf(NavStore.speak(context)) }
    var free by remember { mutableStateOf(NavStore.free(context)) }
    /** Waarom een download mislukte (WorkManager), of niet kon beginnen (te weinig ruimte). */
    var failed by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var refused by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    val progress by Nav.progress.collectAsState()

    LaunchedEffect(Unit) {
        val (i, err) = Nav.info(app)
        info = i
        infoError = err
        loading = false
    }
    // Wat er loopt (ook na een herstart van de app), wat er klaar is of mislukte; halve downloads
    // zonder download die nog loopt of wacht ruimen we op (gestopt, mislukt, oude versie)
    LaunchedEffect(info, local) {
        while (true) {
            val ids = ((info?.regions?.map { it.id } ?: emptyList()) + local.map { it.id }).distinct()
            val (now, errors) = withContext(Dispatchers.IO) {
                NavStore.cleanup(context) { Nav.active(context, it) != false }
                ids.filter { Nav.active(context, it) == true }.toSet() to
                    ids.mapNotNull { id -> Nav.failure(context, id)?.let { id to it } }.toMap()
            }
            failed = errors
            free = NavStore.free(context)
            if (now != running) {
                running = now
                local = NavStore.local(context)
            }
            delay(2000)
        }
    }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text(stringResource(R.string.nav_maps), style = MaterialTheme.typography.headlineSmall)
            Text(stringResource(R.string.nav_maps_hint), style = MaterialTheme.typography.bodyMedium)
            Text(stringResource(R.string.nav_free, NavLogic.size(free)), style = MaterialTheme.typography.bodySmall)
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.nav_wifi_only), Modifier.weight(1f))
                Switch(checked = wifi, onCheckedChange = {
                    wifi = it
                    NavStore.setWifiOnly(context, it)
                })
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.nav_speak), Modifier.weight(1f))
                Switch(checked = speak, onCheckedChange = {
                    speak = it
                    NavStore.setSpeak(context, it)
                })
            }
        }
        if (loading) item { CircularProgressIndicator() }
        when (infoError) {
            "off" -> item { Text(stringResource(R.string.nav_plugin_off)) }
            "net" -> item { Text(stringResource(R.string.nav_maps_offline)) }
        }
        val server = info?.regions ?: emptyList()
        if (info != null) {
            item { Text(stringResource(R.string.nav_server_regions), style = MaterialTheme.typography.titleMedium) }
            if (server.isEmpty()) item { Text(stringResource(R.string.nav_maps_none)) }
        }
        items(server, key = { it.id }) { r ->
            val have = local.firstOrNull { it.id == r.id }
            RegionCard(
                name = r.name,
                bytes = r.bytes,
                have = have,
                outdated = have != null && NavLogic.outdated(have, r),
                running = r.id in running,
                progress = progress[r.id],
                error = (refused[r.id] ?: failed[r.id])?.let { downloadErrorText(it, r.bytes, free) },
                onDownload = {
                    // Eerst kijken of de kaart past (de oude blijft staan tot de nieuwe binnen is)
                    val need = r.bytes - NavStore.partFile(context, r.id).length()
                    if (!NavLogic.enoughSpace(NavStore.free(context), need)) {
                        refused = refused + (r.id to "space")
                    } else {
                        refused = refused - r.id
                        failed = failed - r.id
                        Nav.download(context, r, info!!.offline)
                        running = running + r.id
                    }
                },
                onCancel = { Nav.cancel(context, r.id); running = running - r.id },
                onDelete = { NavStore.delete(context, r.id); local = NavStore.local(context) },
            )
        }
        val only = local.filter { l -> server.none { it.id == l.id } }
        if (only.isNotEmpty()) {
            item { Text(stringResource(if (info == null) R.string.nav_on_device else R.string.nav_device_only), style = MaterialTheme.typography.titleMedium) }
            items(only, key = { "l-" + it.id }) { l ->
                RegionCard(
                    name = l.name,
                    bytes = l.bytes,
                    have = l,
                    outdated = false,
                    running = false,
                    progress = null,
                    error = null,
                    onDownload = {},
                    onCancel = {},
                    onDelete = { NavStore.delete(context, l.id); local = NavStore.local(context) },
                )
            }
        }
    }
}

/** De reden van een mislukte download (codes van NavDownloadWorker en NavMapsScreen). */
@Composable
private fun downloadErrorText(code: String, bytes: Long, free: Long): String = when (code) {
    "space" -> stringResource(R.string.nav_dl_space, NavLogic.size(bytes + NavLogic.SPACE_MARGIN), NavLogic.size(free))
    "gone" -> stringResource(R.string.nav_dl_gone)
    "off" -> stringResource(R.string.nav_plugin_off)
    "login" -> stringResource(R.string.nav_dl_login)
    else -> stringResource(R.string.nav_dl_failed, code.ifBlank { "?" })
}

@Composable
private fun RegionCard(
    name: String,
    bytes: Long,
    have: LocalRegion?,
    outdated: Boolean,
    running: Boolean,
    progress: Pair<Long, Long>?,
    error: String?,
    onDownload: () -> Unit,
    onCancel: () -> Unit,
    onDelete: () -> Unit,
) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                Text(NavLogic.size(bytes), style = MaterialTheme.typography.bodySmall)
            }
            if (!running && error != null) {
                Text(error, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            }
            when {
                running -> {
                    if (progress != null && progress.second > 0) {
                        LinearProgressIndicator(progress = { (progress.first.toFloat() / progress.second).coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth())
                        Text("${NavLogic.size(progress.first)} / ${NavLogic.size(progress.second)}", style = MaterialTheme.typography.bodySmall)
                    } else {
                        LinearProgressIndicator(Modifier.fillMaxWidth())
                        Text(stringResource(R.string.nav_waiting), style = MaterialTheme.typography.bodySmall)
                    }
                    TextButton(onClick = onCancel) { Text(stringResource(R.string.nav_cancel)) }
                }
                have != null -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.nav_on_device), Modifier.weight(1f), color = MaterialTheme.colorScheme.primary)
                    if (outdated) Button(onClick = onDownload) { Text(stringResource(R.string.nav_update, NavLogic.size(bytes))) }
                    OutlinedButton(onClick = onDelete) { Text(stringResource(R.string.nav_delete)) }
                }
                else -> Button(onClick = onDownload) { Text(stringResource(R.string.nav_download, NavLogic.size(bytes))) }
            }
        }
    }
}
