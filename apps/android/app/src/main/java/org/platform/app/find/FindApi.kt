package org.platform.app.find

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.platform.app.PlatformApp
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * Het platform kent dit toestel niet (meer): verwijderd op het web, uitgezet, of de sleutel is
 * vervangen. Toestel zoeken gaat dan uit in de app (Find.lost). Geen IOException: dat is geen
 * netwerkfout om opnieuw te proberen.
 */
class DeviceGone : Exception("Dit toestel is niet meer aangemeld bij Toestel zoeken")

@Serializable
data class FindRegisterIn(
    val install_id: String,
    val name: String,
    val model: String,
    val os: String,
    val app_version: String,
)

@Serializable
data class FindDeviceRef(val id: String, val name: String = "")

@Serializable
data class FindRegistered(val device: FindDeviceRef, val token: String, val created: Boolean = false)

@Serializable
data class FindReport(
    val lat: Double? = null,
    val lon: Double? = null,
    val accuracy: Float? = null,
    val altitude: Double? = null,
    val speed: Float? = null,
    val bearing: Float? = null,
    val provider: String = "",
    val at: String? = null,
    val battery: Int? = null,
    val charging: Boolean? = null,
    val network: String? = null,
    val interval_min: Int? = null,
    val direct: Boolean? = null,
    val app_version: String? = null,
    val reason: String = "schedule",
    val problem: String = "",
)

/** Een opdracht van het platform: ring (met een bericht), stop of locate. */
@Serializable
data class FindCommand(val id: String, val kind: String, val message: String = "", val created_at: String = "")

@Serializable
data class FindCommands(val commands: List<FindCommand> = emptyList())

@Serializable
data class FindAck(val status: String, val detail: String = "")

/**
 * De API van Toestel zoeken (plugin toestel-zoeken van het platform). Aanmelden gaat met de login
 * van de app; al de rest met de eigen sleutel van dit toestel (Authorization: Bearer tz_...), zodat
 * het toestel te vinden blijft ook als de login van de app verloopt.
 */
object FindApi {
    const val BASE = "/api/v1/toestel-zoeken"
    val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }
    private val jsonType = "application/json".toMediaType()

    /** Aanmelden met de login van de app: geeft de sleutel van dit toestel. */
    suspend fun register(app: PlatformApp, body: FindRegisterIn): FindRegistered =
        app.api.send("POST", "$BASE/devices", FindRegisterIn.serializer(), body, FindRegistered.serializer())
            ?: throw IOException("Leeg antwoord")

    private fun request(app: PlatformApp, token: String, method: String, path: String, body: String?): Request =
        Request.Builder()
            .url(app.api.url(BASE + path))
            .header("Authorization", "Bearer $token")
            .method(method, body?.toRequestBody(jsonType))
            .build()

    /** Is dit antwoord "dit toestel kennen we niet (meer)"? (puur, getest in PureTest) */
    fun gone(status: Int, body: String): Boolean = status == 401 && body.contains("\"toestel_token\"")

    private fun message(body: String): String? = runCatching {
        val detail = json.parseToJsonElement(body).jsonObject["detail"]
        if (detail is JsonObject) detail["message"]?.jsonPrimitive?.contentOrNull else detail?.jsonPrimitive?.contentOrNull
    }.getOrNull()

    private suspend fun <T> call(app: PlatformApp, method: String, path: String, body: String?, read: (String) -> T): T =
        withContext(Dispatchers.IO) {
            val token = app.session.findToken ?: throw DeviceGone()
            app.api.http.newCall(request(app, token, method, path, body)).execute().use { res ->
                val text = res.body?.string().orEmpty()
                if (gone(res.code, text)) throw DeviceGone()
                if (!res.isSuccessful) throw IOException(message(text) ?: "HTTP ${res.code}")
                read(text)
            }
        }

    /** De plek en de stand melden; geeft de opdrachten die klaarstonden. */
    suspend fun report(app: PlatformApp, report: FindReport): List<FindCommand> =
        call(app, "POST", "/device/report", json.encodeToString(FindReport.serializer(), report)) {
            json.decodeFromString(FindCommands.serializer(), it).commands
        }

    suspend fun commands(app: PlatformApp): List<FindCommand> =
        call(app, "GET", "/device/commands", null) { json.decodeFromString(FindCommands.serializer(), it).commands }

    /** Hoe het met een opdracht ging: busy (rinkelt), done of failed. */
    suspend fun ack(app: PlatformApp, id: String, status: String, detail: String = "") {
        call(app, "POST", "/device/commands/$id", json.encodeToString(FindAck.serializer(), FindAck(status, detail.take(300)))) {}
    }

    /** Uitgezet in de app: het platform vergeet de sleutel (de plekken blijven daar). */
    suspend fun off(app: PlatformApp) {
        call(app, "DELETE", "/device", null) {}
    }

    /**
     * De open stroom (direct bereikbaar) met deze sleutel: leest tot de server ze sluit (na een uur),
     * de verbinding wegvalt of de coroutine stopt; elke gebeurtenis naar onEvent ("opdracht" met een
     * FindCommand als data, "uit"). De server stuurt om de 25 s een ping: valt er 90 s niets binnen,
     * dan is de verbinding dood.
     */
    suspend fun stream(app: PlatformApp, token: String, onEvent: suspend (SseEvent) -> Unit) {
        val client = app.api.http.newBuilder().readTimeout(90, TimeUnit.SECONDS).build()
        val call = client.newCall(request(app, token, "GET", "/device/stream", null))
        coroutineScope {
            // Het lezen blokkeert: stopt de coroutine, dan breekt call.cancel() het af
            val reading = launch(Dispatchers.IO) {
                call.execute().use { res ->
                    if (!res.isSuccessful) {
                        val text = res.body?.string().orEmpty()
                        if (gone(res.code, text)) throw DeviceGone()
                        throw IOException(message(text) ?: "HTTP ${res.code}")
                    }
                    val source = res.body?.source() ?: throw IOException("Leeg antwoord")
                    val reader = SseReader()
                    while (true) {
                        val line = source.readUtf8Line() ?: break
                        reader.line(line)?.let { onEvent(it) }
                    }
                }
            }
            try {
                reading.join()
            } finally {
                call.cancel()
            }
        }
    }
}
