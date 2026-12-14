package org.platform.app.media

import android.annotation.SuppressLint
import android.view.GestureDetector
import android.view.MotionEvent
import androidx.media3.ui.PlayerView

/** Hoeveel een dubbeltik spoelt. */
const val DOUBLE_TAP_MS = 10_000L

/**
 * Waar een dubbeltik op `x` (in een beeld van `width` breed) heen spoelt: links terug, rechts
 * vooruit, het midden niets (null). Nooit voor 0 of voorbij het einde (als dat bekend is).
 */
fun doubleTapTarget(x: Float, width: Int, position: Long, duration: Long): Long? {
    if (width <= 0) return null
    val part = x / width
    val target = when {
        part < 1f / 3 -> position - DOUBLE_TAP_MS
        part > 2f / 3 -> position + DOUBLE_TAP_MS
        else -> return null
    }
    val end = if (duration > 0) duration else Long.MAX_VALUE
    return target.coerceIn(0, end)
}

/**
 * Dubbeltik om te spoelen (0.2.14): links 10 s terug, rechts 10 s vooruit. Eén tik toont of
 * verbergt de knoppen zoals altijd; de tweede tik van een dubbeltik gaat niet naar de speler.
 */
@SuppressLint("ClickableViewAccessibility")
fun PlayerView.doubleTapSeek() {
    val detector = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDoubleTap(e: MotionEvent): Boolean {
            val p = player ?: return false
            val to = doubleTapTarget(e.x, width, p.currentPosition, p.duration) ?: return false
            p.seekTo(to)
            return true
        }
    })
    setOnTouchListener { _, event -> detector.onTouchEvent(event) }
}
