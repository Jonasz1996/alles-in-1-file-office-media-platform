@file:Suppress("PropertyName")

package org.platform.app.api

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonPrimitive

// De vormen van de API van het platform (api/app/routers en api/app/media/types.py). Alleen de
// velden die de app gebruikt; onbekende velden slaat de JSON-lezer over.

@Serializable
data class Info(val name: String = "", val version: String = "", val mode: String = "")

@Serializable
data class UserOut(val id: String, val email: String = "", val display_name: String = "", val role: String = "user")

@Serializable
data class Tokens(
    val access_token: String,
    val refresh_token: String,
    val expires_in: Int = 900,
    val user: UserOut,
)

@Serializable
data class LoginIn(val email: String, val password: String, val code: String? = null, val device: String = "")

@Serializable
data class RefreshIn(val refresh_token: String)

/** GET /api/v1/auth/oidc: inloggen via Authentik aan, en de naam op de knop. */
@Serializable
data class OidcStatus(val enabled: Boolean = false, val label: String = "Authentik")

/** POST /api/v1/auth/oidc/app-token (SSO in de app, 0.2.26). */
@Serializable
data class AppTokenIn(val code: String, val verifier: String, val device: String = "")


// --- media ---

@Serializable
data class Library(
    val id: String,
    val name: String,
    val kind: String,
    val root_id: String,
    val item_count: Int = 0,
)

@Serializable
data class CardProgress(val position_ms: Long, val duration_ms: Long)

@Serializable
data class Card(
    val node_id: String? = null,
    val library_id: String? = null,
    val title: String,
    val year: Int? = null,
    val kind: String,
    val poster: String? = null,
    val progress: CardProgress? = null,
    val watched: Boolean = false,
    val show_id: String? = null,
    val season: Int? = null,
    val episode: Int? = null,
)

@Serializable
data class LibraryRow(val library_id: String, val name: String, val kind: String, val cards: List<Card> = emptyList())

@Serializable
data class MediaHome(
    val libraries: List<Library> = emptyList(),
    @SerialName("continue") val continue_: List<Card> = emptyList(),
    val next_up: List<Card> = emptyList(),
    val recent: List<Card> = emptyList(),
    val released: List<Card> = emptyList(),
    val library_rows: List<LibraryRow> = emptyList(),
)

@Serializable
data class CardPage(val items: List<Card> = emptyList(), val next: String? = null)

@Serializable
data class Show(
    val id: String,
    val title: String,
    val year: Int? = null,
    val overview: String? = null,
    val poster: String? = null,
    val backdrop: String? = null,
)

@Serializable
data class ShowSeason(val season: Int? = null, val episodes: List<Card> = emptyList())

@Serializable
data class ShowDetail(val show: Show, val seasons: List<ShowSeason> = emptyList())

@Serializable
data class ProfileClient(val kind: String = "android", val name: String = "", val app: String = "platform-android")

@Serializable
data class ProfileEngines(val mse: Boolean = false, val mms: Boolean = false, val native_hls: Boolean = true)

@Serializable
data class CodecSupport(val mse: Boolean = false, val file: Boolean = true)

@Serializable
data class ProfileMax(val height: Int = 1080, val bitrate_kbps: Int = 0)

@Serializable
data class ProfileAudio(val channels: Int = 2, val track_switch: Boolean = false)

/**
 * Het clientprofiel (api/app/media/profile.py). Alleen wat niet null is gaat mee (explicitNulls
 * = false), zodat de server voor de rest het basisprofiel "android-exo" neemt.
 */
@Serializable
data class ClientProfile(
    val v: Int = 1,
    val base: String = "android-exo",
    val client: ProfileClient = ProfileClient(),
    val engines: ProfileEngines? = null,
    val file: List<String>? = null,
    val codecs: Map<String, CodecSupport>? = null,
    val max: ProfileMax? = null,
    val audio: ProfileAudio? = null,
) {
    companion object {
        /**
         * Voor een Chromecast (de Default Media Receiver): altijd HLS (nooit het bestand zelf,
         * dus geen MKV), H.264 en AAC stereo tot 1080p. Zo speelt elke Chromecast het.
         */
        fun chromecast() = ClientProfile(
            client = ProfileClient(kind = "tv", name = "chromecast", app = "platform-android"),
            engines = ProfileEngines(mse = false, mms = false, native_hls = true),
            file = emptyList(),
            codecs = mapOf("avc1.640028" to CodecSupport(), "mp4a.40.2" to CodecSupport()),
            max = ProfileMax(height = 1080),
            audio = ProfileAudio(channels = 2, track_switch = false),
        )
    }
}

