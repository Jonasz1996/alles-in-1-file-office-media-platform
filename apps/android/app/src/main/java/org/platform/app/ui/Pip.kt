package org.platform.app.ui

import android.app.Activity
import android.app.PictureInPictureParams
import android.content.Context
import android.content.ContextWrapper
import android.os.Build
import android.util.Rational
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext

/**
 * Beeld-in-beeld (Android-app 0.2.4). Een speler die video toont, meldt dat met [PipVideo]; druk
 * je dan op "home", dan gaat de app naar een klein venster en speelt de video door. In dat
 * venster verbergt de speler zijn knoppen ([inPip]). Sluit je het venster, dan pauzeert de speler
 * ([onClosed]). Vanaf Android 12 gaat het venster vanzelf open (setAutoEnterEnabled); daarvoor
 * doet MainActivity.onUserLeaveHint het.
 */
object Pip {
    /** Er speelt nu video die naar beeld-in-beeld mag. */
    var videoActive by mutableStateOf(false)
        private set

    /** De app staat nu in een beeld-in-beeld-venster. */
    var inPip by mutableStateOf(false)

    /** Wat de speler doet als het venster dichtgaat (pauzeren). */
    var onClosed: (() -> Unit)? = null

    fun params(active: Boolean = videoActive): PictureInPictureParams =
        PictureInPictureParams.Builder()
            .setAspectRatio(Rational(16, 9))
            .apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) setAutoEnterEnabled(active) }
            .build()

    internal fun set(activity: Activity?, active: Boolean, closed: (() -> Unit)?) {
        videoActive = active
        onClosed = if (active) closed else null
        runCatching { activity?.setPictureInPictureParams(params(active)) }
    }

    /** Vóór Android 12: bij "home" zelf naar het venster. */
    fun enter(activity: Activity) {
        if (!videoActive || Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) return
        runCatching { activity.enterPictureInPictureMode(params()) }
    }
}

/** De speler meldt of hij video toont die naar beeld-in-beeld mag; [pause] bij het sluiten. */
@Composable
fun PipVideo(active: Boolean, pause: () -> Unit) {
    val activity = LocalContext.current.findActivity()
    DisposableEffect(active) {
        Pip.set(activity, active, pause)
        onDispose { Pip.set(activity, false, null) }
    }
}

tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}
