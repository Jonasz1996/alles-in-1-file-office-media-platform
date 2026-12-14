package org.platform.app

import android.content.res.Configuration
import android.os.Bundle
import androidx.appcompat.app.AppCompatActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import org.platform.app.live.LivePlayerScreen
import org.platform.app.live.LiveScreen
import org.platform.app.media.LibraryScreen
import org.platform.app.media.MediaHomeScreen
import org.platform.app.media.OfflinePlayer
import org.platform.app.media.OfflineScreen
import org.platform.app.media.PlayerScreen
import org.platform.app.media.SearchScreen
import org.platform.app.media.ShowScreen
import org.platform.app.music.AlbumScreen
import org.platform.app.music.MusicBar
import org.platform.app.music.MusicScreen
import org.platform.app.sync.SyncScreen
import org.platform.app.ui.FilesScreen
import org.platform.app.ui.LoginScreen
import org.platform.app.ui.PhotoScreen
import org.platform.app.ui.Pip
import org.platform.app.ui.ServerScreen
import org.platform.app.ui.UpdateCheck
import org.platform.app.ui.ViewerScreen
import org.platform.app.ui.isTv

// AppCompatActivity (een FragmentActivity): de cast-knop opent zijn keuzevenster als fragment
class MainActivity : AppCompatActivity() {
    // Een pagina om te openen (snelkoppeling of widget), met een teller: twee keer dezelfde tik opent ze twee keer
    private var openRoute by mutableStateOf<Pair<String, Long>?>(null)

    private fun takeRoute(intent: android.content.Intent?) {
        shortcutRoute(intent)?.let { openRoute = it to System.nanoTime() }
    }

    // App-vergrendeling (0.2.43): zolang locked, alleen het slot
    private var locked by mutableStateOf(false)
    private var unlockedAt = 0L
    private var backgroundAt = 0L
    private var prompting = false

    private fun unlock() {
        if (prompting) return
        prompting = true
        org.platform.app.ui.AppLock.prompt(this) {
            unlockedAt = android.os.SystemClock.elapsedRealtime()
            locked = false
        }
        // De prompt meldt een annulering niet altijd: de knop op het slot probeert opnieuw
        window.decorView.postDelayed({ prompting = false }, 1500)
    }

    override fun onStart() {
        super.onStart()
        // Toestel zoeken: de dienst voor direct bereikbaar mag pas starten als de app open is (Android 12+)
        org.platform.app.find.Find.resume(this)
        val on = org.platform.app.ui.AppLock.enabled(this)
        org.platform.app.ui.AppLock.secure(this, on)
        if (on && org.platform.app.ui.AppLock.needsUnlock(unlockedAt, backgroundAt, android.os.SystemClock.elapsedRealtime())) {
            locked = true
        }
    }

    override fun onResume() {
        super.onResume()
        if (locked) unlock()
    }

    override fun onStop() {
        super.onStop()
        backgroundAt = android.os.SystemClock.elapsedRealtime()
        // Het venster is weggeveegd: de video niet onzichtbaar laten doorspelen
        if (Pip.inPip) Pip.onClosed?.invoke()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val app = application as PlatformApp
        ssoReturn(intent)
        takeRoute(intent)
        ContinueWidget.refreshAll(this)
        setContent {
            PlatformTheme {
                var stage by remember {
                    mutableStateOf(
                        when {
                            app.session.server == null -> "server"
                            !app.session.loggedIn -> "login"
                            else -> "main"
                        },
                    )
                }
                // Het slot ligt erboven: wat eronder open staat (de speler, de pagina) blijft
                androidx.compose.foundation.layout.Box(androidx.compose.ui.Modifier.fillMaxSize()) {
                    when (stage) {
                        "server" -> ServerScreen(app) { stage = "login" }
                        "login" -> LoginScreen(app, onOtherServer = { stage = "server" }) { stage = "main" }
                        else -> Main(app, openRoute) { stage = "login" }
                    }
                    if (locked) {
                        androidx.compose.material3.Surface(androidx.compose.ui.Modifier.fillMaxSize()) {
                            org.platform.app.ui.LockedScreen { unlock() }
                        }
                    }
                }
            }
        }
    }

    // Terug uit de browser na inloggen via Authentik (singleTask: dezelfde activity)
    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        ssoReturn(intent)
        takeRoute(intent)
    }

    private fun ssoReturn(intent: android.content.Intent?) {
        val data = intent?.data ?: return
        if (data.scheme == "platform" && data.host == "auth") org.platform.app.ui.Sso.incoming = data
    }

    // Android TV (0.8.5): de toets Menu of Ondertitels van de afstandsbediening opent in de
    // speler het menu Ondertitels en audio (ui/Tv.kt, TvKeys)
    override fun dispatchKeyEvent(event: android.view.KeyEvent): Boolean {
        if (org.platform.app.ui.TvKeys.handle(event)) return true
        return super.dispatchKeyEvent(event)
    }

    // Beeld-in-beeld (ui/Pip.kt): bij "home" tijdens een video naar een klein venster
    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        Pip.enter(this)
    }

    override fun onPictureInPictureModeChanged(isInPictureInPictureMode: Boolean, newConfig: Configuration) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig)
        Pip.inPip = isInPictureInPictureMode
    }

}

