package org.platform.app.nav

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NavLogicTest {
    // Een rechte lijn naar het oosten, punten om de ~70 m
    private val line = (0..10).map { listOf(4.40 + it * 0.001, 51.20) }
    private val trip = Trip(
        km = 0.7,
        s = 70.0,
        lijn = line,
        stappen = listOf(
            Step(tekst = "Rij naar het oosten", i = 0),
            Step(tekst = "Sla links af", spraak = "Sla na 200 meter links af", type = 15, i = 5),
            Step(tekst = "Je bent er", type = 4, i = 10),
        ),
    )

    @Test
    fun afstanden() {
        val m = NavLogic.meters(4.40, 51.20, 4.41, 51.20)
        assertTrue(m in 690.0..710.0)
        assertEquals("350 m", NavLogic.distance(347.0))
        assertEquals("4,2 km", NavLogic.distance(4_230.0))
        assertEquals("37 km", NavLogic.distance(37_400.0))
        assertEquals("12 min", NavLogic.duration(12 * 60.0))
        assertEquals("1 u 05", NavLogic.duration(65 * 60.0))
        assertEquals("850 MB", NavLogic.size(850_000_000))
        assertEquals("1,2 GB", NavLogic.size(1_240_000_000))
    }

    @Test
    fun opDeRoute() {
        val (i, d) = NavLogic.nearestIndex(line, 4.4031, 51.2001)
        assertEquals(3, i)
        assertTrue(d < 20)
        // Niet terug zoeken voorbij het venster
        assertEquals(3, NavLogic.nearestIndex(line, 4.402, 51.20, from = 8).first)
        val next = NavLogic.nextStep(trip, 3)
        assertEquals("Sla links af", next.step?.tekst)
        assertEquals(1, next.index)
        assertTrue(next.meters in 130.0..150.0)
        assertNull(NavLogic.nextStep(trip, 10).step)
        val (m, s) = NavLogic.remaining(trip, 5)
        assertTrue(m in 340.0..360.0)
        assertTrue(s in 33.0..37.0)
        assertEquals(400.0, NavLogic.speakWithin("auto"), 0.0)
        assertEquals(120.0, NavLogic.speakWithin("fiets"), 0.0)
    }

    private val style = """{"version":8,"glyphs":"/api/v1/navigatie/fonts/{fontstack}/{range}.pbf",
        "sprite":"/api/v1/navigatie/sprites/dark","sources":{"protomaps":{"type":"vector",
        "tiles":["/api/v1/navigatie/tegels/{z}/{x}/{y}.mvt"],"maxzoom":15,"attribution":"OSM"}},
        "layers":[{"id":"water","type":"fill","source":"protomaps","source-layer":"water"}]}"""

    @Test
    fun stijlOnline() {
        val o = Json.parseToJsonElement(NavLogic.onlineStyle(style, "https://media.example/")).jsonObject
        assertEquals("https://media.example/api/v1/navigatie/sprites/dark", o["sprite"]!!.jsonPrimitive.content)
        assertEquals("https://media.example/api/v1/navigatie/fonts/{fontstack}/{range}.pbf", o["glyphs"]!!.jsonPrimitive.content)
        val src = o["sources"]!!.jsonObject["protomaps"]!!.jsonObject
        assertEquals("https://media.example/api/v1/navigatie/tegels/{z}/{x}/{y}.mvt", src["tiles"]!!.jsonArray[0].jsonPrimitive.content)
        assertEquals(15, src["maxzoom"]!!.jsonPrimitive.content.toInt())
        assertEquals(1, o["layers"]!!.jsonArray.size)
    }

    @Test
    fun stijlOffline() {
        val o = Json.parseToJsonElement(
            NavLogic.offlineStyle(style, "/data/nav/kaarten/belgie.pmtiles", "/data/nav/fonts/", "/data/nav/sprites", "dark"),
        ).jsonObject
        val src = o["sources"]!!.jsonObject["protomaps"]!!.jsonObject
        assertEquals("pmtiles://file:///data/nav/kaarten/belgie.pmtiles", src["url"]!!.jsonPrimitive.content)
        assertNull(src["tiles"])
        assertEquals("OSM", src["attribution"]!!.jsonPrimitive.content)
        assertEquals("file:///data/nav/fonts/{fontstack}/{range}.pbf", o["glyphs"]!!.jsonPrimitive.content)
        assertEquals("file:///data/nav/sprites/dark", o["sprite"]!!.jsonPrimitive.content)
        assertEquals(listOf("Noto Sans Regular", "Noto%20Sans%20Regular"), NavLogic.fontDirs("Noto Sans Regular"))
        assertEquals(listOf("Noto"), NavLogic.fontDirs("Noto"))
    }

    @Test
    fun welkeKaart() {
        val be = LocalRegion("belgie", "België", 1, "a", listOf(2.5, 49.48, 6.42, 51.52))
        val bnl = LocalRegion("benelux", "Benelux", 2, "a", listOf(2.5, 49.4, 7.3, 53.7))
        val fr = LocalRegion("frankrijk", "Frankrijk", 3, "a", listOf(-5.2, 41.3, 9.6, 51.1))
        assertEquals("belgie", NavLogic.regionFor(listOf(bnl, be, fr), 51.2, 4.4)?.id)
        assertEquals("benelux", NavLogic.regionFor(listOf(bnl, be, fr), 52.4, 4.9)?.id)
        assertEquals("frankrijk", NavLogic.regionFor(listOf(bnl, be, fr), 48.85, 2.35)?.id)
        // Zonder plek: de grootste. Buiten alles: geen (de kaart van het platform; zonder netwerk de grootste)
        assertEquals("frankrijk", NavLogic.regionFor(listOf(be, fr), null, null)?.id)
        assertNull(NavLogic.regionFor(listOf(bnl, be, fr), 40.0, 20.0))
        assertEquals("frankrijk", NavLogic.largest(listOf(bnl, be, fr))?.id)
        val wereld = LocalRegion("wereld", "Wereld", 9, "a", null)
        assertEquals("belgie", NavLogic.regionFor(listOf(wereld, be), 51.2, 4.4)?.id)
        assertEquals("wereld", NavLogic.regionFor(listOf(wereld, be), 40.0, 20.0)?.id)
        assertEquals("wereld", NavLogic.largest(listOf(be, wereld))?.id)
        assertNull(NavLogic.regionFor(emptyList(), 1.0, 1.0))
        assertNull(NavLogic.largest(emptyList()))
        assertTrue(NavLogic.outdated(be, NavRegion("belgie", installed_at = "b")))
        assertFalse(NavLogic.outdated(be, NavRegion("belgie", installed_at = "a")))
        assertFalse(NavLogic.outdated(be, null))
        assertEquals("bytes=100-", NavLogic.rangeFrom(100))
        assertNull(NavLogic.rangeFrom(0))
    }

    @Test
    fun halveDownload() {
        // Versie en ETag naast de halve download; het oude formaat (alleen de versie) blijft leesbaar
        assertEquals("2026-12-13" to "\"abc\"", NavLogic.partMeta(NavLogic.partMetaText("2026-12-13", "\"abc\"")))
        assertEquals("2026-12-13" to null, NavLogic.partMeta(NavLogic.partMetaText("2026-12-13", null)))
        assertEquals("2026-12-13" to null, NavLogic.partMeta("2026-12-13"))
        assertNull(NavLogic.partMeta(null))
        // Ruimte: de kaart plus 100 MB marge
        val mb = 1024L * 1024
        assertTrue(NavLogic.enoughSpace(1000 * mb, 800 * mb))
        assertFalse(NavLogic.enoughSpace(850 * mb, 800 * mb))
        assertTrue(NavLogic.enoughSpace(0, 0))
    }

    @Test
    fun geoAdressen() {
        assertEquals((51.2 to 4.4) to null, NavLogic.parseGeo("geo:51.2,4.4"))
        assertEquals(null to "Kerkstraat 1, Gent", NavLogic.parseGeo("geo:0,0?q=Kerkstraat+1%2C+Gent"))
        assertEquals((51.05 to 3.72) to null, NavLogic.parseGeo("geo:0,0?q=51.05,3.72(Thuis)"))
        assertEquals(null to null, NavLogic.parseGeo("https://x"))
        // Een kapotte %-code van een andere app: geen crash, de tekst zoals hij is
        assertEquals(null to "50%", NavLogic.parseGeo("geo:0,0?q=50%"))
        assertEquals(null to "a%zz", NavLogic.parseGeo("geo:0,0?q=a%zz"))
    }

    @Test
    fun geoJson() {
        val g = Json.parseToJsonElement(NavLogic.lineGeoJson(listOf(listOf(4.4, 51.2), listOf(4.5, 51.3)))).jsonObject
        assertEquals("LineString", g["geometry"]!!.jsonObject["type"]!!.jsonPrimitive.content)
        assertEquals(
            "Point",
            Json.parseToJsonElement(NavLogic.pointGeoJson(4.4, 51.2)).jsonObject["geometry"]!!.jsonObject["type"]!!.jsonPrimitive.content,
        )
    }

    @Test
    fun afslagen() {
        assertEquals(Turn.DEPART, Turn.of(1))
        assertEquals(Turn.LEFT, Turn.of(15))
        assertEquals(Turn.SLIGHT_RIGHT, Turn.of(9))
        assertEquals(Turn.ROUNDABOUT_ENTER, Turn.of(26))
        assertEquals(Turn.DESTINATION, Turn.of(4))
        assertEquals(Turn.UNKNOWN, Turn.of(99))
        assertEquals("left", Turn.of(14).icon)
        assertEquals("slight_right", Turn.of(20).icon)
        assertEquals("destination", Turn.of(6).icon)
        assertEquals("straight", Turn.of(8).icon)
        // Elk icoon bestaat als ic_turn_<naam>.xml
        val res = java.io.File("src/main/res/drawable").takeIf { it.isDirectory } ?: java.io.File("app/src/main/res/drawable")
        Turn.values().map { it.icon }.toSet().forEach { assertTrue(it, java.io.File(res, "ic_turn_$it.xml").isFile) }
    }
}
