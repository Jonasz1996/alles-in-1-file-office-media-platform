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
    }

    /**
     * Uitloggen (0.2.19): afmelden op de server en alles van dit account opruimen. De muziek stopt
     * (die speelde anders door met de oude sessie, ook op het vergrendelscherm), de slaaptimer gaat
     * uit, en de posters gaan uit de cache (die zijn van wat dit account mocht zien).
     */
    @OptIn(coil.annotation.ExperimentalCoilApi::class)
    suspend fun signOut() {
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
        }
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            runCatching { coil.Coil.imageLoader(this@PlatformApp).diskCache?.clear() }
        }
    }

    /** Coil: posters met een vaste sleutel en schijfcache (ui/Images.kt), via de OkHttp van de API. */
    override fun newImageLoader(): ImageLoader = platformImageLoader(this, api.http)
}
