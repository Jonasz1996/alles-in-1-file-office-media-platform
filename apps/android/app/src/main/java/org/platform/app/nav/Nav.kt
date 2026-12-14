package org.platform.app.nav

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.platform.app.MainActivity
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.ApiException
import java.io.File
import java.io.FileOutputStream
import java.io.IOException

/**
 * Navigatie (0.6.0) aan de rest van de app koppelen: de route via het platform, de dienst op de
 * voorgrond tijdens het navigeren (je plek ook met het scherm uit of in de auto), en kaarten
 * downloaden voor offline (NavDownloadWorker).
 */
object Nav {
    const val PATH = "/api/v1/navigatie"

    fun init(app: PlatformApp) {
        // Fouten als code voor het scherm (navErrorText, carErrorText)
        NavEngine.planner = { req ->
            try {
                app.api.send("POST", "$PATH/route", RouteRequest.serializer(), req, RouteResponse.serializer())!!
            } catch (e: IOException) {
                throw IllegalStateException(errorCode(e))
            }
        }
        NavEngine.onNavigating = { context, on ->
            val intent = Intent(context, NavService::class.java)
            // startService, geen startForegroundService: kan de dienst niet op de voorgrond (geen
            // toestemming voor de plek), dan stopt ze gewoon. Na startForegroundService zonder
            // startForeground laat Android de hele app crashen.
            runCatching {
                if (on) context.startService(intent) else context.stopService(intent)
            }
        }
    }

    /**
     * Een fout van het platform als code voor het scherm: "off" (plugin uit: de routes bestaan
     * niet), "offline" (geen verbinding), "navigatie_geen_route", of de melding van het platform.
     */
    fun errorCode(e: Throwable): String = when {
        e is ApiException && e.status == 404 -> "off"
        e is ApiException && e.code == "navigatie_geen_route" -> "navigatie_geen_route"
        e is ApiException -> e.message?.takeIf { it.isNotBlank() } ?: "HTTP ${e.status}"
        e is IOException -> "offline"
        else -> e.message?.takeIf { it.isNotBlank() } ?: e.toString()
    }

    /** Wat het platform heeft; null + fout: "off" (plugin uit) of "net" (geen verbinding). */
    suspend fun info(app: PlatformApp): Pair<NavInfo?, String?> = try {
        app.api.get("$PATH/info", NavInfo.serializer()) to null
    } catch (e: ApiException) {
        null to if (e.status == 404) "off" else "net"
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        null to "net"
    }

    /** De stijl van de kaart, en van welke kaart op het toestel (null = de kaart van het platform). */
    data class MapStyle(val json: String, val region: LocalRegion?)

    /**
     * De stijl voor de kaart: offline als er een kaart op het toestel is die je plek bevat
     * (NavLogic.regionFor), anders die van het platform; lukt dat niet (geen netwerk), dan
     * `fallback` van het toestel (NavLogic.largest). null: geen kaart.
     */
    suspend fun style(
        app: PlatformApp,
        context: Context,
        region: LocalRegion?,
        online: Boolean,
        flavor: String,
        fallback: LocalRegion? = null,
    ): MapStyle? = withContext(Dispatchers.IO) {
        val file = NavStore.styleFile(context, flavor)
        // Een kapot stijlbestand mag het scherm niet laten crashen: dan gewoon geen offline kaart
        fun offline(r: LocalRegion): MapStyle? = if (!file.isFile) null else runCatching {
            MapStyle(
                NavLogic.offlineStyle(
                    file.readText(),
                    NavStore.mapFile(context, r.id).absolutePath,
                    NavStore.fontsDir(context).absolutePath,
                    NavStore.spritesDir(context).absolutePath,
                    flavor,
                ),
                r,
            )
        }.getOrNull()
        region?.let { offline(it) }?.let { return@withContext it }
        val server = app.session.server
        if (online && server != null) {
            runCatching {
                val text = app.api.call("GET", "$PATH/stijl/$flavor.json").use { it.body!!.string() }
                MapStyle(NavLogic.onlineStyle(text, server), null)
            }.getOrNull()?.let { return@withContext it }
        }
        fallback?.takeIf { it.id != region?.id }?.let { offline(it) }
    }

    /** Zoeken op het platform (Nominatim), dicht bij je plek. */
    suspend fun search(app: PlatformApp, q: String, near: NavFix?): List<Place> {
        val at = near?.let { "&lat=${"%.4f".format(java.util.Locale.ROOT, it.lat)}&lon=${"%.4f".format(java.util.Locale.ROOT, it.lon)}" }.orEmpty()
        return app.api.get(
            "$PATH/zoek?q=${org.platform.app.api.Api.q(q)}$at",
            kotlinx.serialization.builtins.ListSerializer(Place.serializer()),
        )
    }

