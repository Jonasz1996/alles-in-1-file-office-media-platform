package org.platform.app.auto

import android.content.Context
import android.text.SpannableString
import android.text.Spanned
import androidx.car.app.CarContext
import androidx.car.app.CarToast
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ActionStrip
import androidx.car.app.model.CarIcon
import androidx.car.app.model.DateTimeWithZone
import androidx.car.app.model.Distance
import androidx.car.app.model.DurationSpan
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.MessageTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.SearchTemplate
import androidx.car.app.model.Template
import androidx.car.app.navigation.NavigationManager
import androidx.car.app.navigation.NavigationManagerCallback
import androidx.car.app.navigation.model.Maneuver
import androidx.car.app.navigation.model.MessageInfo
import androidx.car.app.navigation.model.NavigationTemplate
import androidx.car.app.navigation.model.RoutePreviewNavigationTemplate
import androidx.car.app.navigation.model.RoutingInfo
import androidx.car.app.navigation.model.Step
import androidx.car.app.navigation.model.TravelEstimate
import androidx.car.app.AppManager
import androidx.core.graphics.drawable.IconCompat
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.nav.Nav
import org.platform.app.nav.NavEngine
import org.platform.app.nav.NavLogic
import org.platform.app.nav.NavMap
import org.platform.app.nav.NavState
import org.platform.app.nav.NavStore
import org.platform.app.nav.Place
import org.platform.app.nav.Turn
import java.util.TimeZone
import kotlin.math.roundToInt

/** Afstand voor Android Auto: meter onder 1 km, anders km. */
internal fun carDistance(m: Double): Distance =
    if (m < 1000) Distance.create(((m / 10).roundToInt() * 10).toDouble(), Distance.UNIT_METERS)
    else Distance.create((m / 100).roundToInt() / 10.0, Distance.UNIT_KILOMETERS)

internal fun icon(context: Context, res: Int): CarIcon =
    CarIcon.Builder(IconCompat.createWithResource(context, res)).build()

internal fun turnRes(t: Turn): Int = when (t.icon) {
    "slight_left" -> R.drawable.ic_turn_slight_left
    "slight_right" -> R.drawable.ic_turn_slight_right
    "left" -> R.drawable.ic_turn_left
    "right" -> R.drawable.ic_turn_right
    "uturn" -> R.drawable.ic_turn_uturn
    "roundabout" -> R.drawable.ic_turn_roundabout
    "destination" -> R.drawable.ic_turn_destination
    else -> R.drawable.ic_turn_straight
}

private fun maneuverType(t: Turn): Int = when (t) {
    Turn.DEPART -> Maneuver.TYPE_DEPART
    Turn.STRAIGHT -> Maneuver.TYPE_STRAIGHT
    Turn.SLIGHT_LEFT -> Maneuver.TYPE_TURN_SLIGHT_LEFT
    Turn.SLIGHT_RIGHT -> Maneuver.TYPE_TURN_SLIGHT_RIGHT
    Turn.LEFT -> Maneuver.TYPE_TURN_NORMAL_LEFT
    Turn.RIGHT -> Maneuver.TYPE_TURN_NORMAL_RIGHT
    Turn.SHARP_LEFT -> Maneuver.TYPE_TURN_SHARP_LEFT
    Turn.SHARP_RIGHT -> Maneuver.TYPE_TURN_SHARP_RIGHT
    Turn.UTURN_LEFT -> Maneuver.TYPE_U_TURN_LEFT
    Turn.UTURN_RIGHT -> Maneuver.TYPE_U_TURN_RIGHT
    Turn.KEEP_LEFT -> Maneuver.TYPE_KEEP_LEFT
    Turn.KEEP_RIGHT -> Maneuver.TYPE_KEEP_RIGHT
    Turn.RAMP_LEFT -> Maneuver.TYPE_ON_RAMP_NORMAL_LEFT
    Turn.RAMP_RIGHT -> Maneuver.TYPE_ON_RAMP_NORMAL_RIGHT
    Turn.EXIT_LEFT -> Maneuver.TYPE_OFF_RAMP_NORMAL_LEFT
    Turn.EXIT_RIGHT -> Maneuver.TYPE_OFF_RAMP_NORMAL_RIGHT
    Turn.MERGE -> Maneuver.TYPE_MERGE_SIDE_UNSPECIFIED
    // Rechts rijden: rotondes tegen de klok in
    Turn.ROUNDABOUT_ENTER -> Maneuver.TYPE_ROUNDABOUT_ENTER_CCW
    Turn.ROUNDABOUT_EXIT -> Maneuver.TYPE_ROUNDABOUT_EXIT_CCW
    Turn.FERRY -> Maneuver.TYPE_FERRY_BOAT
    Turn.DESTINATION -> Maneuver.TYPE_DESTINATION
    Turn.DESTINATION_LEFT -> Maneuver.TYPE_DESTINATION_LEFT
    Turn.DESTINATION_RIGHT -> Maneuver.TYPE_DESTINATION_RIGHT
    Turn.NAME_CHANGE -> Maneuver.TYPE_NAME_CHANGE
    Turn.UNKNOWN -> Maneuver.TYPE_UNKNOWN
}

