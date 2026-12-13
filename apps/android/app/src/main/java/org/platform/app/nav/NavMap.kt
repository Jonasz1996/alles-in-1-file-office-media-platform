package org.platform.app.nav

import android.content.Context
import android.graphics.Color
import android.os.Bundle
import okhttp3.OkHttpClient
import org.maplibre.android.MapLibre
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.camera.CameraUpdateFactory
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.geometry.LatLngBounds
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapLibreMapOptions
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.Style
import org.maplibre.android.module.http.HttpRequestUtil
import org.maplibre.android.style.layers.CircleLayer
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory
import org.maplibre.android.style.sources.GeoJsonSource

/**
 * De kaart (MapLibre Native) zonder Compose: voor het scherm Navigatie in de app en voor het
 * scherm in de auto (fase 3, auto/). Lagen bovenop de stijl: de route (en een andere route
 * lichter), de bestemming en je plek.
 */
class NavMap(context: Context, textureView: Boolean = false) {
    val view: MapView
    var map: MapLibreMap? = null
        private set
    private var style: Style? = null
    private var pending: (() -> Unit)? = null
    private var styleJson: String? = null

    // Wat er getekend moet worden; opnieuw na een nieuwe stijl (licht/donker, offline/online)
    private var routeLine: List<List<Double>> = emptyList()
    private var altLine: List<List<Double>> = emptyList()
    private var dest: Pair<Double, Double>? = null
    private var me: Pair<Double, Double>? = null

    var onLongClick: ((lat: Double, lon: Double) -> Unit)? = null
    /** De gebruiker verschuift de kaart zelf: niet meer volgen. */
    var onUserMove: (() -> Unit)? = null

    init {
        MapLibre.getInstance(context.applicationContext)
        val opts = MapLibreMapOptions.createFromAttributes(context).textureMode(textureView)
        view = MapView(context, opts)
        view.getMapAsync { m ->
            map = m
            m.uiSettings.isCompassEnabled = true
            m.uiSettings.isAttributionEnabled = true
            m.uiSettings.isLogoEnabled = false
            m.addOnMapLongClickListener { p ->
                onLongClick?.invoke(p.latitude, p.longitude)
                onLongClick != null
            }
            m.addOnCameraMoveStartedListener { reason ->
                if (reason == MapLibreMap.OnCameraMoveStartedListener.REASON_API_GESTURE) onUserMove?.invoke()
            }
            styleJson?.let { load(it) }
            pending?.invoke()
            pending = null
        }
    }

    /** Een stijl (JSON) laden; alleen als ze anders is dan de huidige. */
    fun setStyle(json: String) {
        if (json == styleJson && style != null) return
        styleJson = json
        if (map != null) load(json)
    }

    private fun load(json: String) {
        val m = map ?: return
        style = null
        m.setStyle(Style.Builder().fromJson(json)) { s ->
            style = s
            s.addSource(GeoJsonSource(ALT, NavLogic.EMPTY_GEOJSON))
            s.addSource(GeoJsonSource(ROUTE, NavLogic.EMPTY_GEOJSON))
            s.addSource(GeoJsonSource(DEST, NavLogic.EMPTY_GEOJSON))
            s.addSource(GeoJsonSource(ME, NavLogic.EMPTY_GEOJSON))
            s.addLayer(
                LineLayer(ALT, ALT).withProperties(
                    PropertyFactory.lineColor(Color.parseColor("#8fb0e8")),
                    PropertyFactory.lineWidth(6f),
                    PropertyFactory.lineCap(Property.LINE_CAP_ROUND),
                    PropertyFactory.lineJoin(Property.LINE_JOIN_ROUND),
                ),
            )
            s.addLayer(
                LineLayer("$ROUTE-rand", ROUTE).withProperties(
                    PropertyFactory.lineColor(Color.parseColor("#1b4ea8")),
                    PropertyFactory.lineWidth(10f),
                    PropertyFactory.lineCap(Property.LINE_CAP_ROUND),
                    PropertyFactory.lineJoin(Property.LINE_JOIN_ROUND),
                ),
            )
            s.addLayer(
                LineLayer(ROUTE, ROUTE).withProperties(
                    PropertyFactory.lineColor(Color.parseColor("#2f6fde")),
                    PropertyFactory.lineWidth(7f),
                    PropertyFactory.lineCap(Property.LINE_CAP_ROUND),
                    PropertyFactory.lineJoin(Property.LINE_JOIN_ROUND),
                ),
            )
            s.addLayer(
                CircleLayer(DEST, DEST).withProperties(
                    PropertyFactory.circleRadius(9f),
                    PropertyFactory.circleColor(Color.parseColor("#d32f2f")),
                    PropertyFactory.circleStrokeColor(Color.WHITE),
                    PropertyFactory.circleStrokeWidth(3f),
                ),
            )
            s.addLayer(
                CircleLayer(ME, ME).withProperties(
                    PropertyFactory.circleRadius(9f),
                    PropertyFactory.circleColor(Color.parseColor("#2f6fde")),
                    PropertyFactory.circleStrokeColor(Color.WHITE),
                    PropertyFactory.circleStrokeWidth(3f),
                ),
            )
            redraw()
        }
    }

