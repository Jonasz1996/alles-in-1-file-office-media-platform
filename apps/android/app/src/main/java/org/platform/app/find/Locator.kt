package org.platform.app.find

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.Executor
import java.util.function.Consumer

/** Een plek zoals een provider ze gaf (tijd in ms sinds 1970, UTC). */
data class Fix(
    val lat: Double,
    val lon: Double,
    val accuracy: Float?,
    val altitude: Double?,
    val speed: Float?,
    val bearing: Float?,
    val provider: String,
    val time: Long,
)

/** De plek (of null) en wat er misliep: no_permission, no_background, location_off of no_fix. */
data class Located(val fix: Fix?, val problem: String)

/**
 * De plek van dit toestel met de LocationManager van Android zelf (geen Google-diensten nodig):
 * tegelijk aan elke provider die aan staat (fused vanaf Android 12, gps, netwerk) één plek vragen,
 * tot er een nauwkeurige is of de tijd om is; anders de laatst bekende plek.
 */
object Locator {
    /** Nauwkeurig genoeg om niet langer te wachten (meter). */
    const val GOOD_M = 50f
    const val TIMEOUT_MS = 30_000L
    private const val LAST_MAX_AGE_MS = 7L * 24 * 3600 * 1000

    fun hasPermission(context: Context): Boolean =
        granted(context, Manifest.permission.ACCESS_FINE_LOCATION) ||
            granted(context, Manifest.permission.ACCESS_COARSE_LOCATION)

    /** Mag de app de plek ook gebruiken als ze niet open is (Android 10+: "Altijd toestaan")? */
    fun hasBackground(context: Context): Boolean =
        Build.VERSION.SDK_INT < 29 || granted(context, Manifest.permission.ACCESS_BACKGROUND_LOCATION)

    private fun granted(context: Context, permission: String): Boolean =
        context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    /**
     * De beste plek uit wat de providers gaven: van de verse (hooguit 2 minuten ouder dan de
     * nieuwste) de nauwkeurigste. Puur, getest in PureTest.
     */
    fun best(fixes: List<Fix>): Fix? {
        if (fixes.isEmpty()) return null
        val newest = fixes.maxOf { it.time }
        return fixes.filter { newest - it.time <= 120_000 }.minByOrNull { it.accuracy ?: Float.MAX_VALUE }
    }

    fun fixOf(l: Location): Fix = Fix(
        lat = l.latitude,
        lon = l.longitude,
        accuracy = if (l.hasAccuracy()) l.accuracy else null,
        altitude = if (l.hasAltitude()) l.altitude else null,
        speed = if (l.hasSpeed()) l.speed else null,
        bearing = if (l.hasBearing()) l.bearing else null,
        provider = l.provider.orEmpty(),
        time = l.time,
    )

    suspend fun locate(context: Context, timeoutMs: Long = TIMEOUT_MS): Located {
        if (!hasPermission(context)) return Located(null, "no_permission")
        val lm = context.getSystemService(LocationManager::class.java) ?: return Located(null, "location_off")
        val providers = providers(lm)
        val on = if (Build.VERSION.SDK_INT >= 28) lm.isLocationEnabled else providers.isNotEmpty()
        val fixes = if (on && providers.isNotEmpty()) {
            try {
                current(lm, providers, timeoutMs)
            } catch (e: SecurityException) {
                emptyList()
            }
        } else {
            emptyList()
        }
        val background = hasBackground(context)
        best(fixes)?.let { return Located(it, if (background) "" else "no_background") }
        val problem = when {
            !on -> "location_off"
            !background -> "no_background"
            else -> "no_fix"
        }
        return Located(lastKnown(lm), problem)
    }

    private fun providers(lm: LocationManager): List<String> {
        val enabled = lm.getProviders(true)
        val out = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= 31 && LocationManager.FUSED_PROVIDER in enabled) out += LocationManager.FUSED_PROVIDER
        if (LocationManager.GPS_PROVIDER in enabled) out += LocationManager.GPS_PROVIDER
        if (LocationManager.NETWORK_PROVIDER in enabled) out += LocationManager.NETWORK_PROVIDER
        return out
    }

    private suspend fun current(lm: LocationManager, providers: List<String>, timeoutMs: Long): List<Fix> {
        val results = Channel<Fix?>(providers.size)
        val handler = Handler(Looper.getMainLooper())
        val stops = providers.map { p -> request(lm, p, handler) { results.trySend(it?.let(::fixOf)) } }
        val out = mutableListOf<Fix>()
        try {
            withTimeoutOrNull(timeoutMs) {
                for (i in providers.indices) {
                    val fix = results.receive() ?: continue
                    out += fix
                    if ((fix.accuracy ?: Float.MAX_VALUE) <= GOOD_M) break
                }
            }
        } finally {
            stops.forEach { runCatching { it() } }
        }
        return out
    }

    /** Eén plek van deze provider vragen; geeft een functie die het vragen stopt. */
    @SuppressLint("MissingPermission")
    private fun request(lm: LocationManager, provider: String, handler: Handler, done: (Location?) -> Unit): () -> Unit {
        if (Build.VERSION.SDK_INT >= 30) {
            val signal = CancellationSignal()
            lm.getCurrentLocation(provider, signal, Executor { handler.post(it) }, Consumer<Location?> { done(it) })
            return { signal.cancel() }
        }
        val listener = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                lm.removeUpdates(this)
                done(location)
            }

            override fun onProviderDisabled(provider: String) {
                lm.removeUpdates(this)
                done(null)
            }

            override fun onProviderEnabled(provider: String) {}

            @Deprecated("Alleen voor Android 9 en ouder")
            override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
        }
        @Suppress("DEPRECATION")
        lm.requestSingleUpdate(provider, listener, Looper.getMainLooper())
        return { lm.removeUpdates(listener) }
    }

    /** De nieuwste plek die Android nog weet (hooguit een week oud), met haar eigen tijd. */
    @SuppressLint("MissingPermission")
    private fun lastKnown(lm: LocationManager): Fix? {
        val now = System.currentTimeMillis()
        return lm.allProviders
            .mapNotNull { p -> runCatching { lm.getLastKnownLocation(p) }.getOrNull()?.let(::fixOf) }
            .filter { now - it.time <= LAST_MAX_AGE_MS }
            .maxByOrNull { it.time }
    }
}
