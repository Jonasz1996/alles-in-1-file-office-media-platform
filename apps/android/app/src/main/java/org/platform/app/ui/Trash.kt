package org.platform.app.ui

import android.widget.Toast
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.ApiException
import org.platform.app.api.FileNode
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/** "30-11-26 21:15" in de tijdzone van het toestel (puur, getest in PureTest); onleesbaar: "". */
fun deletedLabel(iso: String?, zone: ZoneId = ZoneId.systemDefault(), locale: java.util.Locale = java.util.Locale.getDefault()): String =
    runCatching {
        DateTimeFormatter.ofLocalizedDateTime(FormatStyle.SHORT).withLocale(locale).withZone(zone).format(Instant.parse(iso!!))
    }.getOrDefault("")

/**
 * De prullenbak (0.2.51): wat je weggooide, nieuwste eerst, met *Terugzetten*. Definitief
 * verwijderen kan alleen op de website (niet terug te draaien, dus niet met één tik in de app).
 */
@Composable
fun TrashScreen(app: PlatformApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    Loaded(Unit, { app.api.get("/api/v1/trash", ListSerializer(FileNode.serializer())) }) { nodes, reload ->
        LazyColumn(Modifier.fillMaxSize()) {
            item {
                Text(stringResource(R.string.trash_title), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(16.dp))
            }
            if (nodes.isEmpty()) {
                item { Text(stringResource(R.string.trash_empty), modifier = Modifier.padding(16.dp)) }
            }
            items(nodes, key = { it.id }) { n ->
                ListItem(
                    leadingContent = {
                        Icon(if (n.kind == "dir") Icons.Filled.Folder else Icons.AutoMirrored.Filled.InsertDriveFile, contentDescription = null)
                    },
                    headlineContent = { Text(n.name) },
                    supportingContent = { Text(deletedLabel(n.deleted_at)) },
                    trailingContent = {
                        TextButton(onClick = {
                            scope.launch {
                                try {
                                    app.api.send("POST", "/api/v1/files/${n.id}/restore", Unit.serializer(), Unit, FileNode.serializer())
                                    Toast.makeText(context, context.getString(R.string.trash_restored, n.name), Toast.LENGTH_SHORT).show()
                                } catch (e: Exception) {
                                    val text = if (e is ApiException && e.code == "name_taken") context.getString(R.string.files_name_taken)
                                    else e.message ?: e.toString()
                                    Toast.makeText(context, text, Toast.LENGTH_LONG).show()
                                }
                                reload()
                            }
                        }) { Text(stringResource(R.string.trash_restore)) }
                    },
                )
            }
        }
    }
}
