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

    /** Coil: posters met een vaste sleutel en schijfcache (ui/Images.kt), via de OkHttp van de API. */
    override fun newImageLoader(): ImageLoader = platformImageLoader(this, api.http)
}
