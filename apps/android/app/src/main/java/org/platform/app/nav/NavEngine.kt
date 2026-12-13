package org.platform.app.nav

import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.os.Looper
import android.speech.tts.TextToSpeech
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.Locale

/** Je plek zoals de GPS ze gaf. */
data class NavFix(val lat: Double, val lon: Double, val bearing: Float?, val speed: Float?, val accuracy: Float?)

/** Alles wat de schermen (telefoon en auto) tonen. */
data class NavState(
    val fix: NavFix? = null,
    val destination: Place? = null,
    val profiel: String = "auto",
    val trips: List<Trip> = emptyList(),
    val chosen: Int = 0,
    val navigating: Boolean = false,
    /** Waar je bent op de gekozen route (punt van de lijn). */
    val index: Int = 0,
    val next: NavLogic.Next? = null,
    val remainingM: Double = 0.0,
    val remainingS: Double = 0.0,
    val busy: Boolean = false,
    /** Een foutcode of -tekst (geen route, geen netwerk); null = in orde. */
    val error: String? = null,
    val arrived: Boolean = false,
) {
    val trip: Trip? get() = trips.getOrNull(chosen)
}

/**
 * Navigatie zelf, één keer voor de hele app: de telefoon (NavScreen) en de auto (fase 3) kijken
 * naar dezelfde toestand. De plek met de LocationManager (geen Google-diensten), de route via het
 * platform (`planner`), de stappen uitgesproken met de tekst-naar-spraak van Android (nl-BE).
 * Zonder netwerk rijd je verder op de route die er al was; afwijken rekent dan niet opnieuw.
 */
object NavEngine {
    private val _state = MutableStateFlow(NavState())
    val state: StateFlow<NavState> = _state

    /** De route vragen aan het platform (gezet door Nav.init). */
    var planner: (suspend (RouteRequest) -> RouteResponse)? = null
    /** Navigeren begint of stopt: de dienst op de voorgrond (Nav.kt) aan of uit. */
    var onNavigating: ((Context, Boolean) -> Unit)? = null

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var app: Context? = null
    private var users = 0
    private var manager: LocationManager? = null
    private var offCount = 0
    private var spoken = -1
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var lastGps = 0L

    private val listener = object : LocationListener {
        override fun onLocationChanged(location: Location) = onLocation(location)
        override fun onProviderEnabled(provider: String) {}
        override fun onProviderDisabled(provider: String) {}
        @Deprecated("Deprecated in Java")
        override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
    }

    fun hasPermission(context: Context): Boolean =
        context.checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
            context.checkSelfPermission(android.Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    /** Een scherm wil je plek (tel mee; de GPS gaat uit als niemand meer kijkt en je niet navigeert). */
    fun startLocation(context: Context) {
        users++
        ensureLocation(context)
    }

    @SuppressLint("MissingPermission")
    fun ensureLocation(context: Context) {
        app = context.applicationContext
        if (manager != null || !hasPermission(context)) return
        val lm = context.applicationContext.getSystemService(Context.LOCATION_SERVICE) as LocationManager
        manager = lm
        for (p in listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)) {
            runCatching {
                if (lm.isProviderEnabled(p)) {
                    lm.requestLocationUpdates(p, if (p == LocationManager.GPS_PROVIDER) 1000L else 5000L, 0f, listener, Looper.getMainLooper())
                    lm.getLastKnownLocation(p)?.let { if (_state.value.fix == null) onLocation(it) }
                }
            }
        }
    }

    fun stopLocation() {
        users = (users - 1).coerceAtLeast(0)
        if (users == 0 && !_state.value.navigating) release()
    }

    private fun release() {
        runCatching { manager?.removeUpdates(listener) }
        manager = null
    }

    private fun onLocation(l: Location) {
        val now = System.currentTimeMillis()
        // Een netwerkplek niet over een verse GPS-plek heen
        if (l.provider == LocationManager.GPS_PROVIDER) lastGps = now
        else if (now - lastGps < 10_000) return
        val fix = NavFix(
            l.latitude,
            l.longitude,
            if (l.hasBearing()) l.bearing else null,
            if (l.hasSpeed()) l.speed else null,
            if (l.hasAccuracy()) l.accuracy else null,
        )
        _state.update { it.copy(fix = fix) }
        if (_state.value.navigating) follow(fix)
    }