    // --- kaarten downloaden ---

    private fun work(id: String) = "navigatie-kaart-$id"

    fun download(context: Context, region: NavRegion, offline: NavOffline) {
        val request = OneTimeWorkRequestBuilder<NavDownloadWorker>()
            .setInputData(
                workDataOf(
                    "region" to NavStore.json.encodeToString(NavRegion.serializer(), region),
                    "offline" to NavStore.json.encodeToString(NavOffline.serializer(), offline),
                ),
            )
            .setConstraints(
                Constraints.Builder()
                    .setRequiredNetworkType(if (NavStore.wifiOnly(context)) NetworkType.UNMETERED else NetworkType.CONNECTED)
                    .setRequiresStorageNotLow(true)
                    .build(),
            )
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(work(region.id), ExistingWorkPolicy.KEEP, request)
    }

    fun cancel(context: Context, id: String) {
        WorkManager.getInstance(context).cancelUniqueWork(work(id))
        _progress.update { it - id }
        // De halve download weg (de opruimronde van het scherm vangt wat de worker nog schreef)
        NavStore.deletePart(context, id)
    }

    /** Loopt er een download van deze regio (of wacht ze op wifi)? null: WorkManager antwoordt niet. */
    fun active(context: Context, id: String): Boolean? = runCatching {
        WorkManager.getInstance(context).getWorkInfosForUniqueWork(work(id)).get().any { !it.state.isFinished }
    }.getOrNull()

    /** Waarom de laatste download van deze regio mislukte: een code (zie NavMapsScreen) of null. */
    fun failure(context: Context, id: String): String? = runCatching {
        WorkManager.getInstance(context).getWorkInfosForUniqueWork(work(id)).get()
            .lastOrNull()?.takeIf { it.state == WorkInfo.State.FAILED }?.outputData?.getString("error")
    }.getOrNull()

    /** Hoe ver elke download is: id → (binnen, totaal). */
    private val _progress = MutableStateFlow<Map<String, Pair<Long, Long>>>(emptyMap())
    val progress: StateFlow<Map<String, Pair<Long, Long>>> = _progress
    internal fun report(id: String, done: Long, total: Long) = _progress.update { it + (id to (done to total)) }
    internal fun finished(id: String) = _progress.update { it - id }

    /** Stijl (licht en donker), iconen en lettertypes: één keer, klein. */
    internal suspend fun downloadAssets(app: PlatformApp, context: Context, offline: NavOffline) = withContext(Dispatchers.IO) {
        for (flavor in listOf("light", "dark")) {
            val text = app.api.call("GET", "$PATH/stijl/$flavor.json").use { it.body!!.string() }
            write(NavStore.styleFile(context, flavor), text.toByteArray())
        }
        val sprites = NavStore.spritesDir(context)
        for (name in offline.sprites) for (suffix in listOf("", "@2x")) for (ext in listOf("json", "png")) {
            val f = File(sprites, "$name$suffix.$ext")
            // .leeg: het platform gaf de lege vervanger (nog geen iconen): een volgende keer opnieuw
            val empty = File(f.path + ".leeg")
            if (f.isFile && !empty.exists()) continue
            val (data, real) = fetchAsset(app, "$PATH/sprites/$name$suffix.$ext") ?: continue
            if (real) {
                write(f, data)
                empty.delete()
            } else if (!f.isFile) {
                write(f, data)
                empty.createNewFile()
            }
        }
        val fonts = NavStore.fontsDir(context)
        for (stack in offline.fonts) for (a in offline.ranges) {
            val name = "$a-${a + 255}.pbf"
            val dirs = NavLogic.fontDirs(stack).map { File(fonts, it) }
            if (dirs.all { File(it, name).isFile }) continue
            val data = fetch(app, "$PATH/fonts/${Uri.encode(stack)}/$name") ?: continue
            dirs.forEach { write(File(it, name), data) }
        }
    }

    private suspend fun fetch(app: PlatformApp, path: String): ByteArray? = fetchAsset(app, path)?.first

    /** (inhoud, echt): niet echt = de lege vervanger van het platform (Cache-Control: no-cache). */
    private suspend fun fetchAsset(app: PlatformApp, path: String): Pair<ByteArray, Boolean>? = try {
        app.api.call("GET", path).use { res ->
            if (res.code == 204) {
                null
            } else {
                res.body?.bytes()?.let { it to (res.header("Cache-Control")?.contains("no-cache") != true) }
            }
        }
    } catch (e: ApiException) {
        if (e.status == 404) null else throw e
    }

