package org.platform.app.meldingen

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.ui.Loaded
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/** De kleur van een tegel van het statusbord (zoals de web-app). */
fun stateColor(state: String): Color = when (state) {
    "ok" -> Color(0xFF16A34A)
    "warn" -> Color(0xFFEAB308)
    "problem" -> Color(0xFFEA580C)
    "down" -> Color(0xFFDC2626)
    else -> Color(0xFF9CA3AF)
}

fun prioColor(priority: Int): Color = when {
    priority >= 5 -> Color(0xFFDC2626)
    priority == 4 -> Color(0xFFEA580C)
    priority == 3 -> Color(0xFFCA8A04)
    priority == 2 -> Color(0xFF2563EB)
    else -> Color(0xFF6B7280)
}

/** "8-12-26 07:30" in de tijdzone van het toestel; onleesbaar: "". */
fun meldTime(iso: String, zone: ZoneId = ZoneId.systemDefault()): String = runCatching {
    DateTimeFormatter.ofLocalizedDateTime(FormatStyle.SHORT).format(OffsetDateTime.parse(iso).atZoneSameInstant(zone))
}.getOrDefault("")

/**
 * Meldingscentrum (0.5.0): bovenaan per applicatie groen/geel/oranje/rood met de open problemen,
 * daaronder de problemen. Tik = gelezen (of weer ongelezen). Alle filters en de geschiedenis staan
 * op de website (/meldingen).
 */
@Composable
fun MeldingenScreen(app: PlatformApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var round by remember { mutableStateOf(0) }
    var onlyOpen by remember { mutableStateOf(false) }
    var onlyUnread by remember { mutableStateOf(false) }
    var kanaal by remember { mutableStateOf<String?>(null) }
    // Android 13+: eenmalig toestemming vragen, anders komen de meldingen niet op de telefoon
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= 33) ask.launch(Manifest.permission.POST_NOTIFICATIONS)
        MeldingenWorker.schedule(context)
    }
    val key = listOf(round, onlyOpen, onlyUnread, kanaal)
    Loaded(key, {
        val q = buildList {
            if (onlyOpen) add("staat=open")
            if (onlyUnread) add("ongelezen=1")
            kanaal?.let { add("kanaal=" + org.platform.app.api.Api.q(it)) }
        }.joinToString("&")
        val board = app.api.get(Meldingen.BASE, MBoard.serializer())
        board to app.api.get("${Meldingen.BASE}/problemen?$q", MProblemen.serializer()).items
    }) { (board, list), _ ->
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
            item {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.meld_title), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
                    TextButton(onClick = { scope.launch { runCatching { Meldingen.markAll(app) }; round++ } }) {
                        Text(stringResource(R.string.meld_read_all))
                    }
                }
            }
            item {
                LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(board.kanalen, key = { it.topic }) { k ->
                        FilterChip(
                            selected = kanaal == k.topic,
                            onClick = { kanaal = if (kanaal == k.topic) null else k.topic },
                            leadingIcon = { Box(Modifier.size(12.dp).background(stateColor(k.state), CircleShape)) },
                            label = {
                                Text(
                                    k.name + when {
                                        k.open > 0 -> " · ${k.open}"
                                        else -> ""
                                    },
                                )
                            },
                        )
                    }
                }
            }
            item {
                Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(selected = onlyOpen, onClick = { onlyOpen = !onlyOpen }, label = { Text(stringResource(R.string.meld_only_open)) })
                    FilterChip(selected = onlyUnread, onClick = { onlyUnread = !onlyUnread }, label = { Text(stringResource(R.string.meld_only_unread)) })
                }
            }
            if (list.isEmpty()) {
                item { Text(stringResource(R.string.meld_empty), modifier = Modifier.padding(16.dp)) }
            }
            items(list, key = { it.id }) { p ->
                Card(
                    Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp)
                        .clickable { scope.launch { runCatching { Meldingen.markRead(app, listOf(p.id), read = p.unread) }; round++ } },
                ) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Box(
                                Modifier.background(prioColor(p.priority), RoundedCornerShape(4.dp)).padding(horizontal = 6.dp, vertical = 1.dp),
                            ) { Text(p.priority.toString(), color = Color.White, style = MaterialTheme.typography.labelMedium) }
                            Text(
                                p.title.ifBlank { p.message.take(80) },
                                fontWeight = if (p.unread) FontWeight.Bold else FontWeight.Normal,
                                modifier = Modifier.weight(1f),
                            )
                            if (p.count > 1) AssistChip(onClick = {}, label = { Text("${p.count}×") })
                        }
                        if (p.title.isNotBlank() && p.message.isNotBlank()) Text(p.message, style = MaterialTheme.typography.bodyMedium)
                        Text(
                            listOfNotNull(
                                p.kanaal_naam.ifBlank { p.kanaal },
                                meldTime(p.last_at).ifBlank { null },
                                if (!p.open && p.priority >= 3) stringResource(R.string.meld_resolved) else null,
                            ).joinToString(" · "),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
            // Op deze telefoon (0.8.3): welke kanalen hier een melding geven, en prioriteit 5
            // door "Niet storen" laten
            item {
                Text(
                    stringResource(R.string.meld_follow_title),
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 24.dp, bottom = 4.dp),
                )
            }
            items(board.kanalen, key = { "volg-" + it.topic }) { k ->
                var on by remember(k.topic) { mutableStateOf(Meldingen.follows(context, k.topic)) }
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(k.name.ifBlank { k.topic }, modifier = Modifier.weight(1f))
                    Switch(checked = on, onCheckedChange = { Meldingen.setFollow(context, k.topic, it); on = it })
                }
            }
            item {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        stringResource(
                            if (Meldingen.bypassesDnd(context)) R.string.meld_dnd_on else R.string.meld_dnd_off,
                        ),
                        style = MaterialTheme.typography.bodySmall,
                    )
                    OutlinedButton(onClick = { runCatching { context.startActivity(Meldingen.urgentSettings(context)) } }) {
                        Text(stringResource(R.string.meld_dnd_button))
                    }
                }
            }
        }
    }
}
