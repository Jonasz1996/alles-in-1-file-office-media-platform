package org.platform.app.find

import android.content.Context
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.platform.app.BuildConfig
import org.platform.app.PlatformApp
import org.platform.app.R
import java.io.IOException
import java.time.Instant

/**
 * Toestel zoeken (0.4.0, plugin toestel-zoeken van het platform): dit toestel meldt zijn plek, en
 * voert de opdrachten van de pagina Toestel zoeken uit (laten rinkelen, stoppen, nu zoeken).
 *
 * - Om de 15, 30 of 60 minuten een melding (FindWorker, WorkManager).
 * - Direct bereikbaar (FindService): een open verbinding, zodat laten rinkelen binnen een paar
 *   seconden werkt. Zonder komt een opdracht pas bij de volgende melding binnen.
 * - Eigen sleutel (Session.findToken): blijft werken als de login van de app verloopt.
 */
object Find {
    /** Om de zoveel tijd opnieuw kijken of er een stop klaarstaat, zolang het rinkelt (zonder direct). */
    const val POLL_MS = 10_000L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val reporting = Mutex()
    private val version = MutableStateFlow(0L)

    /** Verandert na elke melding, fout of aan/uit: het scherm leest de instellingen dan opnieuw. */
    val updates: StateFlow<Long> get() = version

    fun changed() = version.update { it + 1 }

    private fun app(context: Context) = context.applicationContext as PlatformApp

    /** Staat Toestel zoeken aan op dit toestel (en is het aangemeld)? */
    fun isOn(context: Context): Boolean = FindPrefs(context).enabled && app(context).session.findToken != null

    /** Aanzetten: aanmelden met de login van de app (ApiException 404: de plugin staat uit). */
    suspend fun enable(app: PlatformApp) {
        val reg = FindApi.register(
            app,
            FindRegisterIn(
                install_id = app.session.deviceId,
                name = DeviceState.name(app).take(200),
                model = DeviceState.model().take(200),
                os = DeviceState.os().take(100),
                app_version = BuildConfig.VERSION_NAME,
            ),
        )
        app.session.findToken = reg.token
        app.session.findDevice = reg.device.id
        val prefs = FindPrefs(app)
        prefs.enabled = true
        prefs.lastError = null
        prefs.lastProblem = null
        prefs.lastFixTime = 0
        resume(app)
        FindWorker.now(app, "app")
        changed()
    }

    /** Uitzetten in de app (ook bij uitloggen): het platform vergeet de sleutel. */
    suspend fun disable(app: PlatformApp, tellServer: Boolean = true) {
        if (tellServer && app.session.findToken != null) {
            try {
                FindApi.off(app)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // Geen netwerk of al weg: de sleutel verdwijnt toch van dit toestel
            }
        }
        stopLocal(app)
        FindPrefs(app).lastError = null
        changed()
    }

    /** Het platform kent dit toestel niet meer (verwijderd op de pagina, of de plugin is weg). */
    fun lost(context: Context) {
        val app = app(context)
        stopLocal(app)
        FindPrefs(app).lastError = app.getString(R.string.find_removed)
        changed()
    }

    private fun stopLocal(app: PlatformApp) {
        FindPrefs(app).enabled = false
        app.session.findToken = null
        app.session.findDevice = null
        FindWorker.cancel(app)
        FindService.stop(app)
        scope.launch(Dispatchers.Main) { Ringer.stop(app, "off") }
    }

    /**
     * De melding en de dienst volgens de instellingen (bij de start van de app, na een herstart
     * van het toestel, na een update, na een wijziging op het scherm).
     */
    fun resume(context: Context) {
        val app = app(context)
        val prefs = FindPrefs(app)
        if (!prefs.enabled || app.session.findToken == null) {
            FindWorker.cancel(app)
            FindService.stop(app)
            return
        }
        FindWorker.schedule(app, prefs.intervalMin)
        if (prefs.direct) FindService.start(app) else FindService.stop(app)
    }

