package org.platform.app.media

import android.content.Context
import android.view.ContextThemeWrapper
import androidx.annotation.OptIn
import androidx.media3.cast.DefaultMediaItemConverter
import androidx.media3.cast.MediaItemConverter
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.mediarouter.app.MediaRouteButton
import com.google.android.gms.cast.CastMediaControlIntent
import com.google.android.gms.cast.MediaInfo
import com.google.android.gms.cast.MediaQueueItem
import com.google.android.gms.cast.MediaTrack
import com.google.android.gms.cast.framework.CastButtonFactory
import com.google.android.gms.cast.framework.CastContext
import com.google.android.gms.cast.framework.CastOptions
import com.google.android.gms.cast.framework.OptionsProvider
import com.google.android.gms.cast.framework.SessionProvider

/**
 * Chromecast (Android-app 0.2) met de Default Media Receiver van Google: geen eigen
 * ontvanger-app nodig. De Chromecast haalt de stroom zelf bij het platform (de sleutel staat in
 * het adres), dus hij moet het adres van het platform kunnen bereiken (zelfde netwerk, of het
 * publieke domein). De server krijgt voor de cast een eigen profiel: altijd HLS met H.264 en AAC
 * (ClientProfile.chromecast()).
 */
class CastOptionsProvider : OptionsProvider {
    override fun getCastOptions(context: Context): CastOptions =
        CastOptions.Builder()
            .setReceiverApplicationId(CastMediaControlIntent.DEFAULT_MEDIA_RECEIVER_APPLICATION_ID)
            .build()

    override fun getAdditionalSessionProviders(context: Context): List<SessionProvider>? = null
}

object Cast {
    /** De CastContext, of null op een toestel zonder Google Play-services. */
    @Suppress("DEPRECATION")
    fun context(context: Context): CastContext? =
        try {
            CastContext.getSharedInstance(context.applicationContext)
        } catch (e: Exception) {
            null
        }

    /** De cast-knop (kiest een Chromecast); wit op de zwarte speler. */
    fun button(context: Context): MediaRouteButton {
        val themed = ContextThemeWrapper(context, androidx.appcompat.R.style.Theme_AppCompat)
        return MediaRouteButton(themed).also {
            runCatching { CastButtonFactory.setUpMediaRouteButton(context.applicationContext, it) }
        }
    }
}

/**
 * Losse ondertitels naar de Chromecast (0.2.2): de omzetter van Media3 stuurt alleen de film; deze
 * zet de WebVTT-ondertitels van het item (subtitleConfigurations) erbij als tekstsporen van de
 * cast (id 1, 2, … in de volgorde van de lijst). Het spoor met SELECTION_FLAG_DEFAULT staat
 * meteen aan. De ontvanger haalt de .vtt zelf op (CORS: Access-Control-Allow-Origin op
 * /api/v1/stream/, zie StreamHeaders).
 */
@OptIn(UnstableApi::class)
class SubtitleConverter : MediaItemConverter {
    private val base = DefaultMediaItemConverter()

    override fun toMediaQueueItem(mediaItem: MediaItem): MediaQueueItem {
        val item = base.toMediaQueueItem(mediaItem)
        val subs = mediaItem.localConfiguration?.subtitleConfigurations.orEmpty()
        val info = item.media
        if (subs.isEmpty() || info == null) return item
        val tracks = subs.mapIndexed { i, s ->
            MediaTrack.Builder(castTrackId(i), MediaTrack.TYPE_TEXT)
                .setSubtype(MediaTrack.SUBTYPE_SUBTITLES)
                .setContentId(s.uri.toString())
                .setContentType(MimeTypes.TEXT_VTT)
                .apply {
                    s.language?.let { setLanguage(it) }
                    s.label?.let { setName(it) }
                }
                .build()
        }
        val media = MediaInfo.Builder(info.contentId)
            .setStreamType(info.streamType)
            .setContentType(info.contentType ?: MimeTypes.APPLICATION_M3U8)
            .setMediaTracks(tracks)
            .apply {
                info.contentUrl?.let { setContentUrl(it) }
                info.metadata?.let { setMetadata(it) }
                info.customData?.let { setCustomData(it) }
                if (info.streamDuration > 0) setStreamDuration(info.streamDuration)
            }
            .build()
        val on = subs.indexOfFirst { (it.selectionFlags and C.SELECTION_FLAG_DEFAULT) != 0 }
        return MediaQueueItem.Builder(media)
            .apply { if (on >= 0) setActiveTrackIds(longArrayOf(castTrackId(on))) }
            .build()
    }

    override fun toMediaItem(mediaQueueItem: MediaQueueItem): MediaItem = base.toMediaItem(mediaQueueItem)
}

/** Het id van het zoveelste tekstspoor op de cast (0 is geen geldig id bij Cast). */
fun castTrackId(index: Int): Long = index + 1L
