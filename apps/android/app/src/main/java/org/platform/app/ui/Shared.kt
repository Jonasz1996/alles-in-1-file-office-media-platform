package org.platform.app.ui

import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.filled.FolderShared
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.ListSerializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.SharedItem

/** Waarheen een tik op een gedeeld item gaat (puur, getest in PureTest); null: downloaden. */
fun sharedRoute(item: SharedItem): String? {
    val n = item.node
    return when {
        n.kind == "dir" -> "files/${n.id}"
        viewKind(n) != null -> "view/${viewKind(n)}/${n.id}/${Uri.encode(n.name)}"
        else -> null
    }
}

/**
 * Gedeeld met mij (0.2.50): wat anderen met jou of een groep van jou delen. Een map opent in
 * Bestanden (met jouw recht: lezen of schrijven), een pdf of tekst in de app, de rest downloadt.
 */
@Composable
fun SharedScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    Loaded(Unit, { app.api.get("/api/v1/shared-with-me", ListSerializer(SharedItem.serializer())) }) { items, _ ->
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Text(
                    stringResource(R.string.files_shared),
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(16.dp),
                )
            }
            if (items.isEmpty()) {
                item { Text(stringResource(R.string.files_shared_none), modifier = Modifier.padding(16.dp)) }
            }
            items(items, key = { it.share_id + it.node.id }) { s ->
                ListItem(
                    leadingContent = {
                        Icon(
                            if (s.node.kind == "dir") Icons.Filled.FolderShared else Icons.AutoMirrored.Filled.InsertDriveFile,
                            contentDescription = null,
                        )
                    },
                    headlineContent = { Text(s.node.name) },
                    supportingContent = {
                        val who = s.owner?.display_name.orEmpty()
                        Text(
                            stringResource(
                                if (s.permission == "write") R.string.files_shared_by_write else R.string.files_shared_by,
                                who,
                            ),
                        )
                    },
                    modifier = Modifier.clickable {
                        val route = sharedRoute(s)
                        if (route != null) open(route) else scope.launch { download(app, context, s.node) }
                    },
                )
            }
        }
    }
}
