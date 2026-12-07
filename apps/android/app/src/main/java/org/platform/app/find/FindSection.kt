package org.platform.app.find

import android.Manifest
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import kotlinx.coroutines.launch
import org.platform.app.PlatformApp
import org.platform.app.R
import org.platform.app.api.ApiException
import java.text.DateFormat
import java.util.Date

/**
 * Toestel zoeken op het scherm Synchroniseren (0.4.0): aan of uit, direct bereikbaar, hoe vaak
 * melden, nu melden, en wat er ontbreekt (toegang tot de locatie, batterijbeperking).
 */
@Composable
fun FindSection(app: PlatformApp) {
    val context = LocalContext.current
    val prefs = remember { FindPrefs(context) }
    val scope = rememberCoroutineScope()
    val version by Find.updates.collectAsState()
    var resumed by remember { mutableIntStateOf(0) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { resumed++ }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var askBackground by remember { mutableStateOf(false) }

    // Opnieuw gelezen na elke melding of wijziging, en als je terugkomt uit de instellingen
    val on = remember(version, resumed) { Find.isOn(context) }
    val direct = remember(version, resumed) { prefs.direct }
    val interval = remember(version, resumed) { prefs.intervalMin }
    val lastReport = remember(version, resumed) { prefs.lastReport }
    val lastProblem = remember(version, resumed) { prefs.lastProblem }
    val lastError = remember(version, resumed) { prefs.lastError }
    val location = remember(version, resumed) { Locator.hasPermission(context) }
    val background = remember(version, resumed) { Locator.hasBackground(context) }
    val unrestricted = remember(version, resumed) { batteryUnrestricted(context) }

    fun turnOn() {
        busy = true
        error = null
        scope.launch {
            try {
                Find.enable(app)
            } catch (e: ApiException) {
                error = if (e.status == 404) context.getString(R.string.find_plugin_off) else e.message
            } catch (e: Exception) {
                error = e.message ?: e.toString()
            } finally {
                busy = false
            }
        }
    }

    val askAlways = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { turnOn() }
    val askLocation = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        when {
            !Locator.hasPermission(context) -> error = context.getString(R.string.find_need_location)
            !Locator.hasBackground(context) -> askBackground = true
            else -> turnOn()
        }
    }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(stringResource(R.string.find_section), style = MaterialTheme.typography.titleMedium)
        Text(stringResource(R.string.find_hint), style = MaterialTheme.typography.bodySmall)
        Toggle(stringResource(R.string.find_setting), on, enabled = !busy) { want ->
            if (want) {
                val perms = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
                if (Build.VERSION.SDK_INT >= 33) perms += Manifest.permission.POST_NOTIFICATIONS
                askLocation.launch(perms.toTypedArray())
            } else {
                busy = true
                error = null
                scope.launch {
                    try {
                        Find.disable(app)
                    } finally {
                        busy = false
                    }
                }
            }
        }
        if (on) {
            Toggle(stringResource(R.string.find_direct), direct) { want ->
                prefs.direct = want
                Find.resume(context)
                Find.changed()
            }
            Text(stringResource(R.string.find_direct_hint), style = MaterialTheme.typography.bodySmall)
            if (direct && !unrestricted) {
                Text(stringResource(R.string.find_battery), style = MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick = { openBatterySettings(context) }) { Text(stringResource(R.string.find_battery_open)) }
            }
            Text(stringResource(R.string.find_every))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FindPrefs.INTERVALS.forEach { minutes ->
                    FilterChip(
                        selected = interval == minutes,
                        onClick = {
                            prefs.intervalMin = minutes
                            FindWorker.schedule(context, minutes)
                            Find.changed()
                        },
                        label = { Text(stringResource(R.string.find_minutes, minutes)) },
                    )
                }
            }
            Button(onClick = { FindWorker.now(context, "app") }) { Text(stringResource(R.string.find_now)) }
            Text(
                if (lastReport > 0) {
                    stringResource(R.string.find_last, DateFormat.getDateTimeInstance().format(Date(lastReport)))
                } else {
                    stringResource(R.string.find_never)
                },
                style = MaterialTheme.typography.bodySmall,
            )
            if (!location || !background) {
                Text(
                    stringResource(if (!location) R.string.find_need_location else R.string.find_background),
                    color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.bodySmall,
                )
                OutlinedButton(onClick = { openAppSettings(context) }) { Text(stringResource(R.string.find_permission_open)) }
            } else {
                problemText(lastProblem)?.let {
                    Text(stringResource(it), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        (error ?: lastError)?.let {
            Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        }
    }

    if (askBackground) {
        AlertDialog(
            onDismissRequest = {
                askBackground = false
                turnOn()
            },
            title = { Text(stringResource(R.string.find_always_title)) },
            text = { Text(stringResource(R.string.find_background)) },
            confirmButton = {
                TextButton(onClick = {
                    askBackground = false
                    if (Build.VERSION.SDK_INT >= 29) askAlways.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION) else turnOn()
                }) { Text(stringResource(R.string.find_always_go)) }
            },
            dismissButton = {
                TextButton(onClick = {
                    askBackground = false
                    turnOn()
                }) { Text(stringResource(R.string.find_always_later)) }
            },
        )
    }
}

@Composable
private fun Toggle(label: String, checked: Boolean, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(label, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange, enabled = enabled)
    }
}

/** De uitleg bij wat het toestel als probleem meldde (Locator.locate). */
private fun problemText(problem: String?): Int? = when (problem) {
    "no_permission" -> R.string.find_problem_no_permission
    "no_background" -> R.string.find_problem_no_background
    "location_off" -> R.string.find_problem_location_off
    "no_fix" -> R.string.find_problem_no_fix
    else -> null
}

private fun batteryUnrestricted(context: Context): Boolean =
    context.getSystemService(PowerManager::class.java)?.isIgnoringBatteryOptimizations(context.packageName) ?: true

private fun openBatterySettings(context: Context) {
    val ask = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${context.packageName}"))
    runCatching { context.startActivity(ask) }.onFailure {
        runCatching { context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) }
    }
}

private fun openAppSettings(context: Context) {
    runCatching {
        context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null)))
    }
}
