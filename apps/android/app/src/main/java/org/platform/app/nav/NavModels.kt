package org.platform.app.nav

import kotlinx.serialization.Serializable

// Navigatie (0.6.0, plugin navigatie van het platform, docs/navigatie.md): wat de API
// /api/v1/navigatie geeft. Namen zoals de server ze stuurt (Nederlands), onbekende velden genegeerd.

/** Een regio die op het platform geïnstalleerd is; installed_at is ook de versie van de kaart. */
@Serializable
data class NavRegion(
    val id: String,
    val name: String = id,
    val bytes: Long = 0,
    val installed_at: String = "",
    /** [west, zuid, oost, noord]; null = de hele wereld. */
    val bbox: List<Double>? = null,
    val center: List<Double>? = null,
)

@Serializable
data class NavOffline(
    val fonts: List<String> = emptyList(),
    val ranges: List<Int> = emptyList(),
    val sprites: List<String> = emptyList(),
)

@Serializable
data class NavInfo(
    val regions: List<NavRegion> = emptyList(),
    val bounds: List<Double>? = null,
    val maxzoom: Int = 15,
    val center: List<Double>? = null,
    val routing: Boolean = false,
    val traffic: Boolean = false,
    val attribution: List<String> = emptyList(),
    val admin: Boolean = false,
    val offline: NavOffline = NavOffline(),
)

/** Een plek uit zoeken (Nominatim via het platform), of een bewaarde bestemming. */
@Serializable
data class Place(val name: String, val label: String = "", val lat: Double, val lon: Double)

@Serializable
data class RoutePoint(val lat: Double, val lon: Double)

@Serializable
data class RouteRequest(
    val punten: List<RoutePoint>,
    val profiel: String = "auto",
    val vermijd_afsluitingen: Boolean = true,
    val alternatieven: Int = 1,
)

/** Een stap van de route; `i` = het punt van de lijn waar de stap begint, `type` = Valhalla. */
@Serializable
data class Step(
    val tekst: String = "",
    val spraak: String = "",
    val km: Double = 0.0,
    val s: Double = 0.0,
    val type: Int = 0,
    val straat: String = "",
    val i: Int = 0,
)

@Serializable
data class TrafficItem(
    val id: String = "",
    val soort: String = "",
    val titel: String = "",
    val dicht: Boolean = false,
    val vertraging_s: Double? = null,
)

/** Een route: lijn = [[lon, lat], ...]. */
@Serializable
data class Trip(
    val km: Double = 0.0,
    val s: Double = 0.0,
    val lijn: List<List<Double>> = emptyList(),
    val stappen: List<Step> = emptyList(),
    val verkeer: List<TrafficItem> = emptyList(),
    val vertraging_s: Double = 0.0,
)

@Serializable
data class RouteResponse(val routes: List<Trip> = emptyList(), val vermeden: Int = 0)

/** Een kaart op dit toestel (naast <id>.pmtiles als <id>.json). */
@Serializable
data class LocalRegion(
    val id: String,
    val name: String,
    val bytes: Long,
    val installed_at: String,
    val bbox: List<Double>? = null,
)

/** De laatste route, bewaard: zo kan je verder rijden als het netwerk wegvalt of de app herstart. */
@Serializable
data class SavedRoute(val destination: Place, val profiel: String, val trip: Trip, val at: Long)
