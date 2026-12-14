package org.platform.app.find

import android.content.Context
import android.content.SharedPreferences

/**
 * De instellingen van Toestel zoeken (0.4.0) en wat de laatste melding gaf. Geen geheimen: de
 * sleutel van dit toestel staat versleuteld in de sessie (Session.findToken).
 */
class FindPrefs(context: Context) {
    private val prefs: SharedPreferences =
        context.getSharedPreferences("platform.find", Context.MODE_PRIVATE)

    var enabled: Boolean
        get() = prefs.getBoolean("enabled", false)
        set(v) = prefs.edit().putBoolean("enabled", v).apply()

    /** Direct bereikbaar: een dienst met een open verbinding, zodat laten rinkelen meteen werkt. */
    var direct: Boolean
        get() = prefs.getBoolean("direct", true)
        set(v) = prefs.edit().putBoolean("direct", v).apply()

    /** Om de zoveel minuten de plek melden (15, 30 of 60; Android kan niet vaker dan 15). */
    var intervalMin: Int
        get() = interval(prefs.getInt("interval", INTERVALS.first()))
        set(v) = prefs.edit().putInt("interval", interval(v)).apply()

    var lastReport: Long
        get() = prefs.getLong("last_report", 0)
        set(v) = prefs.edit().putLong("last_report", v).apply()

    /** De tijd van de laatste plek die naar het platform ging: dezelfde (oude) plek niet nog eens. */
    var lastFixTime: Long
        get() = prefs.getLong("last_fix", 0)
        set(v) = prefs.edit().putLong("last_fix", v).apply()

    var lastError: String?
        get() = prefs.getString("last_error", null)
        set(v) = prefs.edit().putString("last_error", v).apply()

    /** Wat het toestel als probleem meldde (no_permission, no_background, location_off, no_fix). */
    var lastProblem: String?
        get() = prefs.getString("last_problem", null)
        set(v) = prefs.edit().putString("last_problem", v).apply()

    companion object {
        val INTERVALS = listOf(15, 30, 60)

        /** De dichtstbijzijnde keuze die niet korter is (puur, getest in PureTest). */
        fun interval(minutes: Int): Int = INTERVALS.firstOrNull { it >= minutes } ?: INTERVALS.last()
    }
}
