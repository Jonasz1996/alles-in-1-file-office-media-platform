package org.platform.app

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import org.platform.app.api.appLanguage

/** De map op het platform waar gedeelde bestanden komen (in de hoofdmap), in de taal van de app. */
val SHARE_FOLDER: String
    get() = if (appLanguage() == "en") "Shared from Android" else "Gedeeld vanaf Android"

/** De bestanden uit een deel-intent (één of meer, ACTION_SEND of ACTION_SEND_MULTIPLE). */
fun sharedUris(intent: Intent?): List<Uri> {
    if (intent == null) return emptyList()
    @Suppress("DEPRECATION")
    return when (intent.action) {
        Intent.ACTION_SEND -> listOfNotNull(
            if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else intent.getParcelableExtra(Intent.EXTRA_STREAM),
        )
        Intent.ACTION_SEND_MULTIPLE ->
            (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            else intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM)).orEmpty()
        else -> emptyList()
    }
}

/**
 * "Delen" naar het platform (0.2.32): een foto, pdf of ander bestand uit een andere app gaat naar
 * de map [SHARE_FOLDER] op het platform. Geen eigen scherm: een melding bij het begin en het
 * einde, en de activity sluit meteen (de upload loopt in de app door).
 */
class ShareActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as PlatformApp
        val uris = sharedUris(intent)
        if (uris.isEmpty()) {
            finish()
            return
        }
        if (!app.session.loggedIn) {
            Toast.makeText(this, getString(R.string.share_login_first), Toast.LENGTH_LONG).show()
            finish()
            return
        }
        // Uploaden in UploadService (0.2.48): dit venster sluit meteen, de upload loopt door
        // (de leestoegang tot de content://-adressen gaat mee in de intent naar de service)
        Toast.makeText(this, resources.getQuantityString(R.plurals.share_busy, uris.size, uris.size), Toast.LENGTH_SHORT).show()
        org.platform.app.ui.UploadService.start(this, null, uris)
        finish()
    }
}
