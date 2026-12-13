package org.platform.app.nav

import android.content.Context
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import java.io.File

/**
 * Wat Navigatie op het toestel bewaart: de kaarten (<id>.pmtiles + <id>.json), de stijl,
 * lettertypes en iconen, de laatste route en recente bestemmingen. In de app-map op de externe
 * opslag (geen toestemming nodig; weg bij het verwijderen van de app).
 */
object NavStore {
    val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }
    private const val RECENT_MAX = 12

    fun dir(context: Context): File =
        File(context.getExternalFilesDir(null) ?: context.filesDir, "navigatie").also { it.mkdirs() }

    fun mapsDir(context: Context): File = File(dir(context), "kaarten").also { it.mkdirs() }
    fun fontsDir(context: Context): File = File(dir(context), "fonts")
    fun spritesDir(context: Context): File = File(dir(context), "sprites")
    fun styleFile(context: Context, flavor: String): File = File(dir(context), "stijl-$flavor.json")

    fun mapFile(context: Context, id: String): File = File(mapsDir(context), "$id.pmtiles")
    fun partFile(context: Context, id: String): File = File(mapsDir(context), "$id.pmtiles.part")
    /** Versie en ETag van de halve download (NavLogic.partMeta). */
    fun partMetaFile(context: Context, id: String): File = File(mapsDir(context), "$id.pmtiles.part.versie")
    private fun metaFile(context: Context, id: String): File = File(mapsDir(context), "$id.json")

    /** De kaarten die volledig op het toestel staan. */
    fun local(context: Context): List<LocalRegion> =
        mapsDir(context).listFiles { f -> f.name.endsWith(".json") }.orEmpty().mapNotNull { f ->
            runCatching { json.decodeFromString(LocalRegion.serializer(), f.readText()) }.getOrNull()
                ?.takeIf { mapFile(context, it.id).isFile }
        }.sortedBy { it.name.lowercase() }

    fun saveLocal(context: Context, region: LocalRegion) {
        metaFile(context, region.id).writeText(json.encodeToString(LocalRegion.serializer(), region))
    }

    fun delete(context: Context, id: String) {
        mapFile(context, id).delete()
        deletePart(context, id)
        metaFile(context, id).delete()
    }

    /** Een halve download weg (gestopt, mislukt of te groot): geen ruimte vasthouden voor niets. */
    fun deletePart(context: Context, id: String) {
        partFile(context, id).delete()
        partMetaFile(context, id).delete()
    }

    /**
     * Halve downloads zonder download die nog loopt of wacht (gestopt, mislukt, de app weg tijdens
     * een download): weg. `active(id)`: loopt of wacht er een download van die regio (bij twijfel true).
     */
    fun cleanup(context: Context, active: (String) -> Boolean) {
        val files = mapsDir(context).listFiles().orEmpty()
        val ids = files.mapNotNull { f ->
            when {
                f.name.endsWith(".pmtiles.part") -> f.name.removeSuffix(".pmtiles.part")
                f.name.endsWith(".pmtiles.part.versie") -> f.name.removeSuffix(".pmtiles.part.versie")
                else -> null
            }
        }.toSet()
        for (id in ids) if (!active(id)) deletePart(context, id)
    }

    fun free(context: Context): Long = runCatching { dir(context).usableSpace }.getOrDefault(0)

    private fun prefs(context: Context) = context.getSharedPreferences("navigatie", Context.MODE_PRIVATE)

    fun profiel(context: Context): String = prefs(context).getString("profiel", "auto") ?: "auto"
    fun setProfiel(context: Context, value: String) = prefs(context).edit().putString("profiel", value).apply()

    fun speak(context: Context): Boolean = prefs(context).getBoolean("spreken", true)
    fun setSpeak(context: Context, on: Boolean) = prefs(context).edit().putBoolean("spreken", on).apply()

    /** Kaarten alleen via wifi downloaden (standaard aan: een land is honderden MB). */
    fun wifiOnly(context: Context): Boolean = prefs(context).getBoolean("wifi", true)
    fun setWifiOnly(context: Context, on: Boolean) = prefs(context).edit().putBoolean("wifi", on).apply()

    fun recent(context: Context): List<Place> = runCatching {
        json.decodeFromString(ListSerializer(Place.serializer()), prefs(context).getString("recent", "[]") ?: "[]")
    }.getOrDefault(emptyList())

    fun addRecent(context: Context, place: Place) {
        val list = listOf(place) + recent(context).filterNot { it.lat == place.lat && it.lon == place.lon }
        prefs(context).edit()
            .putString("recent", json.encodeToString(ListSerializer(Place.serializer()), list.take(RECENT_MAX)))
            .apply()
    }

    fun lastRoute(context: Context): SavedRoute? = prefs(context).getString("route", null)?.let {
        runCatching { json.decodeFromString(SavedRoute.serializer(), it) }.getOrNull()
    }

    fun saveRoute(context: Context, route: SavedRoute?) {
        val e = prefs(context).edit()
        if (route == null) e.remove("route") else e.putString("route", json.encodeToString(SavedRoute.serializer(), route))
        e.apply()
    }

    /** Bij uitloggen: wat van dit account was (bestemmingen, route). De kaarten blijven. */
    fun reset(context: Context) {
        prefs(context).edit().remove("recent").remove("route").apply()
    }
}
