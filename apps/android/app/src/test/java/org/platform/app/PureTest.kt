package org.platform.app

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.platform.app.api.AudioTrack
import org.platform.app.api.Card
import org.platform.app.api.CardProgress
import org.platform.app.api.ShowSeason
import org.platform.app.api.ClientProfile
import org.platform.app.api.PlayOut
import org.platform.app.api.PlayIn
import org.platform.app.find.DeviceState
import org.platform.app.find.FindApi
import org.platform.app.find.FindCommand
import org.platform.app.find.FindPrefs
import org.platform.app.find.FindReport
import org.platform.app.find.Fix
import org.platform.app.find.Locator
import org.platform.app.find.SseEvent
import org.platform.app.find.SseReader
import org.platform.app.media.Offline
import org.platform.app.live.clockOf
import org.platform.app.media.audioLabel
import org.platform.app.media.offsetLabel
import org.platform.app.media.shiftVtt
import org.platform.app.media.posterState
import org.platform.app.media.timeLabel
import org.platform.app.media.creditsStarted
import org.platform.app.media.defaultQuality
import org.platform.app.media.doubleTapTarget
import org.platform.app.media.nextEpisode
import org.platform.app.media.retryDelayMs
import org.platform.app.music.nextRepeat
import org.platform.app.music.queueIndex
import org.platform.app.music.sleepMinutesLeft
import org.platform.app.ui.challengeOf
import org.platform.app.ui.sortFiles
import org.platform.app.media.addRecent
import org.platform.app.ui.fileSearchPath
import org.platform.app.ui.uploadNote
import org.platform.app.ui.UploadResult
import org.platform.app.ui.safeFileName
import org.platform.app.ui.canEditOnWeb
import org.platform.app.ui.imageKey
import org.platform.app.ui.playbackError
import org.platform.app.ui.randomToken
import org.platform.app.ui.startUrl
import org.platform.app.ui.insecureServer
import org.platform.app.ui.isUpdate
import org.platform.app.ui.newer
import org.platform.app.ui.sha256

