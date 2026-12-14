package org.platform.app.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/**
 * Inloggen via Authentik (0.2.26), zoals docs/fase-11/sso-apps.md. De app praat nooit met
 * Authentik: ze opent in de systeembrowser /api/v1/auth/oidc/start op het platform, met haar eigen
 * PKCE-challenge. Na het inloggen stuurt het platform de browser naar platform://auth?code=…&state=…
 * (het intent-filter van MainActivity), en de app wisselt de code in met haar verifier. Het
 * wachtwoord, passkeys en 2FA blijven in de browser.
 */
object Sso {
    /** De terugkeer uit de browser (MainActivity zet hem, LoginScreen verwerkt hem). */
    var incoming by mutableStateOf<Uri?>(null)

    private fun prefs(context: Context) = context.getSharedPreferences("sso", Context.MODE_PRIVATE)

    /** Verifier, challenge en state voor één poging; de verifier blijft in de app. */
    fun begin(context: Context, server: String) {
        val verifier = randomToken(48)
        val state = randomToken(24)
        // Bewaard: de app kan in de achtergrond gestopt worden terwijl de browser open staat
        prefs(context).edit().putString("verifier", verifier).putString("state", state).apply()
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(startUrl(server, challengeOf(verifier), state)))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
    }

    /** De verifier bij deze state, één keer (daarna weg); null als de state niet klopt. */
    fun take(context: Context, state: String?): String? {
        val p = prefs(context)
        val saved = p.getString("state", null)
        val verifier = p.getString("verifier", null)
        p.edit().clear().apply()
        return if (state != null && saved != null && MessageDigest.isEqual(state.toByteArray(), saved.toByteArray())) verifier else null
    }
}

private val random = SecureRandom()

/** URL-veilig willekeurig, `bytes` bytes. */
fun randomToken(bytes: Int): String {
    val b = ByteArray(bytes)
    random.nextBytes(b)
    return Base64.getUrlEncoder().withoutPadding().encodeToString(b)
}

/** S256: base64url(sha256(verifier)) zonder opvulling (RFC 7636). */
fun challengeOf(verifier: String): String =
    Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))

/** Het adres om in de browser te openen. */
fun startUrl(server: String, challenge: String, state: String): String =
    server.trimEnd('/') + "/api/v1/auth/oidc/start?app=android&challenge=$challenge&state=$state"
