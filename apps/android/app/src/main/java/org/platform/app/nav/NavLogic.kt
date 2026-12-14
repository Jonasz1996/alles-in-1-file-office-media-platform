package org.platform.app.nav

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import java.text.NumberFormat
import java.util.Locale
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.roundToLong

/**
 * Navigatie zonder Android (puur, getest in NavLogicTest): afstanden, waar je bent op de route,
 * de volgende stap, de kaartstijl voor offline of online, en welke kaart bij een plek hoort.
 * Dezelfde regels als de web-app (web/src/navigatie/api.ts).
 */
object NavLogic {
    /** Zo ver van de route (m), zo veel keer na elkaar: opnieuw rekenen. */
    const val OFF_ROUTE_M = 60.0
    const val OFF_ROUTE_FIXES = 3
    /** Zo lang (ms) blijft "Je bent aangekomen" staan voor navigeren vanzelf stopt. */
    const val ARRIVED_END_MS = 20_000L
    const val SOURCE = "protomaps"
    private val NL = Locale.forLanguageTag("nl-BE")

    /** Afstand in meters tussen twee punten (vlak, goed genoeg op korte afstand). */
    fun meters(aLon: Double, aLat: Double, bLon: Double, bLat: Double): Double {
        val lat = (aLat + bLat) / 2 * PI / 180
        val dx = (bLon - aLon) * 111_320 * cos(lat)
        val dy = (bLat - aLat) * 110_540
        return hypot(dx, dy)
    }

    private fun seg(line: List<List<Double>>, k: Int): Double =
        meters(line[k][0], line[k][1], line[k + 1][0], line[k + 1][1])

    /** Het dichtste punt van de lijn (index, meter), vooruit vanaf `from` (je rijdt niet terug). */
    fun nearestIndex(line: List<List<Double>>, lon: Double, lat: Double, from: Int = 0): Pair<Int, Double> {
        var best = from.coerceAtMost(max(0, line.size - 1)) to Double.POSITIVE_INFINITY
        val end = min(line.size, from + 400)
        for (i in max(0, from - 5) until end) {
            val d = meters(line[i][0], line[i][1], lon, lat)
            if (d < best.second) best = i to d
        }
        return best
    }

    data class Next(val step: Step?, val index: Int, val meters: Double)

    /** De volgende stap na punt i, en hoeveel meter tot het begin ervan. */
    fun nextStep(trip: Trip, i: Int): Next {
        val idx = trip.stappen.indexOfFirst { it.i > i }
        if (idx < 0) return Next(null, -1, 0.0)
        var m = 0.0
        var k = max(0, i)
        while (k < trip.stappen[idx].i && k + 1 < trip.lijn.size) {
            m += seg(trip.lijn, k)
            k++
        }
        return Next(trip.stappen[idx], idx, m)
    }

    /** Wat er nog rest vanaf punt i: (meter, seconden naar verhouding van de route). */
    fun remaining(trip: Trip, i: Int): Pair<Double, Double> {
        var m = 0.0
        for (k in max(0, i) until trip.lijn.size - 1) m += seg(trip.lijn, k)
        val total = trip.km * 1000
        val s = if (total > 0) trip.s * min(1.0, m / total) else 0.0
        return m to s
    }

    /** Vanaf hoeveel meter de volgende stap uitgesproken wordt. */
    fun speakWithin(profiel: String): Double = if (profiel == "auto") 400.0 else 120.0

    /** "1 u 05" of "12 min". */
    fun duration(s: Double): String {
        val m = (s / 60).roundToLong()
        return if (m < 60) "$m min" else "${m / 60} u ${(m % 60).toString().padStart(2, '0')}"
    }

    /** "350 m", "4,2 km", "37 km". */
    fun distance(m: Double): String {
        if (m < 1000) return "${(m / 10).roundToInt() * 10} m"
        val f = NumberFormat.getNumberInstance(NL)
        f.maximumFractionDigits = if (m < 10_000) 1 else 0
        return "${f.format(m / 1000)} km"
    }

