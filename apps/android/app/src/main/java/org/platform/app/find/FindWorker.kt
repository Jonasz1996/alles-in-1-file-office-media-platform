package org.platform.app.find

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.CancellationException
import org.platform.app.PlatformApp
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * De melding van Toestel zoeken: om de 15, 30 of 60 minuten (WorkManager; Android kan niet vaker
 * en schuift ze wat op als de batterij moet sparen), en meteen na het aanzetten of met "Nu melden".
 * Voert daarna de opdrachten uit die klaarstonden.
 */
class FindWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as PlatformApp
        val prefs = FindPrefs(app)
        if (!prefs.enabled || app.session.findToken == null) return Result.success()
        // De dienst voor direct bereikbaar weer starten als Android ze stopte
        if (prefs.direct) FindService.start(app)
        val reason = inputData.getString(REASON) ?: "schedule"
        return try {
            Find.handle(app, Find.reportNow(app, reason), poll = true)
            Result.success()
        } catch (e: CancellationException) {
            throw e
        } catch (e: DeviceGone) {
            Find.lost(app)
            Result.success()
        } catch (e: IOException) {
            prefs.lastError = e.message ?: e.toString()
            Find.changed()
            Result.retry()
        } catch (e: Exception) {
            prefs.lastError = e.message ?: e.toString()
            Find.changed()
            Result.failure()
        }
    }

    companion object {
        private const val PERIODIC = "find.periodic"
        private const val NOW = "find.now"
        private const val REASON = "reason"

        private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        /** Om de `minutes` minuten melden (de planning blijft lopen als ze al bestond). */
        fun schedule(context: Context, minutes: Int) {
            val req = PeriodicWorkRequestBuilder<FindWorker>(FindPrefs.interval(minutes).toLong(), TimeUnit.MINUTES)
                .setConstraints(online)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.UPDATE, req)
        }

        /** Meteen één melding (app: aangezet of "Nu melden"). */
        fun now(context: Context, reason: String) {
            val req = OneTimeWorkRequestBuilder<FindWorker>()
                .setConstraints(online)
                .setInputData(workDataOf(REASON to reason))
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, req)
        }

        fun cancel(context: Context) {
            val wm = WorkManager.getInstance(context)
            wm.cancelUniqueWork(PERIODIC)
            wm.cancelUniqueWork(NOW)
        }
    }
}