@Composable
fun PlatformTheme(content: @Composable () -> Unit) {
    val blue = Color(0xFF2F6FDE)
    // Op de tv altijd donker (0.8.5): een wit scherm in een donkere kamer verblindt
    val dark = isSystemInDarkTheme() || androidx.compose.ui.platform.LocalContext.current.isTv()
    val scheme = if (dark) darkColorScheme(primary = blue) else lightColorScheme(primary = blue)
    MaterialTheme(colorScheme = scheme, content = content)
}

private val TABS = listOf("media", "music", "files", "chat", "sync")

@Composable
private fun Main(app: PlatformApp, open: Pair<String, Long>?, onLoggedOut: () -> Unit) {
    val nav = rememberNavController()
    val entry by nav.currentBackStackEntryAsState()
    val route = entry?.destination?.route ?: "media"
    UpdateCheck(app)
    // Een snelkoppeling van het icoon (0.2.17): meteen naar muziek, offline of live tv
    // en sinds 0.2.42 een film uit de widget "Verder kijken"
    androidx.compose.runtime.LaunchedEffect(open) {
        val start = open?.first
        when (start) {
            null -> {}
            "music", "chat" -> go(nav, start)
            else -> nav.navigate(start) { launchSingleTop = true }
        }
    }
    // Een oproep komt binnen terwijl je elders in de app bent: naar Gesprekken
    androidx.compose.runtime.DisposableEffect(nav) {
        org.platform.app.ui.ChatWeb.onRing = { go(nav, "chat") }
        onDispose { org.platform.app.ui.ChatWeb.onRing = null }
    }
    // Voortgang van offline kijken die nog niet op het platform staat
    val context = androidx.compose.ui.platform.LocalContext.current
    androidx.compose.runtime.LaunchedEffect(Unit) { org.platform.app.media.Offline.sync(app, context) }
    // Android TV (0.8.5): het menu staat links (NavigationRail), met de pijltjes te bereiken;
    // onderaan zou het onder de rand van de tv vallen en ver van de inhoud staan
    val tv = remember { context.isTv() }
    // Navigatie (0.6.0): de kaart over het hele scherm
    val bars = !route.startsWith("play") && !route.startsWith("offline/") && !route.startsWith("live/") && route != "navigatie"
    Scaffold(
        bottomBar = {
            if (bars) {
              Column {
                MusicBar()
                if (!tv) NavigationBar {
                    TABS.forEach { tab ->
                        NavigationBarItem(
                            selected = route.startsWith(tab),
                            onClick = { go(nav, tab) },
                            icon = { Icon(tabIcon(tab), contentDescription = null) },
                            label = { Text(stringResource(tabLabel(tab))) },
                        )
                    }
                }
              }
            }
        },
    ) { padding ->
      Row(Modifier.fillMaxSize().padding(padding)) {
        if (tv && bars) {
            NavigationRail {
                TABS.forEach { tab ->
                    NavigationRailItem(
                        selected = route.startsWith(tab),
                        onClick = { go(nav, tab) },
                        icon = { Icon(tabIcon(tab), contentDescription = null) },
                        label = { Text(stringResource(tabLabel(tab))) },
                    )
                }
            }
        }
        NavHost(nav, startDestination = "media", modifier = Modifier.weight(1f)) {
            composable("media") {
                MediaHomeScreen(
                    app,
                    open = { nav.navigate(it) },
                    onLoggedOut = onLoggedOut,
                )
            }
            composable("media/library/{id}") { e ->
                LibraryScreen(app, e.arguments?.getString("id").orEmpty(), open = { nav.navigate(it) })
            }
            composable("media/show/{id}") { e ->
                ShowScreen(app, e.arguments?.getString("id").orEmpty(), open = { nav.navigate(it) })
            }
            composable("media/search") { SearchScreen(app, open = { nav.navigate(it) }) }
            composable("media/offline") { OfflineScreen(app, open = { nav.navigate(it) }) }
            composable("offline/{name}") { e ->
                OfflinePlayer(app, android.net.Uri.decode(e.arguments?.getString("name").orEmpty()))
            }
            composable("play/{node}") { e ->
                PlayerScreen(
                    app,
                    e.arguments?.getString("node").orEmpty(),
                    onDone = { nav.popBackStack() },
                    // De volgende aflevering in de plaats van deze (terug gaat naar de serie)
                    onNext = { id -> nav.navigate("play/$id") { popUpTo("play/{node}") { inclusive = true } } },
                )
            }
            composable("live") { LiveScreen(app, open = { nav.navigate(it) }) }
            composable("live/{id}") { e ->
                LivePlayerScreen(app, e.arguments?.getString("id").orEmpty(), onDone = { nav.popBackStack() })
            }
            composable("music") { MusicScreen(app, open = { nav.navigate(it) }) }
            composable("music/album/{id}") { e -> AlbumScreen(app, e.arguments?.getString("id").orEmpty()) }
            composable("files") { FilesScreen(app, null, open = { nav.navigate(it) }) }
            // Gedeeld met mij (0.2.50): een eigen naam, niet files/{id}
            composable("files_shared") { org.platform.app.ui.SharedScreen(app, open = { nav.navigate(it) }) }
            composable("files_trash") { org.platform.app.ui.TrashScreen(app) }
            // Bestanden zoeken (0.2.53): "all" of een map-id
            composable("files_search/{in}") { e ->
                val inFolder = e.arguments?.getString("in")?.takeIf { it != "all" }
                org.platform.app.ui.FileSearchScreen(app, inFolder, open = { nav.navigate(it) })
            }
            composable("files/{id}") { e ->
                FilesScreen(app, e.arguments?.getString("id"), open = { nav.navigate(it) })
            }
            composable("view/{kind}/{node}/{name}") { e ->
                ViewerScreen(
                    app,
                    e.arguments?.getString("kind").orEmpty(),
                    e.arguments?.getString("node").orEmpty(),
                    e.arguments?.getString("name").orEmpty(),
                )
            }
            composable("photo/{folder}/{node}") { e ->
                PhotoScreen(app, e.arguments?.getString("folder").orEmpty(), e.arguments?.getString("node").orEmpty())
            }
            composable("sync") { SyncScreen(app) }
            // Gesprekken (0.3.0): chatten en bellen, de web-pagina in een WebView (ui/Chat.kt)
            composable("chat") { org.platform.app.ui.ChatScreen(app) { go(nav, "media") } }
            // Meldingscentrum (0.5.0): statusbord en problemen (meldingen/MeldingenScreen.kt)
            composable("meldingen") { org.platform.app.meldingen.MeldingenScreen(app) }
            // Navigatie (0.6.0): kaart, route en navigeren, ook offline (nav/)
            composable("navigatie") { org.platform.app.nav.NavScreen(app, open = { nav.navigate(it) }) }
            composable("navigatie/kaarten") { org.platform.app.nav.NavMapsScreen(app) }
            // De assistent (0.7.0, uit de auto-launcher): de web-app met het paneel meteen open
            composable("assistent") { org.platform.app.ui.WebPage(app, "/?assistent=1") { nav.popBackStack() } }
            // Jarvis (0.8.0, plugin jarvis): de assistent met spraak. "jarvis_praat" komt van de
            // assistent-knop of de spraakknop van een headset: meteen luisteren
            composable("jarvis") { org.platform.app.ui.WebPage(app, "/jarvis", mic = true) { nav.popBackStack() } }
            composable("jarvis_praat") { org.platform.app.ui.WebPage(app, "/jarvis?praat=1", mic = true) { nav.popBackStack() } }
        }
      }
    }
}