internal fun carErrorText(context: Context, code: String): String = when (code) {
    "no_position" -> context.getString(R.string.nav_no_position)
    "no_permission" -> context.getString(R.string.auto_no_permission)
    "navigatie_geen_route" -> context.getString(R.string.nav_no_route)
    "offline" -> context.getString(R.string.nav_offline_route)
    "off" -> context.getString(R.string.nav_plugin_off)
    // MessageTemplate weigert een lege tekst (crash): dan "geen route"
    else -> code.ifBlank { context.getString(R.string.nav_no_route) }
}

/** Navigeren beginnen; zonder toestemming voor de plek een melding in de auto (false). */
internal fun carStart(carContext: CarContext): Boolean {
    if (NavEngine.start(carContext)) return true
    CarToast.makeText(carContext, R.string.auto_no_permission, CarToast.LENGTH_LONG).show()
    return false
}

/**
 * Het hoofdscherm in de auto: de kaart (CarMap) met, tijdens het navigeren, de volgende stap en
 * de aankomsttijd. Anders "Waar naartoe?" (recente bestemmingen en zoeken).
 */
class NavCarScreen(carContext: CarContext) : Screen(carContext) {
    private val app = carContext.applicationContext as PlatformApp
    private val carMap = CarMap(carContext)
    private val navManager = carContext.getCarService(NavigationManager::class.java)
    private var follow = true
    private var started = false
    private var shown: String? = null
    private var fitted: Any? = null