    /**
     * De plek en de stand van het toestel nu melden. Dezelfde plek (zelfde tijd) gaat niet twee keer.
     * Geeft de opdrachten die op het platform klaarstonden (die staan daarna op "verstuurd": voer ze
     * uit met handle).
     */
    suspend fun reportNow(app: PlatformApp, reason: String): List<FindCommand> = reporting.withLock {
        val prefs = FindPrefs(app)
        val located = Locator.locate(app)
        val fix = located.fix?.takeIf { it.time > prefs.lastFixTime }
        val (battery, charging) = DeviceState.battery(app)
        val report = FindReport(
            lat = fix?.lat,
            lon = fix?.lon,
            accuracy = fix?.accuracy?.takeIf { it in 0f..1_000_000f },
            altitude = fix?.altitude?.takeIf { it in -100_000.0..100_000.0 },
            speed = fix?.speed?.takeIf { it in 0f..10_000f },
            bearing = fix?.bearing?.takeIf { it in 0f..360f },
            provider = fix?.provider.orEmpty().take(40),
            at = fix?.let { Instant.ofEpochMilli(it.time).toString() },
            battery = battery,
            charging = charging,
            network = DeviceState.network(app),
            interval_min = prefs.intervalMin,
            direct = prefs.direct,
            app_version = BuildConfig.VERSION_NAME,
            reason = reason,
            problem = located.problem,
        )
        val commands = FindApi.report(app, report)
        if (fix != null) prefs.lastFixTime = fix.time
        prefs.lastReport = System.currentTimeMillis()
        prefs.lastProblem = located.problem.ifEmpty { null }
        prefs.lastError = null
        changed()
        commands
    }

    /**
     * Opdrachten uitvoeren. Met poll (zonder open verbinding): zolang het rinkelt om de POLL_MS
     * kijken of er een stop klaarstaat. DeviceGone gaat naar de aanroeper (die zet het uit).
     */
    suspend fun handle(app: PlatformApp, commands: List<FindCommand>, poll: Boolean) {
        val queue = ArrayDeque(commands)
        while (true) {
            while (queue.isNotEmpty()) queue.addAll(run(app, queue.removeFirst()))
            if (!poll || !Ringer.ringing) return
            delay(POLL_MS)
            queue.addAll(FindApi.commands(app))
        }
    }

    /** Eén opdracht; geeft de opdrachten die intussen klaarstonden (een melding geeft die mee). */
    private suspend fun run(app: PlatformApp, c: FindCommand): List<FindCommand> {
        when (c.kind) {
            "locate" -> {
                val more = try {
                    reportNow(app, "locate")
                } catch (e: CancellationException) {
                    throw e
                } catch (e: DeviceGone) {
                    throw e
                } catch (e: Exception) {
                    ack(app, c.id, "failed", e.message ?: e.toString())
                    return emptyList()
                }
                ack(app, c.id, "done")
                return more
            }
            "stop" -> {
                withContext(Dispatchers.Main) { Ringer.stop(app, "remote") }
                ack(app, c.id, "done")
            }
            "ring" -> ring(app, c)
            else -> ack(app, c.id, "failed", "?")
        }
        return emptyList()
    }

    private suspend fun ring(app: PlatformApp, c: FindCommand) {
        val end = withContext(Dispatchers.Main) { Ringer.start(app, c.message) }
        if (end.isCompleted && end.await() == "error") {
            ack(app, c.id, "failed", app.getString(R.string.find_ring_failed))
            return
        }
        ack(app, c.id, "busy")
        scope.launch {
            val why = end.await()
            try {
                FindApi.ack(app, c.id, "done", ended(app, why))
            } catch (e: Exception) {
                // De opdracht verloopt op het platform vanzelf
            }
        }
    }

    /** Melden hoe het met een opdracht ging; een netwerkfout laat de opdracht verlopen. */
    private suspend fun ack(app: PlatformApp, id: String, status: String, detail: String = "") {
        try {
            FindApi.ack(app, id, status, detail)
        } catch (e: IOException) {
            // Geen netwerk: de opdracht verloopt op het platform vanzelf
        }
    }

    private fun ended(app: PlatformApp, why: String): String = app.getString(
        when (why) {
            "device" -> R.string.find_done_device
            "remote" -> R.string.find_done_remote
            "timeout" -> R.string.find_done_timeout
            "replaced" -> R.string.find_done_replaced
            else -> R.string.find_done_off
        },
    )
}
