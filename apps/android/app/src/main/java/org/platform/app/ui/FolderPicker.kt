package org.platform.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.Listing

/** De map erboven in een lijst (puur, getest in PureTest): null in de hoofdmap. */
fun parentOf(listing: Listing): String? = listing.path.dropLast(1).lastOrNull()?.id

/**
 * Een map kiezen (0.2.54) om iets naartoe te verplaatsen of te kopiëren: bladeren vanaf de
 * hoofdmap, alleen mappen. `skip`: het item zelf (een map kan niet in zichzelf).
 */
@Composable
fun FolderPicker(app: PlatformApp, title: Int, skip: String, onDismiss: () -> Unit, onPick: (String) -> Unit) {
    var at by remember { mutableStateOf<String?>(null) }
    var listing by remember { mutableStateOf<Listing?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(at) {
        listing = null
        error = null
        val path = if (at == null) "/api/v1/files/root" else "/api/v1/files/$at/children"
        runCatching { app.api.get("$path?kind=dir&limit=200", Listing.serializer()) }
            .onSuccess { listing = it }
            .onFailure { error = it.message ?: it.toString() }
    }
    val l = listing
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(title)) },
        text = {
            Column {
                if (l != null) {
                    Text(l.path.joinToString(" / ") { it.name }.ifEmpty { l.folder.name }, style = MaterialTheme.typography.titleSmall)
                }
                error?.let { Text(it) }
                if (l == null && error == null) CircularProgressIndicator()
                LazyColumn(Modifier.heightIn(max = 360.dp)) {
                    if (l != null && l.path.size > 1) {
                        item(key = "up") {
                            ListItem(
                                leadingContent = { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = null) },
                                headlineContent = { Text(stringResource(R.string.picker_up)) },
                                modifier = Modifier.clickable { at = parentOf(l) },
                            )
                        }
                    }
                    items(l?.children.orEmpty().filter { it.kind == "dir" && it.id != skip }, key = { it.id }) { d ->
                        ListItem(
                            leadingContent = { Icon(Icons.Filled.Folder, contentDescription = null) },
                            headlineContent = { Text(d.name) },
                            modifier = Modifier.clickable { at = d.id },
                        )
                    }
                }
            }
        },
        confirmButton = {
            TextButton(enabled = l != null && l.folder.permission != "read", onClick = { l?.let { onPick(it.folder.id) } }) {
                Text(stringResource(R.string.picker_here))
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel)) } },
    )
}