@Serializable
data class PlayIn(
    val profile: ClientProfile = ClientProfile(),
    val audio: Int? = null,
    val subtitle: String? = null,
    val start_ms: Long = 0,
    /** De sid van de sessie die nu dichtgaat (ander audiospoor of ingebrande ondertitel). */
    val replace: String? = null,
    /** "auto", "source" of een hoogte (1080, 720, 480); null: wat de server kiest (0.2.20). */
    val quality: JsonPrimitive? = null,
)

/** GET/PUT /api/v1/media/sub-offset/{node}: de vertraging van een ondertitel (0.2.27). */
@Serializable
data class SubOffset(val sub_id: String, val label: String = "", val offset_ms: Long = 0)

/** Een hoofdstuk van de film (0.2.22). */
@Serializable
data class Chapter(val start_ms: Long, val end_ms: Long = 0, val title: String? = null)

/** De kwaliteit van een sessie: de huidige en wat je kunt kiezen ("auto", "source", 1080, …). */
@Serializable
data class QualityInfo(val current: JsonPrimitive, val options: List<JsonPrimitive> = emptyList())

@Serializable
data class PlayUrls(val file: String? = null, val map: String? = null, val master: String? = null, val audio: String? = null)

@Serializable
data class SubtitleTrack(
    val id: String,
    val lang: String? = null,
    val label: String = "",
    val forced: Boolean = false,
    val default: Boolean = false,
    val state: String = "ready",
)

@Serializable
data class AudioTrack(
    val index: Int,
    val lang: String? = null,
    val title: String? = null,
    val codec: String = "",
    val channels: Int? = null,
    val default: Boolean = false,
)

@Serializable
data class PlayTracks(val audio: List<AudioTrack> = emptyList(), val subtitles: List<SubtitleTrack> = emptyList())

@Serializable
data class PlayOut(
    val sid: String,
    val mode: String,
    /** Waarom geen direct afspelen (container, audio_codec, ...): voor de i-knop (0.8.4) */
    val reasons: List<String> = emptyList(),
    val urls: PlayUrls,
    val mime: String = "",
    val duration_ms: Long = 0,
    val start_ms: Long = 0,
    val intro_ms: List<Long>? = null,
    val credits_ms: Long? = null,
    val tracks: PlayTracks = PlayTracks(),
    val quality: QualityInfo? = null,
    val chapters: List<Chapter> = emptyList(),
    /** De bron (container, codecs, kanalen) voor de i-knop (0.8.4) */
    val source: PlaySource? = null,
    val started_at: String,
)

/** De bron van een sessie, zoals de server ze ziet (afspeeldiagnose, 0.8.4). */
@Serializable
data class PlaySource(
    val container: String? = null,
    val video: String? = null,
    val audio: String? = null,
    val audio_channels: Int? = null,
)

@Serializable
data class ProgressIn(
    val position_ms: Long,
    val duration_ms: Long,
    val event: String,
    val origin: String,
    val seq: Long,
    val started_at: String,
)

// --- bestanden ---

@Serializable
data class FileNode(
    val id: String,
    val name: String,
    val kind: String, // file | dir
    val size: Long = 0,
    val etag: String = "",
    val mime: String? = null,
    val modified_at: String? = null,
    val parent_id: String? = null,
    val permission: String = "owner",
    // Alleen in de prullenbak (0.2.51): wanneer weggegooid
    val deleted_at: String? = null,
)

@Serializable
data class Listing(
    val folder: FileNode,
    val path: List<FileNode> = emptyList(),
    val children: List<FileNode> = emptyList(),
    val next: String? = null,
    val total: Int = 0,
)

@Serializable
data class DownloadLink(val url: String)

@Serializable
data class NewFolder(val name: String)

// POST /api/v1/previews (api/app/routers/previews.py): de grote preview voor de fotoviewer (0.2.35)
@Serializable
data class PreviewRequest(val node_ids: List<String>)

@Serializable
data class PreviewOut(val state: String, val thumb: String? = null, val large: String? = null)

// PATCH /api/v1/files/{id}: hernoemen (0.2.34)
@Serializable
data class Rename(val name: String)

// --- profielen (fase 11, stap 7) ---

@Serializable
data class MediaProfile(val id: String, val name: String, val max_age: Int? = null, val has_pin: Boolean = false)