    init {
        carContext.getCarService(AppManager::class.java).setSurfaceCallback(carMap)
        navManager.setNavigationManagerCallback(object : NavigationManagerCallback {
            // Een andere navigatie-app begint: wij stoppen
            override fun onStopNavigation() = NavEngine.stop(carContext)
            override fun onAutoDriveEnabled() {}
        })
        carMap.onReady = { setup(it) }
        carMap.onUserMove = {
            if (follow) {
                follow = false
                invalidate()
            }
        }
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onCreate(owner: LifecycleOwner) {
                NavEngine.restore(carContext)
                NavEngine.startLocation(carContext)
                if (!NavEngine.hasPermission(carContext)) {
                    CarToast.makeText(carContext, R.string.auto_no_permission, CarToast.LENGTH_LONG).show()
                }
            }

            override fun onDestroy(owner: LifecycleOwner) {
                NavEngine.stopLocation()
                carMap.release()
                if (started) navManager.navigationEnded()
                started = false
            }
        })
        lifecycleScope.launch { NavEngine.state.collect { onState(it) } }
    }

    private fun setup(m: NavMap) {
        NavMap.installHttp(app, app.api.http, { app.session.server }, { app.session.accessToken }, {
            kotlinx.coroutines.runBlocking { app.api.freshToken() }
        })
        lifecycleScope.launch {
            val s = NavEngine.state.value
            val local = NavStore.local(carContext)
            val region = NavLogic.regionFor(local, s.fix?.lat, s.fix?.lon)
            val style = Nav.style(app, carContext, region, true, if (carContext.isDarkMode) "dark" else "light", NavLogic.largest(local))
            if (style != null) {
                m.setStyle(style.json)
            } else {
                // Geen kaart op het toestel en het platform niet bereikbaar: zeg het, geen leeg scherm zonder uitleg
                CarToast.makeText(carContext, R.string.auto_no_map, CarToast.LENGTH_LONG).show()
            }
            fitted = null
            draw(m, NavEngine.state.value)
        }
    }

    private fun draw(m: NavMap, s: NavState) {
        val trip = s.trip
        m.setRoute(trip?.lijn ?: emptyList(), if (s.navigating) emptyList() else s.trips.getOrNull(if (s.chosen == 0) 1 else 0)?.lijn ?: emptyList())
        m.setDestination(s.destination?.lat, s.destination?.lon)
        val fix = s.fix
        m.setPosition(fix?.lat, fix?.lon)
        if (trip != null && !s.navigating && fitted !== trip) {
            fitted = trip
            m.fitLine(trip.lijn, 60)
        } else if (fix != null && follow && (s.navigating || trip == null)) {
            if (s.navigating) m.moveTo(fix.lat, fix.lon, 16.5, (fix.bearing ?: 0f).toDouble(), 45.0)
            else m.moveTo(fix.lat, fix.lon, 15.0)
        }
    }

    private fun onState(s: NavState) {
        if (s.navigating && !started) {
            navManager.navigationStarted()
            started = true
            follow = true
        } else if (!s.navigating && started) {
            navManager.navigationEnded()
            started = false
        }
        carMap.map?.let { draw(it, s) }
        // Het sjabloon alleen opnieuw als wat er staat verandert
        val nx = s.next
        val key = listOf(
            s.navigating, s.arrived, s.busy, nx?.index, nx?.let { NavLogic.distance(it.meters) },
            NavLogic.duration(s.remainingS), NavLogic.distance(s.remainingM), follow,
        ).joinToString("|")
        if (key != shown) {
            shown = key
            invalidate()
        }
    }

    override fun onGetTemplate(): Template {
        val s = NavEngine.state.value
        val b = NavigationTemplate.Builder()
        val strip = ActionStrip.Builder()
        if (s.navigating) {
            strip.addAction(
                Action.Builder().setTitle(carContext.getString(R.string.nav_stop)).setOnClickListener { NavEngine.stop(carContext) }.build(),
            )
        } else if (s.trip != null) {
            // Hooguit één knop met tekst (oudere Car App-versies weigeren er twee: crash); zoeken als icoon
            strip.addAction(
                Action.Builder().setTitle(carContext.getString(R.string.nav_start)).setOnClickListener { carStart(carContext) }.build(),
            )
            strip.addAction(
                Action.Builder().setIcon(icon(carContext, R.drawable.ic_car_search))
                    .setOnClickListener { screenManager.push(DestinationScreen(carContext)) }.build(),
            )
        } else {
            strip.addAction(
                Action.Builder().setTitle(carContext.getString(R.string.auto_where_to))
                    .setOnClickListener { screenManager.push(DestinationScreen(carContext)) }.build(),
            )
        }
        b.setActionStrip(strip.build())
        b.setMapActionStrip(
            ActionStrip.Builder()
                .addAction(Action.PAN)
                .addAction(
                    Action.Builder().setIcon(icon(carContext, R.drawable.ic_car_recenter)).setOnClickListener {
                        follow = true
                        NavEngine.state.value.fix?.let { f -> carMap.map?.moveTo(f.lat, f.lon, if (started) 16.5 else 15.0) }
                        invalidate()
                    }.build(),
                )
                .addAction(Action.Builder().setIcon(icon(carContext, R.drawable.ic_car_zoom_in)).setOnClickListener { carMap.zoom(1.0) }.build())
                .addAction(Action.Builder().setIcon(icon(carContext, R.drawable.ic_car_zoom_out)).setOnClickListener { carMap.zoom(-1.0) }.build())
                .build(),
        )
        if (s.navigating) {
            val nx = s.next
            val step = nx?.step
            when {
                s.arrived -> b.setNavigationInfo(MessageInfo.Builder(carContext.getString(R.string.nav_arrived)).build())
                nx != null && step != null -> {
                    val turn = Turn.of(step.type)
                    val maneuver = Maneuver.Builder(maneuverType(turn)).setIcon(icon(carContext, turnRes(turn))).build()
                    val sb = Step.Builder(step.tekst.ifEmpty { step.straat }).setManeuver(maneuver)
                    if (step.straat.isNotEmpty()) sb.setRoad(step.straat)
                    b.setNavigationInfo(RoutingInfo.Builder().setCurrentStep(sb.build(), carDistance(nx.meters)).build())
                }
                else -> b.setNavigationInfo(RoutingInfo.Builder().setLoading(true).build())
            }
            if (!s.arrived) {
                val arrive = DateTimeWithZone.create(System.currentTimeMillis() + (s.remainingS * 1000).toLong(), TimeZone.getDefault())
                b.setDestinationTravelEstimate(
                    TravelEstimate.Builder(carDistance(s.remainingM), arrive)
                        .setRemainingTimeSeconds(s.remainingS.toLong().coerceAtLeast(0))
                        .build(),
                )
            }
        }
        return b.build()
    }
}

/** Waar naartoe: recente bestemmingen (dezelfde als op de telefoon) en zoeken. */
class DestinationScreen(carContext: CarContext) : Screen(carContext) {
    override fun onGetTemplate(): Template {
        val items = ItemList.Builder()
        val recent = NavStore.recent(carContext).take(6)
        recent.forEach { p ->
            val row = Row.Builder().setTitle(p.name)
            if (p.label.isNotEmpty() && p.label != p.name) row.addText(p.label.take(80))
            row.setOnClickListener { screenManager.push(RouteScreen(carContext, p)) }
            items.addItem(row.build())
        }
        if (recent.isEmpty()) items.setNoItemsMessage(carContext.getString(R.string.auto_no_recent))
        return ListTemplate.Builder()
            .setTitle(carContext.getString(R.string.auto_where_to))
            .setHeaderAction(Action.BACK)
            .setSingleList(items.build())
            .setActionStrip(
                ActionStrip.Builder().addAction(
                    Action.Builder().setTitle(carContext.getString(R.string.auto_search))
                        .setOnClickListener { screenManager.push(SearchScreen(carContext, null)) }.build(),
                ).build(),
            )
            .build()
    }
}

