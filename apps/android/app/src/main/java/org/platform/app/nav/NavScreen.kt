package org.platform.app.nav

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Map
import androidx.compose.material.icons.filled.MyLocation
import androidx.compose.material.icons.filled.Place
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.VolumeOff
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SmallFloatingActionButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import kotlin.math.roundToInt

private val PROFIELEN = listOf("auto" to R.string.nav_profile_auto, "fiets" to R.string.nav_profile_fiets, "voet" to R.string.nav_profile_voet)

/**
 * Navigatie (0.6.0): de kaart (offline van dit toestel als er een kaart is, anders van het
 * platform), zoeken, een route plannen en navigeren met gesproken stappen. Kaarten beheren in
 * NavMapsScreen.
 */
@Composable
fun NavScreen(app: PlatformApp, open: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val flavor = if (isSystemInDarkTheme()) "dark" else "light"
    val state by NavEngine.state.collectAsState()

    var info by remember { mutableStateOf<NavInfo?>(null) }
    var infoError by remember { mutableStateOf<String?>(null) }
    var local by remember { mutableStateOf(NavStore.local(context)) }
    var hasPermission by remember { mutableStateOf(NavEngine.hasPermission(context)) }
    val askPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { r ->
        hasPermission = r.values.any { it }
        if (hasPermission) NavEngine.ensureLocation(context)
    }

    LaunchedEffect(Unit) {
        NavEngine.restore(context)
        if (!hasPermission) {
            askPermission.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
        }
        val (i, err) = Nav.info(app)
        info = i
        infoError = err
        local = NavStore.local(context)
    }
    DisposableEffect(Unit) {
        NavEngine.startLocation(context)
        onDispose { NavEngine.stopLocation() }
    }
    // Het scherm blijft aan zolang je navigeert
    val view = LocalView.current
    DisposableEffect(state.navigating) {
        view.keepScreenOn = state.navigating
        onDispose { view.keepScreenOn = false }
    }

    // --- de kaart ---
    val navMap = remember { NavMap(context) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        navMap.onCreate(null)
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> navMap.onStart()
                Lifecycle.Event.ON_RESUME -> navMap.onResume()
                Lifecycle.Event.ON_PAUSE -> navMap.onPause()
                Lifecycle.Event.ON_STOP -> navMap.onStop()
                else -> {}
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            navMap.onDestroy()
        }
    }
    LaunchedEffect(Unit) {
        NavMap.installHttp(app, app.api.http, { app.session.server }, { app.session.accessToken }, {
            kotlinx.coroutines.runBlocking { app.api.freshToken() }
        })
    }

    val fix = state.fix
    // Welke kaart van het toestel: opnieuw kiezen als je ver genoeg rijdt (halve graad)
    val cell = fix?.let { (it.lat * 2).roundToInt() to (it.lon * 2).roundToInt() }
    val region = remember(local, cell) { NavLogic.regionFor(local, fix?.lat, fix?.lon) }
    var styleLoaded by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(region?.id, region?.installed_at, info, flavor, local) {
        val online = info != null && info!!.regions.isNotEmpty()
        // Buiten de kaarten op het toestel: die van het platform; zonder netwerk de grootste van het toestel
        val style = Nav.style(app, context, region, online, flavor, NavLogic.largest(local))
        if (style != null) {
            navMap.setStyle(style.json)
            styleLoaded = style.region?.name ?: ""
        } else {
            styleLoaded = null
        }
    }

    var follow by remember { mutableStateOf(true) }
    var placed by remember { mutableStateOf(false) }
    navMap.onUserMove = { follow = false }
    navMap.onLongClick = { lat, lon ->
        if (!NavEngine.state.value.navigating) {
            val p = Place(context.getString(R.string.nav_pick_point), "%.5f, %.5f".format(java.util.Locale.ROOT, lat, lon), lat, lon)
            NavEngine.plan(context, p, NavStore.profiel(context))
        }
    }
    LaunchedEffect(state.trips, state.chosen) {
        val trip = state.trip
        navMap.setRoute(trip?.lijn ?: emptyList(), state.trips.getOrNull(if (state.chosen == 0) 1 else 0)?.lijn ?: emptyList())
        if (trip != null && !state.navigating) {
            follow = false
            navMap.fitLine(trip.lijn)
        }
    }
    LaunchedEffect(state.destination) { navMap.setDestination(state.destination?.lat, state.destination?.lon) }
    LaunchedEffect(fix, follow, state.navigating) {
        navMap.setPosition(fix?.lat, fix?.lon)
        if (fix == null) return@LaunchedEffect
        if (state.navigating && follow) {
            navMap.moveTo(fix.lat, fix.lon, 17.0, (fix.bearing ?: 0f).toDouble(), 50.0)
        } else if (follow && (!placed || state.trip == null)) {
            navMap.moveTo(fix.lat, fix.lon, if (placed) navMap.map?.cameraPosition?.zoom ?: 14.0 else 14.0)
        }
        placed = true
    }
    // Zonder plek: het gebied van de kaart
    LaunchedEffect(region?.id, info) {
        if (fix != null || placed) return@LaunchedEffect
        (region?.bbox ?: info?.bounds)?.let { navMap.fit(it, 20) }
    }

    // --- zoeken ---
    var query by remember { mutableStateOf("") }
    var results by remember { mutableStateOf<List<Place>?>(null) }
    var searching by remember { mutableStateOf(false) }
    var searchError by remember { mutableStateOf<String?>(null) }
    var focused by remember { mutableStateOf(false) }
    fun pick(p: Place) {
        focus.clearFocus()
        results = null
        query = p.name
        follow = false
        NavEngine.plan(context, p, NavStore.profiel(context))
    }
    fun doSearch() {
        val q = query.trim()
        if (q.length < 2) return
        searching = true
        searchError = null
        scope.launch {
            try {
                results = Nav.search(app, q, NavEngine.state.value.fix)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                searchError = when (val code = Nav.errorCode(e)) {
                    "off" -> context.getString(R.string.nav_plugin_off)
                    "offline" -> context.getString(R.string.nav_search_offline)
                    else -> code
                }
            } finally {
                searching = false
            }
        }
    }

    Box(Modifier.fillMaxSize()) {
        AndroidView(factory = { navMap.view }, modifier = Modifier.fillMaxSize())

        Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (state.navigating) {
                Instruction(state)
            } else {
                Surface(shape = MaterialTheme.shapes.large, tonalElevation = 3.dp, shadowElevation = 3.dp) {
                    Column {
                        OutlinedTextField(
                            value = query,
                            onValueChange = {
                                query = it
                                if (it.isBlank()) results = null
                            },
                            modifier = Modifier.fillMaxWidth().onFocusChanged { focused = it.isFocused },
                            singleLine = true,
                            placeholder = { Text(stringResource(R.string.nav_search)) },
                            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
                            trailingIcon = {
                                if (searching) {
                                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                                } else if (query.isNotEmpty()) {
                                    IconButton(onClick = {
                                        query = ""
                                        results = null
                                    }) { Icon(Icons.Filled.Close, contentDescription = null) }
                                }
                            },
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                            keyboardActions = KeyboardActions(onSearch = { doSearch() }),
                        )
                        val list = results
                        val recent = if (focused && query.isBlank()) NavStore.recent(context) else emptyList()
                        when {
                            searchError != null -> Text(searchError!!, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.error)
                            list != null && list.isEmpty() -> Text(stringResource(R.string.nav_search_none), Modifier.padding(12.dp))
                            list != null -> PlaceList(list, Icons.Filled.Place, ::pick)
                            recent.isNotEmpty() -> PlaceList(recent, Icons.Filled.History, ::pick)
                        }
                    }
                }
            }
            MapStatus(styleLoaded, infoError, local.isEmpty() && (info?.regions?.isEmpty() ?: true), open)
            if (!hasPermission) {
                Card(Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(stringResource(R.string.nav_permission), Modifier.weight(1f))
                        TextButton(onClick = {
                            askPermission.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
                        }) { Text(stringResource(R.string.nav_allow)) }
                    }
                }
            }
        }

        Column(
            Modifier.align(Alignment.CenterEnd).padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            SmallFloatingActionButton(onClick = {
                follow = true
                fix?.let { navMap.moveTo(it.lat, it.lon, if (state.navigating) 17.0 else 15.0) }
            }) { Icon(Icons.Filled.MyLocation, contentDescription = stringResource(R.string.nav_my_location)) }
            if (!state.navigating) {
                SmallFloatingActionButton(onClick = { open("navigatie/kaarten") }) {
                    Icon(Icons.Filled.Map, contentDescription = stringResource(R.string.nav_maps))
                }
            }
        }

        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(12.dp)) {
            if (state.navigating) {
                Driving(state, onStop = { NavEngine.stop(context) })
            } else if (state.trip != null || state.busy || state.error != null) {
                RoutePanel(
                    state,
                    onProfile = { p ->
                        NavStore.setProfiel(context, p)
                        state.destination?.let { NavEngine.plan(context, it, p) }
                    },
                    onChoose = { NavEngine.choose(it) },
                    onStart = {
                        follow = true
                        // Zonder toestemming voor de plek: eerst vragen (navigeren start dan niet)
                        if (!NavEngine.start(context)) {
                            askPermission.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
                        }
                    },
                    onClear = {
                        query = ""
                        NavEngine.clear(context)
                    },
                )
            }
        }
    }
}

