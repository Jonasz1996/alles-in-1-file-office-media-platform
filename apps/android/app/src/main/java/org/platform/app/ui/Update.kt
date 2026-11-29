package org.platform.app.ui

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.widget.Toast
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import kotlinx.coroutines.launch
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import org.platform.app.BuildConfig
import org.platform.app.PlatformApp
import org.platform.app.R

/** "0.10.1" > "0.9.3": per deel als getal (zoals de desktop-app, update.rs). */
fun newer(latest: String, current: String): Boolean {
    fun parts(v: String) = v.removePrefix("v").split('.', '-', '+').take(3).map { it.toIntOrNull() ?: 0 }
    val a = parts(latest)
    val b = parts(current)
    for (i in 0 until 3) {
        val x = a.getOrElse(i) { 0 }
        val y = b.getOrElse(i) { 0 }
        if (x != y) return x > y
    }
    return false
}

/**
 * De update-check van de Android-app (0.2): bij de start vraagt de app aan het platform welke
 * versie het heeft (GET /api/v1/apps/versions). Is die nieuwer, dan één keer per versie de vraag
 * om de nieuwe APK te downloaden; de melding van de download opent het installeren.
 */
@Composable
fun UpdateCheck(app: PlatformApp) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var latest by remember { mutableStateOf<String?>(null) }
    val prefs = remember { context.getSharedPreferences("update", Context.MODE_PRIVATE) }
    LaunchedEffect(Unit) {
        val versions = runCatching {
            app.api.get("/api/v1/apps/versions", MapSerializer(String.serializer(), String.serializer()))
        }.getOrNull() ?: return@LaunchedEffect
        val v = versions["android"] ?: return@LaunchedEffect
        if (newer(v, BuildConfig.VERSION_NAME) && prefs.getString("asked", null) != v) latest = v
    }
    val v = latest ?: return
    AlertDialog(
        onDismissRequest = { prefs.edit().putString("asked", v).apply(); latest = null },
        title = { Text(stringResource(R.string.update_title)) },
        text = { Text(stringResource(R.string.update_text, v, BuildConfig.VERSION_NAME)) },
        confirmButton = {
            TextButton(onClick = {
                prefs.edit().putString("asked", v).apply()
                latest = null
                scope.launch { download(app, context, v) }
            }) { Text(stringResource(R.string.update_download)) }
        },
        dismissButton = {
            TextButton(onClick = { prefs.edit().putString("asked", v).apply(); latest = null }) {
                Text(stringResource(R.string.update_later))
            }
        },
    )
}

private suspend fun download(app: PlatformApp, context: Context, version: String) {
    try {
        // Een verzoek met login eerst: dat ververst het access-token als het verlopen is
        app.api.call("GET", "/api/v1/apps").close()
        val token = app.session.accessToken ?: return
        val request = DownloadManager.Request(Uri.parse(app.api.url("/api/v1/apps/file/platform-android.apk")))
            .addRequestHeader("Authorization", "Bearer $token")
            .setTitle("Platform $version")
            .setMimeType("application/vnd.android.package-archive")
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "platform-android-$version.apk")
        (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
        Toast.makeText(context, context.getString(R.string.update_started), Toast.LENGTH_LONG).show()
    } catch (e: Exception) {
        Toast.makeText(context, e.message ?: e.toString(), Toast.LENGTH_LONG).show()
    }
}
