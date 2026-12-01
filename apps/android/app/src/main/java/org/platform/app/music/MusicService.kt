package org.platform.app.music

import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.ResolvingDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.runBlocking
import org.platform.app.PlatformApp
import org.platform.app.api.PlayIn
import org.platform.app.api.PlayOut
import org.platform.app.media.streamUrl
import java.util.concurrent.ConcurrentHashMap

/** Het adres in de wachtrij: platform-music://<node-id>; de echte stroom komt pas bij het spelen. */
const val MUSIC_SCHEME = "platform-music"

fun musicUri(node: String): Uri = Uri.parse("$MUSIC_SCHEME://$node")

/**
 * Muziek op de achtergrond (Android-app 0.2): een MediaSessionService met ExoPlayer. Speelt door
 * met het scherm uit, met een melding en de knoppen op het vergrendelscherm, een koptelefoon of
 * in de auto. Elk nummer krijgt pas een sessie (POST …/play) als ExoPlayer het opent: de
 * wachtrij kan dus een heel album zijn zonder tien sessies tegelijk. Een sessie die intussen
 * verlopen is, geeft een fout; dan één keer opnieuw (nieuwe sessie).
 */
@OptIn(UnstableApi::class)
class MusicService : MediaSessionService() {
    private var session: MediaSession? = null
    private val resolved = ConcurrentHashMap<String, Pair<Uri, Long>>()

    private fun resolve(app: PlatformApp, node: String): Uri {
        // Offline (0.2.36): staat het nummer helemaal op het toestel, dan van daar
        MusicOffline.local(this, node)?.let { return Uri.fromFile(it) }
        val now = SystemClock.elapsedRealtime()
        resolved[node]?.let { (uri, at) -> if (now - at < 20 * 60_000) return uri }
        val out = runBlocking {
            app.api.send("POST", "/api/v1/media/$node/play", PlayIn.serializer(), PlayIn(), PlayOut.serializer())!!
        }
        val uri = Uri.parse(streamUrl(app, out))
        resolved[node] = uri to now
        return uri
    }

    override fun onCreate() {
        super.onCreate()
        val app = application as PlatformApp
        val sources = ResolvingDataSource.Factory(DefaultDataSource.Factory(this)) { spec: DataSpec ->
            val uri = spec.uri
            if (uri.scheme == MUSIC_SCHEME && uri.host != null) spec.withUri(resolve(app, uri.host!!)) else spec
        }
        val player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(sources))
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build(),
                true,
            )
            .setHandleAudioBecomingNoisy(true)
            .build()
        var retried: String? = null
        player.addListener(object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                // Verlopen sessie (410) of netwerk weg: één keer met een nieuwe sessie
                val id = player.currentMediaItem?.mediaId ?: return
                if (retried == id) return
                retried = id
                resolved.remove(id)
                player.prepare()
                player.play()
            }
        })
        session = MediaSession.Builder(this, player)
            .setCallback(object : MediaSession.Callback {
                // Een item van de app heeft alleen de node-id (mediaId): het adres hier invullen
                override fun onAddMediaItems(
                    mediaSession: MediaSession,
                    controller: MediaSession.ControllerInfo,
                    mediaItems: MutableList<MediaItem>,
                ): ListenableFuture<MutableList<MediaItem>> =
                    Futures.immediateFuture(
                        mediaItems.map { it.buildUpon().setUri(musicUri(it.mediaId)).build() }.toMutableList(),
                    )
            })
            .build()
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    override fun onTaskRemoved(rootIntent: Intent?) {
        val p = session?.player
        if (p == null || !p.playWhenReady || p.mediaItemCount == 0) stopSelf()
    }

    override fun onDestroy() {
        session?.run {
            player.release()
            release()
        }
        session = null
        super.onDestroy()
    }
}
