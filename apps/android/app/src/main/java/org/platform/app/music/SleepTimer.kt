package org.platform.app.music

import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import org.platform.app.R

/** Einde van het nummer in plaats van een aantal minuten. */
const val SLEEP_END_OF_TRACK = 0

/** De keuzes van de slaaptimer: minuten, of [SLEEP_END_OF_TRACK]. */
val SLEEP_CHOICES = listOf(15, 30, 60, SLEEP_END_OF_TRACK)

/** Hele minuten die nog over zijn (naar boven afgerond, minstens 1 zolang er tijd is). */
fun sleepMinutesLeft(at: Long, now: Long): Int = if (at <= now) 0 else ((at - now + 59_999) / 60_000).toInt()

/**
 * Slaaptimer voor muziek (0.2.16): na 15, 30 of 60 min, of aan het einde van het nummer, pauzeert
 * de muziek. Loopt in het proces van de app, dat blijft leven zolang MusicService speelt.
 */
object SleepTimer {
    private val handler = Handler(Looper.getMainLooper())
    private var player: Player? = null
    private var pause: Runnable? = null
    private var endListener: Player.Listener? = null

    /** Wanneer de timer afloopt (elapsedRealtime), of null. */
    var at by mutableStateOf<Long?>(null)
        private set

    /** Aan tot het einde van het nummer. */
    var endOfTrack by mutableStateOf(false)
        private set

    /** Uit: niets meer pauzeren. */
    fun cancel() {
        pause?.let(handler::removeCallbacks)
        pause = null
        endListener?.let { l -> player?.removeListener(l) }
        endListener = null
        at = null
        endOfTrack = false
    }

    fun set(p: Player, choice: Int) {
        cancel()
        player = p
        if (choice == SLEEP_END_OF_TRACK) {
            val l = object : Player.Listener {
                override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
                    if (reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO || reason == Player.MEDIA_ITEM_TRANSITION_REASON_REPEAT) {
                        p.pause()
                        cancel()
                    }
                }

                override fun onPlaybackStateChanged(state: Int) {
                    // Het laatste nummer van de wachtrij is uit: de timer is klaar
                    if (state == Player.STATE_ENDED) cancel()
                }
            }
            p.addListener(l)
            endListener = l
            endOfTrack = true
        } else {
            val r = Runnable {
                p.pause()
                cancel()
            }
            pause = r
            at = SystemClock.elapsedRealtime() + choice * 60_000L
            handler.postDelayed(r, choice * 60_000L)
        }
    }
}

/** De keuze van de slaaptimer in de wachtrij; `tick` tekent de resterende minuten opnieuw. */
@Composable
fun SleepRow(player: Player, @Suppress("UNUSED_PARAMETER") tick: Int) {
    val at = SleepTimer.at
    val end = SleepTimer.endOfTrack
    Column(Modifier.padding(vertical = 4.dp)) {
        val state = when {
            end -> stringResource(R.string.sleep_end_of_track)
            at != null -> {
                val left = sleepMinutesLeft(at, SystemClock.elapsedRealtime())
                pluralStringResource(R.plurals.sleep_minutes_left, left, left)
            }
            else -> stringResource(R.string.sleep_off)
        }
        Text(stringResource(R.string.sleep_title) + " · " + state, style = MaterialTheme.typography.titleSmall)
        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(SLEEP_CHOICES, key = { it }) { m ->
                val selected = if (m == SLEEP_END_OF_TRACK) end else false
                FilterChip(
                    selected = selected,
                    onClick = { SleepTimer.set(player, m) },
                    label = { Text(if (m == SLEEP_END_OF_TRACK) stringResource(R.string.sleep_end_of_track) else stringResource(R.string.sleep_minutes, m)) },
                )
            }
            if (at != null || end) {
                item(key = "off") {
                    FilterChip(selected = false, onClick = { SleepTimer.cancel() }, label = { Text(stringResource(R.string.sleep_off)) })
                }
            }
        }
    }
}
