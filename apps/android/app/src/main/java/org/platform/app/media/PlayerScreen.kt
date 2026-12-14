package org.platform.app.media

import android.app.Activity
import android.content.Context
import android.content.pm.ActivityInfo
import android.net.Uri
import android.view.View
import android.view.WindowManager
import androidx.annotation.OptIn
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Subtitles
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.cast.CastPlayer
import androidx.media3.cast.SessionAvailabilityListener
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import androidx.media3.ui.SubtitleView
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.AudioTrack
import org.platform.app.api.Card
import org.platform.app.api.Chapter
import org.platform.app.api.ClientProfile
import org.platform.app.api.PlayIn
import org.platform.app.api.PlayOut
import org.platform.app.api.ProgressIn
import org.platform.app.api.ShowDetail
import org.platform.app.api.SubOffset
import org.platform.app.api.ShowSeason
import org.platform.app.api.SubtitleTrack
import org.platform.app.ui.Pip
import org.platform.app.ui.PipVideo
import org.platform.app.ui.TvKeys
import org.platform.app.ui.isTv
import org.platform.app.ui.errorText

/** Wat de kijker laatst koos (taal van audio en ondertitels), voor de volgende film. */
class PlayerPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("player", Context.MODE_PRIVATE)

    /** De taal van het audiospoor, of null: wat het bestand als standaard heeft. */
    var audioLang: String?
        get() = prefs.getString("audio_lang", null)
        set(v) = prefs.edit().putString("audio_lang", v).apply()

    /** De taal van de ondertitels, "off" (uit) of null: zoals het bestand zegt. */
    var subLang: String?
        get() = prefs.getString("sub_lang", null)
        set(v) = prefs.edit().putString("sub_lang", v).apply()

    /** Grootte van de ondertitels t.o.v. de standaard (0.2.9): 0.75, 1, 1.35 of 1.75. */
    var subSize: Float
        get() = prefs.getFloat("sub_size", 1f)
        set(v) = prefs.edit().putFloat("sub_size", v).apply()

    /** Op mobiele data (een netwerk met een limiet) hooguit 720p, tenzij je zelf iets kiest (0.2.20). */
    var mobileLimit: Boolean
        get() = prefs.getBoolean("mobile_limit", true)
        set(v) = prefs.edit().putBoolean("mobile_limit", v).apply()

    /** Ondertitels op een donker vlak (beter leesbaar op lichte beelden) in plaats van met een rand. */
    var subBox: Boolean
        get() = prefs.getBoolean("sub_box", false)
        set(v) = prefs.edit().putBoolean("sub_box", v).apply()
}

/** De keuzes voor de grootte van de ondertitels, met hun naam (R.string). */
val SUB_SIZES = listOf(0.75f to R.string.subs_small, 1f to R.string.subs_normal, 1.35f to R.string.subs_large, 1.75f to R.string.subs_huge)

/** De stijl van de ondertitels in een PlayerView (ook offline): grootte en vlak of rand. */
@OptIn(UnstableApi::class)
fun styleSubtitles(view: PlayerView, size: Float, box: Boolean) {
    val sub = view.subtitleView ?: return
    sub.setFractionalTextSize(SubtitleView.DEFAULT_TEXT_SIZE_FRACTION * size)
    sub.setStyle(
        CaptionStyleCompat(
            android.graphics.Color.WHITE,
            if (box) 0xB3000000.toInt() else android.graphics.Color.TRANSPARENT,
            android.graphics.Color.TRANSPARENT,
            if (box) CaptionStyleCompat.EDGE_TYPE_NONE else CaptionStyleCompat.EDGE_TYPE_OUTLINE,
            android.graphics.Color.BLACK,
            null,
        ),
    )
}

/** De kwaliteit als je niets kiest: 720 op een netwerk met een limiet (als dat aan staat), anders null (auto). */
fun defaultQuality(metered: Boolean, mobileLimit: Boolean): JsonPrimitive? =
    if (metered && mobileLimit) JsonPrimitive(720) else null

/** De naam van een hoogte ("720p"), of null voor "auto" en "source" (die komen uit de strings). */
fun qualityName(q: JsonPrimitive): String? = q.intOrNull?.let { "${it}p" }

/**
 * Is de aftiteling begonnen? Op credits_ms van de server, maar niet in de laatste 2 s (dan doet het
 * einde het) en niet als credits_ms ontbreekt.
 */
fun creditsStarted(creditsMs: Long?, position: Long, duration: Long): Boolean {
    if (creditsMs == null || creditsMs <= 0 || position < creditsMs) return false
    return duration <= 0 || position < duration - 2_000
}

/** Het hoofdstuk waarin `position` valt (het laatste dat begonnen is), of -1. */
fun chapterAt(chapters: List<Chapter>, position: Long): Int = chapters.indexOfLast { it.start_ms <= position }

/** 1:02:03 of 4:05. */
fun timeLabel(ms: Long): String {
    val s = (ms / 1000).coerceAtLeast(0)
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}

/** "+1,25 s", "−0,5 s", "0 s". */
fun offsetLabel(ms: Long): String {
    if (ms == 0L) return "0 s"
    val sign = if (ms > 0) "+" else "−"
    val abs = kotlin.math.abs(ms)
    val text = if (abs % 1000 == 0L) "${abs / 1000}" else "%d,%s".format(abs / 1000, "%03d".format(abs % 1000).trimEnd('0'))
    return "$sign$text s"
}

private val VTT_TIME = Regex("(?:(\\d+):)?(\\d{2}):(\\d{2})\\.(\\d{3})")

private fun vttMs(m: MatchResult): Long {
    val (h, mi, s, ms) = m.destructured
    return (h.ifEmpty { "0" }.toLong() * 3600 + mi.toLong() * 60 + s.toLong()) * 1000 + ms.toLong()
}

