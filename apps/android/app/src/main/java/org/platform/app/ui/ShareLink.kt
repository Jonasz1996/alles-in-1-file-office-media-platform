package org.platform.app.ui

import android.content.Context
import android.content.Intent
import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.ListSerializer
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.FileNode
import org.platform.app.api.NewLink
import org.platform.app.api.ShareOut
import java.time.Instant

/** Hoe lang een nieuwe link werkt (0.2.52): null is zonder einde. */
val LINK_DAYS = listOf<Int?>(null, 1, 7)

/** De vervaldatum voor `days` dagen vanaf `now`, als ISO-tijd (puur, getest in PureTest). */
fun expiryIso(days: Int?, now: Instant = Instant.now()): String? =
    days?.let { now.plusSeconds(it * 86_400L).toString() }

/**
 * Een link die de app opnieuw mag geven (puur, getest in PureTest): een publieke link om te
 * bekijken, zonder wachtwoord en zonder vervaldatum. Zo maakt *Delen* zonder einde niet telkens
 * een nieuwe link; een link met wachtwoord of einddatum laat de app met rust.
 */
fun reusableLink(shares: List<ShareOut>): String? =
    shares.firstOrNull {
        it.type == "link" && it.permission == "read" && it.expires_at == null && it.link?.has_password == false
    }?.link?.url

/** De publieke links van dit bestand of deze map (alleen de eigenaar), oudste eerst. */
suspend fun links(app: PlatformApp, node: FileNode): List<ShareOut> =
    app.api.get("/api/v1/files/${node.id}/shares", ListSerializer(ShareOut.serializer())).filter { it.type == "link" }

/** Het volledige adres van een link om te bekijken: zonder einde de bestaande als die er is. */
suspend fun shareLink(app: PlatformApp, node: FileNode, days: Int?, existing: List<ShareOut>): String {
    val path = (if (days == null) reusableLink(existing) else null)
        ?: app.api.send(
            "POST", "/api/v1/files/${node.id}/links",
            NewLink.serializer(), NewLink(label = "Android", expires_at = expiryIso(days)), ShareOut.serializer(),
        )!!.link!!.url
    return app.api.url(path)
}

/** Het deelvenster van Android met de link (WhatsApp, mail, kopiëren). */
fun shareText(context: Context, name: String, url: String) {
    val send = Intent(Intent.ACTION_SEND)
        .setType("text/plain")
        .putExtra(Intent.EXTRA_SUBJECT, name)
        .putExtra(Intent.EXTRA_TEXT, url)
    context.startActivity(Intent.createChooser(send, context.getString(R.string.files_share)))
}

/**
 * Link delen (0.2.44) en links beheren (0.2.52): de bestaande links van dit bestand (delen of
 * intrekken) en een nieuwe link, zonder einde of voor 1 of 7 dagen.
 */
@Composable
fun LinksDialog(app: PlatformApp, node: FileNode, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var existing by remember { mutableStateOf<List<ShareOut>?>(null) }
    var tick by remember { mutableIntStateOf(0) }
    var days by remember { mutableStateOf<Int?>(null) }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(tick) {
        existing = runCatching { links(app, node) }.getOrElse {
            Toast.makeText(context, it.message ?: it.toString(), Toast.LENGTH_LONG).show()
            emptyList()
        }
    }
    fun failed(e: Throwable) = Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.files_share)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                val list = existing.orEmpty()
                if (list.isNotEmpty()) {
                    Text(stringResource(R.string.links_existing), style = MaterialTheme.typography.titleSmall)
                }
                list.forEach { s ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(
                                when {
                                    s.permission == "upload" -> stringResource(R.string.links_upload)
                                    s.link?.has_password == true -> stringResource(R.string.links_password)
                                    else -> stringResource(R.string.links_view)
                                },
                            )
                            Text(
                                if (s.expires_at == null) stringResource(R.string.links_no_end)
                                else stringResource(R.string.links_until, deletedLabel(s.expires_at)),
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        val url = s.link?.url
                        if (url != null) {
                            TextButton(onClick = { shareText(context, node.name, app.api.url(url)) }) {
                                Text(stringResource(R.string.links_send))
                            }
                        }
                        TextButton(onClick = {
                            scope.launch {
                                runCatching { app.api.call("DELETE", "/api/v1/shares/${s.id}").close() }.onFailure(::failed)
                                tick++
                            }
                        }) { Text(stringResource(R.string.links_revoke)) }
                    }
                }
                Text(stringResource(R.string.links_new), style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    LINK_DAYS.forEach { d ->
                        FilterChip(
                            selected = days == d,
                            onClick = { days = d },
                            label = {
                                Text(
                                    when (d) {
                                        null -> stringResource(R.string.links_no_end)
                                        1 -> stringResource(R.string.links_one_day)
                                        else -> stringResource(R.string.links_days, d)
                                    },
                                )
                            },
                        )
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = existing != null && !busy,
                onClick = {
                    busy = true
                    scope.launch {
                        try {
                            shareText(context, node.name, shareLink(app, node, days, existing.orEmpty()))
                            onDismiss()
                        } catch (e: Exception) {
                            failed(e)
                        } finally {
                            busy = false
                        }
                    }
                },
            ) { Text(stringResource(R.string.links_share_new)) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel)) } },
    )
}
