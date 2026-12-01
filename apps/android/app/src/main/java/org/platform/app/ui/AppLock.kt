package org.platform.app.ui

import android.app.Activity
import android.content.Context
import android.view.WindowManager
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import org.platform.app.R

/**
 * App-vergrendeling (0.2.43, optioneel, in Synchroniseren → Beveiliging): bij het openen en na een
 * minuut weg ontgrendelen met vingerafdruk, gezicht of de pincode van het toestel
 * (BiometricPrompt). Zolang hij aan staat, toont "Recente apps" geen inhoud (FLAG_SECURE).
 */
object AppLock {
    const val AUTHENTICATORS = BIOMETRIC_WEAK or DEVICE_CREDENTIAL

    /** Zo lang mag de app weg zijn zonder opnieuw te ontgrendelen. */
    const val GRACE_MS = 60_000L

    private fun prefs(context: Context) = context.getSharedPreferences("app_lock", Context.MODE_PRIVATE)

    fun enabled(context: Context): Boolean = prefs(context).getBoolean("on", false)

    fun setEnabled(activity: Activity, on: Boolean) {
        prefs(activity).edit().putBoolean("on", on).apply()
        secure(activity, on)
    }

    /** Kan dit toestel ontgrendelen (vingerafdruk, gezicht of een schermvergrendeling)? */
    fun available(context: Context): Boolean =
        BiometricManager.from(context).canAuthenticate(AUTHENTICATORS) == BiometricManager.BIOMETRIC_SUCCESS

    fun secure(activity: Activity, on: Boolean) {
        if (on) activity.window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        else activity.window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
    }

    /** Opnieuw ontgrendelen? (puur, getest in PureTest) Nooit ontgrendeld (0) of langer weg dan de marge. */
    fun needsUnlock(unlockedAt: Long, backgroundAt: Long, now: Long, grace: Long = GRACE_MS): Boolean =
        unlockedAt == 0L || (backgroundAt > 0 && backgroundAt >= unlockedAt && now - backgroundAt > grace)

    fun prompt(activity: FragmentActivity, onOk: () -> Unit) {
        val prompt = BiometricPrompt(
            activity,
            ContextCompat.getMainExecutor(activity),
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) = onOk()
            },
        )
        prompt.authenticate(
            BiometricPrompt.PromptInfo.Builder()
                .setTitle(activity.getString(R.string.lock_title))
                .setAllowedAuthenticators(AUTHENTICATORS)
                .build(),
        )
    }
}

/** Wat je ziet zolang de app vergrendeld is. */
@Composable
fun LockedScreen(onUnlock: () -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(stringResource(R.string.lock_title), style = MaterialTheme.typography.headlineSmall)
        Button(onClick = onUnlock) { Text(stringResource(R.string.lock_unlock)) }
    }
}