private fun vttTime(ms: Long): String {
    val t = ms.coerceAtLeast(0)
    return "%02d:%02d:%02d.%03d".format(t / 3_600_000, t / 60_000 % 60, t / 1000 % 60, t % 1000)
}

/**
 * Een WebVTT met alle tijden `offsetMs` verschoven (positief: later). Alleen de regels met "-->";
 * een tijd voor 0 wordt 0. Een ondertitel die helemaal voor 0 valt, blijft (0 tot 0) en toont niet.
 */
fun shiftVtt(text: String, offsetMs: Long): String = text.lines().joinToString("\n") { line ->
    if ("-->" !in line) {
        line
    } else {
        val parts = line.split("-->", limit = 2)
        val start = VTT_TIME.find(parts[0])
        val end = VTT_TIME.find(parts[1])
        if (start == null || end == null) {
            line
        } else {
            val rest = parts[1].substring(end.range.last + 1)
            vttTime(vttMs(start) + offsetMs) + " --> " + vttTime(vttMs(end) + offsetMs) + rest
        }
    }
}

/** De ondertitel ophalen, verschuiven en als bestand in de cache zetten (voor ExoPlayer). */
private suspend fun shiftedSubtitle(app: PlatformApp, context: Context, url: String, sid: String, id: String, shift: Long): Uri =
    kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
        val text = app.api.http.newCall(okhttp3.Request.Builder().url(url).build()).execute().use { res ->
            check(res.isSuccessful) { "HTTP ${res.code}" }
            res.body!!.string()
        }
        val dir = java.io.File(context.cacheDir, "subs").apply { mkdirs() }
        // Oude bestanden opruimen (andere sessies)
        dir.listFiles()?.filter { System.currentTimeMillis() - it.lastModified() > 86_400_000 }?.forEach { it.delete() }
        val file = java.io.File(dir, "${sid.hashCode().toUInt()}-$id-$shift.vtt")
        file.writeText(shiftVtt(text, shift))
        Uri.fromFile(file)
    }

/** Seconden aftellen voor de volgende aflevering start. */
const val NEXT_SECONDS = 10

/** De aflevering na `node` in de volgorde van de serie (seizoenen zoals de server ze geeft), of null. */
fun nextEpisode(seasons: List<ShowSeason>, node: String): Card? {
    val all = seasons.flatMap { it.episodes }.filter { it.node_id != null }
    val i = all.indexOfFirst { it.node_id == node }
    return if (i >= 0) all.getOrNull(i + 1) else null
}

/** Wachten voor herstelpoging `attempt` (1, 2, 3): 1, 3 en 6 s; daarna null (opgeven). */
fun retryDelayMs(attempt: Int): Long? = when (attempt) {
    1 -> 1_000L
    2 -> 3_000L
    3 -> 6_000L
    else -> null
}

/** Het adres van een sessie: relatief aan /api/v1/stream/{sid}/ ("file", "master.m3u8"). */
fun streamUrl(app: PlatformApp, out: PlayOut): String {
    val url = out.urls.master ?: out.urls.file ?: out.urls.audio ?: error("Geen adres om af te spelen")
    return if (url.startsWith("/") || url.startsWith("http")) app.api.url(url)
    else app.api.url("/api/v1/stream/${out.sid}/$url")
}

fun audioLabel(t: AudioTrack, n: Int): String = buildString {
    append(t.title?.takeIf { it.isNotBlank() } ?: t.lang?.let { java.util.Locale(it).displayLanguage } ?: "Spoor $n")
    val ch = when (t.channels) {
        null -> null
        1 -> "mono"
        2 -> "stereo"
        6 -> "5.1"
        8 -> "7.1"
        else -> "${t.channels} kan."
    }
    val extra = listOfNotNull(t.codec.uppercase().takeIf { it.isNotBlank() }, ch).joinToString(" ")
    if (extra.isNotEmpty()) append(" ($extra)")
}

/**
 * Afspelen met Media3/ExoPlayer. POST /api/v1/media/{node}/play geeft de sessie: direct (het
 * bestand) of HLS (remux of transcode, master.m3u8). Het profiel "android-exo" staat op de
 * server; de stream-adressen hebben de sleutel in het pad en hebben geen login nodig.
 *
 * 0.2: de knop rechtsboven kiest het audiospoor en de ondertitels. Bij direct afspelen kiest
 * ExoPlayer zelf in het bestand; bij HLS (één audiospoor per sessie) vraagt de app een nieuwe
 * sessie met dat spoor (replace: de oude gaat dicht) op dezelfde plek. Een ondertitel als beeld
 * (PGS, VobSub: state "burn") brandt de server in. De keuze (taal) geldt ook voor de volgende
 * film. De cast-knop stuurt de film naar een Chromecast (Cast.kt).
 *
 * De voortgang gaat elke 10 s naar het platform, en bij pauze, stoppen en het einde.
 */
