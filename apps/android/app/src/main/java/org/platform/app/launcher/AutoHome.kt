package org.platform.app.launcher

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.drawable.Drawable
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.LiveTv
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Navigation
import androidx.compose.material.icons.filled.SmartToy
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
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
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.graphics.drawable.toBitmap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.platform.app.MainActivity
import org.platform.app.PlatformTheme
import org.platform.app.R
import org.platform.app.nav.NavEngine
import org.platform.app.nav.NavLogic
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Media auto (0.7.0, fase 3): een eigen startscherm voor in de auto (een tablet of een
 * Android-scherm in de wagen): grote tegels voor Navigatie, Muziek, Gesprekken, de assistent en
 * live tv, de klok, de volgende stap als je navigeert, en al je andere apps. Kan het standaard
 * startscherm worden (schakelaar onderaan; de activity-alias AutoHomeAsHome).
 */
class AutoHomeActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { PlatformTheme { AutoHome() } }
    }

}

object AutoHomeLogic {
    private const val ALIAS = "org.platform.app.launcher.AutoHomeAsHome"

    fun isHome(context: Context): Boolean =
        context.packageManager.getComponentEnabledSetting(ComponentName(context, ALIAS)) ==
            PackageManager.COMPONENT_ENABLED_STATE_ENABLED

    /** Het startscherm aan of uit (Android vraagt daarna welke je standaard wilt). */
    fun setHome(context: Context, on: Boolean) {
        context.packageManager.setComponentEnabledSetting(
            ComponentName(context, ALIAS),
            if (on) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
            PackageManager.DONT_KILL_APP,
        )
        if (on) {
            runCatching {
                context.startActivity(Intent(android.provider.Settings.ACTION_HOME_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
    }

    /** Een pagina van de app openen (MainActivity, de routes van allowedRoute). */
    fun open(context: Context, route: String?) {
        val i = Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (route != null) i.setAction("org.platform.app.OPEN").putExtra("route", route)
        context.startActivity(i)
    }
}

private data class Tile(val label: Int, val icon: ImageVector, val route: String?)

private val TILES = listOf(
    Tile(R.string.nav_title, Icons.Filled.Navigation, "navigatie"),
    Tile(R.string.music, Icons.Filled.MusicNote, "music"),
    Tile(R.string.chat, Icons.Filled.Chat, "chat"),
    Tile(R.string.auto_assistant, Icons.Filled.SmartToy, "assistent"),
    Tile(R.string.shortcut_jarvis, Icons.Filled.Mic, "jarvis"),
    Tile(R.string.live, Icons.Filled.LiveTv, "live"),
    Tile(R.string.media, Icons.Filled.Movie, null),
)

private data class LaunchApp(val label: String, val pkg: String, val icon: Drawable)

@Composable
private fun AutoHome() {
    val context = LocalContext.current
    val nav by NavEngine.state.collectAsState()
    var now by remember { mutableStateOf(LocalDateTime.now()) }
    var showApps by remember { mutableStateOf(false) }
    var home by remember { mutableStateOf(AutoHomeLogic.isHome(context)) }
    LaunchedEffect(Unit) {
        while (true) {
            now = LocalDateTime.now()
            delay(10_000)
        }
    }
    // Terug: eerst de lijst met apps dicht; als startscherm blijft Media auto staan (een
    // startscherm sluit niet: anders start Android het meteen opnieuw, en de lijst is weg)
    BackHandler(enabled = showApps) { showApps = false }
    BackHandler(enabled = !showApps && home) {}
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().padding(24.dp)) {
            Row(verticalAlignment = Alignment.Bottom) {
                Text(now.format(DateTimeFormatter.ofPattern("HH:mm")), fontSize = 64.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.width(16.dp))
                Text(
                    now.format(DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.getDefault())),
                    style = MaterialTheme.typography.titleLarge,
                    modifier = Modifier.padding(bottom = 12.dp),
                )
            }
            // Navigeer je, dan de volgende stap bovenaan
            val nx = nav.next
            val step = nx?.step
            if (nav.navigating && nx != null && step != null) {
                Card(Modifier.fillMaxWidth().padding(vertical = 12.dp).clickable { AutoHomeLogic.open(context, "navigatie") }) {
                    Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            androidx.compose.ui.res.painterResource(org.platform.app.auto.turnRes(org.platform.app.nav.Turn.of(step.type))),
                            contentDescription = null,
                            modifier = Modifier.size(48.dp),
                        )
                        Spacer(Modifier.width(16.dp))
                        Column(Modifier.weight(1f)) {
                            Text(NavLogic.distance(nx.meters), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                            Text(step.tekst, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        }
                        Text(NavLogic.duration(nav.remainingS), style = MaterialTheme.typography.titleLarge)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
            if (showApps) {
                AllApps(Modifier.weight(1f)) { showApps = false }
            } else {
                LazyVerticalGrid(GridCells.Adaptive(180.dp), Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                    items(TILES) { t ->
                        BigTile(stringResource(t.label), t.icon) { AutoHomeLogic.open(context, t.route) }
                    }
                    item { BigTile(stringResource(R.string.auto_all_apps), Icons.Filled.Apps) { showApps = true } }
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.auto_as_home), Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                Switch(checked = home, onCheckedChange = {
                    home = it
                    AutoHomeLogic.setHome(context, it)
                })
            }
        }
    }
}

@Composable
private fun BigTile(label: String, icon: ImageVector, onClick: () -> Unit) {
    Card(Modifier.aspectRatio(1.4f).clickable(onClick = onClick)) {
        Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(56.dp), tint = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.height(8.dp))
            Text(label, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** Alle apps van het toestel (een startscherm moet ook de rest kunnen openen). */
@Composable
private fun AllApps(modifier: Modifier, onClose: () -> Unit) {
    val context = LocalContext.current
    var apps by remember { mutableStateOf<List<LaunchApp>>(emptyList()) }
    LaunchedEffect(Unit) {
        apps = withContext(Dispatchers.IO) {
            val pm = context.packageManager
            val main = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            @Suppress("DEPRECATION")
            pm.queryIntentActivities(main, 0)
                .filter { it.activityInfo.packageName != context.packageName }
                .map { LaunchApp(it.loadLabel(pm).toString(), it.activityInfo.packageName, it.loadIcon(pm)) }
                .distinctBy { it.pkg }
                .sortedBy { it.label.lowercase() }
        }
    }
    Column(modifier) {
        TextButton(onClick = onClose) { Text(stringResource(R.string.auto_back)) }
        LazyVerticalGrid(GridCells.Adaptive(110.dp), Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            items(apps, key = { it.pkg }) { a ->
                Column(
                    Modifier.clickable {
                        context.packageManager.getLaunchIntentForPackage(a.pkg)?.let {
                            context.startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        }
                    }.padding(8.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(Modifier.size(56.dp)) {
                        val bmp = remember(a.pkg) { a.icon.toBitmap(112, 112).asImageBitmap() }
                        Image(bmp, contentDescription = null, modifier = Modifier.fillMaxSize())
                    }
                    Text(a.label, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}