    private fun source(id: String): GeoJsonSource? = style?.getSourceAs(id)

    private fun redraw() {
        source(ROUTE)?.setGeoJson(if (routeLine.size > 1) NavLogic.lineGeoJson(routeLine) else NavLogic.EMPTY_GEOJSON)
        source(ALT)?.setGeoJson(if (altLine.size > 1) NavLogic.lineGeoJson(altLine) else NavLogic.EMPTY_GEOJSON)
        source(DEST)?.setGeoJson(dest?.let { NavLogic.pointGeoJson(it.second, it.first) } ?: NavLogic.EMPTY_GEOJSON)
        source(ME)?.setGeoJson(me?.let { NavLogic.pointGeoJson(it.second, it.first) } ?: NavLogic.EMPTY_GEOJSON)
    }

    fun setRoute(line: List<List<Double>>, alt: List<List<Double>> = emptyList()) {
        routeLine = line
        altLine = alt
        redraw()
    }

    fun setDestination(lat: Double?, lon: Double?) {
        dest = if (lat != null && lon != null) lat to lon else null
        redraw()
    }

    fun setPosition(lat: Double?, lon: Double?) {
        me = if (lat != null && lon != null) lat to lon else null
        redraw()
    }

    private fun whenReady(block: (MapLibreMap) -> Unit) {
        val m = map
        if (m != null) block(m) else pending = { map?.let(block) }
    }

    /** Naar een plek; met `bearing` en kanteling bij het rijden. */
    fun moveTo(lat: Double, lon: Double, zoom: Double, bearing: Double = 0.0, tilt: Double = 0.0, animate: Boolean = true) =
        whenReady { m ->
            val pos = CameraPosition.Builder().target(LatLng(lat, lon)).zoom(zoom).bearing(bearing).tilt(tilt).build()
            val u = CameraUpdateFactory.newCameraPosition(pos)
            if (animate) m.animateCamera(u, 800) else m.moveCamera(u)
        }

    /** Een gebied [west, zuid, oost, noord] helemaal in beeld. */
    fun fit(bbox: List<Double>, padding: Int = 80) = whenReady { m ->
        if (bbox.size != 4) return@whenReady
        val b = LatLngBounds.Builder()
            .include(LatLng(bbox[1], bbox[0]))
            .include(LatLng(bbox[3], bbox[2]))
            .build()
        m.animateCamera(CameraUpdateFactory.newLatLngBounds(b, padding), 800)
    }

    /** De lijn in beeld (een route na het plannen). */
    fun fitLine(line: List<List<Double>>, padding: Int = 120) {
        if (line.size < 2) return
        fit(listOf(line.minOf { it[0] }, line.minOf { it[1] }, line.maxOf { it[0] }, line.maxOf { it[1] }), padding)
    }

    fun center(): Pair<Double, Double>? = map?.cameraPosition?.target?.let { it.latitude to it.longitude }

    // De levensloop van de MapView, elke stap één keer (Compose en de auto roepen ze vrij aan)
    private var stage = 0 // 0 niets, 1 gemaakt, 2 gestart, 3 actief, -1 weg

    fun onCreate(state: Bundle?) {
        if (stage != 0) return
        view.onCreate(state)
        stage = 1
    }

    fun onStart() {
        if (stage != 1) return
        view.onStart()
        stage = 2
    }

    fun onResume() {
        if (stage != 2) return
        view.onResume()
        stage = 3
    }

    fun onPause() {
        if (stage != 3) return
        view.onPause()
        stage = 2
    }

    fun onStop() {
        onPause()
        if (stage != 2) return
        view.onStop()
        stage = 1
    }

    fun onDestroy() {
        onStop()
        onLongClick = null
        onUserMove = null
        if (stage != 1) return
        view.onDestroy()
        stage = -1
    }

    companion object {
        private const val ROUTE = "nav-route"
        private const val ALT = "nav-alt"
        private const val DEST = "nav-dest"
        private const val ME = "nav-me"
        private var installedFor: Any? = null

        /**
         * Kaarttegels van het platform (online) met het token: MapLibre gebruikt deze OkHttp.
         * `token` geeft het huidige access-token; `fresh` ververst het na een 401.
         */
        fun installHttp(owner: Any, base: OkHttpClient, server: () -> String?, token: () -> String?, fresh: () -> String?) {
            if (installedFor === owner) return
            installedFor = owner
            val client = base.newBuilder()
                .addInterceptor { chain ->
                    val req = chain.request()
                    val host = server()?.trimEnd('/')
                    val ours = host != null && req.url.toString().startsWith("$host/api/v1/navigatie/")
                    val t = if (ours) token() else null
                    val res = chain.proceed(if (t != null) req.newBuilder().header("Authorization", "Bearer $t").build() else req)
                    if (ours && res.code == 401) {
                        val n = fresh()
                        if (n != null && n != t) {
                            res.close()
                            return@addInterceptor chain.proceed(req.newBuilder().header("Authorization", "Bearer $n").build())
                        }
                    }
                    res
                }
                .build()
            HttpRequestUtil.setOkHttpClient(client)
        }
    }
}
