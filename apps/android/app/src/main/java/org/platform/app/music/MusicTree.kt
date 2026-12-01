package org.platform.app.music

import android.content.Context
import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import org.platform.app.PlatformApp
import org.platform.app.api.AlbumCard
import org.platform.app.api.AlbumDetail
import org.platform.app.api.AlbumPage
import org.platform.app.api.Api
import org.platform.app.api.MediaHome

/**
 * De boom voor Android Auto en andere bladeraars (0.2.41): root → muziekbibliotheken (en
 * "Offline") → albums → nummers. Een id zegt wat het is: "lib:<id>", "album:<id>", "offline";
 * een nummer heeft gewoon zijn node-id (zoals in de wachtrij van de app).
 */
object MusicTree {
    const val ROOT = "root"
    const val OFFLINE = "offline"
    private const val LIB = "lib:"
    private const val ALBUM = "album:"

    /** Hooguit zoveel albums per bibliotheek in de auto (een lange lijst leest daar niet). */
    const val MAX_ALBUMS = 500

    /** Wat een id is (puur, getest in PureTest): ("lib"|"album"|"root"|"offline"|"track", id). */
    fun parse(id: String): Pair<String, String> = when {
        id == ROOT -> "root" to ""
        id == OFFLINE -> "offline" to ""
        id.startsWith(LIB) -> "lib" to id.removePrefix(LIB)
        id.startsWith(ALBUM) -> "album" to id.removePrefix(ALBUM)
        else -> "track" to id
    }

    private fun folder(id: String, title: String, type: Int, subtitle: String? = null, art: Uri? = null): MediaItem =
        MediaItem.Builder()
            .setMediaId(id)
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(title)
                    .setSubtitle(subtitle)
                    .setArtworkUri(art)
                    .setIsBrowsable(true)
                    .setIsPlayable(false)
                    .setMediaType(type)
                    .build(),
            )
            .build()

    fun root(): MediaItem = folder(ROOT, "Platform", MediaMetadata.MEDIA_TYPE_FOLDER_MIXED)

    private fun album(app: PlatformApp, a: AlbumCard): MediaItem =
        folder(ALBUM + a.id, a.title, MediaMetadata.MEDIA_TYPE_ALBUM, a.album_artist, a.cover?.let { Uri.parse(app.api.url(it)) })

    private fun tracks(app: PlatformApp, d: AlbumDetail): List<MediaItem> = d.tracks.map { t ->
        MediaItem.Builder()
            .setMediaId(t.node_id)
            .setUri(musicUri(t.node_id))
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(t.title)
                    .setArtist(t.artist ?: d.album.album_artist)
                    .setAlbumTitle(d.album.title)
                    .setArtworkUri(d.album.cover?.let { Uri.parse(app.api.url(it)) })
                    .setIsBrowsable(false)
                    .setIsPlayable(true)
                    .setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC)
                    .build(),
            )
            .build()
    }

    /** De kinderen van `id`; zonder verbinding alleen wat offline staat. */
    suspend fun children(app: PlatformApp, context: Context, id: String): List<MediaItem> {
        val (kind, key) = parse(id)
        return when (kind) {
            "root" -> {
                val offline = if (MusicOffline.albums(context).isNotEmpty()) {
                    listOf(folder(OFFLINE, "Offline", MediaMetadata.MEDIA_TYPE_FOLDER_ALBUMS))
                } else {
                    emptyList()
                }
                val libs = runCatching {
                    app.api.get("/api/v1/media/home", MediaHome.serializer()).libraries.filter { it.kind == "music" }
                }.getOrDefault(emptyList())
                libs.map { folder(LIB + it.id, it.name, MediaMetadata.MEDIA_TYPE_FOLDER_ALBUMS) } + offline
            }
            "offline" -> MusicOffline.albums(context).map { album(app, it.album) }
            "lib" -> {
                val out = mutableListOf<AlbumCard>()
                var cursor: String? = ""
                while (cursor != null && out.size < MAX_ALBUMS) {
                    val q = if (cursor.isEmpty()) "" else "?cursor=${Api.q(cursor)}"
                    val page = app.api.get("/api/v1/media/libraries/$key/albums$q", AlbumPage.serializer())
                    out += page.items
                    cursor = page.next
                }
                out.take(MAX_ALBUMS).map { album(app, it) }
            }
            "album" -> {
                val d = runCatching { app.api.get("/api/v1/media/albums/$key", org.platform.app.api.AlbumDetail.serializer()) }
                    .getOrElse { e -> MusicOffline.album(context, key) ?: throw e }
                tracks(app, d)
            }
            else -> emptyList()
        }
    }
}