private fun tabIcon(tab: String): ImageVector = when (tab) {
    "media" -> Icons.Filled.Movie
    "music" -> Icons.Filled.MusicNote
    "files" -> Icons.Filled.Folder
    "chat" -> Icons.Filled.Chat
    else -> Icons.Filled.Sync
}

private fun tabLabel(tab: String): Int = when (tab) {
    "media" -> R.string.media
    "music" -> R.string.music
    "files" -> R.string.files
    "chat" -> R.string.chat
    else -> R.string.sync
}

/** De pagina van een snelkoppeling (res/xml/shortcuts.xml) of een melding van het Meldingscentrum (0.5.0). */
private val SHORTCUTS = setOf("music", "media/offline", "live", "meldingen", "navigatie", "chat", "assistent", "jarvis", "jarvis_praat")

private val PLAY = Regex("^play/[0-9a-fA-F-]{36}$")

/** Een pagina die een intent van buiten mag openen (puur, getest in PureTest): de drie snelkoppelingen, of een film (widget). */
fun allowedRoute(route: String?): String? = route?.takeIf { it in SHORTCUTS || PLAY.matches(it) }

/** Jarvis (0.8.0): de assistent-knop (lang op Home drukken, als je de app als assistent koos) of
 * de spraakknop van een headset opent Jarvis die meteen luistert. Puur, getest in PureTest. */
fun assistRoute(action: String?): String? =
    if (action == android.content.Intent.ACTION_ASSIST || action == android.content.Intent.ACTION_VOICE_COMMAND) "jarvis_praat" else null

private fun shortcutRoute(intent: android.content.Intent?): String? =
    assistRoute(intent?.action)
        ?: allowedRoute(intent?.takeIf { it.action == "org.platform.app.OPEN" }?.getStringExtra("route"))

private fun go(nav: NavHostController, tab: String) {
    nav.navigate(tab) {
        popUpTo(nav.graph.startDestinationId) { saveState = true }
        launchSingleTop = true
        restoreState = true
    }
}
