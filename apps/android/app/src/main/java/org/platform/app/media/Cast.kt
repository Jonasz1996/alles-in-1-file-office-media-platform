package org.platform.app.media

import android.content.Context
import android.view.ContextThemeWrapper
import androidx.mediarouter.app.MediaRouteButton
import com.google.android.gms.cast.CastMediaControlIntent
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
