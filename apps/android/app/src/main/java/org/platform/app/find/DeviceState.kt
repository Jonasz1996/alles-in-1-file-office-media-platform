package org.platform.app.find

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.provider.Settings

/** Wat Toestel zoeken over dit toestel meldt naast de plek: batterij, netwerk, naam. */
object DeviceState {
    /** (procent, laadt het) of (null, null) als Android het niet zegt. */
    fun battery(context: Context): Pair<Int?, Boolean?> {
        val bm = context.getSystemService(BatteryManager::class.java) ?: return null to null
        val level = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY).takeIf { it in 0..100 }
        return level to bm.isCharging
    }

    /** wifi, mobile, ethernet, none of other. */
    fun network(context: Context): String {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return "other"
        val caps = cm.getNetworkCapabilities(cm.activeNetwork ?: return "none") ?: return "none"
        return when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "other"
        }
    }

    /** De naam die je zelf gaf (Instellingen → Over de telefoon), anders merk en model. */
    fun name(context: Context): String =
        runCatching { Settings.Global.getString(context.contentResolver, Settings.Global.DEVICE_NAME) }
            .getOrNull()?.trim()?.takeIf { it.isNotEmpty() } ?: model()

    fun model(): String = modelName(Build.MANUFACTURER.orEmpty(), Build.MODEL.orEmpty())

    /** "Google Pixel 8", zonder het merk twee keer ("samsung SM-S911B" → "Samsung SM-S911B"). Puur. */
    fun modelName(manufacturer: String, model: String): String {
        val brand = manufacturer.trim().replaceFirstChar { it.uppercase() }
        val m = model.trim()
        return when {
            m.isEmpty() -> brand
            brand.isEmpty() || m.lowercase().startsWith(brand.lowercase()) -> m
            else -> "$brand $m"
        }
    }

    fun os(): String = "Android ${Build.VERSION.RELEASE}"
}