@Composable
private fun PlaceList(places: List<Place>, icon: androidx.compose.ui.graphics.vector.ImageVector, pick: (Place) -> Unit) {
    LazyColumn(Modifier.heightIn(max = 320.dp)) {
        items(places) { p ->
            Row(
                Modifier.fillMaxWidth().clickable { pick(p) }.padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(icon, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(p.name, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (p.label.isNotEmpty() && p.label != p.name) {
                        Text(p.label, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
            HorizontalDivider()
        }
    }
}

@Composable
private fun MapStatus(styleLoaded: String?, infoError: String?, nothing: Boolean, open: (String) -> Unit) {
    val text = when {
        infoError == "off" && styleLoaded.isNullOrEmpty() -> stringResource(R.string.nav_plugin_off)
        styleLoaded == null && nothing && infoError == null -> stringResource(R.string.nav_no_map)
        styleLoaded == null && infoError == "net" -> stringResource(R.string.nav_maps_offline)
        else -> null
    }
    if (text != null) {
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp)) {
                Text(text)
                TextButton(onClick = { open("navigatie/kaarten") }) { Text(stringResource(R.string.nav_maps)) }
            }
        }
    } else if (styleLoaded != null) {
        AssistChip(
            onClick = { open("navigatie/kaarten") },
            label = {
                Text(
                    if (styleLoaded.isNotEmpty()) stringResource(R.string.nav_offline_map, styleLoaded)
                    else stringResource(R.string.nav_online_map),
                )
            },
        )
    }
}

@Composable
fun navErrorText(code: String): String = when (code) {
    "no_position" -> stringResource(R.string.nav_no_position)
    "no_permission" -> stringResource(R.string.nav_permission)
    "navigatie_geen_route" -> stringResource(R.string.nav_no_route)
    "offline" -> stringResource(R.string.nav_offline_route)
    "off" -> stringResource(R.string.nav_plugin_off)
    else -> code
}

@Composable
private fun RoutePanel(
    state: NavState,
    onProfile: (String) -> Unit,
    onChoose: (Int) -> Unit,
    onStart: () -> Unit,
    onClear: () -> Unit,
) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            state.destination?.let {
                Text(it.name, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PROFIELEN.forEach { (id, label) ->
                    FilterChip(selected = state.profiel == id, onClick = { onProfile(id) }, label = { Text(stringResource(label)) })
                }
            }
            if (state.busy) CircularProgressIndicator(Modifier.size(24.dp))
            state.error?.let { Text(navErrorText(it), color = MaterialTheme.colorScheme.error) }
            val trip = state.trip
            if (trip != null) {
                Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text(NavLogic.duration(trip.s + trip.vertraging_s), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Text(NavLogic.distance(trip.km * 1000), style = MaterialTheme.typography.titleMedium)
                }
                if (trip.vertraging_s >= 60) {
                    Text(stringResource(R.string.nav_delay, NavLogic.duration(trip.vertraging_s)), color = MaterialTheme.colorScheme.error)
                }
                if (trip.verkeer.isNotEmpty()) Text(stringResource(R.string.nav_traffic, trip.verkeer.size))
                if (state.trips.size > 1) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        state.trips.forEachIndexed { i, t ->
                            FilterChip(
                                selected = i == state.chosen,
                                onClick = { onChoose(i) },
                                label = { Text("${stringResource(R.string.nav_route_n, i + 1)} · ${NavLogic.duration(t.s + t.vertraging_s)}") },
                            )
                        }
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = onStart, enabled = trip != null && !state.busy) { Text(stringResource(R.string.nav_start)) }
                TextButton(onClick = onClear) { Text(stringResource(R.string.nav_clear)) }
            }
        }
    }
}

