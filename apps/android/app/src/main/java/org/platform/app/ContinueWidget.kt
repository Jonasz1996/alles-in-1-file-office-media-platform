package org.platform.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.view.View
import android.widget.RemoteViews
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.platform.app.api.Card
import org.platform.app.api.MediaHome

/** Een regel in de widget (puur, getest in PureTest): titel, bij een aflevering met SxxEyy. */
fun widgetLine(card: Card): String = buildString {
    append(card.title)
    if (card.season != null && card.episode != null) append(" · S%02dE%02d".format(card.season, card.episode))
    card.progress?.let { p ->
        if (p.duration_ms > 0) append(" · ").append((p.position_ms * 100 / p.duration_ms).coerceIn(0, 100)).append("%")
    }
}

/**
 * Widget "Verder kijken" (0.2.42): de eerste drie films of afleveringen uit "Verder kijken" van het
 * platform. Tik op een regel: de film speelt verder (MainActivity, route play/<node>). Ververst bij
 * het plaatsen, elke 30 minuten (Android) en als de app start.
 */
class ContinueWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val pending = goAsync()
        scope.launch {
            try {
                refresh(context.applicationContext, manager, ids)
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        private val ROWS = intArrayOf(R.id.widget_row1, R.id.widget_row2, R.id.widget_row3)

        /** Alle widgets bijwerken (bv. bij de start van de app). */
        fun refreshAll(context: Context) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, ContinueWidget::class.java))
            if (ids.isEmpty()) return
            scope.launch { refresh(context.applicationContext, manager, ids) }
        }

        private suspend fun refresh(context: Context, manager: AppWidgetManager, ids: IntArray) {
            val app = context as? PlatformApp ?: return
            val cards = if (!app.session.loggedIn) {
                null
            } else {
                runCatching { app.api.get("/api/v1/media/home", MediaHome.serializer()).continue_ }.getOrNull()
            }
            val views = RemoteViews(context.packageName, R.layout.widget_continue)
            // De titel opent de app
            views.setOnClickPendingIntent(R.id.widget_title, open(context, null, 0))
            val shown = cards.orEmpty().filter { it.node_id != null }.take(ROWS.size)
            ROWS.forEachIndexed { i, row ->
                val card = shown.getOrNull(i)
                if (card == null) {
                    views.setViewVisibility(row, View.GONE)
                } else {
                    views.setViewVisibility(row, View.VISIBLE)
                    views.setTextViewText(row, widgetLine(card))
                    views.setOnClickPendingIntent(row, open(context, "play/${card.node_id}", i + 1))
                }
            }
            val empty = when {
                cards == null && !app.session.loggedIn -> context.getString(R.string.widget_login)
                cards == null -> context.getString(R.string.widget_offline)
                shown.isEmpty() -> context.getString(R.string.widget_empty)
                else -> null
            }
            views.setViewVisibility(R.id.widget_empty, if (empty == null) View.GONE else View.VISIBLE)
            views.setTextViewText(R.id.widget_empty, empty ?: "")
            manager.updateAppWidget(ids, views)
        }

        private fun open(context: Context, route: String?, code: Int): PendingIntent {
            val intent = Intent(context, MainActivity::class.java).apply {
                if (route != null) {
                    action = "org.platform.app.OPEN"
                    putExtra("route", route)
                }
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            return PendingIntent.getActivity(
                context,
                code,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }
    }
}