    /** "850 MB", "1,2 GB". */
    fun size(bytes: Long): String {
        val f = NumberFormat.getNumberInstance(NL)
        if (bytes >= 1_000_000_000) {
            f.maximumFractionDigits = 1
            return "${f.format(bytes / 1e9)} GB"
        }
        return "${f.format(max(1L, (bytes / 1e6).roundToLong()))} MB"
    }

    private val json = Json { ignoreUnknownKeys = true }

    private fun absolute(server: String, path: String): String =
        if (path.startsWith("/")) server.trimEnd('/') + path else path

    /** De stijl van het platform (paden zonder host) met het adres van het platform ervoor. */
    fun onlineStyle(style: String, server: String): String {
        val o = json.parseToJsonElement(style).jsonObject
        val src = o["sources"]?.jsonObject?.get(SOURCE)?.jsonObject ?: return style
        val tiles = (src["tiles"] as? JsonArray)?.map { JsonPrimitive(absolute(server, (it as JsonPrimitive).content)) }
        val newSrc = JsonObject(src + mapOf("tiles" to JsonArray(tiles ?: emptyList())))
        return JsonObject(
            o + mapOf(
                "glyphs" to JsonPrimitive(absolute(server, (o["glyphs"] as JsonPrimitive).content)),
                "sprite" to JsonPrimitive(absolute(server, (o["sprite"] as JsonPrimitive).content)),
                "sources" to JsonObject(mapOf(SOURCE to newSrc)),
            ),
        ).toString()
    }

    /**
     * Dezelfde stijl helemaal van dit toestel: de kaart als PMTiles-bestand (MapLibre Native leest
     * pmtiles://file://), lettertypes en iconen als bestanden. `flavor` = light of dark.
     */
    fun offlineStyle(style: String, pmtiles: String, fontsDir: String, spritesDir: String, flavor: String): String {
        val o = json.parseToJsonElement(style).jsonObject
        val old = o["sources"]?.jsonObject?.get(SOURCE)?.jsonObject
        val src = buildJsonObject {
            put("type", "vector")
            put("url", "pmtiles://file://$pmtiles")
            old?.get("attribution")?.let { put("attribution", it) }
        }
        return JsonObject(
            o + mapOf(
                "glyphs" to JsonPrimitive("file://${fontsDir.trimEnd('/')}/{fontstack}/{range}.pbf"),
                "sprite" to JsonPrimitive("file://${spritesDir.trimEnd('/')}/$flavor"),
                "sources" to JsonObject(mapOf(SOURCE to src)),
            ),
        ).toString()
    }

    fun contains(bbox: List<Double>?, lat: Double, lon: Double): Boolean =
        bbox == null || (bbox.size == 4 && lon >= bbox[0] && lat >= bbox[1] && lon <= bbox[2] && lat <= bbox[3])

