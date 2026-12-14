package org.platform.app.ui

import android.widget.Toast
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.FileNode
import org.platform.app.api.VersionOut

/** "30-11-26 11:30 · 2 kB · Ines" (puur op de datum na, getest in ContractTest). */
fun versionLine(v: VersionOut): String =
    listOfNotNull(deletedLabel(v.replaced_at).ifEmpty { null }, size(v.size), v.replaced_by?.display_name).joinToString(" · ")

/**
 * Versies van een bestand (0.2.57): eerdere inhoud, nieuwste eerst, met *Terugzetten*. De
 * huidige inhoud gaat dan zelf als versie in de lijst, dus er gaat niets verloren.
 */
@Composable
fun VersionsDialog(app: PlatformApp, node: FileNode, onDone: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var list by remember { mutableStateOf<List<VersionOut>?>(null) }
    LaunchedEffect(node.id) {
        list = runCatching { app.api.get("/api/v1/files/${node.id}/versions", ListSerializer(VersionOut.serializer())) }
            .getOrElse {
                Toast.makeText(context, it.message ?: it.toString(), Toast.LENGTH_LONG).show()
                emptyList()
            }
    }
    AlertDialog(
        onDismissRequest = onDone,
        title = { Text(stringResource(R.string.versions_title, node.name)) },
        text = {
            Column {
                val l = list
                when {
                    l == null -> CircularProgressIndicator()
                    l.isEmpty() -> Text(stringResource(R.string.versions_none))
                    else -> LazyColumn(Modifier.heightIn(max = 360.dp)) {
                        items(l, key = { it.id }) { v ->
                            ListItem(
                                headlineContent = { Text(versionLine(v)) },
                                trailingContent = {
                                    if (node.permission != "read") {
                                        TextButton(onClick = {
                                            scope.launch {
                                                try {
                                                    app.api.send(
                                                        "POST", "/api/v1/files/${node.id}/versions/${v.id}/restore",
                                                        Unit.serializer(), Unit, FileNode.serializer(),
                                                    )
                                                    Toast.makeText(context, context.getString(R.string.versions_restored), Toast.LENGTH_SHORT).show()
                                                    onDone()
                                                } catch (e: Exception) {
                                                    Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
                                                }
                                            }
                                        }) { Text(stringResource(R.string.trash_restore)) }
                                    }
                                },
                            )
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDone) { Text(stringResource(R.string.close)) } },
    )
}