@Composable
private fun Instruction(state: NavState) {
    val next = state.next
    val step = next?.step
    Surface(
        Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.primary,
        shadowElevation = 4.dp,
    ) {
        Column(Modifier.padding(16.dp)) {
            when {
                state.arrived -> Text(stringResource(R.string.nav_arrived), style = MaterialTheme.typography.headlineSmall)
                next != null && step != null -> Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(
                        androidx.compose.ui.res.painterResource(org.platform.app.auto.turnRes(Turn.of(step.type))),
                        contentDescription = null,
                        modifier = Modifier.size(48.dp),
                    )
                    Spacer(Modifier.width(12.dp))
                    Column {
                        Text(NavLogic.distance(next.meters), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                        Text(step.tekst, style = MaterialTheme.typography.titleMedium)
                    }
                }
                else -> state.trip?.stappen?.firstOrNull()?.let { Text(it.tekst, style = MaterialTheme.typography.titleMedium) }
            }
            state.error?.let { Text(navErrorText(it), style = MaterialTheme.typography.bodySmall) }
        }
    }
}

@Composable
private fun Driving(state: NavState, onStop: () -> Unit) {
    val context = LocalContext.current
    var speak by remember { mutableStateOf(NavStore.speak(context)) }
    val eta = LocalTime.now().plusSeconds(state.remainingS.toLong()).format(DateTimeFormatter.ofPattern("HH:mm"))
    Card(Modifier.fillMaxWidth()) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(NavLogic.duration(state.remainingS), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                Text("${NavLogic.distance(state.remainingM)} · ${stringResource(R.string.nav_arrive_at, eta)}")
            }
            IconButton(onClick = {
                speak = !speak
                NavStore.setSpeak(context, speak)
            }) {
                Icon(if (speak) Icons.Filled.VolumeUp else Icons.Filled.VolumeOff, contentDescription = stringResource(R.string.nav_speak))
            }
            Button(onClick = onStop) { Text(stringResource(R.string.nav_stop)) }
        }
    }
}