/** Tests op de JVM (geen toestel nodig): de stukken zonder Android. */
class PureTest {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true }

    @Test
    fun versiesVergelijken() {
        assertTrue(newer("0.2.0", "0.1.0"))
        assertTrue(newer("0.10.0", "0.9.9"))
        assertTrue(newer("v1.0.0", "0.9.0"))
        assertFalse(newer("0.2.0", "0.2.0"))
        assertFalse(newer("0.1.9", "0.2.0"))
        assertFalse(newer("0.2.0-rc1", "0.2.0"))
    }

    @Test
    fun updateAlleenMetEenHogereVersionCode() {
        // 14/12: het label heeft de code erachter; een oudere build is nooit een update
        assertFalse(isUpdate("0.7.2+67", "0.8.0", 69))
        assertFalse(isUpdate("0.8.0+69", "0.8.0", 69))
        assertTrue(isUpdate("0.8.0+70", "0.8.0", 69))
        assertTrue(isUpdate("0.8.1+70", "0.8.0", 69))
        // Een label zonder code (ouder platform): de versie zoals vroeger
        assertTrue(isUpdate("0.8.1", "0.8.0", 69))
        assertFalse(isUpdate("0.7.2", "0.8.0", 69))
    }

    @Test
    fun hetGewoneProfielStuurtAlleenBaseEnClient() {
        // De server neemt voor de rest het basisprofiel android-exo: niets anders meesturen
        val out = json.encodeToString(PlayIn.serializer(), PlayIn())
        assertFalse(out, out.contains("\"engines\""))
        assertFalse(out, out.contains("\"file\""))
        assertFalse(out, out.contains("\"codecs\""))
        assertTrue(out, out.contains("\"base\":\"android-exo\""))
    }

    @Test
    fun hetProfielVoorDeChromecastIsAltijdHls() {
        val out = json.encodeToString(ClientProfile.serializer(), ClientProfile.chromecast())
        assertTrue(out, out.contains("\"file\":[]"))
        assertTrue(out, out.contains("\"native_hls\":true"))
        assertTrue(out, out.contains("\"name\":\"chromecast\""))
        assertTrue(out, out.contains("avc1.640028"))
    }

    @Test
    fun audioLabels() {
        assertEquals("Commentaar (AC3 5.1)", audioLabel(AudioTrack(index = 2, title = "Commentaar", codec = "ac3", channels = 6), 2))
        assertEquals("Spoor 3", audioLabel(AudioTrack(index = 4), 3))
    }

    @Test
    fun sha256VanDeDownload() {
        // De bekende testvector, en een stroom groter dan de buffer van 64 KB
        assertEquals(
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            sha256("abc".byteInputStream()),
        )
        assertEquals(64, sha256(ByteArray(200_000) { (it % 251).toByte() }.inputStream()).length)
    }

    @Test
    fun httpNaarEenPubliekAdresIsOnveilig() {
        assertTrue(insecureServer("http://media.jbogaert.be"))
        assertTrue(insecureServer("http://81.82.83.84:8080"))
        assertTrue(insecureServer("http://172.32.0.1"))
        assertFalse(insecureServer("https://media.jbogaert.be"))
        assertFalse(insecureServer("http://192.168.10.146"))
        assertFalse(insecureServer("http://10.0.0.5:8080"))
        assertFalse(insecureServer("http://172.20.1.1"))
        assertFalse(insecureServer("http://100.101.102.103"))
        assertFalse(insecureServer("http://localhost:8000"))
        assertFalse(insecureServer("http://nas"))
        assertFalse(insecureServer("http://platform.lan"))
        assertFalse(insecureServer("http://[fd00::1]"))
        assertFalse(insecureServer("geen adres"))
    }

    @Test
    fun offlineWachtrij() {
        val start = java.time.Instant.parse("2026-11-30T20:00:00Z")
        assertNull(Offline.entry(1_000, 0, start, 5))
        // Midden in de film: stop op die plek, seq = het tijdstip
        val mid = Offline.progressOf(Offline.entry(600_000, 5_400_000, start, 42)!!, "tel-offline")!!
        assertEquals(600_000L, mid.position_ms)
        assertEquals("stop", mid.event)
        assertEquals(42L, mid.seq)
        assertEquals("2026-11-30T20:00:00Z", mid.started_at)
        assertEquals("tel-offline", mid.origin)
        // In de laatste minuut: gezien, op het einde
        val end = Offline.progressOf(Offline.entry(5_350_000, 5_400_000, start, 43)!!, "x")!!
        assertEquals("end", end.event)
        assertEquals(5_400_000L, end.position_ms)
        // Kapotte regel, te lange origin
        assertNull(Offline.progressOf("{kapot", "x"))
        assertEquals(64, Offline.progressOf(Offline.entry(1, 100_000, start, 1)!!, "o".repeat(80))!!.origin.length)
        assertTrue(Offline.dropAfter(404))
        assertTrue(Offline.dropAfter(410))
        assertFalse(Offline.dropAfter(500))
        assertFalse(Offline.dropAfter(401))
    }

    @Test
    fun herhalenRondgaan() {
        val off = androidx.media3.common.Player.REPEAT_MODE_OFF
        val all = androidx.media3.common.Player.REPEAT_MODE_ALL
        val one = androidx.media3.common.Player.REPEAT_MODE_ONE
        assertEquals(all, nextRepeat(off))
        assertEquals(one, nextRepeat(all))
        assertEquals(off, nextRepeat(one))
    }

    @Test
    fun posterSleutelZonderHandtekening() {
        // exp en sig wisselen, het plaatje (sha in het pad) niet: dezelfde sleutel
        val a = "https://p.example/api/v1/media/art/ab12/w512.webp?exp=100&sig=xyz"
        val b = "https://p.example/api/v1/media/art/ab12/w512.webp?exp=200&sig=klm"
        assertEquals(imageKey(a), imageKey(b))
        assertEquals("https://p.example/api/v1/media/art/ab12/w512.webp", imageKey(a))
        // v (PDF-generatie) hoort bij de inhoud en blijft
        assertEquals("/api/v1/previews/ab/256.webp?v=3", imageKey("/api/v1/previews/ab/256.webp?exp=1&v=3&sig=s"))
        assertEquals("/zonder/query.png", imageKey("/zonder/query.png"))
    }

    @Test
    fun herstelDrieKeer() {
        assertEquals(1_000L, retryDelayMs(1))
        assertEquals(6_000L, retryDelayMs(3))
        assertNull(retryDelayMs(4))
    }

    @Test
    fun dubbeltikSpoelen() {
        // Links terug, rechts vooruit, midden niets; nooit voor 0 of voorbij het einde
        assertEquals(20_000L, doubleTapTarget(10f, 900, 30_000, 60_000))
        assertEquals(40_000L, doubleTapTarget(800f, 900, 30_000, 60_000))
        assertNull(doubleTapTarget(450f, 900, 30_000, 60_000))
        assertEquals(0L, doubleTapTarget(10f, 900, 4_000, 60_000))
        assertEquals(60_000L, doubleTapTarget(800f, 900, 55_000, 60_000))
        assertEquals(40_000L, doubleTapTarget(800f, 900, 30_000, -1))
    }

    @Test
    fun volgendeAflevering() {
        fun ep(id: String?, s: Int, e: Int) = Card(node_id = id, title = "S${s}E$e", kind = "episode", season = s, episode = e)
        val seasons = listOf(
            ShowSeason(1, listOf(ep("a", 1, 1), ep("b", 1, 2))),
            ShowSeason(2, listOf(ep(null, 2, 1), ep("c", 2, 2))),
        )
        assertEquals("b", nextEpisode(seasons, "a")?.node_id)
        // Over het seizoen heen, en een aflevering zonder bestand overslaan
        assertEquals("c", nextEpisode(seasons, "b")?.node_id)
        assertNull(nextEpisode(seasons, "c"))
        assertNull(nextEpisode(seasons, "x"))
    }

    @Test
    fun slaaptimerMinuten() {
        assertEquals(15, sleepMinutesLeft(15 * 60_000L, 0))
        assertEquals(1, sleepMinutesLeft(10_000L, 0))
        assertEquals(0, sleepMinutesLeft(5, 10))
    }

    @Test
    fun kwaliteitOpMobieleData() {
        assertEquals(720, defaultQuality(metered = true, mobileLimit = true)?.content?.toInt())
        assertNull(defaultQuality(metered = true, mobileLimit = false))
        assertNull(defaultQuality(metered = false, mobileLimit = true))
    }

    @Test
    fun aftitelingBegonnen() {
        assertTrue(creditsStarted(50_000, 51_000, 60_000))
        assertFalse(creditsStarted(50_000, 49_000, 60_000))
        assertFalse(creditsStarted(null, 59_000, 60_000))
        // De laatste 2 s: dat doet het einde
        assertFalse(creditsStarted(50_000, 58_500, 60_000))
    }

    @Test
    fun tijdLabel() {
        assertEquals("4:05", timeLabel(245_000))
        assertEquals("1:02:03", timeLabel(3_723_000))
        assertEquals("0:00", timeLabel(-5))
    }

    @Test
    fun seizoenDownloaden() {
        fun ep(id: String?, watched: Boolean) = Card(node_id = id, title = "x", kind = "episode", watched = watched)
        val season = listOf(ep("a", true), ep("b", false), ep(null, false), ep("c", false))
        assertEquals(listOf("b", "c"), Offline.seasonToDownload(season).map { it.node_id })
        // Alles gezien: het hele seizoen (met bestand)
        assertEquals(listOf("a"), Offline.seasonToDownload(listOf(ep("a", true), ep(null, true))).map { it.node_id })
    }

    @Test
    fun posterVoorTalkBack() {
        assertEquals(true to 100, posterState(Card(node_id = "a", title = "x", kind = "movie", watched = true)))
        assertEquals(false to 25, posterState(Card(node_id = "a", title = "x", kind = "movie", progress = CardProgress(250, 1000))))
        assertNull(posterState(Card(node_id = "a", title = "x", kind = "movie")))
    }

    @Test
    fun uurVanDeGids() {
        val brussel = java.time.ZoneId.of("Europe/Brussels")
        assertEquals("21:30", clockOf("2026-11-30T20:30:00Z", brussel))
        assertEquals("21:30", clockOf("2026-11-30T20:30:00+00:00", brussel))
        assertNull(clockOf("geen tijd", brussel))
    }

    @Test
    fun pkceVoorSso() {
        // Het voorbeeld uit RFC 7636, bijlage B
        assertEquals("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", challengeOf("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"))
        val v = randomToken(48)
        assertEquals(64, v.length)
        assertTrue(v.matches(Regex("[A-Za-z0-9_-]+")))
        assertEquals(43, challengeOf(v).length)
        assertEquals(
            "https://p.example/api/v1/auth/oidc/start?app=android&challenge=c&state=s",
            startUrl("https://p.example/", "c", "s"),
        )
    }

    @Test
    fun ondertitelVerschuiven() {
        val vtt = "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500 line:90%\nHallo\n\n02:03.000 --> 02:04.000\nDaar"
        val later = shiftVtt(vtt, 1500)
        assertTrue(later.contains("00:00:02.500 --> 00:00:04.000 line:90%"))
        assertTrue(later.contains("00:02:04.500 --> 00:02:05.500"))
        assertTrue(later.contains("Hallo"))
        // Vroeger dan 0: wordt 0
        assertTrue(shiftVtt(vtt, -2000).contains("00:00:00.000 --> 00:00:00.500"))
        assertEquals("+1,25 s", offsetLabel(1250))
        assertEquals("−0,5 s", offsetLabel(-500))
        assertEquals("+2 s", offsetLabel(2000))
        assertEquals("0 s", offsetLabel(0))
    }

    @Test
    fun wachtrijPlek() {
        assertEquals(3, queueIndex(current = 2, count = 5, next = true))
        assertEquals(5, queueIndex(current = 2, count = 5, next = false))
        assertEquals(0, queueIndex(current = -1, count = 0, next = true))
    }

    @Test
    fun foutenVanDeSpeler() {
        val bad = androidx.media3.common.PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS
        assertEquals(R.string.play_err_session, playbackError(bad, 410))
        assertEquals(R.string.play_err_access, playbackError(bad, 403))
        assertEquals(R.string.play_err_server, playbackError(bad, 502))
        assertEquals(R.string.error_network, playbackError(androidx.media3.common.PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED, null))
        assertEquals(R.string.play_err_format, playbackError(androidx.media3.common.PlaybackException.ERROR_CODE_DECODING_FORMAT_UNSUPPORTED, null))
        assertEquals(R.string.play_err_other, playbackError(1000, null))
    }

    @Test
    fun geldigeNaam() {
        assertTrue(org.platform.app.ui.validName("Foto's 2026"))
        assertTrue(org.platform.app.ui.validName("  rapport.pdf "))
        assertFalse(org.platform.app.ui.validName("   "))
        assertFalse(org.platform.app.ui.validName(".."))
        assertFalse(org.platform.app.ui.validName("a/b"))
        assertFalse(org.platform.app.ui.validName("a\\b"))
        assertFalse(org.platform.app.ui.validName("tab\tnaam"))
        assertFalse(org.platform.app.ui.validName("x".repeat(256)))
    }

    @Test
    fun fotoOfNiet() {
        assertTrue(org.platform.app.ui.isPhoto("image/jpeg"))
        assertTrue(org.platform.app.ui.isPhoto("image/heic"))
        assertFalse(org.platform.app.ui.isPhoto("image/svg+xml"))
        assertFalse(org.platform.app.ui.isPhoto("application/pdf"))
        assertFalse(org.platform.app.ui.isPhoto(null))
    }

    @Test
    fun mapVanEenAlbum() {
        val id = "0000-aaaa-1111"
        assertEquals(id, org.platform.app.music.MusicOffline.safeId(id))
        // Nooit een pad uit een id
        assertEquals("etcpasswd", org.platform.app.music.MusicOffline.safeId("../etc/passwd"))
    }

    @Test
    fun zoekenOverAlles() {
        val films = org.platform.app.api.Library("f1", "Films", "movies", "r1")
        val muziek = org.platform.app.api.Library("m1", "Muziek", "music", "r2")
        assertEquals("/api/v1/media/libraries/f1/items?limit=20&q=de+nacht", org.platform.app.media.searchPath(films, "de nacht"))
        assertEquals("/api/v1/media/libraries/m1/albums?q=AC%2FDC", org.platform.app.media.searchPath(muziek, "AC/DC"))
    }

    @Test
    fun bekijkenInDeApp() {
        val v = { mime: String?, name: String, size: Long -> org.platform.app.ui.viewKind(mime, name, size) }
        assertEquals("pdf", v("application/pdf", "factuur.pdf", 3_000_000))
        assertEquals("pdf", v(null, "scan.PDF", 10))
        assertEquals(null, v("application/pdf", "groot.pdf", 200L * 1024 * 1024))
        assertEquals("text", v("text/plain", "notitie.txt", 100))
        assertEquals("text", v("application/octet-stream", "config.yml", 100))
        assertEquals("text", v("application/json", "data", 100))
        assertEquals(null, v("text/plain", "enorm.log", 3L * 1024 * 1024))
        assertEquals(null, v("image/jpeg", "foto.jpg", 100))
    }

    @Test
    fun voortgangVanEenUpload() {
        assertEquals(0f, org.platform.app.ui.uploadFraction(10, -1))
        assertEquals(0.5f, org.platform.app.ui.uploadFraction(50, 100))
        assertEquals(1f, org.platform.app.ui.uploadFraction(150, 100))
    }

    @Test
    fun boomVoorDeAuto() {
        val t = org.platform.app.music.MusicTree
        assertEquals("root" to "", t.parse("root"))
        assertEquals("offline" to "", t.parse("offline"))
        assertEquals("lib" to "abc", t.parse("lib:abc"))
        assertEquals("album" to "x-1", t.parse("album:x-1"))
        assertEquals("track" to "0000-1111", t.parse("0000-1111"))
    }

    @Test
    fun widgetEnRoutes() {
        val film = org.platform.app.api.Card(node_id = "n", title = "Nemo", kind = "movie",
            progress = org.platform.app.api.CardProgress(position_ms = 30_000, duration_ms = 120_000))
        assertEquals("Nemo · 25%", widgetLine(film))
        val ep = org.platform.app.api.Card(node_id = "e", title = "Serie", kind = "episode", season = 2, episode = 5)
        assertEquals("Serie · S02E05", widgetLine(ep))
        assertEquals("music", allowedRoute("music"))
        assertEquals("play/0000000a-0000-0000-0000-000000000001", allowedRoute("play/0000000a-0000-0000-0000-000000000001"))
        assertEquals("meldingen", allowedRoute("meldingen"))
        assertEquals("navigatie", allowedRoute("navigatie"))
        assertEquals("assistent", allowedRoute("assistent"))
        assertEquals("chat", allowedRoute("chat"))
        assertEquals("jarvis", allowedRoute("jarvis"))
        assertEquals("jarvis_praat", allowedRoute("jarvis_praat"))
        assertEquals("jarvis_praat", assistRoute("android.intent.action.ASSIST"))
        assertEquals("jarvis_praat", assistRoute("android.intent.action.VOICE_COMMAND"))
        assertNull(assistRoute("org.platform.app.OPEN"))
        assertNull(assistRoute(null))
        assertNull(allowedRoute("files/../x"))
        assertNull(allowedRoute("play/abc"))
        assertNull(allowedRoute(null))
    }

    @Test
    fun vergrendelen() {
        val lock = org.platform.app.ui.AppLock
        assertTrue(lock.needsUnlock(0, 0, 1_000))  // nog nooit ontgrendeld
        assertFalse(lock.needsUnlock(1_000, 0, 5_000))  // niet weg geweest
        assertFalse(lock.needsUnlock(1_000, 2_000, 50_000))  // 48 s weg: binnen de minuut
        assertTrue(lock.needsUnlock(1_000, 2_000, 70_000))  // 68 s weg
        assertFalse(lock.needsUnlock(10_000, 2_000, 90_000))  // weg geweest vóór het ontgrendelen
    }

    @Test
    fun linkOpnieuwGebruiken() {
        fun link(perm: String = "read", expires: String? = null, pw: Boolean = false, url: String = "/s/a") =
            org.platform.app.api.ShareOut(id = url, type = "link", permission = perm, expires_at = expires,
                link = org.platform.app.api.ShareLink(url = url, has_password = pw))
        val user = org.platform.app.api.ShareOut(id = "u", type = "user", permission = "read")
        assertNull(org.platform.app.ui.reusableLink(emptyList()))
        assertNull(org.platform.app.ui.reusableLink(listOf(user, link(perm = "upload"), link(pw = true), link(expires = "2027-01-01T00:00:00Z"))))
        assertEquals("/s/b", org.platform.app.ui.reusableLink(listOf(user, link(pw = true), link(url = "/s/b"), link(url = "/s/c"))))
    }

    @Test
    fun bestandenSorteren() {
        fun f(name: String, kind: String = "file", size: Long = 0, at: String? = null) =
            org.platform.app.api.FileNode(id = name, name = name, kind = kind, size = size, modified_at = at)
        val list = listOf(
            f("B", "dir", at = "2026-01-01T00:00:00Z"), f("a", "dir", at = "2026-06-01T00:00:00Z"),
            f("x.txt", size = 10, at = "2026-03-01T00:00:00Z"), f("y.txt", size = 99, at = "2026-02-01T00:00:00Z"),
            f("z.txt", size = 10, at = null),
        )
        val sort = ::sortFiles
        assertEquals(list, sort(list, "name"))
        assertEquals(listOf("a", "B", "x.txt", "y.txt", "z.txt"), sort(list, "date").map { it.name })
        assertEquals(listOf("B", "a", "y.txt", "x.txt", "z.txt"), sort(list, "size").map { it.name })
    }

    @Test
    fun recentGezocht() {
        val add = ::addRecent
        assertEquals(listOf("nemo"), add(emptyList(), " nemo ", 5))
        assertEquals(listOf("Nemo", "up"), add(listOf("up", "nemo"), "Nemo", 5))
        assertEquals(listOf("up"), add(listOf("up"), "  ", 5))
        assertEquals(listOf("f", "a", "b", "c", "d"), add(listOf("a", "b", "c", "d", "e"), "f", 5))
        assertEquals(listOf("a b"), add(emptyList(), "a\nb", 5))
    }

    @Test
    fun gedeeldMetMij() {
        fun item(kind: String, name: String, mime: String? = null) = org.platform.app.api.SharedItem(
            share_id = "s", permission = "read",
            node = org.platform.app.api.FileNode(id = "n1", name = name, kind = kind, mime = mime, size = 10),
        )
        assertEquals("files/n1", org.platform.app.ui.sharedRoute(item("dir", "Vakantie")))
        assertNull(org.platform.app.ui.sharedRoute(item("file", "foto.zip", "application/zip")))
    }

    @Test
    fun prullenbakDatum() {
        val zone = java.time.ZoneId.of("Europe/Brussels")
        val nl = java.util.Locale("nl", "BE")
        assertTrue(org.platform.app.ui.deletedLabel("2026-11-30T20:15:00Z", zone, nl).contains("21:15"))
        assertEquals("", org.platform.app.ui.deletedLabel(null, zone, nl))
        assertEquals("", org.platform.app.ui.deletedLabel("gisteren", zone, nl))
    }

    @Test
    fun vervaldatumVanEenLink() {
        val now = java.time.Instant.parse("2026-11-30T20:00:00Z")
        assertNull(org.platform.app.ui.expiryIso(null, now))
        assertEquals("2026-12-01T20:00:00Z", org.platform.app.ui.expiryIso(1, now))
        assertEquals("2026-12-07T20:00:00Z", org.platform.app.ui.expiryIso(7, now))
        assertEquals(listOf(null, 1, 7), org.platform.app.ui.LINK_DAYS)
    }

    @Test
    fun bestandenZoeken() {
        val path = ::fileSearchPath
        assertEquals("/api/v1/search?limit=30&q=plan+a", path(" plan a ", null, null))
        assertEquals("/api/v1/search?limit=30&q=x&in=m1", path("x", "m1", null))
        val page = org.platform.app.api.FileSearchPage(more = true, offset = 0)
        assertEquals("/api/v1/search?limit=30&q=x&offset=30", path("x", null, page))
        assertEquals("/api/v1/search?limit=30&q=x&after=99", path("x", null, page.copy(after = 99)))
        assertNull(path("x", null, page.copy(more = false)))
        assertNull(path("x", null, page.copy(offset = 990)))
    }

    @Test
    fun meldingNaEenUpload() {
        val note = ::uploadNote
        val res = ::UploadResult
        assertNull(note(res(0, 2, null), null))  // alles gestopt: niets melden
        assertEquals(org.platform.app.ui.UploadNote.Done(3, null), note(res(3, 0, null), null))
        assertEquals(org.platform.app.ui.UploadNote.Done(1, "Gedeeld vanaf Android"), note(res(1, 1, null), "Gedeeld vanaf Android"))
        assertEquals(org.platform.app.ui.UploadNote.Failed("weg"), note(res(2, 0, "weg"), null))
    }

    @Test
    fun mapErboven() {
        fun d(id: String) = org.platform.app.api.FileNode(id = id, name = id, kind = "dir")
        val root = org.platform.app.api.Listing(folder = d("r"), path = listOf(d("r")))
        assertNull(org.platform.app.ui.parentOf(root))
        val deep = org.platform.app.api.Listing(folder = d("b"), path = listOf(d("r"), d("a"), d("b")))
        assertEquals("a", org.platform.app.ui.parentOf(deep))
    }

    @Test
    fun veiligeNaam() {
        val safe = ::safeFileName
        assertEquals("offerte.docx", safe("offerte.docx"))
        assertEquals("a_b_c.txt", safe("a/b\\c.txt"))
        assertEquals("bestand", safe("  "))
        assertEquals("verborgen", safe(".verborgen"))
        assertEquals(120, safe("x".repeat(300)).length)
    }

    @Test
    fun miniaturenVragen() {
        fun f(id: String, mime: String?, kind: String = "file") = org.platform.app.api.FileNode(id = id, name = id, kind = kind, mime = mime)
        val list = listOf(f("a", "image/jpeg"), f("b", "image/svg+xml"), f("c", "application/pdf"), f("d", null, "dir"), f("e", "image/png"))
        assertEquals(listOf("a", "e"), org.platform.app.ui.photosToAsk(list, emptySet()))
        assertEquals(listOf("e"), org.platform.app.ui.photosToAsk(list, setOf("a")))
        val many = (1..600).map { f("p$it", "image/jpeg") }
        assertEquals(500, org.platform.app.ui.photosToAsk(many, emptySet()).size)
    }

    @Test
    fun bewerkenInDeBrowser() {
        val on = org.platform.app.api.OfficeStatus(enabled = true, editing = true, edit_formats = listOf("docx", "xlsx", "pptx"), max_bytes = 1000)
        fun f(name: String, size: Long = 10, perm: String = "owner") = org.platform.app.api.FileNode(id = "x", name = name, kind = "file", size = size, permission = perm)
        val can = ::canEditOnWeb
        assertTrue(can(f("Plan.DOCX"), on))
        assertFalse(can(f("plan.odt"), on))
        assertFalse(can(f("plan.docx", size = 2000), on))
        assertFalse(can(f("plan.docx", perm = "read"), on))
        assertFalse(can(f("plan.docx"), on.copy(enabled = false)))
        assertFalse(can(f("plan.docx"), null))
    }

    @Test
    fun toestelZoekenSse() {
        val r = SseReader()
        assertNull(r.line("retry: 10000"))
        assertNull(r.line(""))
        assertNull(r.line(": ping"))
        assertNull(r.line(""))
        assertNull(r.line("event: opdracht"))
        assertNull(r.line("data: {\"id\":\"1\"}"))
        assertEquals(SseEvent("opdracht", "{\"id\":\"1\"}"), r.line(""))
        assertNull(r.line("data: a"))
        assertNull(r.line("data:b"))
        assertEquals(SseEvent("message", "a\nb"), r.line(""))
        assertNull(r.line("event: uit"))
        assertNull(r.line("data: {}"))
        assertEquals(SseEvent("uit", "{}"), r.line(""))
    }

    @Test
    fun toestelZoekenOpdrachtEnMelding() {
        val c = FindApi.json.decodeFromString(
            FindCommand.serializer(),
            """{"id":"7","kind":"ring","message":"Bel me","created_at":"2026-12-07T14:00:00Z","extra":1}""",
        )
        assertEquals(FindCommand("7", "ring", "Bel me", "2026-12-07T14:00:00Z"), c)
        // Zonder plek: geen lat/lon in de JSON (de server wil ze samen of niet)
        val text = FindApi.json.encodeToString(FindReport.serializer(), FindReport(battery = 50, reason = "locate", problem = "no_fix"))
        assertFalse(text.contains("\"lat\""))
        assertFalse(text.contains("\"lon\""))
        assertTrue(text.contains("\"reason\":\"locate\""))
        assertTrue(text.contains("\"battery\":50"))
        assertTrue(text.contains("\"problem\":\"no_fix\""))
    }

    @Test
    fun toestelZoekenHulp() {
        assertEquals(15, FindPrefs.interval(1))
        assertEquals(15, FindPrefs.interval(15))
        assertEquals(30, FindPrefs.interval(16))
        assertEquals(60, FindPrefs.interval(45))
        assertEquals(60, FindPrefs.interval(600))

        fun fix(acc: Float?, t: Long) = Fix(51.0, 4.0, acc, null, null, null, "gps", t)
        assertNull(Locator.best(emptyList()))
        // De nauwkeurigste van de verse plekken
        assertEquals(fix(10f, 100_000), Locator.best(listOf(fix(50f, 200_000), fix(10f, 100_000))))
        // Een oude nauwkeurige plek telt niet (meer dan 2 minuten ouder dan de nieuwste)
        assertEquals(fix(80f, 500_000), Locator.best(listOf(fix(5f, 100_000), fix(80f, 500_000))))
        // Zonder nauwkeurigheid achteraan
        assertEquals(fix(30f, 0), Locator.best(listOf(fix(null, 0), fix(30f, 0))))

        assertEquals("Google Pixel 8", DeviceState.modelName("Google", "Pixel 8"))
        assertEquals("Samsung SM-S911B", DeviceState.modelName("samsung", "SM-S911B"))
        assertEquals("OnePlus 12", DeviceState.modelName("OnePlus", "OnePlus 12"))
        assertEquals("X", DeviceState.modelName("", "X"))
        assertEquals("Fairphone", DeviceState.modelName("Fairphone", ""))

        assertTrue(FindApi.gone(401, """{"detail": {"code": "toestel_token", "message": "Onbekend toestel"}}"""))
        assertFalse(FindApi.gone(401, """{"detail": {"code": "token_expired"}}"""))
        assertFalse(FindApi.gone(404, """{"detail": {"code": "toestel_token"}}"""))
    }

    @Test
    fun meldingscentrum() {
        val m = org.platform.app.meldingen.Meldingen
        assertEquals(m.URGENT, m.channelFor(5))
        assertEquals(m.HOOG, m.channelFor(4))
        assertEquals(m.LAAG, m.channelFor(3))
        assertEquals(m.LAAG, m.channelFor(2))
        assertNull(m.channelFor(1))
        val p = org.platform.app.meldingen.MProbleem(id = "a", priority = 5, open = true, unread = true)
        assertEquals(org.platform.app.meldingen.Actie.Melden(m.URGENT), m.actie(p))
        // Opgelost: de melding weg; gelezen: niets; gelukt (1): nooit een melding
        assertEquals(org.platform.app.meldingen.Actie.Weghalen, m.actie(p.copy(open = false)))
        assertEquals(org.platform.app.meldingen.Actie.Niets, m.actie(p.copy(unread = false)))
        assertEquals(org.platform.app.meldingen.Actie.Niets, m.actie(p.copy(priority = 1, open = false)))
        assertEquals(m.noteId("a"), m.noteId("a"))
        // 0.8.3: een kanaal dat deze telefoon niet volgt, geeft geen nieuwe melding; opgelost
        // haalt een oude wel weg. Prio 5 heeft een eigen Android-kanaal (alarmgeluid, Niet storen)
        assertEquals(org.platform.app.meldingen.Actie.Niets, m.actie(p, followed = false))
        assertEquals(org.platform.app.meldingen.Actie.Weghalen, m.actie(p.copy(open = false), followed = false))
        assertEquals(org.platform.app.meldingen.Actie.Melden(m.LAAG), m.actie(p.copy(priority = 3)))
        assertEquals("meldingen_plat", m.URGENT)
        val json = Json { ignoreUnknownKeys = true }
        val items = json.decodeFromString(
            org.platform.app.meldingen.MProblemen.serializer(),
            """{"items":[{"id":"x","kanaal":"media","priority":4,"open":true,"unread":true,"tags":[],"count":2}]}""",
        ).items
        assertEquals(4, items[0].priority)
        assertEquals(2, items[0].count)
        assertEquals("", org.platform.app.meldingen.meldTime("geen tijd"))
    }

    @Test
    fun afspeeldiagnoseVanDeApp() {
        // 0.8.4: de i-knop van de Android-app, uit PlayOut (server) en ExoPlayer
        val out = json.decodeFromString(
            PlayOut.serializer(),
            """{"sid":"x","mode":"remux","reasons":["container","audio_codec"],"urls":{"master":"master.m3u8"},
               "mime":"video/mp4; codecs=\"avc1.640028, mp4a.40.2\"","duration_ms":1000,"started_at":"t",
               "source":{"container":"matroska","video":"avc1.640028","audio":"ac-3","audio_channels":6}}""",
        )
        val exo = org.platform.app.media.ExoDiag(
            videoMime = "video/avc", width = 1920, height = 1080, bitrate = 8_000_000,
            audioMime = "audio/mp4a-latm", audioChannels = 2, videoDecoder = "c2.qti.avc.decoder", dropped = 3, ttffMs = 1234,
        )
        val rows = org.platform.app.media.playDiagRows(out, casting = false, exo = exo, device = "Pixel 8").toMap()
        assertEquals("ExoPlayer", rows[org.platform.app.media.DiagKey.ENGINE])
        assertEquals("remux", rows[org.platform.app.media.DiagKey.MODE])
        assertEquals("container, audio_codec", rows[org.platform.app.media.DiagKey.REASONS])
        assertEquals("ac-3 (6 kan.)", rows[org.platform.app.media.DiagKey.AUDIO])
        assertEquals("c2.qti.avc.decoder (video/avc)", rows[org.platform.app.media.DiagKey.DECODER_VIDEO])
        assertEquals("1920×1080 · 8.0 Mbit/s", rows[org.platform.app.media.DiagKey.PICTURE])
        assertEquals("3", rows[org.platform.app.media.DiagKey.DROPPED])
        assertEquals("1.2 s", rows[org.platform.app.media.DiagKey.TTFF])
        assertEquals("-", rows[org.platform.app.media.DiagKey.ERROR])
        // Op de Chromecast: geen decoders van de telefoon; zonder sessie: streepjes
        val cast = org.platform.app.media.playDiagRows(out, casting = true, exo = exo, device = "d").toMap()
        assertEquals("Chromecast", cast[org.platform.app.media.DiagKey.ENGINE])
        assertNull(cast[org.platform.app.media.DiagKey.DECODER_VIDEO])
        val none = org.platform.app.media.playDiagRows(null, false, org.platform.app.media.ExoDiag(error = "ERROR_CODE_DECODING_FAILED"), "d").toMap()
        assertEquals("-", none[org.platform.app.media.DiagKey.MODE])
        assertEquals("ERROR_CODE_DECODING_FAILED", none[org.platform.app.media.DiagKey.ERROR])
        assertTrue(org.platform.app.media.playDiagText(listOf(org.platform.app.media.DiagKey.MODE to "remux")) { it.name } == "MODE: remux")
    }

    @Test
    fun tvMenuKeys() {
        // Menu (82) en Ondertitels/CC (175) openen het spelermenu; OK (23) en Terug (4) niet
        assertTrue(org.platform.app.ui.TvKeys.opensMenu(82))
        assertTrue(org.platform.app.ui.TvKeys.opensMenu(175))
        assertFalse(org.platform.app.ui.TvKeys.opensMenu(23))
        assertFalse(org.platform.app.ui.TvKeys.opensMenu(4))
    }
}