    private fun write(file: File, data: ByteArray) {
        file.parentFile?.mkdirs()
        val tmp = File(file.path + ".tmp")
        tmp.writeBytes(data)
        if (!tmp.renameTo(file)) {
            file.delete()
            tmp.renameTo(file)
        }
    }

    /** Een download die stopt zonder opnieuw te proberen; `code` voor het scherm (NavMapsScreen). */
    class DownloadError(val code: String) : Exception(code)

    /**
     * De kaart zelf, verder waar ze stopte (Range + If-Range met de ETag): alleen als het
     * bestand op het platform nog dezelfde versie is (X-Kaart-Versie), anders van voren.
     */
    internal suspend fun downloadMap(
        app: PlatformApp,
        context: Context,
        region: NavRegion,
        stopped: () -> Boolean,
        progress: suspend (Long, Long) -> Unit,
    ) = withContext(Dispatchers.IO) {
        val part = NavStore.partFile(context, region.id)
        val metaFile = NavStore.partMetaFile(context, region.id)
        val meta = NavLogic.partMeta(runCatching { metaFile.readText() }.getOrNull())
        if (meta == null || meta.first != region.installed_at) NavStore.deletePart(context, region.id)
        var have = if (part.isFile) part.length() else 0L
        if (region.bytes in 1 until have) {
            // Groter dan de kaart: kapot, van voren
            NavStore.deletePart(context, region.id)
            have = 0L
        }
        if (region.bytes <= 0 || have < region.bytes) {
            if (!NavLogic.enoughSpace(NavStore.free(context), region.bytes - have)) throw DownloadError("space")
            val headers = mutableMapOf<String, String>()
            NavLogic.rangeFrom(have)?.let { range ->
                headers["Range"] = range
                meta?.second?.let { headers["If-Range"] = it }
            }
            val response = try {
                app.api.call("GET", "$PATH/regios/${region.id}/bestand", headers = headers)
            } catch (e: ApiException) {
                // 416: wat er al is, past niet bij het bestand op het platform: de volgende keer van voren
                if (e.status == 416) NavStore.deletePart(context, region.id)
                throw e
            }
            response.use { res ->
                val version = res.header("X-Kaart-Versie")
                if (!version.isNullOrEmpty() && region.installed_at.isNotEmpty() && version != region.installed_at) {
                    // Intussen een nieuwere kaart op het platform: de volgende poging vraagt de nieuwe op
                    NavStore.deletePart(context, region.id)
                    throw IOException("Nieuwere kaart op het platform")
                }
                val append = res.code == 206 && have > 0
                metaFile.writeText(NavLogic.partMetaText(region.installed_at, res.header("ETag")))
                var done = if (append) have else 0L
                val body = res.body ?: throw IOException("Geen inhoud")
                val total = if (region.bytes > 0) region.bytes else done + body.contentLength().coerceAtLeast(0L)
                FileOutputStream(part, append).use { out ->
                    body.byteStream().use { input ->
                        val buf = ByteArray(256 * 1024)
                        var last = 0L
                        while (true) {
                            if (stopped()) throw CancellationException("gestopt")
                            val n = input.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n)
                            done += n
                            val now = System.currentTimeMillis()
                            if (now - last > 1000) {
                                last = now
                                progress(done, total)
                            }
                        }
                    }
                }
            }
        }
        if (region.bytes > 0 && part.length() != region.bytes) throw IOException("Onvolledige download")
        val target = NavStore.mapFile(context, region.id)
        target.delete()
        if (!part.renameTo(target)) throw IOException("Kan de kaart niet bewaren")
        metaFile.delete()
        NavStore.saveLocal(context, LocalRegion(region.id, region.name, target.length(), region.installed_at, region.bbox))
    }
}

