package org.platform.app

import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneOffset
import org.platform.app.api.AlbumDetail
import org.platform.app.api.Card
import org.platform.app.api.CardPage
import org.platform.app.api.LiveChannels
import org.platform.app.api.MediaProfiles
import org.platform.app.api.SubOffset
import org.platform.app.api.MediaHome
import org.platform.app.api.PlayOut
import org.platform.app.api.ShowDetail
import org.platform.app.live.clockOf
import org.platform.app.media.chapterAt
import org.platform.app.media.nextEpisode
import org.platform.app.media.qualityName

/**
 * Het contract met de server (0.2.18). De JSON in src/test/resources/api komt van de modellen
 * van de server (api/tests/test_app_contract.py controleert die kant); hier decodeert de app
 * ze met dezelfde instellingen als Api.json. Breekt de server de app, dan faalt een van beide.
 */
class ContractTest {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }

    private fun <T> read(name: String, strategy: DeserializationStrategy<T>): T {
        val text = javaClass.classLoader!!.getResource("api/$name.json")!!.readText()
        return json.decodeFromString(strategy, text)
    }

    @Test
    fun mediaHome() {
        val home = read("media_home", MediaHome.serializer())
        assertEquals("Films", home.libraries.single().name)
        assertEquals(60_000L, home.continue_.single().progress?.position_ms)
        assertEquals("episode", home.next_up.single().kind)
        assertEquals(1, home.library_rows.single().cards.size)
    }

    @Test
    fun kaartenEnSerie() {
        val page = read("card_page", CardPage.serializer())
        assertEquals("abc", page.next)
        assertTrue(page.items[1].watched)
        val show = read("show_detail", ShowDetail.serializer())
        assertEquals("Serie", show.show.title)
        // Seizoen null (absolute nummering) mag
        assertEquals(null, show.seasons[1].season)
        val first = show.seasons[0].episodes[0].node_id!!
        assertEquals(show.seasons[0].episodes[1].node_id, nextEpisode(show.seasons, first)?.node_id)
    }

    @Test
    fun afspelen() {
        val out = read("play_out", PlayOut.serializer())
        assertEquals("master.m3u8", out.urls.master)
        assertEquals(listOf(5000L, 65000L), out.intro_ms)
        assertEquals("burn", out.tracks.subtitles[1].state)
        assertEquals(1, out.tracks.audio.single().index)
        assertTrue(out.started_at.startsWith("2026-11-30"))
        // Kwaliteit: woorden en getallen door elkaar ("auto", 1080)
        assertEquals("auto", out.quality?.current?.content)
        assertEquals("Begin", out.chapters[0].title)
        assertEquals(1, chapterAt(out.chapters, 700_000))
        assertEquals("1080p", qualityName(out.quality!!.options[1]))
        // De i-knop (0.8.4): redenen en de bron
        assertEquals(listOf("container"), out.reasons)
        assertEquals("ac-3", out.source?.audio)
        assertEquals(6, out.source?.audio_channels)
    }

    @Test
    fun album() {
        val d = read("album_detail", AlbumDetail.serializer())
        assertEquals("Artiest", d.album.album_artist)
        assertEquals(1, d.tracks.single().track)
    }

    @Test
    fun item() {
        // De speler leest GET /media/items/{id} als Card: de extra velden vallen weg
        val card = read("item", Card.serializer())
        assertEquals("episode", card.kind)
        assertEquals(2, card.season)
        assertEquals(3, card.episode)
        assertEquals(2021, card.year)
        assertTrue(card.show_id != null)
    }

    @Test
    fun liveTv() {
        val live = read("live_channels", LiveChannels.serializer())
        assertTrue(live.configured)
        assertEquals(listOf("Nieuws"), live.groups)
        val een = live.channels[0]
        assertTrue(een.favorite)
        assertEquals("Journaal", een.now?.title)
        assertEquals("S1E2", een.next?.episode)
        assertEquals("19:45", clockOf(een.next!!.start, ZoneOffset.UTC))
        // Een zender zonder gids en zonder nummer
        assertEquals(null, live.channels[1].now)
        assertEquals(null, live.channels[1].number)
    }

    @Test
    fun profielen() {
        val p = read("profiles", MediaProfiles.serializer())
        assertEquals("self", p.current)
        assertTrue(p.can_manage)
        assertEquals(12, p.profiles[1].max_age)
        assertTrue(p.profiles[1].has_pin)
        assertEquals(null, p.profiles[0].max_age)
    }

    @Test
    fun ondertitelVertraging() {
        val o = read("sub_offset", SubOffset.serializer())
        assertEquals("e3", o.sub_id)
        assertEquals(-1250L, o.offset_ms)
        // Wat de app terugstuurt, heeft dezelfde velden (de serverkant kijkt het na)
        val sent = json.parseToJsonElement(json.encodeToString(SubOffset.serializer(), o)).toString()
        assertTrue(sent.contains("\"offset_ms\":-1250"))
    }

    @Test
    fun linkDelen() {
        val s = read("share_link", org.platform.app.api.ShareOut.serializer())
        assertEquals("link", s.type)
        assertEquals("read", s.permission)
        assertEquals(s.link!!.url, org.platform.app.ui.reusableLink(listOf(s)))
        assertTrue(s.link!!.url.startsWith("/s/"))
    }

    @Test
    fun gedeeldMetMij() {
        val s = read("shared_item", org.platform.app.api.SharedItem.serializer())
        assertEquals("dir", s.node.kind)
        assertEquals("read", s.node.permission)
        assertEquals("Ines", s.owner!!.display_name)
        assertEquals("files/${s.node.id}", org.platform.app.ui.sharedRoute(s))
    }

    @Test
    fun bestandenZoeken() {
        val p = read("file_search", org.platform.app.api.FileSearchPage.serializer())
        val hit = p.results.single()
        assertEquals("offerte.pdf", hit.node.name)
        assertEquals("Jonas / Werk", org.platform.app.ui.hitWhere(hit))
        assertEquals("de offerte", hit.snippet!!.joinToString("") { it.t })
        assertEquals("/api/v1/search?limit=30&q=offerte&after=4242", org.platform.app.ui.fileSearchPath("offerte", null, p))
    }

    @Test
    fun prullenbakEnVersies() {
        val n = read("trash_node", org.platform.app.api.FileNode.serializer())
        assertEquals("2026-11-30T20:15:00Z", n.deleted_at)
        val v = read("version", org.platform.app.api.VersionOut.serializer())
        assertEquals(2048L, v.size)
        assertEquals("Ines", v.replaced_by!!.display_name)
        assertTrue(org.platform.app.ui.versionLine(v).endsWith("2 kB · Ines"))
    }
}
