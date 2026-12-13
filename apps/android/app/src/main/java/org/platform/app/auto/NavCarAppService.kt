package org.platform.app.auto

import android.content.Intent
import android.content.pm.ApplicationInfo
import androidx.car.app.CarAppService
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.ScreenManager
import androidx.car.app.Session
import androidx.car.app.validation.HostValidator
import org.platform.app.nav.NavLogic
import org.platform.app.nav.Place

/**
 * Navigatie in Android Auto (0.7.0, fase 3): een eigen navigatie-app in de auto (Car App
 * Library, NavigationTemplate). De kaart, de route en de stappen komen uit dezelfde NavEngine en
 * NavMap als op de telefoon. Bijladen (sideload): in Android Auto de ontwikkelaarsinstellingen aan
 * en "Onbekende bronnen" toestaan (docs/navigatie.md).
 */
class NavCarAppService : CarAppService() {
    override fun createHostValidator(): HostValidator {
        // Een debug-APK (zelf gebouwd of uit de CI) werkt met elke host, ook de Desktop Head Unit
        val debuggable = applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        return if (debuggable) {
            HostValidator.ALLOW_ALL_HOSTS_VALIDATOR
        } else {
            HostValidator.Builder(applicationContext)
                .addAllowedHosts(androidx.car.app.R.array.hosts_allowlist_sample)
                .build()
        }
    }

    override fun onCreateSession(): Session = NavCarSession()
}

class NavCarSession : Session() {
    override fun onCreateScreen(intent: Intent): Screen {
        val main = NavCarScreen(carContext)
        // Een bestemming in de intent: de kaart eronder, het scherm van de bestemming erboven
        val target = target(intent) ?: return main
        carContext.getCarService(ScreenManager::class.java).push(main)
        return target
    }

    override fun onNewIntent(intent: Intent) {
        val target = target(intent) ?: return
        val sm = carContext.getCarService(ScreenManager::class.java)
        sm.popToRoot()
        sm.push(target)
    }

    /** "Navigeer naar ..." van de assistent of een andere app: geo:lat,lon of geo:0,0?q=adres. */
    private fun target(intent: Intent): Screen? {
        if (intent.action != CarContext.ACTION_NAVIGATE) return null
        val (point, query) = NavLogic.parseGeo(intent.dataString ?: return null)
        return when {
            point != null -> RouteScreen(
                carContext,
                Place("%.5f, %.5f".format(java.util.Locale.ROOT, point.first, point.second), "", point.first, point.second),
            )
            query != null -> SearchScreen(carContext, query)
            else -> null
        }
    }
}