/** Een kaart downloaden op de achtergrond, met een melding; verder na een onderbreking. */
class NavDownloadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as PlatformApp
        val asked = runCatching {
            NavStore.json.decodeFromString(NavRegion.serializer(), inputData.getString("region")!!)
        }.getOrNull() ?: return Result.failure()
        if (!app.session.loggedIn) return fail(asked.id, "login")
        runCatching { setForeground(info(asked.name, 0, asked.bytes)) }
        Nav.report(asked.id, 0, asked.bytes)
        return try {
            // De regio zoals het platform ze nu heeft: de versie of grootte kan veranderd zijn sinds
            // het scherm ze opvroeg (dan van voren, niet een oud en een nieuw stuk aan elkaar)
            val platform = try {
                app.api.get("${Nav.PATH}/info", NavInfo.serializer())
            } catch (e: ApiException) {
                if (e.status == 404) return fail(asked.id, "off")
                throw e
            }
            val region = platform.regions.firstOrNull { it.id == asked.id } ?: return fail(asked.id, "gone")
            Nav.downloadAssets(app, applicationContext, platform.offline)
            Nav.downloadMap(app, applicationContext, region, stopped = { isStopped }) { done, total ->
                Nav.report(region.id, done, total)
                runCatching { setForeground(info(region.name, done, total)) }
            }
            Nav.finished(region.id)
            Result.success()
        } catch (e: CancellationException) {
            // Gestopt (wifi weg, of Stoppen: dan ruimt Nav.cancel de halve download op)
            Nav.finished(asked.id)
            throw e
        } catch (e: Nav.DownloadError) {
            fail(asked.id, e.code)
        } catch (e: ApiException) {
            when {
                e.status == 0 || e.status == 401 || e.status == 403 -> fail(asked.id, "login")
                e.status == 404 -> fail(asked.id, "gone")
                e.status == 408 || e.status == 416 || e.status == 429 || e.status >= 500 -> again(asked.id, e)
                else -> fail(asked.id, e.message)
            }
        } catch (e: IOException) {
            // De schijf liep vol tijdens het schrijven: niet vijf keer opnieuw proberen
            if (NavStore.free(applicationContext) < NavLogic.SPACE_MARGIN) fail(asked.id, "space") else again(asked.id, e)
        } catch (e: Exception) {
            fail(asked.id, e.message ?: e.toString())
        }
    }

    /** Later opnieuw (verder waar het stopte); na vijf keer: mislukt. */
    private fun again(id: String, e: Exception): Result {
        Nav.finished(id)
        return if (runAttemptCount < 5) Result.retry() else fail(id, e.message)
    }

    /** Mislukt: de halve download weg (geen ruimte vasthouden), de reden voor het scherm. */
    private fun fail(id: String, code: String?): Result {
        Nav.finished(id)
        NavStore.deletePart(applicationContext, id)
        return Result.failure(workDataOf("error" to (code ?: "")))
    }

    private fun info(name: String, done: Long, total: Long): ForegroundInfo {
        val ctx = applicationContext
        val manager = ctx.getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26 && manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, ctx.getString(R.string.nav_channel_download), NotificationManager.IMPORTANCE_LOW),
            )
        }
        val pct = if (total > 0) (done * 100 / total).toInt() else 0
        val n = NotificationCompat.Builder(ctx, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(ctx.getString(R.string.nav_downloading, name))
            .setContentText(if (total > 0) "${NavLogic.size(done)} / ${NavLogic.size(total)}" else "")
            .setProgress(100, pct, total <= 0)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build()
        return if (Build.VERSION.SDK_INT >= 29) {
            ForegroundInfo(NOTIFICATION, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            ForegroundInfo(NOTIFICATION, n)
        }
    }

    companion object {
        private const val CHANNEL = "navigatie-kaarten"
        private const val NOTIFICATION = 7301
    }
}

/**
 * Op de voorgrond zolang je navigeert: je plek blijft komen met het scherm uit en in de auto,
 * en de melding toont de volgende stap. Tik erop: terug naar Navigatie.
 */
class NavService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val type = if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        try {
            ServiceCompat.startForeground(this, NOTIFICATION, notification(getString(R.string.nav_active)), type)
        } catch (e: Exception) {
            // Geen toestemming voor de plek, of gestart van op de achtergrond: zonder dienst verder
            stopSelf()
            return START_NOT_STICKY
        }
        job?.cancel()
        job = scope.launch {
            NavEngine.state.collect { s ->
                if (!s.navigating) {
                    stopSelf()
                    return@collect
                }
                val nx = s.next
                val step = nx?.step
                val text = when {
                    s.arrived -> getString(R.string.nav_arrived)
                    nx != null && step != null -> "${NavLogic.distance(nx.meters)} · ${step.tekst}"
                    else -> getString(R.string.nav_active)
                }
                getSystemService(NotificationManager::class.java).notify(NOTIFICATION, notification(text))
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        job?.cancel()
        super.onDestroy()
    }

    private fun notification(text: String): android.app.Notification {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26 && manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, getString(R.string.nav_channel_active), NotificationManager.IMPORTANCE_LOW),
            )
        }
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java)
                .setAction("org.platform.app.OPEN")
                .putExtra("route", "navigatie")
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        // Op het vergrendelscherm zonder straten (waar je rijdt): alleen "Navigatie loopt"
        val public = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentTitle(getString(R.string.nav_title))
            .setContentText(getString(R.string.nav_active))
            .build()
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentTitle(getString(R.string.nav_title))
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_NAVIGATION)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPublicVersion(public)
            .build()
    }

    companion object {
        private const val CHANNEL = "navigatie"
        private const val NOTIFICATION = 7302
    }
}