/** Zoeken met het toetsenbord of de stem van de auto (op het platform, zoals op de telefoon). */
class SearchScreen(carContext: CarContext, private val initial: String?) : Screen(carContext) {
    private val app = carContext.applicationContext as PlatformApp
    private var results: List<Place>? = null
    private var loading = false
    private var error: String? = null

    init {
        initial?.let { search(it) }
    }

    private fun search(q: String) {
        if (q.trim().length < 2) return
        loading = true
        error = null
        invalidate()
        lifecycleScope.launch {
            try {
                results = Nav.search(app, q.trim(), NavEngine.state.value.fix)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                results = emptyList()
                error = when (val code = Nav.errorCode(e)) {
                    "off" -> carContext.getString(R.string.nav_plugin_off)
                    "offline" -> carContext.getString(R.string.nav_search_offline)
                    else -> code
                }
            }
            loading = false
            invalidate()
        }
    }

    override fun onGetTemplate(): Template {
        val b = SearchTemplate.Builder(object : SearchTemplate.SearchCallback {
            override fun onSearchTextChanged(searchText: String) {}
            override fun onSearchSubmitted(searchText: String) = search(searchText)
        })
            .setHeaderAction(Action.BACK)
            .setSearchHint(carContext.getString(R.string.nav_search))
            .setShowKeyboardByDefault(initial == null && results == null)
        initial?.let { b.setInitialSearchText(it) }
        if (loading) {
            b.setLoading(true)
        } else {
            val list = results
            if (list != null) {
                val items = ItemList.Builder()
                list.take(6).forEach { p ->
                    val row = Row.Builder().setTitle(p.name)
                    if (p.label.isNotEmpty() && p.label != p.name) row.addText(p.label.take(80))
                    row.setOnClickListener { screenManager.push(RouteScreen(carContext, p)) }
                    items.addItem(row.build())
                }
                if (list.isEmpty()) items.setNoItemsMessage(error ?: carContext.getString(R.string.nav_search_none))
                b.setItemList(items.build())
            }
        }
        return b.build()
    }
}

/** De route naar een bestemming (met een andere om uit te kiezen) en "Start". */
class RouteScreen(carContext: CarContext, private val place: Place) : Screen(carContext) {
    private var shown: String? = null

    init {
        NavEngine.plan(carContext, place, "auto")
        lifecycleScope.launch {
            NavEngine.state.collect { s ->
                val key = "${s.busy}|${s.trips.size}|${s.chosen}|${s.error}"
                if (key != shown) {
                    shown = key
                    invalidate()
                }
            }
        }
    }

    override fun onGetTemplate(): Template {
        val s = NavEngine.state.value
        val err = s.error
        if (!s.busy && err != null && s.trips.isEmpty()) {
            // Opnieuw proberen (geen netwerk, de routeserver even weg); zonder plek komt de route
            // vanzelf zodra er een plek is (NavEngine)
            return MessageTemplate.Builder(carErrorText(carContext, err))
                .setTitle(place.name)
                .setHeaderAction(Action.BACK)
                .addAction(
                    Action.Builder().setTitle(carContext.getString(R.string.auto_retry))
                        .setOnClickListener { NavEngine.plan(carContext, place, "auto") }.build(),
                )
                .build()
        }
        val b = RoutePreviewNavigationTemplate.Builder().setTitle(place.name).setHeaderAction(Action.BACK)
        if (s.busy || s.trips.isEmpty() || s.destination != place) {
            b.setLoading(true)
            return b.build()
        }
        val items = ItemList.Builder()
        s.trips.forEach { t ->
            val title = SpannableString(" ")
            title.setSpan(DurationSpan.create((t.s + t.vertraging_s).toLong()), 0, 1, Spanned.SPAN_INCLUSIVE_INCLUSIVE)
            var text = NavLogic.distance(t.km * 1000)
            if (t.vertraging_s >= 60) text += " · " + carContext.getString(R.string.nav_delay, NavLogic.duration(t.vertraging_s))
            items.addItem(Row.Builder().setTitle(title).addText(text).build())
        }
        items.setOnSelectedListener { NavEngine.choose(it) }
        items.setSelectedIndex(s.chosen.coerceIn(0, s.trips.size - 1))
        b.setItemList(items.build())
        b.setNavigateAction(
            Action.Builder().setTitle(carContext.getString(R.string.nav_start)).setOnClickListener {
                if (carStart(carContext)) screenManager.popToRoot()
            }.build(),
        )
        return b.build()
    }
}
