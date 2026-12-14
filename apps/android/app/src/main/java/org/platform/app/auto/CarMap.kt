package org.platform.app.auto

import android.app.Presentation
import android.graphics.Rect
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import androidx.car.app.CarContext
import androidx.car.app.SurfaceCallback
import androidx.car.app.SurfaceContainer
import org.maplibre.android.camera.CameraUpdateFactory
import org.platform.app.nav.NavMap
import kotlin.math.ln

/**
 * De kaart op het scherm van de auto: Android Auto geeft een Surface; daarop een eigen
 * (virtueel) scherm met een Presentation, en daarin dezelfde NavMap als op de telefoon.
 * Schuiven en zoomen met de vinger (of de draaiknop) van de auto.
 */
class CarMap(private val carContext: CarContext) : SurfaceCallback {
    private var display: VirtualDisplay? = null
    private var presentation: Presentation? = null
    var map: NavMap? = null
        private set
    private var width = 0
    private var height = 0

    /** Een nieuwe kaart staat klaar (na elke nieuwe Surface): stijl, route en plek erop zetten. */
    var onReady: ((NavMap) -> Unit)? = null

    override fun onSurfaceAvailable(surfaceContainer: SurfaceContainer) {
        val surface = surfaceContainer.surface ?: return
        release()
        val dm = carContext.getSystemService(DisplayManager::class.java) ?: return
        val vd = dm.createVirtualDisplay(
            "platform-navigatie",
            surfaceContainer.width,
            surfaceContainer.height,
            surfaceContainer.dpi,
            surface,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_OWN_CONTENT_ONLY,
        ) ?: return
        display = vd
        width = surfaceContainer.width
        height = surfaceContainer.height
        val p = Presentation(carContext, vd.display)
        val m = NavMap(p.context)
        p.setContentView(m.view)
        m.onCreate(null)
        m.onStart()
        m.onResume()
        runCatching { p.show() }
        presentation = p
        map = m
        onReady?.invoke(m)
    }

    override fun onSurfaceDestroyed(surfaceContainer: SurfaceContainer) = release()

    override fun onVisibleAreaChanged(visibleArea: Rect) {
        // De kaart niet onder de kaarten van Android Auto: het midden in het zichtbare deel
        val m = map?.map ?: return
        m.setPadding(
            visibleArea.left,
            visibleArea.top,
            (width - visibleArea.right).coerceAtLeast(0),
            (height - visibleArea.bottom).coerceAtLeast(0),
        )
    }

    override fun onStableAreaChanged(stableArea: Rect) {}

    override fun onScroll(distanceX: Float, distanceY: Float) {
        map?.map?.scrollBy(-distanceX, -distanceY, 0)
        onUserMove?.invoke()
    }

    override fun onScale(focusX: Float, focusY: Float, scaleFactor: Float) {
        if (scaleFactor <= 0f) return
        val m = map?.map ?: return
        m.moveCamera(CameraUpdateFactory.zoomBy(ln(scaleFactor.toDouble()) / ln(2.0)))
        onUserMove?.invoke()
    }

    /** De gebruiker verschuift de kaart: niet meer volgen. */
    var onUserMove: (() -> Unit)? = null

    fun zoom(delta: Double) {
        map?.map?.animateCamera(CameraUpdateFactory.zoomBy(delta))
    }

    fun release() {
        map?.onDestroy()
        map = null
        runCatching { presentation?.dismiss() }
        presentation = null
        display?.release()
        display = null
    }
}