@OptIn(UnstableApi::class)
@Composable
fun PlayerScreen(app: PlatformApp, node: String, onDone: () -> Unit, onNext: ((String) -> Unit)? = null) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val prefs = remember { PlayerPrefs(context) }
    var subSize by remember { mutableStateOf(prefs.subSize) }
    var subBox by remember { mutableStateOf(prefs.subBox) }
    var play by remember(node) { mutableStateOf<PlayOut?>(null) }
    var error by remember(node) { mutableStateOf<Throwable?>(null) }
    var showSkip by remember { mutableStateOf(false) }
    var showTracks by remember { mutableStateOf(false) }
    var showChapters by remember { mutableStateOf(false) }
    // Afspeeldiagnose (i-knop, 0.8.4): wat ExoPlayer meldt, en wanneer de sessie begon (voor de
    // tijd tot het eerste beeld)
    var showDiag by remember { mutableStateOf(false) }
    var exo by remember(node) { mutableStateOf(ExoDiag()) }
    val loadAt = remember { java.util.concurrent.atomic.AtomicLong(0) }
    // Of de bediening van de speler nu te zien is: de knoppen rechtsboven (ondertitels,
    // hoofdstukken, casten) gaan mee weg, anders bleven ze altijd over het beeld staan
    var controlsShown by remember { mutableStateOf(true) }
    // Android TV (0.8.5): Menu of CC op de afstandsbediening opent het menu Ondertitels en audio
    val tv = remember { context.isTv() }
    DisposableEffect(Unit) {
        TvKeys.onMenu = { showTracks = true }
        onDispose { TvKeys.onMenu = null }
    }
    // Wat er nu gekozen is: audio (index in het bestand), ingebrande ondertitel, losse ondertitel
    var audio by remember { mutableStateOf<Int?>(null) }
    var burned by remember { mutableStateOf<String?>(null) }
    var textId by remember { mutableStateOf<String?>(null) }
    // Gekozen kwaliteit (0.2.20); null: auto, of 720 op mobiele data
    var quality by remember { mutableStateOf<JsonPrimitive?>(null) }
    var mobileLimit by remember { mutableStateOf(prefs.mobileLimit) }
    // Vertraging per ondertitel (0.2.27), bewaard op het platform per gebruiker en video
    var subOffsets by remember(node) { mutableStateOf<Map<String, Long>>(emptyMap()) }
    val player = remember { ExoPlayer.Builder(context).build() }
    val seq = remember { java.util.concurrent.atomic.AtomicLong(0) }
    // Chromecast: null zonder Google Play-services
    val castContext = remember { Cast.context(context) }
    val cast = remember { castContext?.let { CastPlayer(it, SubtitleConverter()) } }
    var casting by remember { mutableStateOf(false) }
    // Herstel na een fout of failover (0.2.13): hoeveel pogingen al, en of er nu een loopt
    var retries by remember { mutableIntStateOf(0) }
    var recovering by remember { mutableStateOf(false) }
    // De volgende aflevering (0.2.15) en het aftellen aan het einde (null: niet aan het aftellen)
    var next by remember(node) { mutableStateOf<Card?>(null) }
    var countdown by remember(node) { mutableStateOf<Int?>(null) }
    // Annuleren tijdens de aftiteling: niet opnieuw beginnen met aftellen (0.2.21)
    var creditsDismissed by remember(node) { mutableStateOf(false) }
    var castPlay by remember { mutableStateOf<PlayOut?>(null) }

    fun active(): Player = if (casting && cast != null) cast else player
    fun session(): PlayOut? = if (casting) castPlay else play

    fun report(event: String) {
        val p = session() ?: return
        val pl = active()
        val pos = pl.currentPosition.coerceAtLeast(0)
        val dur = if (pl.duration > 0) pl.duration else p.duration_ms
        val body = ProgressIn(pos, dur, event, app.session.deviceId, seq.getAndIncrement(), p.started_at)
        // Bij stoppen kan het scherm al weg zijn: dan in een eigen draad, kort
        Thread {
            runCatching {
                runBlocking { app.api.send<ProgressIn, Unit>("PUT", "/api/v1/media/progress/$node", ProgressIn.serializer(), body, null) }
            }
        }.start()
    }

    /** De losse ondertitel `id` tonen (null: uit). Ingebrande blijven tot een nieuwe sessie. */
    fun selectText(id: String?) {
        val b = player.trackSelectionParameters.buildUpon().clearOverridesOfType(C.TRACK_TYPE_TEXT)
        if (id == null) {
            player.trackSelectionParameters = b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
            return
        }
        b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
        val t = play?.tracks?.subtitles?.firstOrNull { it.id == id }
        var found = false
        for (g in player.currentTracks.groups) {
            if (g.type != C.TRACK_TYPE_TEXT || found) continue
            for (i in 0 until g.length) {
                val f = g.getTrackFormat(i)
                val same = f.id == id || f.id?.endsWith(":$id") == true ||
                    (t != null && f.label == t.label && f.language == t.lang)
                if (same) {
                    b.setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, i))
                    found = true
                    break
                }
            }
        }
        if (!found) t?.lang?.let { b.setPreferredTextLanguage(it) }
        player.trackSelectionParameters = b.build()
    }

    /** De losse ondertitels van de cast-sessie, in de volgorde van de tekstsporen op de cast. */
    fun castSubs(): List<SubtitleTrack> = castPlay?.tracks?.subtitles.orEmpty().filter { it.state == "ready" }

    /** Op de Chromecast een ander tekstspoor aanzetten (null: uit), zonder nieuwe sessie. */
    fun selectCastText(id: String?): Boolean {
        val remote = castContext?.sessionManager?.currentCastSession?.remoteMediaClient ?: return false
        val ids = if (id == null) {
            longArrayOf()
        } else {
            val k = castSubs().indexOfFirst { it.id == id }
            if (k < 0) return false
            longArrayOf(castTrackId(k))
        }
        remote.setActiveMediaTracks(ids)
        return true
    }

    /** Bij direct afspelen: het audiospoor in het bestand (de zoveelste audiogroep). */
    fun selectAudioInFile(track: AudioTrack): Boolean {
        val list = play?.tracks?.audio ?: return false
        val k = list.indexOf(track)
        val groups = player.currentTracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
        val b = player.trackSelectionParameters.buildUpon().clearOverridesOfType(C.TRACK_TYPE_AUDIO)
        if (groups.size == list.size && k in groups.indices) {
            b.setOverrideForType(TrackSelectionOverride(groups[k].mediaTrackGroup, 0))
        } else {
            track.lang?.let { b.setPreferredAudioLanguage(it) } ?: return false
        }
        player.trackSelectionParameters = b.build()
        return true
    }

    /**
     * De sessie `out` in de speler zetten op `at`. Losse ondertitels als WebVTT (subs/{id}.vtt), alleen
     * wat klaar is (pending geeft 202). Een ondertitel met een vertraging (0.2.27) haalt de app zelf,
     * verschuift hem en speelt hem uit een bestand.
     */
    suspend fun load(out: PlayOut, at: Long) {
        val subs = out.tracks.subtitles.filter { it.state == "ready" }.map { t ->
            val remote = app.api.url("/api/v1/stream/${out.sid}/subs/${t.id}.vtt")
            val shift = subOffsets[t.id] ?: 0L
            val uri = if (shift == 0L) Uri.parse(remote) else runCatching { shiftedSubtitle(app, context, remote, out.sid, t.id, shift) }.getOrElse { Uri.parse(remote) }
            MediaItem.SubtitleConfiguration.Builder(uri)
                .setId(t.id)
                .setMimeType(MimeTypes.TEXT_VTT)
                .setLanguage(t.lang)
                .setLabel(t.label)
                .setSelectionFlags(if (t.default || t.forced) C.SELECTION_FLAG_DEFAULT else 0)
                .build()
        }
        val item = MediaItem.Builder().setUri(streamUrl(app, out)).setSubtitleConfigurations(subs).apply {
            if (out.urls.master != null) setMimeType(MimeTypes.APPLICATION_M3U8)
        }.build()
        // De taal van de vorige keer
        val b = player.trackSelectionParameters.buildUpon()
        prefs.audioLang?.let { b.setPreferredAudioLanguage(it) }
        when (val s = prefs.subLang) {
            null -> {}
            "off" -> b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
            else -> b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false).setPreferredTextLanguage(s)
        }
        player.trackSelectionParameters = b.build()
        // Een nieuwe sessie: de diagnose begint opnieuw (de laatste fout blijft staan)
        exo = ExoDiag(error = exo.error)
        loadAt.set(android.os.SystemClock.elapsedRealtime())
        play = out
        player.setMediaItem(item, at)
        player.prepare()
        player.playWhenReady = true
    }

    /** Een (nieuwe) sessie op de telefoon, vanaf `startMs`. */
    suspend fun startLocal(startMs: Long?, replace: String?) {
        val out = app.api.send(
            "POST", "/api/v1/media/$node/play", PlayIn.serializer(),
            PlayIn(
                audio = audio,
                subtitle = burned,
                start_ms = startMs ?: 0,
                replace = replace,
                quality = quality ?: defaultQuality(metered(context), mobileLimit),
            ),
            PlayOut.serializer(),
        )!!
        load(out, startMs ?: out.start_ms)
    }

    /** Naar de Chromecast: een sessie met het profiel voor de cast, op dezelfde plek. */
    suspend fun startCast() {
        val c = cast ?: return
        // Al op de cast (ander spoor): vanaf de plek daar; anders vanaf de plek op de telefoon
        val pos = when {
            casting -> c.currentPosition.coerceAtLeast(0)
            play != null -> player.currentPosition.coerceAtLeast(0)
            else -> 0
        }
        val replace = if (casting) castPlay?.sid else play?.sid
        player.pause()
        val out = app.api.send(
            "POST", "/api/v1/media/$node/play", PlayIn.serializer(),
            PlayIn(profile = ClientProfile.chromecast(), audio = audio, subtitle = burned, start_ms = pos, replace = replace),
            PlayOut.serializer(),
        )!!
        castPlay = out
        casting = true
        // Losse ondertitels als tekstsporen van de cast (SubtitleConverter); de taal van de vorige
        // keer staat meteen aan, anders een standaard- of geforceerd spoor
        val ready = out.tracks.subtitles.filter { it.state == "ready" }
        val want = when (val l = prefs.subLang) {
            "off" -> null
            null -> ready.firstOrNull { it.default || it.forced }
            else -> ready.firstOrNull { it.lang == l }
        }
        val subs = ready.map { t ->
            MediaItem.SubtitleConfiguration.Builder(Uri.parse(app.api.url("/api/v1/stream/${out.sid}/subs/${t.id}.vtt")))
                .setId(t.id)
                .setMimeType(MimeTypes.TEXT_VTT)
                .setLanguage(t.lang)
                .setLabel(t.label)
                .setSelectionFlags(if (t == want && burned == null) C.SELECTION_FLAG_DEFAULT else 0)
                .build()
        }
        val item = MediaItem.Builder()
            .setUri(streamUrl(app, out))
            .setSubtitleConfigurations(subs)
            .setMimeType(if (out.urls.master != null) MimeTypes.APPLICATION_M3U8 else MimeTypes.VIDEO_MP4)
            .setMediaMetadata(MediaMetadata.Builder().setTitle(context.getString(R.string.app_name)).build())
            .build()
        c.setMediaItem(item, if (pos > 0) pos else out.start_ms)
        c.playWhenReady = true
        c.prepare()
    }

    /**
     * Een nieuwe sessie op de plek `pos` na een fout van de stroom: in het cluster geeft een oude
     * sessie na een failover 410, of de verbinding valt even weg. Tot 3 keer, met wat wachten
     * ertussen ([retryDelayMs]); lukt het niet, dan de fout met de knop Opnieuw.
     */
    suspend fun recover(pos: Long?, cause: Throwable) {
        var last = cause
        recovering = true
        try {
            while (true) {
                val wait = retryDelayMs(++retries)
                if (wait == null) {
                    error = last
                    return
                }
                delay(wait)
                try {
                    startLocal(pos, play?.sid)
                    return
                } catch (e: Exception) {
                    last = e
                }
            }
        } finally {
            recovering = false
        }
    }

    LaunchedEffect(node) {
        // De vertragingen van de vorige keer, voor de eerste sessie start
        subOffsets = runCatching {
            app.api.get("/api/v1/media/sub-offset/$node", ListSerializer(SubOffset.serializer())).associate { it.sub_id to it.offset_ms }
        }.getOrDefault(emptyMap())
        try {
            if (cast?.isCastSessionAvailable == true) startCast() else startLocal(null, null)
        } catch (e: Exception) {
            error = e
        }
    }

    // Is dit een aflevering, welke komt erna (voor het aftellen aan het einde)
    LaunchedEffect(node) {
        runCatching {
            val me = app.api.get("/api/v1/media/items/$node", Card.serializer())
            val show = me.show_id
            if (me.kind == "episode" && show != null) {
                next = nextEpisode(app.api.get("/api/v1/media/shows/$show", ShowDetail.serializer()).seasons, node)
            }
        }
    }

    LaunchedEffect(countdown) {
        val left = countdown ?: return@LaunchedEffect
        val id = next?.node_id
        if (left <= 0 && id != null) {
            countdown = null
            onNext?.invoke(id)
        } else {
            delay(1000)
            if (countdown == left) countdown = left - 1
        }
    }

    // De cast begint of stopt (ook vanuit de melding van de Chromecast)
    DisposableEffect(cast) {
        cast?.setSessionAvailabilityListener(object : SessionAvailabilityListener {
            override fun onCastSessionAvailable() {
                scope.launch { runCatching { startCast() }.onFailure { error = it } }
            }

            override fun onCastSessionUnavailable() {
                if (!casting) return
                val pos = cast?.currentPosition?.coerceAtLeast(0) ?: 0
                val old = castPlay?.sid
                casting = false
                castPlay = null
                scope.launch { runCatching { startLocal(pos, old) }.onFailure { error = it } }
            }
        })
        onDispose { cast?.setSessionAvailabilityListener(null) }
    }

    // Elke 10 s de voortgang; en de knop "Intro overslaan" tijdens de intro
    LaunchedEffect(play, casting) {
        var last = 0L
        while (isActive) {
            delay(1000)
            val p = session() ?: continue
            val pl = active()
            val intro = p.intro_ms
            showSkip = intro != null && intro.size == 2 && pl.currentPosition in intro[0]..(intro[1] - 1000)
            // De aftiteling begint: al aftellen voor de volgende aflevering (0.2.21)
            if (!casting && countdown == null && !creditsDismissed && onNext != null && next?.node_id != null &&
                creditsStarted(p.credits_ms, pl.currentPosition, pl.duration)
            ) {
                countdown = NEXT_SECONDS
            }
            if (pl.isPlaying && System.currentTimeMillis() - last >= 10_000) {
                last = System.currentTimeMillis()
                report("tick")
            }
        }
    }

    DisposableEffect(player) {
        val activity = context as? Activity
        activity?.window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        val listener = object : Player.Listener {
            override fun onPlayerError(e: PlaybackException) {
                if (casting || recovering) return
                val pos = player.currentPosition.coerceAtLeast(0)
                scope.launch { recover(if (pos > 0) pos else null, e) }
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                // Het speelt weer: de volgende fout krijgt opnieuw 3 pogingen
                if (isPlaying) retries = 0
                if (!casting && !isPlaying && player.playbackState == Player.STATE_READY) report("pause")
            }

            override fun onPlaybackStateChanged(state: Int) {
                if (!casting && state == Player.STATE_ENDED) {
                    report("end")
                    // Een aflevering met een volgende: aftellen en dan die starten
                    if (next?.node_id != null && onNext != null) countdown = countdown ?: NEXT_SECONDS else onDone()
                }
            }

            override fun onTracksChanged(tracks: Tracks) {
                // Welke losse ondertitel ExoPlayer nu toont (voor het vinkje in het menu)
                if (burned != null) return
                textId = tracks.groups.firstOrNull { it.type == C.TRACK_TYPE_TEXT && it.isSelected }
                    ?.let { g -> (0 until g.length).firstOrNull { g.isTrackSelected(it) }?.let { g.getTrackFormat(it).id } }
                    ?.substringAfterLast(':')
            }
        }
        player.addListener(listener)
        // De i-knop (0.8.4): decoders, verloren frames, tijd tot het eerste beeld, de laatste fout
        val analytics = object : AnalyticsListener {
            override fun onVideoDecoderInitialized(
                eventTime: AnalyticsListener.EventTime,
                decoderName: String,
                initializedTimestampMs: Long,
                initializationDurationMs: Long,
            ) {
                exo = exo.copy(videoDecoder = decoderName)
            }

            override fun onAudioDecoderInitialized(
                eventTime: AnalyticsListener.EventTime,
                decoderName: String,
                initializedTimestampMs: Long,
                initializationDurationMs: Long,
            ) {
                exo = exo.copy(audioDecoder = decoderName)
            }

            override fun onDroppedVideoFrames(eventTime: AnalyticsListener.EventTime, droppedFrames: Int, elapsedMs: Long) {
                exo = exo.copy(dropped = exo.dropped + droppedFrames)
            }

            override fun onRenderedFirstFrame(eventTime: AnalyticsListener.EventTime, output: Any, renderTimeMs: Long) {
                val t0 = loadAt.get()
                if (t0 > 0 && exo.ttffMs == null) exo = exo.copy(ttffMs = android.os.SystemClock.elapsedRealtime() - t0)
            }

            override fun onPlayerError(eventTime: AnalyticsListener.EventTime, error: PlaybackException) {
                exo = exo.copy(error = (error.errorCodeName + (error.message?.let { ": $it" } ?: "")).take(200))
            }
        }
        player.addAnalyticsListener(analytics)
        onDispose {
            player.removeAnalyticsListener(analytics)
            // Op de Chromecast loopt de film door als de speler hier dichtgaat
            if (!casting && player.playbackState != Player.STATE_ENDED) report("stop")
            player.removeListener(listener)
            player.release()
            cast?.release()
            activity?.window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }

    // Beeld-in-beeld bij "home" (niet tijdens het casten: dan is er hier geen beeld)
    PipVideo(active = !casting && play != null && error == null) { player.pause() }
    val pip = Pip.inPip

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        val err = error
        when {
            err != null -> Column(
                Modifier.align(Alignment.Center).padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(errorText(err), color = Color.White)
                // Opnieuw op de plek waar het stopte (de voortgang staat ook op het platform)
                Button(onClick = {
                    val pos = player.currentPosition.coerceAtLeast(0)
                    error = null
                    retries = 0
                    scope.launch {
                        runCatching {
                            if (cast?.isCastSessionAvailable == true) startCast()
                            else startLocal(if (play != null && pos > 0) pos else null, play?.sid)
                        }.onFailure { error = it }
                    }
                }) { Text(stringResource(R.string.retry)) }
                // Afspeeldiagnose (0.8.4): ook na een mislukte start
                TextButton(onClick = { showDiag = true }) { Text(stringResource(R.string.diag_open), color = Color.White) }
            }
            play == null && castPlay == null -> CircularProgressIndicator(Modifier.align(Alignment.Center))
            else -> AndroidView(
                factory = { ctx ->
                    PlayerView(ctx).apply {
                        this.player = player
                        setShowSubtitleButton(false)
                        doubleTapSeek()
                        setControllerVisibilityListener(
                            PlayerView.ControllerVisibilityListener { v -> controlsShown = v == View.VISIBLE },
                        )
                        // Op de tv opent het tandwiel in de balk (met de pijltjes te bereiken) ons
                        // menu Ondertitels en audio, in plaats van het menu van de speler zelf
                        if (tv) {
                            findViewById<View>(androidx.media3.ui.R.id.exo_settings)?.setOnClickListener { showTracks = true }
                        }
                        // Android TV: de speler krijgt de focus, de afstandsbediening bedient hem
                        isFocusable = true
                        requestFocus()
                    }
                },
                update = { view ->
                    styleSubtitles(view, subSize, subBox)
                    val want = active()
                    if (view.player !== want) view.player = want
                    view.useController = !pip
                },
                modifier = Modifier.fillMaxSize(),
            )
        }
        if (!pip) {
            if (recovering) {
                Text(
                    stringResource(R.string.player_reconnecting),
                    color = Color.White,
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.align(Alignment.Center).background(Color(0x99000000)).padding(12.dp),
                )
            }
            if (casting) {
                Text(
                    stringResource(R.string.cast_playing),
                    color = Color.White,
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.align(Alignment.Center).padding(bottom = 120.dp),
                )
            }
            if (controlsShown || casting) Row(Modifier.align(Alignment.TopEnd).padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                if (session()?.chapters.orEmpty().size > 1) {
                    IconButton(onClick = { showChapters = true }) {
                        Icon(Icons.AutoMirrored.Filled.List, contentDescription = stringResource(R.string.chapters_title), tint = Color.White)
                    }
                }
                if (play != null || castPlay != null) {
                    IconButton(onClick = { showTracks = true }) {
                        Icon(Icons.Filled.Subtitles, contentDescription = stringResource(R.string.tracks_title), tint = Color.White)
                    }
                }
                if (play != null || castPlay != null) {
                    IconButton(onClick = { showDiag = true }) {
                        Icon(Icons.Filled.Info, contentDescription = stringResource(R.string.diag_open), tint = Color.White)
                    }
                }
                if (cast != null) {
                    AndroidView(factory = { ctx -> Cast.button(ctx) }, modifier = Modifier.size(48.dp))
                }
            }
            val left = countdown
            val n = next
            if (left != null && n != null) {
                Column(
                    Modifier.align(Alignment.BottomEnd).padding(32.dp).background(Color(0xCC000000)).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    val code = if (n.season != null && n.episode != null) "S%02dE%02d · ".format(n.season, n.episode) else ""
                    Text(stringResource(R.string.next_episode_in, code + n.title, left), color = Color.White)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { countdown = 0 }) { Text(stringResource(R.string.next_episode_now)) }
                        TextButton(onClick = {
                            countdown = null
                            // Aan het einde: terug naar de serie; tijdens de aftiteling: verder kijken
                            if (player.playbackState == Player.STATE_ENDED) onDone() else creditsDismissed = true
                        }) { Text(stringResource(R.string.cancel), color = Color.White) }
                    }
                }
            }
            if (showSkip) {
                Button(
                    onClick = { session()?.intro_ms?.getOrNull(1)?.let { active().seekTo(it) } },
                    modifier = Modifier.align(Alignment.BottomEnd).padding(32.dp),
                ) { Text(stringResource(R.string.player_skip_intro), style = MaterialTheme.typography.labelLarge) }
            }
        }
    }

    if (showDiag) {
        val v = player.videoFormat
        val a = player.audioFormat
        val now = exo.copy(
            videoMime = v?.sampleMimeType,
            videoCodecs = v?.codecs,
            width = v?.width?.takeIf { it > 0 } ?: 0,
            height = v?.height?.takeIf { it > 0 } ?: 0,
            bitrate = v?.bitrate?.takeIf { it > 0 } ?: 0,
            audioMime = a?.sampleMimeType,
            audioChannels = a?.channelCount?.takeIf { it > 0 } ?: 0,
            error = exo.error ?: error?.let { (it.message ?: it.toString()).take(200) },
        )
        val device = "${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}, Android ${android.os.Build.VERSION.RELEASE}, app ${org.platform.app.BuildConfig.VERSION_NAME}"
        DiagDialog(playDiagRows(session(), casting, now, device), onClose = { showDiag = false })
    }
    val p = session()
    if (showChapters && p != null) {
        ChaptersDialog(p.chapters, active().currentPosition, onClose = { showChapters = false }) { c ->
            showChapters = false
            active().seekTo(c.start_ms)
        }
    }
    if (showTracks && p != null) {
        TracksDialog(
            audioTracks = p.tracks.audio,
            subtitles = p.tracks.subtitles,
            audio = audio ?: p.tracks.audio.firstOrNull { it.default }?.index,
            subtitle = burned ?: textId,
            onClose = { showTracks = false },
            qualities = if (casting) emptyList() else p.quality?.options.orEmpty(),
            currentQuality = p.quality?.current,
            mobileLimit = mobileLimit,
            onQuality = { q ->
                showTracks = false
                quality = q
                scope.launch { runCatching { startLocal(player.currentPosition, play?.sid) }.onFailure { error = it } }
            },
            subtitleOffset = textId?.let { subOffsets[it] ?: 0L },
            onSubtitleOffset = textId?.takeIf { !casting && burned == null }?.let { id ->
                { ms: Long ->
                    val label = p.tracks.subtitles.firstOrNull { it.id == id }?.label.orEmpty()
                    subOffsets = subOffsets + (id to ms)
                    scope.launch {
                        runCatching {
                            app.api.send<SubOffset, Unit>("PUT", "/api/v1/media/sub-offset/$node", SubOffset.serializer(), SubOffset(id, label, ms), null)
                        }
                        val cur = play
                        if (cur != null) {
                            runCatching {
                                load(cur, player.currentPosition)
                                selectText(id)
                            }.onFailure { error = it }
                        }
                    }
                }
            },
            onMobileLimit = { on ->
                mobileLimit = on
                prefs.mobileLimit = on
            },
            subSize = subSize,
            subBox = subBox,
            onStyle = { f, b ->
                subSize = f
                subBox = b
                prefs.subSize = f
                prefs.subBox = b
            },
            onAudio = { t ->
                showTracks = false
                prefs.audioLang = t.lang
                audio = t.index
                val direct = !casting && play?.mode == "direct"
                if (!(direct && selectAudioInFile(t))) {
                    // HLS: één spoor per sessie; een nieuwe op dezelfde plek
                    scope.launch {
                        runCatching {
                            if (casting) startCast() else startLocal(player.currentPosition, play?.sid)
                        }.onFailure { error = it }
                    }
                }
            },
            onSubtitle = { t ->
                showTracks = false
                prefs.subLang = t?.lang ?: if (t == null) "off" else null
                // Een nieuwe sessie als de server iets moet doen: een beeld-ondertitel inbranden
                // (of een ingebrande weghalen), of een ondertitel die nog niet klaar was. Op de cast
                // wisselt een losse ondertitel zonder nieuwe sessie (tekstsporen van de cast).
                val fresh = burned != null || (t != null && t.state != "ready") ||
                    (casting && !selectCastText(t?.id))
                if (!fresh) {
                    if (!casting) selectText(t?.id)
                } else {
                    burned = t?.takeIf { it.state == "burn" }?.id
                    val wanted = t?.takeIf { it.state != "burn" }?.id
                    scope.launch {
                        runCatching {
                            if (casting) {
                                startCast()
                            } else {
                                startLocal(player.currentPosition, play?.sid)
                                selectText(wanted)
                            }
                        }.onFailure { error = it }
                    }
                }
            },
        )
    }
}

