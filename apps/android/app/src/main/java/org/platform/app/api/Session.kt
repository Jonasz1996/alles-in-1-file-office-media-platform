package org.platform.app.api

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys
import java.util.UUID

/**
 * Het adres van het platform en de tokens, versleuteld met een sleutel uit de Android Keystore.
 * Het refresh-token werkt één keer (de server geeft bij elke refresh een nieuw paar).
 */
class Session(context: Context) {
    private val prefs: SharedPreferences = open(context)

    var server: String?
        get() = prefs.getString("server", null)
        set(value) = prefs.edit().putString("server", value).apply()

    var accessToken: String?
        get() = prefs.getString("access", null)
        private set(value) = prefs.edit().putString("access", value).apply()

    var refreshToken: String?
        get() = prefs.getString("refresh", null)
        private set(value) = prefs.edit().putString("refresh", value).apply()

    var userName: String?
        get() = prefs.getString("user", null)
        private set(value) = prefs.edit().putString("user", value).apply()

    /** Het token van het gekozen mediaprofiel (X-Media-Profile), of null: het account zelf. */
    var mediaProfile: String?
        get() = prefs.getString("media_profile", null)
        set(value) = prefs.edit().putString("media_profile", value).apply()

    /** Een vaste id van dit toestel: de origin van de kijkvoortgang. */
    val deviceId: String
        get() = prefs.getString("device", null) ?: UUID.randomUUID().toString().also {
            prefs.edit().putString("device", it).apply()
        }

    /**
     * Toestel zoeken (0.4.0): de eigen sleutel van dit toestel (tz_...) en zijn id op het platform.
     * Blijft bij een verlopen login (clear() laat ze staan), zodat het toestel te vinden blijft;
     * uitloggen zet Toestel zoeken wel uit (PlatformApp.signOut).
     */
    var findToken: String?
        get() = prefs.getString("find_token", null)
        set(value) = put("find_token", value)

    var findDevice: String?
        get() = prefs.getString("find_device", null)
        set(value) = put("find_device", value)

    private fun put(key: String, value: String?) {
        if (value == null) prefs.edit().remove(key).apply() else prefs.edit().putString(key, value).apply()
    }

    val loggedIn: Boolean get() = server != null && refreshToken != null

    fun store(tokens: Tokens) {
        prefs.edit()
            .putString("access", tokens.access_token)
            .putString("refresh", tokens.refresh_token)
            .putString("user", tokens.user.display_name)
            .apply()
    }

    fun clear() {
        prefs.edit().remove("access").remove("refresh").remove("user").remove("media_profile").apply()
    }

    companion object {
        private const val FILE = "platform.session"

        private fun create(context: Context): SharedPreferences = EncryptedSharedPreferences.create(
            FILE,
            MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC),
            context,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )

        /**
         * Het versleutelde bestand openen (0.2.12). Past de sleutel niet (een oude back-up op een
         * nieuw toestel, of een Keystore die gewist is), dan crashte de app bij de start. Nu
         * begint ze opnieuw: bestand weg, opnieuw kiezen en inloggen.
         */
        private fun open(context: Context): SharedPreferences =
            try {
                create(context)
            } catch (e: Exception) {
                android.util.Log.w("Session", "Login onleesbaar, opnieuw beginnen", e)
                context.deleteSharedPreferences(FILE)
                create(context)
            }
    }
}