    /** Een route plannen van je plek (of `from`) naar de bestemming. */
    fun plan(context: Context, destination: Place, profiel: String, from: Pair<Double, Double>? = null) {
        app = context.applicationContext
        val start = from ?: _state.value.fix?.let { it.lat to it.lon }
        // Een nieuwe bestemming: de oude routes weg (tijdens het navigeren blijft de route tot er een nieuwe is)
        val keep = _state.value.navigating
        if (start == null) {
            _state.update { it.copy(destination = destination, profiel = profiel, error = "no_position", trips = if (keep) it.trips else emptyList()) }
            return
        }
        NavStore.addRecent(context, destination)
        val p = planner ?: return
        _state.update {
            it.copy(destination = destination, profiel = profiel, busy = true, error = null, arrived = false, trips = if (keep) it.trips else emptyList(), chosen = if (keep) it.chosen else 0)
        }
        scope.launch {
            try {
                val res = p(
                    RouteRequest(
                        listOf(RoutePoint(start.first, start.second), RoutePoint(destination.lat, destination.lon)),
                        profiel,
                        alternatieven = if (_state.value.navigating) 0 else 1,
                    ),
                )
                if (res.routes.isEmpty()) throw IllegalStateException("navigatie_geen_route")
                spoken = -1
                offCount = 0
                _state.update { it.copy(trips = res.routes, chosen = 0, index = 0, busy = false) }
                NavStore.saveRoute(context, SavedRoute(destination, profiel, res.routes[0], System.currentTimeMillis()))
                _state.value.fix?.let { if (_state.value.navigating) follow(it) }
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, error = e.message ?: e.toString()) }
            }
        }
    }

    /** De bewaarde route terug (na een herstart, zonder netwerk). */
    fun restore(context: Context) {
        if (_state.value.trips.isNotEmpty()) return
        val r = NavStore.lastRoute(context) ?: return
        _state.update { it.copy(destination = r.destination, profiel = r.profiel, trips = listOf(r.trip), chosen = 0) }
    }

    fun choose(i: Int) {
        val s = _state.value
        if (i !in s.trips.indices) return
        _state.update { it.copy(chosen = i) }
        app?.let { ctx -> s.destination?.let { NavStore.saveRoute(ctx, SavedRoute(it, s.profiel, s.trips[i], System.currentTimeMillis())) } }
    }

    fun start(context: Context) {
        val trip = _state.value.trip ?: return
        app = context.applicationContext
        spoken = -1
        offCount = 0
        // Alleen de gekozen route blijft over
        _state.update { it.copy(navigating = true, trips = listOfNotNull(it.trip), chosen = 0, arrived = false, error = null) }
        ensureLocation(context)
        onNavigating?.invoke(context.applicationContext, true)
        trip.stappen.firstOrNull()?.let { say(context, it.spraak.ifEmpty { it.tekst }) }
        _state.value.fix?.let { follow(it) }
    }

    fun stop(context: Context) {
        _state.update { it.copy(navigating = false, next = null, arrived = false) }
        tts?.stop()
        onNavigating?.invoke(context.applicationContext, false)
        if (users == 0) release()
    }

    /** Route en bestemming weg. */
    fun clear(context: Context) {
        if (_state.value.navigating) stop(context)
        _state.update { NavState(fix = it.fix, profiel = it.profiel) }
        NavStore.saveRoute(context, null)
    }

    private fun follow(fix: NavFix) {
        val s = _state.value
        val trip = s.trip ?: return
        if (trip.lijn.size < 2) return
        val (i, d) = NavLogic.nearestIndex(trip.lijn, fix.lon, fix.lat, s.index)
        val next = NavLogic.nextStep(trip, i)
        val (m, sec) = NavLogic.remaining(trip, i)
        val arrived = next.step == null && m < 30 || (i >= trip.lijn.size - 2 && d < 40)
        _state.update { it.copy(index = i, next = next, remainingM = m, remainingS = sec, arrived = it.arrived || arrived) }
        val ctx = app ?: return
        if (arrived && !s.arrived) {
            trip.stappen.lastOrNull()?.let { say(ctx, it.spraak.ifEmpty { it.tekst }) }
            return
        }
        // Afgeweken: na een paar plekken na elkaar opnieuw rekenen (als er netwerk is)
        if (d > NavLogic.OFF_ROUTE_M && (fix.accuracy ?: 0f) < NavLogic.OFF_ROUTE_M) {
            offCount++
            if (offCount >= NavLogic.OFF_ROUTE_FIXES && !s.busy) {
                offCount = 0
                s.destination?.let { plan(ctx, it, s.profiel, fix.lat to fix.lon) }
            }
        } else {
            offCount = 0
        }
        val step = next.step
        if (step != null && next.index != spoken && next.meters < NavLogic.speakWithin(s.profiel)) {
            spoken = next.index
            say(ctx, step.spraak.ifEmpty { step.tekst })
        }
    }

    /** Uitspreken (als het aan staat in de app). */
    fun say(context: Context, text: String) {
        if (text.isBlank() || !NavStore.speak(context)) return
        val t = tts
        if (t == null) {
            tts = TextToSpeech(context.applicationContext) { status ->
                ttsReady = status == TextToSpeech.SUCCESS
                if (ttsReady) {
                    tts?.language = Locale.forLanguageTag("nl-BE")
                    tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "nav")
                }
            }
            return
        }
        if (ttsReady) t.speak(text, TextToSpeech.QUEUE_FLUSH, null, "nav")
    }
}