/** De hoofdstukken (0.2.22): tik om ernaartoe te gaan; het huidige is gemarkeerd. */
@Composable
private fun DiagDialog(rows: List<Pair<DiagKey, String>>, onClose: () -> Unit) {
    val clipboard = LocalClipboardManager.current
    val labels = DiagKey.entries.associateWith { stringResource(diagLabel(it)) }
    var copied by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.diag_title)) },
        text = {
            LazyColumn {
                items(rows.size) { i ->
                    val (k, v) = rows[i]
                    Column(Modifier.padding(vertical = 4.dp)) {
                        Text(labels.getValue(k), style = MaterialTheme.typography.labelMedium)
                        Text(v, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                clipboard.setText(AnnotatedString(playDiagText(rows) { labels.getValue(it) }))
                copied = true
            }) { Text(stringResource(if (copied) R.string.diag_copied else R.string.diag_copy)) }
        },
        dismissButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.close)) } },
    )
}

private fun diagLabel(k: DiagKey): Int = when (k) {
    DiagKey.ENGINE -> R.string.diag_engine
    DiagKey.MODE -> R.string.diag_mode
    DiagKey.REASONS -> R.string.diag_reasons
    DiagKey.CONTAINER -> R.string.diag_container
    DiagKey.VIDEO -> R.string.diag_video
    DiagKey.AUDIO -> R.string.diag_audio
    DiagKey.MIME -> R.string.diag_mime
    DiagKey.DECODER_VIDEO -> R.string.diag_decoder_video
    DiagKey.DECODER_AUDIO -> R.string.diag_decoder_audio
    DiagKey.PICTURE -> R.string.diag_picture
    DiagKey.DROPPED -> R.string.diag_dropped
    DiagKey.ERROR -> R.string.diag_error
    DiagKey.TTFF -> R.string.diag_ttff
    DiagKey.DEVICE -> R.string.diag_device
}

