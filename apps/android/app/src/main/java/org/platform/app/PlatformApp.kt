package org.platform.app

import android.app.Application
import coil.ImageLoader
import coil.ImageLoaderFactory
import org.platform.app.api.Api
import org.platform.app.api.Session
import org.platform.app.ui.platformImageLoader

/** De app: één sessie (adres en tokens) en één API-client voor alles. */
class PlatformApp : Application(), ImageLoaderFactory {
    lateinit var session: Session
        private set
    lateinit var api: Api
        private set

    /** "Wie kijkt er?" is bij deze start van de app al gevraagd (Profiles.kt). */
    var profileAsked = false

    override fun onCreate() {
        super.onCreate()
        session = Session(this)
        api = Api(session)
        // Synchroniseren op de achtergrond (als er iets aan staat)
        org.platform.app.sync.SyncWorker.schedule(this)
        // Toestel zoeken (0.4.0): de meldingen en direct bereikbaar (als het aan staat)
        org.platform.app.find.Find.resume(this)
        // Meldingscentrum (0.5.0): om de 15 minuten de problemen van het centrale meldingsysteem
        org.platform.app.meldingen.MeldingenWorker.schedule(this)
        // Navigatie (0.6.0): routes via het platform, de dienst tijdens het navigeren
        org.platform.app.nav.Nav.init(this)
    }

    /**
     * Uitloggen (0.2.19): afmelden op de server en alles van dit account opruimen. De muziek stopt
     * (die speelde anders door met de oude sessie, ook op het vergrendelscherm), de slaaptimer gaat
     * uit, en de posters gaan uit de cache (die zijn van wat dit account mocht zien). Toestel zoeken
     * gaat uit (0.4.0).
     */
    @OptIn(coil.annotation.ExperimentalCoilApi::class)
    suspend fun signOut() {
        // Toestel zoeken uit: de sleutel hoort bij dit account (0.4.0)
        org.platform.app.find.Find.disable(this)
        // Meldingscentrum: de meldingen waren van dit account
        org.platform.app.meldingen.Meldingen.reset(this)
        api.logout()
        profileAsked = false
        org.platform.app.media.RecentSearches.clear(this)
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) {
            org.platform.app.music.SleepTimer.cancel()
            val f = org.platform.app.music.Music.controller(this@PlatformApp)
            f.addListener({
                runCatching { f.get() }.getOrNull()?.let { c ->
                    c.stop()
                    c.clearMediaItems()
                }
            }, androidx.core.content.ContextCompat.getMainExecutor(this@PlatformApp))
            coil.Coil.imageLoader(this@PlatformApp).memoryCache?.clear()
            // Gesprekken: de pagina hield het token van dit account
            org.platform.app.ui.ChatWeb.reset()
            // Navigatie: route en bestemmingen waren van dit account (de kaarten blijven)
            org.platform.app.nav.NavEngine.clear(this@PlatformApp)
            org.platform.app.nav.NavStore.reset(this@PlatformApp)
        }
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            runCatching { coil.Coil.imageLoader(this@PlatformApp).diskCache?.clear() }
        }
    }

    /** Coil: posters met een vaste sleutel en schijfcache (ui/Images.kt), via de OkHttp van de API. */
    override fun newImageLoader(): ImageLoader = platformImageLoader(this, api.http)
}