    private fun area(bbox: List<Double>?): Double =
        if (bbox == null || bbox.size != 4) Double.MAX_VALUE else (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])

    /**
     * Welke kaart op het toestel past bij deze plek: de kleinste die ze bevat (België voor Benelux,
     * want gedetailleerder is ze niet maar wel kleiner om te openen); zonder plek de grootste (die
     * toont het meest). Buiten alle kaarten: geen (dan de kaart van het platform, en pas zonder
     * netwerk de grootste, zie [largest]); anders bleef de kaart leeg terwijl er online een was.
     */
    fun regionFor(local: List<LocalRegion>, lat: Double?, lon: Double?): LocalRegion? {
        if (local.isEmpty()) return null
        if (lat == null || lon == null) return largest(local)
        return local.filter { contains(it.bbox, lat, lon) }.minByOrNull { area(it.bbox) }
    }

    /** De grootste kaart op het toestel (beter dan niets als het platform niet bereikbaar is). */
    fun largest(local: List<LocalRegion>): LocalRegion? = local.maxByOrNull { area(it.bbox) }

    /** Zoveel ruimte moet er na een download nog vrij blijven (het toestel loopt anders vol). */
    const val SPACE_MARGIN = 100L * 1024 * 1024

    /** Past een download van `need` bytes nog op het toestel? */
    fun enoughSpace(free: Long, need: Long): Boolean = need <= 0 || free - need >= SPACE_MARGIN

    /**
     * Wat er naast een half gedownloade kaart staat (<id>.pmtiles.part.versie): de versie op het
     * platform (installed_at) en de ETag van het bestand, één per regel. Oud formaat: alleen de versie.
     */
    fun partMeta(text: String?): Pair<String, String?>? {
        if (text == null) return null
        val lines = text.lines()
        return lines[0] to lines.getOrNull(1)?.trim()?.takeIf { it.isNotEmpty() }
    }

    fun partMetaText(version: String, etag: String?): String = if (etag.isNullOrBlank()) version else "$version\n$etag"

    /** Staat er op het platform een nieuwere kaart van deze regio? */
    fun outdated(local: LocalRegion, server: NavRegion?): Boolean =
        server != null && server.installed_at.isNotEmpty() && server.installed_at != local.installed_at

    /** De mappen waarin een lettertype moet staan: letterlijk en met %20 (hoe MapLibre het pad ook vraagt). */
    fun fontDirs(stack: String): List<String> = listOf(stack, stack.replace(" ", "%20")).distinct()

    /** De Range-header om een afgebroken download verder te zetten (null = van voren). */
    fun rangeFrom(have: Long): String? = if (have > 0) "bytes=$have-" else null

    /** Een lijn als GeoJSON (voor MapLibre). */
    fun lineGeoJson(line: List<List<Double>>): String = buildJsonObject {
        put("type", "Feature")
        put("properties", JsonObject(emptyMap()))
        put(
            "geometry",
            buildJsonObject {
                put("type", "LineString")
                put("coordinates", JsonArray(line.map { p -> JsonArray(p.map { JsonPrimitive(it) }) }))
            },
        )
    }.toString()

    fun pointGeoJson(lon: Double, lat: Double): String =
        """{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[$lon,$lat]}}"""

    const val EMPTY_GEOJSON = """{"type":"FeatureCollection","features":[]}"""

    /** geo:51.2,4.4 of geo:0,0?q=Kerkstraat+1 (Android Auto, andere apps): (plek of null, zoekterm of null). */
    fun parseGeo(uri: String): Pair<Pair<Double, Double>?, String?> {
        if (!uri.startsWith("geo:")) return null to null
        val rest = uri.removePrefix("geo:")
        val coords = rest.substringBefore('?').substringBefore(';')
        val q = rest.substringAfter("?", "").split('&').firstOrNull { it.startsWith("q=") }
            // Een kapotte %-code (een andere app) mag de auto niet laten vastlopen: dan de tekst zoals hij is
            ?.removePrefix("q=")?.let { runCatching { java.net.URLDecoder.decode(it, "UTF-8") }.getOrDefault(it) }
            ?.trim()?.takeIf { it.isNotEmpty() }
        val parts = coords.split(',')
        val lat = parts.getOrNull(0)?.toDoubleOrNull()
        val lon = parts.getOrNull(1)?.toDoubleOrNull()
        val point = if (lat != null && lon != null && !(lat == 0.0 && lon == 0.0)) lat to lon else null
        // "q=51.2,4.4(naam)" is ook een plek
        val qPoint = q?.substringBefore('(')?.split(',')?.let { p ->
            val a = p.getOrNull(0)?.trim()?.toDoubleOrNull()
            val b = p.getOrNull(1)?.trim()?.toDoubleOrNull()
            if (p.size == 2 && a != null && b != null) a to b else null
        }
        return (point ?: qPoint) to (if (qPoint != null) null else q)
    }
}