@Composable
private fun ChaptersDialog(chapters: List<Chapter>, position: Long, onClose: () -> Unit, onPick: (Chapter) -> Unit) {
    val now = chapterAt(chapters, position)
    val idle = autoClose(onClose)
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.chapters_title)) },
        text = {
            LazyColumn(idle) {
                items(chapters.size) { i ->
                    val c = chapters[i]
                    ListItem(
                        headlineContent = {
                            Text(
                                c.title ?: stringResource(R.string.chapter_n, i + 1),
                                color = if (i == now) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                            )
                        },
                        supportingContent = { Text(timeLabel(c.start_ms)) },
                        modifier = Modifier.clickable { onPick(c) },
                    )
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.close)) } },
    )
}

@Composable
private fun TracksDialog(
    audioTracks: List<AudioTrack>,
    subtitles: List<SubtitleTrack>,
    audio: Int?,
    subtitle: String?,
    onClose: () -> Unit,
    onAudio: (AudioTrack) -> Unit,
    onSubtitle: (SubtitleTrack?) -> Unit,
    qualities: List<JsonPrimitive> = emptyList(),
    currentQuality: JsonPrimitive? = null,
    mobileLimit: Boolean = true,
    onQuality: (JsonPrimitive) -> Unit = {},
    onMobileLimit: (Boolean) -> Unit = {},
    subtitleOffset: Long? = null,
    onSubtitleOffset: ((Long) -> Unit)? = null,
    subSize: Float = 1f,
    subBox: Boolean = false,
    onStyle: ((Float, Boolean) -> Unit)? = null,
) {
    val idle = autoClose(onClose)
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(stringResource(R.string.tracks_title)) },
        text = {
            LazyColumn(idle) {
                if (audioTracks.size > 1) {
                    item { Text(stringResource(R.string.tracks_audio), style = MaterialTheme.typography.titleSmall) }
                    items(audioTracks, key = { "a${it.index}" }) { t ->
                        ListItem(
                            headlineContent = { Text(audioLabel(t, audioTracks.indexOf(t) + 1) + if (t.index == audio) " ✓" else "") },
                            modifier = Modifier.clickable { onAudio(t) },
                        )
                    }
                    item { HorizontalDivider() }
                }
                item { Text(stringResource(R.string.tracks_subtitles), style = MaterialTheme.typography.titleSmall) }
                item {
                    ListItem(
                        headlineContent = { Text(stringResource(R.string.tracks_off) + if (subtitle == null) " ✓" else "") },
                        modifier = Modifier.clickable { onSubtitle(null) },
                    )
                }
                items(subtitles, key = { "s${it.id}" }) { t ->
                    val note = when (t.state) {
                        "pending" -> " · " + stringResource(R.string.tracks_pending)
                        "failed" -> " · " + stringResource(R.string.tracks_failed)
                        else -> ""
                    }
                    ListItem(
                        headlineContent = { Text(t.label + (if (t.forced) " (forced)" else "") + note + if (t.id == subtitle) " ✓" else "") },
                        modifier = if (t.state == "failed") Modifier else Modifier.clickable { onSubtitle(t) },
                    )
                }
                if (onSubtitleOffset != null && subtitleOffset != null) {
                    item {
                        // Vertraging van de ondertitel (0.2.27): te vroeg of te laat, per 0,25 s
                        Column(Modifier.padding(vertical = 8.dp)) {
                            Text(stringResource(R.string.subs_offset), style = MaterialTheme.typography.titleSmall)
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                TextButton(onClick = { onSubtitleOffset(subtitleOffset - 250) }) { Text("−0,25 s") }
                                Text(offsetLabel(subtitleOffset))
                                TextButton(onClick = { onSubtitleOffset(subtitleOffset + 250) }) { Text("+0,25 s") }
                                if (subtitleOffset != 0L) {
                                    TextButton(onClick = { onSubtitleOffset(0) }) { Text(stringResource(R.string.subs_offset_reset)) }
                                }
                            }
                        }
                    }
                }
                if (qualities.size > 1) {
                    item { HorizontalDivider() }
                    item {
                        // Kwaliteit (0.2.20): auto, origineel of lager (de server zegt wat kan)
                        Column(Modifier.padding(vertical = 8.dp)) {
                            Text(stringResource(R.string.quality_title), style = MaterialTheme.typography.titleSmall)
                            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                items(qualities, key = { it.content }) { q ->
                                    val name = qualityName(q) ?: stringResource(
                                        if (q.content == "source") R.string.quality_source else R.string.quality_auto,
                                    )
                                    FilterChip(selected = q == currentQuality, onClick = { onQuality(q) }, label = { Text(name) })
                                }
                            }
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(checked = mobileLimit, onCheckedChange = onMobileLimit)
                                Text(stringResource(R.string.quality_mobile))
                            }
                        }
                    }
                }
                if (onStyle != null) {
                    item {
                        // De stijl van de ondertitels (0.2.9): grootte en een donker vlak
                        Column(Modifier.padding(vertical = 8.dp)) {
                            Text(stringResource(R.string.subs_style), style = MaterialTheme.typography.titleSmall)
                            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                items(SUB_SIZES, key = { it.first }) { (f, name) ->
                                    FilterChip(selected = f == subSize, onClick = { onStyle(f, subBox) }, label = { Text(stringResource(name)) })
                                }
                            }
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(checked = subBox, onCheckedChange = { onStyle(subSize, it) })
                                Text(stringResource(R.string.subs_box))
                            }
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.close)) } },
    )
}

/** Hoe lang een menu van de speler zonder aanraken of toets open blijft. */
private const val MENU_IDLE_MS = 8_000L

/**
 * Een menu van de speler sluit zichzelf na [MENU_IDLE_MS] zonder aanraken of toets, net als de
 * bediening (anders bleef het over de ondertitels staan, zeker op de tv). Geeft de Modifier voor
 * de inhoud van het menu: die ziet elke tik en elke toets en begint dan opnieuw te tellen.
 */
@Composable
private fun autoClose(onClose: () -> Unit): Modifier {
    var touched by remember { mutableIntStateOf(0) }
    LaunchedEffect(touched) {
        delay(MENU_IDLE_MS)
        onClose()
    }
    return Modifier
        .onPreviewKeyEvent { touched++; false }
        .pointerInput(Unit) {
            awaitPointerEventScope {
                while (true) {
                    awaitPointerEvent(PointerEventPass.Initial)
                    touched++
                }
            }
        }
}

/** Een netwerk met een limiet (mobiele data, hotspot): dan liever een lagere kwaliteit. */
fun metered(context: Context): Boolean {
    val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? android.net.ConnectivityManager ?: return false
    return cm.isActiveNetworkMetered
}
