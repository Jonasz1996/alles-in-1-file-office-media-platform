package org.platform.app.find

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Na een herstart van het toestel of een update van de app: Toestel zoeken weer opstarten (de
 * dienst voor direct bereikbaar; de meldingen van WorkManager lopen vanzelf door).
 */
class FindBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED -> Find.resume(context)
        }
    }
}