@Serializable
data class MediaProfiles(val current: String, val max_age: Int? = null, val can_manage: Boolean = false, val profiles: List<MediaProfile> = emptyList())

@Serializable
data class SelectIn(val pin: String? = null)

@Serializable
data class ProfileIn(val name: String, val max_age: Int? = null, val pin: String? = null)

@Serializable
data class ProfilePatch(
    val name: String? = null,
    val max_age: Int? = null,
    val clear_age: Boolean = false,
    val pin: String? = null,
    val clear_pin: Boolean = false,
)

// --- muziek (M9): /api/v1/media/libraries/{id}/albums, /api/v1/media/albums/{id} ---

@Serializable
data class AlbumCard(
    val id: String,
    val library_id: String = "",
    val title: String,
    val album_artist: String = "",
    val year: Int? = null,
    val cover: String? = null,
    val track_count: Int = 0,
)

@Serializable
data class AlbumPage(val items: List<AlbumCard> = emptyList(), val next: String? = null)

@Serializable
data class MusicTrack(
    val node_id: String,
    val title: String,
    val artist: String? = null,
    val album_id: String? = null,
    val disc: Int? = null,
    val track: Int? = null,
    val duration_ms: Long? = null,
)

@Serializable
data class AlbumDetail(val album: AlbumCard, val tracks: List<MusicTrack> = emptyList())

@Serializable
data class SelectOut(val token: String)

// Live tv (IPTV): GET /api/v1/iptv/channels (api/app/routers/iptv.py)
@Serializable
data class LiveSlot(
    val id: Long,
    val start: String,
    val stop: String,
    val title: String,
    val subtitle: String? = null,
    val episode: String? = null,
)

@Serializable
data class LiveChannel(
    val id: String,
    val key: String,
    val name: String,
    val number: Int? = null,
    val group: String? = null,
    val logo: String? = null,
    val favorite: Boolean = false,
    val now: LiveSlot? = null,
    val next: LiveSlot? = null,
)

@Serializable
data class LiveChannels(
    val configured: Boolean = false,
    val channels: List<LiveChannel> = emptyList(),
    val groups: List<String> = emptyList(),
)

// POST/GET /api/v1/files/{id}/links|shares (api/app/routers/shares.py): Link delen (0.2.44)
@Serializable
data class NewLink(val permission: String = "read", val label: String? = null, val expires_at: String? = null)

@Serializable
data class ShareLink(val url: String, val label: String? = null, val has_password: Boolean = false)

@Serializable
data class ShareOut(
    val id: String,
    val type: String, // user | group | link
    val permission: String,
    val expires_at: String? = null,
    val link: ShareLink? = null,
)

// GET /api/v1/shared-with-me (api/app/routers/shares.py): Gedeeld met mij (0.2.50)
@Serializable
data class OwnerRef(val id: String, val display_name: String)

@Serializable
data class SharedItem(
    val share_id: String,
    val node: FileNode,
    val permission: String,
    val via: String = "user", // user | group
    val owner: OwnerRef? = null,
)

// GET /api/v1/search (api/app/search/types.py): bestanden zoeken (0.2.53)
@Serializable
data class PathPart(val id: String, val name: String)

@Serializable
data class SnippetPart(val t: String, val m: Boolean = false)

@Serializable
data class FileHit(
    val node: FileNode,
    val path: List<PathPart> = emptyList(),
    val match: String = "name",
    val snippet: List<SnippetPart>? = null,
)

@Serializable
data class FileSearchPage(
    val results: List<FileHit> = emptyList(),
    val more: Boolean = false,
    val offset: Int = 0,
    val after: Long? = null,
)

// PATCH /api/v1/files/{id} met parent_id (verplaatsen) en POST /files/{id}/copy (0.2.54)
@Serializable
data class MoveTo(val parent_id: String)

// GET /api/v1/files/{id}/versions en POST …/versions/{vid}/restore (0.2.57)
@Serializable
data class VersionOut(
    val id: String,
    val size: Long,
    val created_at: String,
    val replaced_at: String,
    val replaced_by: OwnerRef? = null,
)

// GET /api/v1/office/status (api/app/routers/office_contracts.py): bewerken in de browser (0.2.58)
@Serializable
data class OfficeStatus(
    val enabled: Boolean = false,
    val editing: Boolean = false,
    val edit_formats: List<String> = emptyList(),
    val max_bytes: Long = 0,
)
