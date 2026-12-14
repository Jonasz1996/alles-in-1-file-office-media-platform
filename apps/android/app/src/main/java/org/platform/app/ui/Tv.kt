package org.platform.app.ui

import android.app.UiModeManager
import android.content.Context
import android.content.res.Configuration
import android.view.KeyEvent
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

/**
 * Android TV (0.2.10). De app draait ook op een tv met afstandsbediening: ze staat in de
 * tv-launcher (manifest: LEANBACK_LAUNCHER en een banner) en alles is met de pijltjes te bereiken.
 * Wat de focus heeft, krijgt een rand en wordt iets groter ([tvFocus]); zonder dat zie je op een
 * tv niet waar je staat.
 */
fun Context.isTv(): Boolean {
    val ui = getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager
    return ui?.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION
}

/** Een rand en iets groter zolang dit element de focus heeft (pijltjes van de afstandsbediening). */
fun Modifier.tvFocus(): Modifier = composed {
    var focused by remember { mutableStateOf(false) }
    val color = MaterialTheme.colorScheme.primary
    this
        .onFocusChanged { focused = it.hasFocus }
        .scale(if (focused) 1.05f else 1f)
        .border(3.dp, if (focused) color else Color.Transparent, RoundedCornerShape(10.dp))
}

/**
 * Toetsen van de afstandsbediening voor heel de app (0.8.3): MainActivity geeft elke toets eerst
 * hier. Zolang de speler open is, opent Menu of Ondertitels (CC) het menu Ondertitels en audio:
 * de knoppen rechtsboven in de speler zijn op een tv met de pijltjes niet te bereiken.
 */
object TvKeys {
    /** Gezet door de speler zolang ze open is. */
    var onMenu: (() -> Unit)? = null

    fun handle(event: KeyEvent): Boolean {
        val menu = onMenu ?: return false
        if (!opensMenu(event.keyCode)) return false
        if (event.action == KeyEvent.ACTION_UP) menu()
        return true
    }

    /** Welke toetsen het menu openen (puur, getest in PureTest). */
    fun opensMenu(keyCode: Int): Boolean =
        keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_CAPTIONS
}
